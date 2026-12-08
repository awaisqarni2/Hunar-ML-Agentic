"""Reusable Qwen3-1.7B QLoRA formatting, token counting, training, resume, GGUF export, and HF demo."""

from __future__ import annotations

import inspect
import json
import math
import os
import re
import shutil
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from hunar_lm.data.gate5_validators import (
    extract_chunk_ids,
    extract_placeholders,
    strip_think_blocks,
    validate_module_topics,
    validate_outline_brief,
    validate_placeholder_integrity,
    validate_topic_mcq,
    validate_topic_teach,
)
from hunar_lm.model.qlora_config import (
    STANDALONE_DEMO_CASES,
    STANDALONE_SYSTEM_PROMPT,
    Qwen3QLoRAConfig,
)

PLACEHOLDER_TOKENS = {"enter_your_token_here", "your_hf_token", "hf_xxx", "changeme"}


def resolve_hf_token(secret_names: tuple[str, ...] = ("HF_FULL_ACCESS", "HF_WRITE_TOKEN", "HF_TOKEN")) -> str | None:
    """Resolve Hugging Face write token strictly from Kaggle Secrets or environment variables."""
    def _clean(val: Any) -> str | None:
        s = str(val or "").strip()
        if not s or s.lower() in PLACEHOLDER_TOKENS:
            return None
        return s

    try:
        from kaggle_secrets import UserSecretsClient  # type: ignore

        client = UserSecretsClient()
        for name in secret_names:
            try:
                tok = _clean(client.get_secret(name))
                if tok:
                    return tok
            except Exception:
                continue
    except Exception:
        pass

    for name in secret_names:
        tok = _clean(os.environ.get(name))
        if tok:
            return tok
    return None


def format_qwen3_messages(
    tokenizer: Any,
    messages: list[dict[str, Any]],
    *,
    add_generation_prompt: bool = False,
) -> str:
    """Format ChatML turns with enable_thinking=False and remove empty Qwen3 <think> wrappers."""
    try:
        rendered = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=add_generation_prompt,
            enable_thinking=False,
        )
    except TypeError:
        rendered = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=add_generation_prompt,
        )
    # Strip any empty/inserted <think>...</think> wrappers identically in train and inference strings
    cleaned = re.sub(r"<think>.*?</think>\s*", "", str(rendered or ""), flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"</?think>\s*", "", cleaned, flags=re.IGNORECASE)
    return cleaned


