"""Hunar-Qwen2.5 End-to-End Training, Evaluation, Hugging Face Upload & Viva Server CLI.

Synced with `model.ipynb` so you can run training/serving from either Kaggle Notebook
or Python CLI:
  python model.py train  --model-size 3b --epochs 1
  python model.py upload --repo-id awais22/hunar-qwen2.5-3b-career-coach --private
  python model.py serve  --repo-id awais22/hunar-qwen2.5-3b-career-coach --tunnel
  python model.py all    --model-size 3b --epochs 1
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

ROOT = Path(__file__).resolve().parent
DEFAULT_REPO_ID = "awais22/hunar-qwen3-4b-career-coach-kaggle"
DEFAULT_GITHUB_REPO = "https://github.com/awaisqarni2/Hunar-ML-Agentic.git"

MODEL_MAP = {
    "4b": "unsloth/Qwen3-4B-Instruct-2507-unsloth-bnb-4bit",
    "1.5b": "unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit",
    "3b": "unsloth/Qwen2.5-3B-Instruct-bnb-4bit",
    "7b": "unsloth/Qwen2.5-7B-Instruct-bnb-4bit",
}
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

URL_RE = re.compile(r'https?://[^\s)\]}\x22\x27>,;]+')
TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
ROMAN_URDU_MARKERS = {
    "aap", "ap", "ke", "ka", "ki", "ko", "mein", "me", "se", "aur", "hai",
    "hain", "karein", "karo", "seekhein", "seekho", "pehle", "phir", "agla",
    "kyunke", "madad", "samjhein", "samjho", "zaroori", "behtar", "taraf",
    "abhi", "waqt", "rozana", "hisab", "nahi", "masla", "mukammal", "tayyar",
}
TOOL_ALLOWED_ARGS = {
    "get_user_profile": set(),
    "update_user_profile": {"goal", "level", "skills", "daily_minutes", "weaknesses"},
    "search_hunar_kb": {"query", "track", "top_k"},
    "generate_roadmap_blueprint": {"goal", "known_skills", "level", "daily_minutes", "target_days"},
    "get_topic_workspace": {"roadmap_id", "topic_id"},
    "get_user_progress": {"roadmap_id"},
    "recommend_next_activity": {"roadmap_id"},
    "evaluate_quiz_and_adapt": {"topic_id", "score", "missed_concepts"},
    "web_search_verified": {"query"},
}


def _resolve_hf_token() -> str | None:
    try:
        from kaggle_secrets import UserSecretsClient

        secrets = UserSecretsClient()
        for name in ("HF_FULL_ACCESS", "HF_WRITE_TOKEN", "HF_TOKEN"):
            try:
                tok = secrets.get_secret(name)
                if tok:
                    return tok
            except Exception:
                continue
    except Exception:
        pass
    return os.environ.get("HF_FULL_ACCESS") or os.environ.get("HF_WRITE_TOKEN") or os.environ.get("HF_TOKEN")


def _find_data_file(filename: str, repo_dir: Path) -> Path | None:
    candidates = [
        ROOT / "hunar_lm" / "data" / filename,
        repo_dir / "hunar_lm" / "data" / filename,
        Path(filename),
        Path("/kaggle/working") / filename,
    ]
    kaggle_in = Path("/kaggle/input")
    if kaggle_in.exists():
        candidates.extend(sorted(kaggle_in.rglob(filename)))
    for c in candidates:
        if c.exists():
            return c
    return None


def _ensure_dataset_files(repo_dir: Path) -> tuple[Path, Path, Path]:
    tr = _find_data_file("qwen_sft_train.jsonl", repo_dir)
    va = _find_data_file("qwen_sft_val.jsonl", repo_dir)
    te = _find_data_file("qwen_sft_test.jsonl", repo_dir)
    if tr and va and te:
        return tr, va, te

    if not (repo_dir / ".git").exists():
        subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", "main", DEFAULT_GITHUB_REPO, str(repo_dir)],
            check=True,
        )
    else:
        subprocess.run(["git", "-C", str(repo_dir), "fetch", "--depth", "1", "origin", "main"], check=True)
        subprocess.run(["git", "-C", str(repo_dir), "reset", "--hard", "origin/main"], check=True)

    tr = _find_data_file("qwen_sft_train.jsonl", repo_dir)
    va = _find_data_file("qwen_sft_val.jsonl", repo_dir)
    te = _find_data_file("qwen_sft_test.jsonl", repo_dir)
    if not (tr and va and te) and (repo_dir / "hunar_lm" / "data" / "build_qwen_dataset.py").exists():
        subprocess.run([sys.executable, "-m", "hunar_lm.data.build_qwen_dataset"], cwd=str(repo_dir), check=True)
        tr = _find_data_file("qwen_sft_train.jsonl", repo_dir)
        va = _find_data_file("qwen_sft_val.jsonl", repo_dir)
        te = _find_data_file("qwen_sft_test.jsonl", repo_dir)

    if not (tr and va and te):
        raise FileNotFoundError("Could not locate qwen_sft_{train,val,test}.jsonl.")
    return tr, va, te


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _extract_json_obj(text: str) -> dict[str, Any] | None:
    raw = str(text or "").strip()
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


def _stratified_subset(rows: list[dict[str, Any]], per_task: int = 8) -> list[dict[str, Any]]:
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_task[r.get("task_type", "other")].append(r)
    out: list[dict[str, Any]] = []
    for k in sorted(by_task):
        out.extend(by_task[k][:per_task])
    return out


def _run_benchmark(model, tokenizer, samples: list[dict[str, Any]], tag: str) -> dict[str, Any]:
    import torch
    from unsloth import FastLanguageModel

    FastLanguageModel.for_inference(model)
    records: list[dict[str, Any]] = []
    latencies: list[float] = []
    tok_total = 0
    time_total = 0.0

    for sample in samples:
        msgs = sample["messages"]
        prompt_msgs: list[dict[str, Any]] = []
        ref_assistant = ""
        ctx_urls: set[str] = set()
        user_blob = ""
        for m in msgs:
            if m["role"] == "assistant" and not ref_assistant:
                ref_assistant = m["content"]
                break
            prompt_msgs.append(m)
            if m["role"] in {"system", "user", "tool"}:
                ctx_urls.update(u.rstrip(".,;:") for u in URL_RE.findall(m["content"]))
            if m["role"] == "user":
                user_blob += "\n" + m["content"]

        try:
            prompt_str = tokenizer.apply_chat_template(prompt_msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except TypeError:
            prompt_str = tokenizer.apply_chat_template(prompt_msgs, tokenize=False, add_generation_prompt=True)
        inputs = tokenizer([prompt_str], return_tensors="pt").to("cuda")
        t0 = time.perf_counter()
        with torch.inference_mode():
            outputs = model.generate(
                **inputs,
                max_new_tokens=2400,
                do_sample=False,
                temperature=None,
                top_p=None,
                repetition_penalty=1.08,
                pad_token_id=tokenizer.eos_token_id,
            )
        dt = time.perf_counter() - t0
        gen_ids = outputs[0][inputs["input_ids"].shape[1] :]
        pred = _THINK_RE.sub("", tokenizer.decode(gen_ids, skip_special_tokens=True)).strip()
        latencies.append(dt)
        tok_total += len(gen_ids)
        time_total += max(1e-6, dt)

        pred_urls = {u.rstrip(".,;:") for u in URL_RE.findall(pred)}
        row: dict[str, Any] = {
            "task_type": sample.get("task_type"),
            "zero_hallucinated_url": len(pred_urls - ctx_urls) == 0,
        }
        ref_tcs = TOOL_CALL_RE.findall(ref_assistant)
        if ref_tcs:
            ref_name = json.loads(ref_tcs[0]).get("name")
            pred_tcs = TOOL_CALL_RE.findall(pred)
            tc_ok = False
            if pred_tcs:
                try:
                    pobj = json.loads(pred_tcs[0])
                    p_name = pobj.get("name")
                    p_args = pobj.get("arguments")
                    allowed = TOOL_ALLOWED_ARGS.get(p_name)
                    args_ok = isinstance(p_args, dict) and (allowed is None or set(p_args.keys()).issubset(allowed))
                    tc_ok = p_name == ref_name and args_ok
                except Exception:
                    tc_ok = False
            row["tool_call_ok"] = tc_ok

        task = sample.get("task_type")
        if task in {"roadmap_blueprint", "topic_workspace"}:
            parsed = _extract_json_obj(pred)
            req = (
                ("career_goal", "roadmap_title", "skipped_skills", "phases")
                if task == "roadmap_blueprint"
                else ("topic_title", "learning_objectives", "explanation", "activities")
            )
            row["json_schema_ok"] = bool(parsed and all(k in parsed for k in req))
            if not row["json_schema_ok"] and "Base" not in tag:
                print(f"[JSON eval miss] task={task} len={len(pred)} tail={pred[-120:]!r}")
            if task == "roadmap_blueprint":
                km = re.search(r"KnownSkills=(\[[^\]]*\])", user_blob)
                known = json.loads(km.group(1)) if km else []
                if row["json_schema_ok"] and parsed and known:
                    sk_blob = json.dumps(parsed.get("skipped_skills") or []).lower()
                    mod_titles = [
                        str(m.get("title") or "").lower()
                        for p in (parsed.get("phases") or [])
                        for m in (p.get("modules") or [])
                        if isinstance(m, dict)
                    ]
                    row["personalization_ok"] = all((k.lower() in sk_blob or k.lower() not in mod_titles) for k in known)
                else:
                    row["personalization_ok"] = False
                total_topics = sum(
                    len(m.get("topics") or [])
                    for p in (parsed.get("phases") or [])
                    for m in (p.get("modules") or [])
                    if isinstance(m, dict)
                ) if (row["json_schema_ok"] and parsed) else 0
                row["roadmap_complete_ok"] = bool(
                    row["json_schema_ok"] and parsed and len(parsed.get("phases") or []) >= 3 and total_topics >= 10
                )

        if task == "progress_mastery" and any(s in user_blob for s in ("QuizScore=35%", "QuizScore=48%", "QuizScore=54%", "QuizScore=58%", "QuizScore=62%", "QuizScore=65%")):
            low = pred.lower()
            row["mastery_adapt_ok"] = any(kw in low for kw in ("needs review", "revisit", "revise", "retake", "below the 70%", "practice"))

        if sample.get("language") == "ur_rom" and not ref_tcs:
            words = set(re.findall(r"[a-zA-Z]+", pred.lower()))
            row["roman_urdu_ok"] = len(words & ROMAN_URDU_MARKERS) >= 2

        records.append(row)

    def _rate(key: str) -> float | None:
        vals = [r[key] for r in records if key in r]
        return round(sum(1 for v in vals if v) / len(vals), 4) if vals else None

    return {
        "model_tag": tag,
        "evaluated_samples": len(records),
        "tool_call_accuracy": _rate("tool_call_ok"),
        "json_schema_validity": _rate("json_schema_ok"),
        "zero_hallucinated_url_rate": _rate("zero_hallucinated_url"),
        "profile_personalization_rate": _rate("personalization_ok"),
        "roadmap_completeness_rate": _rate("roadmap_complete_ok"),
        "mastery_adaptation_rate": _rate("mastery_adapt_ok"),
        "roman_urdu_match_rate": _rate("roman_urdu_ok"),
        "avg_latency_sec": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
        "tokens_per_sec": round(tok_total / time_total, 2) if time_total > 0 else 0.0,
    }


def cmd_train(args: argparse.Namespace) -> None:
    from datasets import Dataset, load_dataset
    import matplotlib.pyplot as plt
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel, is_bfloat16_supported
    from unsloth.chat_templates import train_on_responses_only

    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = work_dir / "hunar_repo"
    train_path, val_path, test_path = _ensure_dataset_files(repo_dir)

    train_rows = _load_jsonl(train_path)
    val_rows = _load_jsonl(val_path)
    test_rows = _load_jsonl(test_path)

    if args.hf_blend:
        try:
            hf_ds = load_dataset("NousResearch/hermes-function-calling-v1", "func_calling_singleturn", split="train[:800]")
            added = 0
            for row in hf_ds:
                msgs = []
                for turn in row.get("conversations") or []:
                    role = {"system": "system", "human": "user", "gpt": "assistant", "tool": "tool"}.get(turn.get("from", ""))
                    if role and turn.get("value"):
                        msgs.append({"role": role, "content": str(turn["value"])})
                if len(msgs) >= 2 and msgs[-1]["role"] == "assistant":
                    train_rows.append({"task_type": "hf_tool_calling", "language": "en", "track": "general", "messages": msgs})
                    added += 1
                if added >= 350:
                    break
            print(f"Blended {added} Hermes function-calling samples.")
        except Exception as exc:
            print(f"Skipping optional HF blend: {exc}")

    random.Random(42).shuffle(train_rows)
    print("Dataset splits:", {"train": len(train_rows), "val": len(val_rows), "test": len(test_rows)})
    print("Train distribution:", dict(Counter(r.get("task_type", "unknown") for r in train_rows)))

    base_model = MODEL_MAP[args.model_size]
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=base_model,
        max_seq_length=args.max_seq_length,
        dtype=None,
        load_in_4bit=True,
    )
    model.generation_config.max_length = None

    eval_subset = _stratified_subset(test_rows, per_task=8)
    baseline = _run_benchmark(model, tokenizer, eval_subset, "Base Qwen (Zero-Shot)")
    (work_dir / "baseline_metrics.json").write_text(json.dumps(baseline, indent=2), encoding="utf-8")
    print("Baseline:", json.dumps(baseline, indent=2))

    model = FastLanguageModel.get_peft_model(
        model,
        r=32,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )

    train_ds = Dataset.from_list([{"messages": r["messages"]} for r in train_rows])
    val_ds = Dataset.from_list([{"messages": r["messages"]} for r in val_rows])

    def _fmt(batch):
        texts = []
        for m in batch["messages"]:
            try:
                texts.append(tokenizer.apply_chat_template(m, tokenize=False, add_generation_prompt=False, enable_thinking=False))
            except TypeError:
                texts.append(tokenizer.apply_chat_template(m, tokenize=False, add_generation_prompt=False))
        return {"text": texts}

    train_fmt = train_ds.map(_fmt, batched=True, remove_columns=train_ds.column_names)
    val_fmt = val_ds.map(_fmt, batched=True, remove_columns=val_ds.column_names)

    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=train_fmt,
        eval_dataset=val_fmt,
        dataset_text_field="text",
        max_seq_length=args.max_seq_length,
        packing=False,
        args=SFTConfig(
            output_dir=str(work_dir / "hunar_qwen_checkpoints"),
            per_device_train_batch_size=2,
            per_device_eval_batch_size=2,
            gradient_accumulation_steps=8,
            warmup_steps=15,
            num_train_epochs=args.epochs,
            learning_rate=1e-4,
            fp16=not is_bfloat16_supported(),
            bf16=is_bfloat16_supported(),
            logging_steps=25,
            eval_strategy="steps",
            eval_steps=100,
            save_strategy="steps",
            save_steps=200,
            save_total_limit=2,
            optim="adamw_8bit",
            weight_decay=0.02,
            lr_scheduler_type="cosine",
            neftune_noise_alpha=5,
            seed=42,
            report_to="none",
        ),
    )
    trainer = train_on_responses_only(
        trainer,
        instruction_part="<|im_start|>user\n",
        response_part="<|im_start|>assistant\n",
    )
    trainer.train()

    history = trainer.state.log_history
    tr_s = [h["step"] for h in history if "loss" in h]
    tr_l = [h["loss"] for h in history if "loss" in h]
    ev_s = [h["step"] for h in history if "eval_loss" in h]
    ev_l = [h["eval_loss"] for h in history if "eval_loss" in h]
    plt.figure(figsize=(8, 4.5))
    if tr_s:
        plt.plot(tr_s, tr_l, label="Train Loss", linewidth=2)
    if ev_s:
        plt.plot(ev_s, ev_l, label="Validation Loss", marker="o", linewidth=2)
    plt.title(f"Hunar-Qwen2.5-{args.model_size.upper()} QLoRA Loss Curve")
    plt.xlabel("Step")
    plt.ylabel("Loss")
    plt.grid(alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(work_dir / "hunar_qwen_loss_curve.png", dpi=150)

    finetuned = _run_benchmark(model, tokenizer, eval_subset, f"Hunar-Qwen2.5-{args.model_size.upper()} (Fine-Tuned)")
    (work_dir / "eval_comparison.json").write_text(json.dumps({"baseline": baseline, "finetuned": finetuned}, indent=2), encoding="utf-8")
    print("Fine-Tuned:", json.dumps(finetuned, indent=2))

    import shutil

    lora_dir = work_dir / "hunar_qwen3_4b_lora"
    model.save_pretrained(str(lora_dir))
    tokenizer.save_pretrained(str(lora_dir))

    gguf_out_dir = work_dir / "hunar_qwen3_4b_gguf"
    gguf_out_dir.mkdir(parents=True, exist_ok=True)
    gguf_tmp = Path("/tmp/hunar_qwen3_4b_gguf")
    shutil.rmtree(gguf_tmp, ignore_errors=True)
    gguf_tmp.mkdir(parents=True, exist_ok=True)
    model.save_pretrained_gguf(str(gguf_tmp), tokenizer, quantization_method="q4_k_m")
    for gf in sorted(gguf_tmp.rglob("*.Q4_K_M.gguf")):
        shutil.copy2(gf, gguf_out_dir / gf.name)
    shutil.rmtree(gguf_tmp, ignore_errors=True)
    gguf_files = sorted(gguf_out_dir.glob("*.Q4_K_M.gguf"))
    if gguf_files:
        mf_path = gguf_out_dir / "Modelfile"
        if not mf_path.exists():
            mf_path.write_text(
                f'FROM ./{gguf_files[0].name}\nPARAMETER temperature 0.2\nPARAMETER num_ctx 4096\n'
                'SYSTEM "You are Hunar, a Multi-Agent Career Coach. Use <tool_call> for tools, cite only verified RAG URLs, and respond in clear English."\n',
                encoding="utf-8",
            )
    print("Saved LoRA + GGUF inside:", work_dir)


def cmd_upload(args: argparse.Namespace) -> None:
    from huggingface_hub import HfApi, login

    token = _resolve_hf_token()
    if not token:
        raise RuntimeError("Set HF_WRITE_TOKEN or HF_TOKEN before uploading.")

    work_dir = Path(args.work_dir)
    login(token=token)
    api = HfApi()
    api.create_repo(repo_id=args.repo_id, repo_type="model", private=args.private, exist_ok=True)

    lora_dir = work_dir / "hunar_qwen3_4b_lora"
    if not lora_dir.exists():
        lora_dir = work_dir / "hunar_qwen_lora"
    if lora_dir.exists():
        api.upload_folder(folder_path=str(lora_dir), repo_id=args.repo_id, repo_type="model", commit_message="Upload Hunar-Qwen3-4B LoRA")

    gguf_files = sorted(work_dir.rglob("*.Q4_K_M.gguf"))
    if gguf_files:
        api.upload_file(path_or_fileobj=str(gguf_files[0]), path_in_repo=gguf_files[0].name, repo_id=args.repo_id, repo_type="model")
        mf = gguf_files[0].parent / "Modelfile"
        if mf.exists():
            api.upload_file(path_or_fileobj=str(mf), path_in_repo="Modelfile", repo_id=args.repo_id, repo_type="model")

    for art in ("baseline_metrics.json", "eval_comparison.json", "hunar_qwen_loss_curve.png", "eval_comparison.png"):
        p = work_dir / art
        if p.exists():
            api.upload_file(path_or_fileobj=str(p), path_in_repo=f"viva_reports/{art}", repo_id=args.repo_id, repo_type="model")

    print(f"Uploaded successfully to https://huggingface.co/{args.repo_id}")


def cmd_serve(args: argparse.Namespace) -> None:
    import traceback

    import torch
    import uvicorn
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel
    from unsloth import FastLanguageModel

    token = _resolve_hf_token()
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.repo_id,
        max_seq_length=args.max_seq_length,
        dtype=None,
        load_in_4bit=True,
        token=token,
    )
    for _attr in ("max_length", "temperature", "top_p", "top_k"):
        try:
            if hasattr(model.generation_config, _attr):
                setattr(model.generation_config, _attr, None)
        except Exception:
            pass
    FastLanguageModel.for_inference(model)

    gpu_lock = threading.Lock()
    with gpu_lock:
        warm_in = tokenizer(
            ["<|im_start|>user\nHi<|im_end|>\n<|im_start|>assistant\n"],
            return_tensors="pt",
        ).to("cuda")
        with torch.inference_mode():
            _ = model.generate(
                **warm_in,
                max_new_tokens=8,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )

    app = FastAPI(title="Hunar-Qwen Viva Server")

    class ChatReq(BaseModel):
        model: str = "hunar-qwen3-4b"
        messages: list[dict]
        temperature: float | None = 0.2
        max_tokens: int | None = 2400

    @app.get("/health")
    def health():
        return {"status": "ok", "hf_repo": args.repo_id}

    @app.get("/v1/models")
    def models():
        return {"object": "list", "data": [{"id": "hunar-qwen3-4b", "object": "model"}]}

    def _sanitize_messages(raw_messages: list[dict]) -> list[dict]:
        cleaned = []
        for item in raw_messages or []:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "user").strip().lower()
            if role not in {"system", "user", "assistant", "tool"}:
                role = "user"
            cleaned.append({"role": role, "content": str(item.get("content") or "")})
        return cleaned or [{"role": "user", "content": "Hello"}]

    @app.post("/v1/chat/completions")
    def chat_completions(req: ChatReq):
        try:
            msgs = _sanitize_messages(req.messages)
            try:
                prompt_str = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
            except TypeError:
                prompt_str = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            max_in_len = max(512, int(args.max_seq_length) - 256)
            inputs = tokenizer(
                [prompt_str],
                return_tensors="pt",
                truncation=True,
                max_length=max_in_len,
            ).to("cuda")
            temp = float(req.temperature if req.temperature is not None else 0.0)
            gen_kwargs: dict[str, Any] = {
                "max_new_tokens": min(int(req.max_tokens or 1024), 3072),
                "repetition_penalty": 1.08,
                "pad_token_id": tokenizer.eos_token_id,
            }
            if temp > 0.05:
                gen_kwargs.update({"do_sample": True, "temperature": temp, "top_p": 0.9})
            else:
                gen_kwargs["do_sample"] = False

            with gpu_lock:
                with torch.inference_mode():
                    outputs = model.generate(**inputs, **gen_kwargs)
            gen_ids = outputs[0][inputs["input_ids"].shape[1] :]
            content = _THINK_RE.sub("", tokenizer.decode(gen_ids, skip_special_tokens=True)).strip()
            return {
                "id": "hunar-viva-1",
                "object": "chat.completion",
                "model": req.model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": int(inputs["input_ids"].shape[1]),
                    "completion_tokens": int(len(gen_ids)),
                    "total_tokens": int(inputs["input_ids"].shape[1] + len(gen_ids)),
                },
            }
        except Exception as exc:
            traceback.print_exc()
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass
            return JSONResponse(
                status_code=500,
                content={"error": str(exc), "type": type(exc).__name__},
            )

    if not args.tunnel:
        uvicorn.run(app, host="0.0.0.0", port=args.port)
        return

    threading.Thread(target=lambda: uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning"), daemon=True).start()
    time.sleep(2)
    subprocess.run(["wget", "-q", "-O", "/tmp/cloudflared", "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"], check=True)
    subprocess.run(["chmod", "+x", "/tmp/cloudflared"], check=True)
    proc = subprocess.Popen(["/tmp/cloudflared", "tunnel", "--url", f"http://127.0.0.1:{args.port}", "--no-autoupdate"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    start_t = time.time()
    while time.time() - start_t < 30:
        line = proc.stdout.readline()
        if not line:
            break
        m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", line)
        if m:
            print(f"HUNAR_QWEN_BASE_URL={m.group(0)}")
            break
    proc.wait()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Hunar-Qwen2.5 Training, HF Upload & Viva Server CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_train = sub.add_parser("train", help="Fine-tune Qwen3-4B via QLoRA, benchmark, and export Q4_K_M GGUF")
    p_train.add_argument("--model-size", choices=tuple(MODEL_MAP), default="4b")
    p_train.add_argument("--epochs", type=int, default=1)
    p_train.add_argument("--max-seq-length", type=int, default=4096)
    p_train.add_argument("--work-dir", default="/kaggle/working")
    p_train.add_argument("--hf-blend", action="store_true", help="Optionally blend external Hermes tool samples")

    p_up = sub.add_parser("upload", help="Upload trained LoRA, GGUF & viva reports to Hugging Face")
    p_up.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    p_up.add_argument("--work-dir", default="/kaggle/working")
    p_up.add_argument("--private", action=argparse.BooleanOptionalAction, default=True)

    p_srv = sub.add_parser("serve", help="Load fine-tuned model from HF and serve OpenAI-compatible API")
    p_srv.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    p_srv.add_argument("--max-seq-length", type=int, default=4096)
    p_srv.add_argument("--port", type=int, default=8000)
    p_srv.add_argument("--tunnel", action="store_true", help="Expose via free trycloudflare.com tunnel")

    p_all = sub.add_parser("all", help="Run train followed by upload")
    p_all.add_argument("--model-size", choices=tuple(MODEL_MAP), default="4b")
    p_all.add_argument("--epochs", type=int, default=1)
    p_all.add_argument("--max-seq-length", type=int, default=4096)
    p_all.add_argument("--work-dir", default="/kaggle/working")
    p_all.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    p_all.add_argument("--hf-blend", action="store_true", help="Optionally blend external Hermes tool samples")
    p_all.add_argument("--private", action=argparse.BooleanOptionalAction, default=True)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "train":
        cmd_train(args)
    elif args.command == "upload":
        cmd_upload(args)
    elif args.command == "serve":
        cmd_serve(args)
    elif args.command == "all":
        cmd_train(args)
        cmd_upload(args)


if __name__ == "__main__":
    main()
