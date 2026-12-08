"""Unified 10-tool V2 ToolRegistry with schema validation and {ok, data, source_urls, fetched_at, error} envelopes."""

from __future__ import annotations

import ast
from datetime import datetime, timezone
import operator
from typing import Any, Callable

from hunar_lm.prompts.registry import V2_TOOL_NAMES
from hunar_lm.rag.cache import MultiLayerCache
from hunar_lm.rag.index import OfflineRAGIndex
from hunar_lm.tools.tavily_tool import tavily_extract, web_search_with_fallback
from hunar_lm.understand.kb_lookup import kb_lookup


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def safe_calculator(expression: str) -> dict[str, Any]:
    """Evaluate simple arithmetic safely without eval()."""
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return float(ops[type(node.op)](_eval(node.left), _eval(node.right)))
        if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
            return float(ops[type(node.op)](_eval(node.operand)))
        raise ValueError("Unsupported expression")

    expr = str(expression or "").strip()
    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval(tree.body)
        if val.is_integer():
            val_out: int | float = int(val)
        else:
            val_out = round(val, 4)
        return {"ok": True, "data": {"expression": expr, "result": val_out}, "source_urls": [], "fetched_at": _now_iso(), "error": None}
    except Exception as exc:
        return {"ok": False, "data": None, "source_urls": [], "fetched_at": _now_iso(), "error": f"calc_error:{exc}"}


TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "kb_lookup": {"required": ["goal"], "allowed": {"goal", "top_k"}},
    "kb_search": {"required": ["query"], "allowed": {"query", "top_k"}},
    "web_search": {"required": ["query"], "allowed": {"query", "max_results", "search_depth", "offline"}},
    "fetch_page": {"required": ["urls"], "allowed": {"urls", "offline"}},
    "youtube_search_rank": {"required": ["query"], "allowed": {"query", "goal", "max_results"}},
    "get_module_details": {"required": ["roadmap_id", "module_id"], "allowed": {"roadmap_id", "module_id"}},
    "get_topic_lesson": {"required": ["topic"], "allowed": {"topic", "module", "goal", "level"}},
    "get_today_tasks": {"required": [], "allowed": {"user_id"}},
    "tracker_forecast": {"required": [], "allowed": {"user_id"}},
    "calculator": {"required": ["expression"], "allowed": {"expression"}},
}


