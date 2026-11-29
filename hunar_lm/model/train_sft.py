"""SFT stage for Hunar-LM: loss on assistant tokens only."""
import json
import time
from pathlib import Path


def assistant_only_labels(input_ids, assistant_start):
    return [-100] * int(assistant_start) + list(input_ids[int(assistant_start):])


def format_sft_text(sample):
    """Chat-template text; assistant text uses placeholders, not URLs."""
    return (f"{sample['language_tag']}<|system|>{sample['system']}<|end|>"
            f"<|user|>{sample['user']}<|end|><|assistant|>{sample['assistant']}<|end|>")


def sft_rows(samples, encode, seq_len=512):
    rows = []
    for sample in samples or []:
        full = encode(format_sft_text(sample))
        prefix = encode(f"{sample['language_tag']}<|system|>{sample['system']}<|end|><|user|>{sample['user']}<|end|><|assistant|>")
        ids = list(full[:seq_len])
        if len(ids) > 2:
            rows.append({"input_ids": ids, "labels": assistant_only_labels(ids, min(len(prefix), len(ids)))})
    return rows


def train_sft(samples, encode, config_name="mini", vocab_size=None, checkpoint=None,
              max_steps=100, lr=1e-4, checkpoint_dir="/kaggle/working/hunar-checkpoints"):
    """Fine-tune the from-scratch checkpoint on assistant tokens only."""
    import torch
    from torch.optim import AdamW
    from .train_pretrain import build_fresh_model, load_checkpoint, save_checkpoint
    rows = sft_rows(samples, encode)
    if not rows:
        raise ValueError("No valid SFT rows")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = build_fresh_model(config_name, vocab_size=vocab_size).to(device)
    optimizer = AdamW(model.parameters(), lr=lr, betas=(0.9, 0.95), weight_decay=0.1)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max_steps)
    if checkpoint and Path(checkpoint).exists():
        load_checkpoint(checkpoint, model, optimizer, scheduler)
    scaler = torch.amp.GradScaler("cuda", enabled=(device == "cuda"))
    losses = []; started = time.time(); model.train()
    for step in range(max_steps):
        row = rows[step % len(rows)]
        x = torch.tensor([row["input_ids"]], dtype=torch.long, device=device)
        y = torch.tensor([row["labels"]], dtype=torch.long, device=device)
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", dtype=torch.float16, enabled=(device == "cuda")):
            loss = model(input_ids=x, labels=y).loss
        scaler.scale(loss).backward(); scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        scaler.step(optimizer); scaler.update(); scheduler.step(); losses.append(float(loss.detach().cpu()))
        if step % 10 == 0:
            print(json.dumps({"sft_step": step, "loss": round(losses[-1], 4)}))
    out = Path(checkpoint_dir) / f"{config_name}-sft-latest.pt"
    save_checkpoint(out, model, optimizer, scheduler, max_steps, sum(len(r["input_ids"]) for r in rows), config_name)
    return {"steps": max_steps, "final_loss": losses[-1] if losses else None,
            "seconds": round(time.time() - started, 2), "checkpoint": str(out), "device": device}
