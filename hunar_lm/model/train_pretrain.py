"""Pretrain Hunar-LM from random weights.

Run this on Kaggle/Colab where torch and transformers are available.
The script refuses to load pretrained weights: it builds a fresh
LlamaConfig and trains from random initialisation.
"""
from .config import CONFIGS


def build_fresh_model(config_name="mini"):
    try:
        from transformers import LlamaConfig, LlamaForCausalLM
    except ImportError as exc:
        raise RuntimeError("Install torch + transformers on Kaggle/Colab to train Hunar-LM") from exc
    cfg = CONFIGS[config_name]
    hf_config = LlamaConfig(
        vocab_size=cfg.vocab_size, hidden_size=cfg.hidden_size,
        intermediate_size=cfg.intermediate_size,
        num_hidden_layers=cfg.num_hidden_layers,
        num_attention_heads=cfg.num_attention_heads,
        num_key_value_heads=cfg.num_key_value_heads,
        max_position_embeddings=cfg.max_position_embeddings,
        tie_word_embeddings=cfg.tie_word_embeddings)
    return LlamaForCausalLM(hf_config)  # random init; no pretrained checkpoint


def training_plan(config_name="mini"):
    cfg = CONFIGS[config_name]
    return {"model": cfg.name, "estimated_params": cfg.estimate_params(),
            "optimizer": "AdamW(0.9, 0.95, wd=0.1)", "precision": "fp16 AMP on T4",
            "checkpoint_every_minutes": 20, "resume": "model+optimizer+scheduler+data+RNG"}