class ToolRegistry:
    """Executes all 10 V2 tools safely with strict schema checks and zero unhandled exceptions."""

    def __init__(
        self,
        *,
        cache: MultiLayerCache | None = None,
        rag_index: OfflineRAGIndex | None = None,
        handlers: dict[str, Callable[..., dict[str, Any]]] | None = None,
    ) -> None:
        self.cache = cache
        self.rag_index = rag_index
        self._handlers: dict[str, Callable[..., dict[str, Any]]] = {
            "kb_lookup": lambda goal, top_k=3: kb_lookup(goal, top_k=top_k),
            "kb_search": self._default_kb_search,
            "web_search": self._default_web_search,
            "fetch_page": self._default_fetch_page,
            "youtube_search_rank": self._default_youtube_search_rank,
            "get_module_details": self._default_get_module_details,
            "get_topic_lesson": self._default_get_topic_lesson,
            "get_today_tasks": self._default_get_today_tasks,
            "tracker_forecast": self._default_tracker_forecast,
            "calculator": lambda expression: safe_calculator(expression),
        }
        if handlers:
            self._handlers.update(handlers)

    @property
    def tool_names(self) -> tuple[str, ...]:
        return V2_TOOL_NAMES

    def _default_kb_search(self, query: str, top_k: int = 5) -> dict[str, Any]:
        rag = self.rag_index or OfflineRAGIndex()
        if rag.stats()["total_chunks"] == 0:
            rag.index_kb()
        res = rag.search(query, top_k=top_k, min_score=0.5, source_types=("kb", "lesson", "web"))
        return {
            "ok": not res["abstain"],
            "data": res["chunks"],
            "source_urls": [c["url"] for c in res["chunks"] if c.get("url")],
            "fetched_at": _now_iso(),
            "error": None if not res["abstain"] else "no_kb_match",
        }

    def _default_web_search(
        self,
        query: str,
        max_results: int = 5,
        search_depth: str = "basic",
        offline: bool | None = None,
    ) -> dict[str, Any]:
        return web_search_with_fallback(
            query,
            max_results=max_results,
            search_depth=search_depth,
            cache=self.cache,
            rag_index=self.rag_index,
            offline=offline,
        )

    def _default_fetch_page(self, urls: list[str], offline: bool = False) -> dict[str, Any]:
        return tavily_extract(urls, cache=self.cache, rag_index=self.rag_index, offline=offline)

    def _default_youtube_search_rank(self, query: str, goal: str = "", max_results: int = 3) -> dict[str, Any]:
        from hunar_lm.scraper.tools import youtube_search

        res = youtube_search(f"{query} {goal}".strip(), max_results=max_results)
        return {
            "ok": bool(res.get("ok")),
            "data": res.get("data") or [],
            "source_urls": res.get("source_urls") or [],
            "fetched_at": res.get("fetched_at") or _now_iso(),
            "error": res.get("error"),
        }

    def _default_get_module_details(self, roadmap_id: str, module_id: str) -> dict[str, Any]:
        if self.cache is not None:
            hit = self.cache.get_content("module_details", f"{roadmap_id}:{module_id}")
            if hit:
                return {"ok": True, "data": hit["data"], "source_urls": [], "fetched_at": hit["fetched_at"], "error": None}
        return {"ok": False, "data": None, "source_urls": [], "fetched_at": _now_iso(), "error": "module_not_cached"}

    def _default_get_topic_lesson(self, topic: str, module: str = "", goal: str = "", level: str = "Beginner") -> dict[str, Any]:
        if self.cache is not None:
            for k in (f"{goal}:{topic}", topic):
                hit = self.cache.get_content("topic_lesson", k)
                if hit:
                    return {"ok": True, "data": hit["data"], "source_urls": [], "fetched_at": hit["fetched_at"], "error": None}
        return {
            "ok": False,
            "data": {"topic": topic, "module": module, "goal": goal, "level": level},
            "source_urls": [],
            "fetched_at": _now_iso(),
            "error": "lesson_not_cached",
        }

    def _default_get_today_tasks(self, user_id: int | None = None) -> dict[str, Any]:
        return {"ok": True, "data": {"user_id": user_id, "tasks": []}, "source_urls": [], "fetched_at": _now_iso(), "error": None}

    def _default_tracker_forecast(self, user_id: int | None = None) -> dict[str, Any]:
        return {"ok": True, "data": {"user_id": user_id, "status": "on_track", "completion_percent": 0.0}, "source_urls": [], "fetched_at": _now_iso(), "error": None}

    def validate_call(self, name: str, arguments: dict[str, Any] | None) -> tuple[bool, str | None]:
        if name not in TOOL_SCHEMAS:
            return False, f"unknown_tool:{name}"
        args = arguments or {}
        if not isinstance(args, dict):
            return False, "arguments_must_be_dict"
        spec = TOOL_SCHEMAS[name]
        for req in spec["required"]:
            if req not in args or args[req] in (None, "", []):
                return False, f"missing_required_arg:{req}"
        extra = set(args.keys()) - spec["allowed"]
        if extra:
            return False, f"unexpected_args:{sorted(extra)}"
        return True, None

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        ok, err = self.validate_call(name, arguments)
        if not ok:
            return {"ok": False, "data": None, "source_urls": [], "fetched_at": _now_iso(), "error": err}
        try:
            res = self._handlers[name](**(arguments or {}))
            if not isinstance(res, dict):
                return {"ok": False, "data": None, "source_urls": [], "fetched_at": _now_iso(), "error": "invalid_tool_return"}
            return {
                "ok": bool(res.get("ok")),
                "data": res.get("data"),
                "source_urls": list(res.get("source_urls") or []),
                "fetched_at": str(res.get("fetched_at") or _now_iso()),
                "error": res.get("error"),
            }
        except Exception as exc:
            return {"ok": False, "data": None, "source_urls": [], "fetched_at": _now_iso(), "error": f"tool_exception:{exc}"}