def assert_train_chat_format_match(tokenizer: Any, sample_messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify exact byte-for-byte prefix parity between training formatting and chat inference prompt."""
    first_asst = next(
        (i for i, m in enumerate(sample_messages) if m.get("role") == "assistant"),
        None,
    )
    if first_asst is None or first_asst == 0:
        raise ValueError("Sample messages must contain a prompt turn followed by an assistant turn.")

    prompt_msgs = sample_messages[:first_asst]
    full_msgs = sample_messages[: first_asst + 1]

    prompt_text = format_qwen3_messages(tokenizer, prompt_msgs, add_generation_prompt=True)
    train_text = format_qwen3_messages(tokenizer, full_msgs, add_generation_prompt=False)

    if "<think>" in prompt_text.lower() or "</think>" in prompt_text.lower():
        raise ValueError("Inference prompt still contains <think> tag after formatting.")
    if "<think>" in train_text.lower() or "</think>" in train_text.lower():
        raise ValueError("Training sample still contains <think> tag after formatting.")
    if not train_text.startswith(prompt_text):
        raise ValueError(
            "Train/chat format mismatch: train_text does not start with add_generation_prompt=True prefix.\n"
            f"Prompt tail: {prompt_text[-140:]!r}\nTrain slice: {train_text[max(0, len(prompt_text)-140):len(prompt_text)+80]!r}"
        )
    expected_marker = "<|im_start|>assistant\n"
    if not prompt_text.endswith(expected_marker):
        raise ValueError(f"Expected generation prompt to end with {expected_marker!r}, got {prompt_text[-60:]!r}")

    return {
        "matched": True,
        "prompt_chars": len(prompt_text),
        "train_chars": len(train_text),
        "marker": expected_marker,
    }


def assert_response_masking_valid(trainer: Any, sample_count: int = 3) -> dict[str, Any]:
    """Fail fast if train_on_responses_only masked 0% or 100% of tokens on training examples."""
    ds = getattr(trainer, "train_dataset", None)
    if ds is None or len(ds) == 0:
        raise ValueError("Trainer train_dataset is empty after masking.")

    ratios: list[float] = []
    limit = min(sample_count, len(ds))
    for i in range(limit):
        item = ds[i]
        labels = item.get("labels") if isinstance(item, dict) else None
        if not labels:
            raise ValueError(f"Sample {i} in masked train_dataset has no 'labels' field.")
        total = len(labels)
        masked = sum(1 for x in labels if int(x) == -100)
        unmasked = total - masked
        if masked == 0 or unmasked == 0:
            raise ValueError(
                f"Response masking broken on sample {i}: total={total}, masked(-100)={masked}, unmasked={unmasked}"
            )
        ratios.append(round(unmasked / total, 4))

    return {"checked": limit, "assistant_token_ratios": ratios}


def count_dataset_tokens(
    tokenizer: Any,
    rows: list[dict[str, Any]],
    *,
    max_seq_length: int = 3072,
) -> dict[str, Any]:
    """Count real Qwen3 tokens across rows formatted identically to SFT training."""
    lengths: list[int] = []
    for row in rows:
        txt = format_qwen3_messages(tokenizer, row.get("messages") or [], add_generation_prompt=False)
        enc = tokenizer(txt, add_special_tokens=False)
        ids = enc["input_ids"] if isinstance(enc, dict) else getattr(enc, "input_ids", [])
        lengths.append(len(ids))

    if not lengths:
        return {
            "count": 0,
            "min": 0,
            "median": 0,
            "p95": 0,
            "p99": 0,
            "max": 0,
            "total_tokens": 0,
            "over_max_seq_length": 0,
            "over_max_seq_length_pct": 0.0,
        }

    s = sorted(lengths)
    n = len(s)
    over = sum(1 for x in s if x > max_seq_length)
    return {
        "count": n,
        "min": s[0],
        "median": s[n // 2],
        "p95": s[min(n - 1, int(n * 0.95))],
        "p99": s[min(n - 1, int(n * 0.99))],
        "max": s[-1],
        "total_tokens": sum(s),
        "max_seq_length_checked": max_seq_length,
        "over_max_seq_length": over,
        "over_max_seq_length_pct": round(100.0 * over / n, 3),
    }


def resolve_effective_max_seq_length(
    token_stats: dict[str, Any],
    *,
    default: int = 3072,
    cap: int = 4096,
) -> int:
    """Adjust max_seq_length upward (rounded to 256, up to cap) only if real tokens exceed default."""
    max_tok = int(token_stats.get("max") or 0)
    if max_tok <= default:
        return default
    rounded = int(math.ceil(max_tok / 256.0) * 256)
    return min(cap, max(default, rounded))


def assert_token_lengths_within_limit(
    token_stats: dict[str, Any],
    max_seq_length: int,
    *,
    split_name: str = "dataset",
) -> None:
    """Fail fast (L6) if real tokenized examples exceed max_seq_length instead of silent truncation."""
    max_tok = int(token_stats.get("max") or 0)
    if max_tok > int(max_seq_length):
        raise ValueError(
            f"{split_name} max real token count ({max_tok}) exceeds effective max_seq_length ({max_seq_length}). "
            "Trim context packs or raise max_seq_length_cap."
        )


def make_stratified_subset(rows: list[dict[str, Any]], *, max_samples: int = 256) -> list[dict[str, Any]]:
    """Select an evenly stratified subset across task_type for fast eval / mid-training validation."""
    if len(rows) <= max_samples:
        return list(rows)
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_task[str(r.get("task_type") or "other")].append(r)

    chosen: list[dict[str, Any]] = []
    keys = sorted(by_task)
    round_idx = 0
    while len(chosen) < max_samples:
        added = False
        for k in keys:
            bucket = by_task[k]
            if round_idx < len(bucket):
                chosen.append(bucket[round_idx])
                added = True
                if len(chosen) >= max_samples:
                    break
        if not added:
            break
        round_idx += 1
    return chosen


def is_full_trainer_checkpoint(ckpt_dir: str | Path | None) -> bool:
    """Return True only when ckpt_dir contains full Trainer state (optimizer.pt + trainer_state.json)."""
    if not ckpt_dir:
        return False
    p = Path(ckpt_dir)
    return p.exists() and (p / "trainer_state.json").exists() and (p / "optimizer.pt").exists()


def find_latest_checkpoint(output_dir: str | Path) -> str | None:
    """Return path to the highest-step valid Trainer checkpoint directory, or None."""
    root = Path(output_dir)
    if not root.exists():
        return None
    best_step = -1
    best_path: Path | None = None
    for cand in root.iterdir():
        if not cand.is_dir():
            continue
        m = re.fullmatch(r"checkpoint-(\d+)", cand.name)
        if not m:
            continue
        if (cand / "trainer_state.json").exists() or (cand / "adapter_model.safetensors").exists():
            step = int(m.group(1))
            if step > best_step:
                best_step = step
                best_path = cand
    return str(best_path) if best_path else None


def download_hf_checkpoint_if_available(
    hf_repo_id: str,
    token: str | None,
    local_dir: str | Path,
    *,
    subfolder: str = "checkpoints/latest",
) -> str | None:
    """Download resumable checkpoint LoRA/state from Hugging Face if present."""
    if not token:
        return None
    try:
        from huggingface_hub import HfApi, snapshot_download

        api = HfApi(token=token)
        files = api.list_repo_files(repo_id=hf_repo_id, repo_type="model")
        prefix = subfolder.strip("/") + "/"
        if not any(f.startswith(prefix) for f in files):
            return None
        dest = Path(local_dir)
        dest.mkdir(parents=True, exist_ok=True)
        snapshot_download(
            repo_id=hf_repo_id,
            repo_type="model",
            token=token,
            local_dir=str(dest),
            allow_patterns=[f"{prefix}*"],
        )
        ckpt_dir = dest / prefix.rstrip("/")
        return str(ckpt_dir) if ckpt_dir.exists() else None
    except Exception:
        return None


def build_sft_config_kwargs(
    cfg: Qwen3QLoRAConfig,
    *,
    output_dir: str,
    gpu_major: int = 7,
    effective_max_seq_length: int | None = None,
    sft_config_cls: Any = None,
) -> dict[str, Any]:
    """Build T4/P100-safe SFTConfig arguments with L1 early-stop, L6 padding_free toggle, and L7 NEFTune OFF."""
    use_bf16 = gpu_major >= 8
    seq_len = effective_max_seq_length or cfg.max_seq_length
    eval_steps = int(cfg.eval_steps)
    save_steps = int(cfg.save_steps)
    # Transformers load_best_model_at_end requires save_steps to be a multiple of eval_steps
    if cfg.load_best_model_at_end and save_steps % eval_steps != 0:
        save_steps = eval_steps
    kwargs: dict[str, Any] = {
        "output_dir": str(output_dir),
        "per_device_train_batch_size": cfg.per_device_train_batch_size,
        "per_device_eval_batch_size": cfg.per_device_eval_batch_size,
        "gradient_accumulation_steps": cfg.gradient_accumulation_steps,
        "warmup_ratio": cfg.warmup_ratio,
        "num_train_epochs": cfg.num_train_epochs,
        "learning_rate": cfg.learning_rate,
        "fp16": not use_bf16,
        "bf16": use_bf16,
        "logging_steps": cfg.logging_steps,
        "eval_strategy": "steps",
        "eval_steps": eval_steps,
        "save_strategy": "steps",
        "save_steps": save_steps,
        "save_total_limit": cfg.save_total_limit,
        "load_best_model_at_end": bool(cfg.load_best_model_at_end),
        "metric_for_best_model": cfg.metric_for_best_model,
        "greater_is_better": bool(cfg.greater_is_better),
        "padding_free": bool(cfg.padding_free),
        "optim": cfg.optim,
        "weight_decay": cfg.weight_decay,
        "lr_scheduler_type": cfg.lr_scheduler_type,
        "max_grad_norm": cfg.max_grad_norm,
        "seed": cfg.seed,
        "report_to": "none",
        "max_seq_length": seq_len,
        "dataset_text_field": "text",
        "packing": False,
    }
    if cfg.neftune_noise_alpha is not None:
        kwargs["neftune_noise_alpha"] = cfg.neftune_noise_alpha

    if sft_config_cls is not None:
        params = set(inspect.signature(sft_config_cls.__init__).parameters.keys())
        if "eval_strategy" not in params and "evaluation_strategy" in params:
            kwargs["evaluation_strategy"] = kwargs.pop("eval_strategy")
        if "max_seq_length" not in params and "max_length" in params:
            kwargs["max_length"] = kwargs.pop("max_seq_length")
        kwargs = {k: v for k, v in kwargs.items() if k in params}

    return kwargs


def create_early_stopping_callback(cfg: Qwen3QLoRAConfig) -> Any:
    """Create Transformers EarlyStoppingCallback using cfg patience & threshold (L1)."""
    from transformers import EarlyStoppingCallback

    return EarlyStoppingCallback(
        early_stopping_patience=int(cfg.early_stopping_patience),
        early_stopping_threshold=float(cfg.early_stopping_threshold),
    )


def extract_best_checkpoint_summary(trainer: Any) -> dict[str, Any]:
    """Extract honest best-step & eval_loss trajectory from Trainer state (L1)."""
    state = getattr(trainer, "state", None)
    history = list(getattr(state, "log_history", None) or [])
    eval_points = [
        {"step": int(h["step"]), "eval_loss": float(h["eval_loss"])}
        for h in history
        if isinstance(h, dict) and "eval_loss" in h and "step" in h
    ]
    best_point = min(eval_points, key=lambda x: x["eval_loss"]) if eval_points else None
    best_ckpt = getattr(state, "best_model_checkpoint", None)
    best_step = None
    if isinstance(best_ckpt, str):
        m = re.search(r"checkpoint-(\d+)", best_ckpt)
        if m:
            best_step = int(m.group(1))
    if best_step is None and best_point is not None:
        best_step = best_point["step"]
    best_metric = getattr(state, "best_metric", None)
    if best_metric is None and best_point is not None:
        best_metric = best_point["eval_loss"]
    return {
        "best_step": best_step,
        "best_eval_loss": round(float(best_metric), 4) if best_metric is not None else None,
        "best_model_checkpoint": best_ckpt,
        "final_step": int(getattr(state, "global_step", 0) or 0),
        "eval_points_count": len(eval_points),
        "eval_history": eval_points,
    }


def create_hf_checkpoint_callback(hf_repo_id: str, token: str | None, work_dir: str | Path) -> Any:
    """Create a TrainerCallback that pushes full Trainer checkpoints (when saved) + LoRA progress to HF."""
    from transformers import TrainerCallback

    class _HFCheckpointCallback(TrainerCallback):
        def _push_snapshot(self, args, state, model_ref, tokenizer_ref, tag: str) -> None:
            if not token or model_ref is None:
                return
            stage_dir = Path(work_dir) / "_hf_ckpt_stage"
            shutil.rmtree(stage_dir, ignore_errors=True)
            stage_dir.mkdir(parents=True, exist_ok=True)
            try:
                latest_ckpt = find_latest_checkpoint(getattr(args, "output_dir", "")) if args else None
                if tag == "step_save" and is_full_trainer_checkpoint(latest_ckpt):
                    upload_src = Path(latest_ckpt)
                else:
                    model_ref.save_pretrained(str(stage_dir))
                    if tokenizer_ref is not None:
                        tokenizer_ref.save_pretrained(str(stage_dir))
                    upload_src = stage_dir

                (upload_src / "training_state.json").write_text(
                    json.dumps(
                        {
                            "tag": tag,
                            "global_step": int(getattr(state, "global_step", 0)),
                            "epoch": float(getattr(state, "epoch", 0.0) or 0.0),
                            "best_metric": getattr(state, "best_metric", None),
                            "has_optimizer": is_full_trainer_checkpoint(upload_src),
                            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                from huggingface_hub import HfApi

                api = HfApi(token=token)
                api.create_repo(repo_id=hf_repo_id, repo_type="model", private=True, exist_ok=True)
                api.upload_folder(
                    folder_path=str(upload_src),
                    repo_id=hf_repo_id,
                    repo_type="model",
                    path_in_repo="checkpoints/latest",
                    commit_message=f"Checkpoint ({tag}) at step {getattr(state, 'global_step', 0)}",
                )
            except Exception as exc:
                print(f"[HFCheckpointCallback] Warning: skipped HF push ({exc})")
            finally:
                shutil.rmtree(stage_dir, ignore_errors=True)

        def on_save(self, args, state, control, **kwargs):
            self._push_snapshot(args, state, kwargs.get("model"), kwargs.get("processing_class") or kwargs.get("tokenizer"), "step_save")

        def on_epoch_end(self, args, state, control, **kwargs):
            self._push_snapshot(args, state, kwargs.get("model"), kwargs.get("processing_class") or kwargs.get("tokenizer"), "epoch_end")

    return _HFCheckpointCallback()


def find_q4_km_gguf_files(search_roots: list[str | Path]) -> list[Path]:
    """Recursively find *.gguf artifacts across search roots, prioritizing Q4_K_M files (L4 fix)."""
    seen: dict[Path, Path] = {}
    for root in search_roots:
        p = Path(root)
        if not p.exists():
            continue
        candidates = [p] if p.is_file() and p.suffix.lower() == ".gguf" else list(p.rglob("*.gguf"))
        for gf in candidates:
            if gf.is_file():
                resolved = gf.resolve()
                seen[resolved] = gf

    def _sort_key(path: Path) -> tuple[int, int, str]:
        name_l = path.name.lower()
        is_q4 = 1 if ("q4_k_m" in name_l or "q4-k-m" in name_l) else 0
        try:
            sz = path.stat().st_size
        except OSError:
            sz = 0
        return (is_q4, sz, path.name)

    return sorted(seen.values(), key=_sort_key, reverse=True)


def export_q4_km_gguf_via_tmp(
    model: Any,
    tokenizer: Any,
    cfg: Qwen3QLoRAConfig,
    *,
    work_dir: str | Path | None = None,
    search_root: str | Path | None = None,
) -> dict[str, Any]:
    """Save LoRA adapter, quantize Q4_K_M GGUF cleanly via /tmp (including *_gguf sibling), and verify size >= 700 MB."""
    wdir = Path(work_dir or cfg.work_dir)
    lora_dir = wdir / "hunar_qwen3_1_7b_lora"
    gguf_out_dir = wdir / "hunar_qwen3_1_7b_gguf"
    tmp_dir = Path(cfg.gguf_tmp_dir)
    sibling_tmp_gguf = tmp_dir.parent / f"{tmp_dir.name}_gguf"

    lora_dir.mkdir(parents=True, exist_ok=True)
    gguf_out_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(lora_dir))
    tokenizer.save_pretrained(str(lora_dir))

    shutil.rmtree(tmp_dir, ignore_errors=True)
    shutil.rmtree(sibling_tmp_gguf, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_parent = str(tmp_dir.parent if tmp_dir.parent.exists() else "/")
    tmp_free_gb = shutil.disk_usage(tmp_parent).free / (1024 ** 3)

    gguf_file = ""
    gguf_size_mb = 0.0
    extra_roots: list[str | Path] = [tmp_dir, sibling_tmp_gguf]
    if search_root is not None:
        extra_roots.append(search_root)

    try:
        if tmp_free_gb >= 8.0 or search_root is not None:
            model.save_pretrained_gguf(
                str(tmp_dir),
                tokenizer,
                quantization_method=cfg.quantization_method,
            )
            found_ggufs = find_q4_km_gguf_files(extra_roots)
            if found_ggufs:
                gf = found_ggufs[0]
                dest = gguf_out_dir / gf.name
                shutil.copy2(gf, dest)
                gguf_file = str(dest)
                gguf_size_mb = round(dest.stat().st_size / (1024 * 1024), 1)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        shutil.rmtree(sibling_tmp_gguf, ignore_errors=True)

    gguf_name = Path(gguf_file).name if gguf_file else "Qwen3-1.7B.Q4_K_M.gguf"
    modelfile_text = (
        f"FROM ./{gguf_name}\n"
        f"PARAMETER temperature 0.2\n"
        f"PARAMETER num_ctx 4096\n"
        f'SYSTEM "{STANDALONE_SYSTEM_PROMPT}"\n'
    )
    modelfile_path = gguf_out_dir / "Modelfile"
    modelfile_path.write_text(modelfile_text, encoding="utf-8")

    (gguf_out_dir / "llama_server_cmd.txt").write_text(
        f"llama-server -m {gguf_name} -c 4096 -t 3 --port 8080\n",
        encoding="utf-8",
    )

    min_mb = float(getattr(cfg, "gguf_min_size_mb", 700.0))
    if not gguf_file or not Path(gguf_file).exists():
        smoke_ok = False
        smoke_reason = "Q4_K_M .gguf artifact missing after /tmp recursive scan"
    elif gguf_size_mb < min_mb:
        smoke_ok = False
        smoke_reason = f"GGUF size {gguf_size_mb} MB is below minimum {min_mb} MB"
    else:
        smoke_ok = True
        smoke_reason = "ok"

    return {
        "lora_dir": str(lora_dir),
        "gguf_dir": str(gguf_out_dir),
        "gguf_file": gguf_file,
        "gguf_size_mb": gguf_size_mb,
        "tmp_free_gb": round(tmp_free_gb, 2),
        "modelfile": str(modelfile_path),
        "smoke_ok": smoke_ok,
        "smoke_reason": smoke_reason,
    }


def upload_lora_to_hf(
    cfg: Qwen3QLoRAConfig,
    token: str,
    *,
    lora_dir: str | Path,
    report_files: list[str | Path] = (),
) -> dict[str, Any]:
    """L5: Upload LoRA adapter, tokenizer, and eval reports to HF immediately after training/eval."""
    from huggingface_hub import HfApi, login

    if not token:
        raise ValueError("Missing HF write token.")
    lora_path = Path(lora_dir)
    if not lora_path.exists():
        raise FileNotFoundError(f"LoRA directory missing: {lora_path}")

    login(token=token)
    api = HfApi(token=token)
    api.create_repo(repo_id=cfg.hf_repo_id, repo_type="model", private=True, exist_ok=True)

    api.upload_folder(
        folder_path=str(lora_path),
        repo_id=cfg.hf_repo_id,
        repo_type="model",
        commit_message=f"Upload Hunar-Qwen3-{cfg.model_label.upper()} ({cfg.platform}) LoRA adapter (root)",
    )
    api.upload_folder(
        folder_path=str(lora_path),
        path_in_repo="hunar_qwen3_1_7b_lora",
        repo_id=cfg.hf_repo_id,
        repo_type="model",
        commit_message=f"Upload Hunar-Qwen3-{cfg.model_label.upper()} ({cfg.platform}) LoRA adapter (subfolder)",
    )

    uploaded_reports: list[str] = []
    for rp in report_files:
        p = Path(rp)
        if p.exists():
            api.upload_file(
                path_or_fileobj=str(p),
                path_in_repo=f"viva_reports/{p.name}",
                repo_id=cfg.hf_repo_id,
                repo_type="model",
            )
            uploaded_reports.append(p.name)

    return {
        "hf_repo_url": f"https://huggingface.co/{cfg.hf_repo_id}",
        "lora_uploaded": True,
        "uploaded_reports": uploaded_reports,
    }


def upload_gguf_to_hf(
    cfg: Qwen3QLoRAConfig,
    token: str,
    *,
    gguf_dir: str | Path,
    model: Any = None,
    tokenizer: Any = None,
) -> dict[str, Any]:
    """L5: Upload verified Q4_K_M GGUF, Modelfile, and run command to Hugging Face."""
    from huggingface_hub import HfApi, login

    if not token:
        raise ValueError("Missing HF write token.")
    login(token=token)
    api = HfApi(token=token)
    api.create_repo(repo_id=cfg.hf_repo_id, repo_type="model", private=True, exist_ok=True)

    gguf_files = find_q4_km_gguf_files([Path(gguf_dir)])
    uploaded_gguf = ""
    if gguf_files:
        gp = gguf_files[0]
        api.upload_file(path_or_fileobj=str(gp), path_in_repo=gp.name, repo_id=cfg.hf_repo_id, repo_type="model")
        uploaded_gguf = gp.name
    elif model is not None and tokenizer is not None:
        model.push_to_hub_gguf(
            cfg.hf_repo_id,
            tokenizer,
            quantization_method=cfg.quantization_method,
            token=token,
        )
        uploaded_gguf = "streamed_push_to_hub_gguf"

    for extra_name in ("Modelfile", "llama_server_cmd.txt"):
        ep = Path(gguf_dir) / extra_name
        if ep.exists():
            api.upload_file(path_or_fileobj=str(ep), path_in_repo=extra_name, repo_id=cfg.hf_repo_id, repo_type="model")

    return {
        "hf_repo_url": f"https://huggingface.co/{cfg.hf_repo_id}",
        "uploaded_gguf": uploaded_gguf,
    }


def upload_artifacts_to_hf(
    cfg: Qwen3QLoRAConfig,
    token: str,
    *,
    lora_dir: str | Path,
    gguf_dir: str | Path,
    report_files: list[str | Path] = (),
    model: Any = None,
    tokenizer: Any = None,
) -> dict[str, Any]:
    """Upload LoRA adapter first (L5), then Q4_K_M GGUF + Modelfile + eval reports to private HF repo."""
    lora_res = upload_lora_to_hf(cfg, token, lora_dir=lora_dir, report_files=report_files)
    gguf_res = upload_gguf_to_hf(cfg, token, gguf_dir=gguf_dir, model=model, tokenizer=tokenizer)
    return {
        "hf_repo_url": lora_res["hf_repo_url"],
        "lora_uploaded": lora_res["lora_uploaded"],
        "uploaded_gguf": gguf_res["uploaded_gguf"],
        "uploaded_reports": lora_res["uploaded_reports"],
    }


def _extract_json_block(text: str) -> dict[str, Any] | None:
    raw = strip_think_blocks(text)
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except Exception:
        s, e = raw.find("{"), raw.rfind("}")
        if s != -1 and e > s:
            try:
                obj = json.loads(raw[s : e + 1])
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def validate_demo_case_output(case: dict[str, Any], raw_output: str) -> dict[str, Any]:
    """Validate one standalone HF demo response against Gate 5 validators."""
    cleaned = strip_think_blocks(raw_output)
    kind = case["kind"]
    user_blob = "\n".join(str(m.get("content") or "") for m in case["messages"] if m.get("role") == "user")
    chunk_ids = extract_chunk_ids(user_blob)
    placeholders = extract_placeholders(user_blob)

    errs = validate_placeholder_integrity(cleaned, user_blob, forbid_raw_urls=True)
    if kind == "clarify":
        low = cleaned.lower()
        if "understand you want" not in low or "is that right" not in low or "?" not in cleaned:
            errs.append("Clarification case did not ask 'I understand you want ... Is that right?'")
        if "<tool_call>" in low:
            errs.append("Clarification case must not call tools before confirmation.")
    elif kind == "outline_brief":
        errs.extend(validate_outline_brief(_extract_json_block(cleaned), user_blob))
    elif kind == "module_topics":
        errs.extend(
            validate_module_topics(
                _extract_json_block(cleaned),
                chunk_ids,
                placeholders,
                expected_est_hours=case.get("expected_est_hours"),
                context_text=user_blob,
            )
        )
    elif kind == "topic_teach_and_mcq":
        errs.extend(validate_topic_teach(cleaned, placeholders, is_offline=False, context_text=user_blob))
        mcq_obj = _extract_json_block(cleaned)
        errs.extend(validate_topic_mcq(mcq_obj, user_blob, chunk_ids))
    elif kind == "general_qa":
        if len(cleaned.strip()) < 25:
            errs.append("General QA answer is too short.")
        if "[ctx:" not in cleaned.lower():
            errs.append("General QA answer must cite at least one [ctx:...] chunk id.")
    elif kind == "abstain":
        low = cleaned.lower()
        if not any(kw in low for kw in ("don't have reliable", "couldn't find reliable", "cannot verify", "connect to the internet", "offline", "not enough reliable")):
            errs.append("Offline abstain case did not clearly abstain.")

    return {
        "name": case["name"],
        "kind": kind,
        "passed": len(errs) == 0,
        "errors": errs,
        "output_preview": cleaned[:600],
    }


def _resolve_hf_demo_model_source(hf_repo_id: str, token: str | None) -> str:
    """Resolve HF repo root or hunar_qwen3_1_7b_lora/ subfolder seamlessly for FastLanguageModel."""
    try:
        from huggingface_hub import HfApi, snapshot_download

        api = HfApi(token=token)
        files = api.list_repo_files(repo_id=hf_repo_id, repo_type="model")
        if "adapter_config.json" in files or "config.json" in files:
            return hf_repo_id
        sub = "hunar_qwen3_1_7b_lora/"
        if any(f.startswith(sub) for f in files):
            local_root = Path("/tmp/hunar_hf_demo_repo")
            snapshot_download(
                repo_id=hf_repo_id,
                repo_type="model",
                token=token,
                local_dir=str(local_root),
                allow_patterns=[f"{sub}*"],
            )
            candidate = local_root / "hunar_qwen3_1_7b_lora"
            if (candidate / "adapter_config.json").exists():
                return str(candidate)
    except Exception:
        pass
    return hf_repo_id


def run_standalone_hf_demo(
    cfg: Qwen3QLoRAConfig | None = None,
    *,
    token: str | None = None,
    max_new_tokens: int = 1200,
) -> list[dict[str, Any]]:
    """Standalone demo (L5): load trained Hunar-Qwen3-1.7B from HF and run all 6 test cases."""
    import torch
    from unsloth import FastLanguageModel

    cfg = cfg or Qwen3QLoRAConfig()
    tok = token or resolve_hf_token(cfg.hf_secret_names)
    model_source = _resolve_hf_demo_model_source(cfg.hf_repo_id, tok)
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=model_source,
        max_seq_length=cfg.max_seq_length,
        dtype=torch.float16,
        load_in_4bit=True,
        token=tok,
    )
    FastLanguageModel.for_inference(model)

    results: list[dict[str, Any]] = []
    for case in STANDALONE_DEMO_CASES:
        prompt_text = format_qwen3_messages(tokenizer, case["messages"], add_generation_prompt=True)
        inputs = tokenizer([prompt_text], return_tensors="pt").to(model.device)
        t0 = time.perf_counter()
        with torch.no_grad():
            out_ids = model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                use_cache=True,
                pad_token_id=tokenizer.eos_token_id,
            )
        dt = round(time.perf_counter() - t0, 2)
        gen_ids = out_ids[0][inputs["input_ids"].shape[1] :]
        decoded = strip_think_blocks(tokenizer.decode(gen_ids, skip_special_tokens=True))
        checked = validate_demo_case_output(case, decoded)
        checked["latency_sec"] = dt
        checked["gen_tokens"] = int(len(gen_ids))
        print(f"\n=== [{checked['name']}] passed={checked['passed']} ({dt}s, {checked['gen_tokens']} tok) ===")
        if checked["errors"]:
            print("Errors:", checked["errors"])
        print(decoded[:900])
        results.append(checked)
    return results
