"""Pretrain Hunar-LM from random weights.

Run on Kaggle where torch + transformers exist. The model is built
from a fresh LlamaConfig; no pretrained checkpoint is loaded.
Checkpoints save model, optimizer, scheduler, step, tokens, and RNG
so a Kaggle session can stop and the next session can resume.
"""
import json
import math
import random
import time
from pathlib import Path

from .config import CONFIGS


def build_fresh_model(config_name="mini", vocab_size=None):
    try:
        from transformers import LlamaConfig, LlamaForCausalLM
    except ImportError as exc:
        raise RuntimeError("Install torch + transformers on Kaggle to train Hunar-LM") from exc
    cfg = CONFIGS[config_name]
    hf_config = LlamaConfig(
        vocab_size=int(vocab_size or cfg.vocab_size), hidden_size=cfg.hidden_size,
        intermediate_size=cfg.intermediate_size, num_hidden_layers=cfg.num_hidden_layers,
        num_attention_heads=cfg.num_attention_heads, num_key_value_heads=cfg.num_key_value_heads,
        max_position_embeddings=cfg.max_position_embeddings, tie_word_embeddings=cfg.tie_word_embeddings)
    return LlamaForCausalLM(hf_config)  # random init; no pretrained weights


def training_plan(config_name="mini"):
    cfg = CONFIGS[config_name]
    return {"model": cfg.name, "estimated_params": cfg.estimate_params(),
            "optimizer": "AdamW(0.9, 0.95, wd=0.1)", "precision": "fp16 AMP on T4",
            "checkpoint_every_minutes": 20, "resume": "model+optimizer+scheduler+data+RNG"}


def pack_sequences(token_ids, seq_len):
    """Pack one token stream into fixed-length training rows."""
    seq_len = int(seq_len)
    usable = (len(token_ids) // seq_len) * seq_len
    return [list(token_ids[i:i + seq_len]) for i in range(0, usable, seq_len)]


def make_batches(rows, batch_size, start_step=0):
    """Yield deterministic batches; start_step resumes data position."""
    if not rows:
        return
    step = int(start_step)
    while True:
        batch = [rows[(step * batch_size + i) % len(rows)] for i in range(batch_size)]
        yield step, batch
        step += 1


def save_checkpoint(path, model, optimizer, scheduler, step, tokens_seen, config_name):
    import torch
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"model": model.state_dict(), "optimizer": optimizer.state_dict(),
                "scheduler": scheduler.state_dict(), "step": int(step),
                "tokens_seen": int(tokens_seen), "config_name": config_name,
                "rng": torch.get_rng_state(), "python_rng": random.getstate()}, path)
    return str(path)


def load_checkpoint(path, model, optimizer, scheduler):
    import torch
    state = torch.load(path, map_location="cpu")
    model.load_state_dict(state["model"]); optimizer.load_state_dict(state["optimizer"])
    scheduler.load_state_dict(state["scheduler"])
    if state.get("rng") is not None:
        torch.set_rng_state(state["rng"])
    return int(state.get("step", 0)), int(state.get("tokens_seen", 0))


def train_pretrain(token_ids, config_name="mini", vocab_size=None, seq_len=512,
                   batch_size=4, max_steps=100, lr=3e-4, checkpoint_dir="/kaggle/working/hunar-checkpoints",
                   checkpoint_minutes=20, log_every=10):
    """Train from scratch and return measured loss/throughput numbers."""
    import torch
    from torch.optim import AdamW
    from transformers import get_cosine_schedule_with_warmup
    device = "cuda" if torch.cuda.is_available() else "cpu"
    rows = pack_sequences(token_ids, seq_len)
    if not rows:
        raise ValueError("Corpus is shorter than one sequence; add more text")
    model = build_fresh_model(config_name, vocab_size=vocab_size).to(device)
    optimizer = AdamW(model.parameters(), lr=lr, betas=(0.9, 0.95), weight_decay=0.1)
    scheduler = get_cosine_schedule_with_warmup(optimizer, max(1, max_steps // 20), max_steps)
    scaler = torch.amp.GradScaler("cuda", enabled=(device == "cuda"))
    ckpt = Path(checkpoint_dir) / f"{config_name}-latest.pt"
    step, tokens_seen = (0, 0)
    if ckpt.exists():
        step, tokens_seen = load_checkpoint(ckpt, model, optimizer, scheduler)
    model.train(); started = time.time(); last_ckpt = started; losses = []
    for step, batch in make_batches(rows, batch_size, start_step=step):
        if step >= max_steps:
            break
        x = torch.tensor(batch, dtype=torch.long, device=device)
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", dtype=torch.float16, enabled=(device == "cuda")):
            loss = model(input_ids=x, labels=x).loss
        scaler.scale(loss).backward(); scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        scaler.step(optimizer); scaler.update(); scheduler.step()
        tokens_seen += x.numel(); losses.append(float(loss.detach().cpu()))
        if log_every and step % log_every == 0:
            print(json.dumps({"step": step, "loss": round(losses[-1], 4), "tokens_seen": tokens_seen}))
        if (time.time() - last_ckpt) >= checkpoint_minutes * 60:
            save_checkpoint(ckpt, model, optimizer, scheduler, step + 1, tokens_seen, config_name); last_ckpt = time.time()
    save_checkpoint(ckpt, model, optimizer, scheduler, min(step + 1, max_steps), tokens_seen, config_name)
    elapsed = max(1e-9, time.time() - started)
    return {"config": config_name, "steps": min(step + 1, max_steps), "tokens_seen": tokens_seen,
            "final_loss": losses[-1] if losses else None, "perplexity": math.exp(losses[-1]) if losses else None,
            "tokens_per_second": round(tokens_seen / elapsed, 2), "checkpoint": str(ckpt), "device": device}
