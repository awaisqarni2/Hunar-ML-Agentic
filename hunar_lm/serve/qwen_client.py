"""HTTP client for fine-tuned Hunar-Qwen2.5 serving endpoints.

Works identically with:
- Kaggle GPU FastAPI + Cloudflare Quick Tunnel (HUNAR_QWEN_BASE_URL)
- Local Ollama OpenAI-compatible server (http://127.0.0.1:11434)
- Local llama.cpp `llama-server` (/v1/chat/completions or /completion)
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

_TOOL_CALL_BLOCK_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class QwenUnavailable(RuntimeError):
    """Raised when the configured Hunar-Qwen server is down or times out."""


def parse_qwen_tool_calls(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Strip any <think> traces, extract <tool_call>{...}</tool_call>, and return (clean_text, calls)."""
    raw = _THINK_BLOCK_RE.sub("", str(text or "")).strip()
    calls: list[dict[str, Any]] = []
    for match in _TOOL_CALL_BLOCK_RE.finditer(raw):
        try:
            payload = json.loads(match.group(1))
        except Exception:
            continue
        name = payload.get("name")
        arguments = payload.get("arguments")
        if isinstance(name, str) and name.strip():
            if not isinstance(arguments, dict):
                arguments = {}
            calls.append({"name": name.strip(), "arguments": arguments})
    clean_text = _TOOL_CALL_BLOCK_RE.sub("", raw).strip()
    return clean_text, calls


def _format_tool_system_hint(tools: list[dict[str, Any]] | None) -> str:
    if not tools:
        return ""
    lines = ["Available tools (call via <tool_call>{\"name\": ..., \"arguments\": {...}}</tool_call>):"]
    for item in tools:
        fn = item.get("function", item) if isinstance(item, dict) else {}
        name = fn.get("name") or getattr(item, "name", "")
        desc = fn.get("description") or ""
        params = fn.get("parameters") or {}
        if name:
            lines.append(f"- {name}: {desc} Schema: {json.dumps(params, ensure_ascii=False)}")
    return "\n".join(lines)


class HunarQwenClient:
    """Zero-dependency HTTP client for Hunar-Qwen servers."""

    def __init__(
        self,
        base_url: str,
        model: str = "hunar-qwen3-4b",
        timeout: int = 30,
    ) -> None:
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.model = model
        self.timeout = timeout

    def health(self) -> bool:
        """Return True if /health or /v1/models responds 200 OK."""
        if not self.base_url:
            return False
        for path in ("/health", "/v1/models"):
            try:
                req = urllib.request.Request(
                    self.base_url + path,
                    headers={"User-Agent": "HunarBackend/1.0"},
                )
                with urllib.request.urlopen(req, timeout=min(5, self.timeout)) as resp:
                    if 200 <= getattr(resp, "status", 200) < 300:
                        return True
            except Exception:
                continue
        return False

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.25,
        max_tokens: int = 768,
    ) -> dict[str, Any]:
        """Call /v1/chat/completions (fallback /completion) and parse tool calls."""
        if not self.base_url:
            raise QwenUnavailable("Empty base_url")

        prepared = [dict(m) for m in (messages or [])]
        if tools:
            hint = _format_tool_system_hint(tools)
            if prepared and prepared[0].get("role") == "system":
                prepared[0]["content"] = f"{prepared[0].get('content', '')}\n{hint}".strip()
            else:
                prepared.insert(0, {"role": "system", "content": hint})

        body = json.dumps(
            {
                "model": self.model,
                "messages": prepared,
                "temperature": float(temperature),
                "max_tokens": int(max_tokens),
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            self.base_url + "/v1/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "HunarBackend/1.0",
            },
        )
        last_exc: Exception | None = None
        data: dict[str, Any] = {}
        t_start = time.monotonic()
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                # Fallback to llama-server /completion ONLY if /v1/chat/completions is missing (404/405).
                if isinstance(exc, urllib.error.HTTPError):
                    if exc.code in (404, 405):
                        break
                    raise QwenUnavailable(str(exc)) from exc
                if (
                    attempt == 0
                    and isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionResetError))
                    and (time.monotonic() - t_start) < 15.0
                ):
                    time.sleep(0.5)
                    continue
                raise QwenUnavailable(str(exc)) from exc

        if last_exc is not None:
            try:
                prompt_text = "\n".join(
                    f"<|im_start|>{m.get('role', 'user')}\n{m.get('content', '')}<|im_end|>"
                    for m in prepared
                ) + "\n<|im_start|>assistant\n"
                comp_body = json.dumps(
                    {"prompt": prompt_text, "n_predict": int(max_tokens), "temperature": float(temperature)}
                ).encode("utf-8")
                comp_req = urllib.request.Request(
                    self.base_url + "/completion",
                    data=comp_body,
                    headers={"Content-Type": "application/json", "User-Agent": "HunarBackend/1.0"},
                )
                with urllib.request.urlopen(comp_req, timeout=self.timeout) as resp:
                    comp_data = json.loads(resp.read().decode("utf-8"))
                raw_text = str(comp_data.get("content") or "")
                clean_text, parsed_calls = parse_qwen_tool_calls(raw_text)
                return {
                    "text": clean_text,
                    "tool_calls": parsed_calls,
                    "raw": raw_text,
                    "usage": {},
                }
            except Exception:
                raise QwenUnavailable(str(last_exc)) from last_exc

        choice_msg = ((data.get("choices") or [{}])[0].get("message")) or {}
        raw_content = str(choice_msg.get("content") or "")
        clean_text, parsed_calls = parse_qwen_tool_calls(raw_content)

        # Also support native OpenAI `tool_calls` array if a server returns it directly
        for tc in choice_msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            name = fn.get("name")
            raw_args = fn.get("arguments", {})
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args)
                except Exception:
                    args = {}
            elif isinstance(raw_args, dict):
                args = raw_args
            else:
                args = {}
            if isinstance(name, str) and name.strip():
                parsed_calls.append({"name": name.strip(), "arguments": args})

        return {
            "text": clean_text,
            "tool_calls": parsed_calls,
            "raw": raw_content,
            "usage": data.get("usage") or {},
        }
