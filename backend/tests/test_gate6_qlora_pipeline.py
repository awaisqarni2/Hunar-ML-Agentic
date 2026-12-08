"""Gate 6 unit & notebook verification tests for Qwen3-1.7B Kaggle QLoRA pipeline."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from hunar_lm.model.qlora_config import Qwen3QLoRAConfig, STANDALONE_DEMO_CASES
from hunar_lm.model.train_qlora import (
    assert_response_masking_valid,
    assert_train_chat_format_match,
    build_sft_config_kwargs,
    count_dataset_tokens,
    find_latest_checkpoint,
    format_qwen3_messages,
    is_full_trainer_checkpoint,
    make_stratified_subset,
    resolve_effective_max_seq_length,
    resolve_hf_token,
    validate_demo_case_output,
)

ROOT = Path(__file__).resolve().parents[2]


class _FakeQwen3Tokenizer:
    """Simulates Qwen3 ChatML chat_template (including <think></think> wrapper suppression)."""

    def __init__(self, *, inject_empty_think: bool = True, break_parity: bool = False):
        self.inject_empty_think = inject_empty_think
        self.break_parity = break_parity

    def apply_chat_template(self, messages, *, tokenize=False, add_generation_prompt=False, enable_thinking=False):
        assert tokenize is False
        parts = []
        for idx, m in enumerate(messages):
            role = m["role"]
            content = m["content"]
            if self.inject_empty_think and role == "assistant":
                content = "<think>\n\n</think>\n\n" + content
            if self.break_parity and not add_generation_prompt and role == "user":
                content = content + " [DRIFT]"
            parts.append(f"<|im_start|>{role}\n{content}<|im_end|>\n")
        if add_generation_prompt:
            suffix = "<|im_start|>assistant\n"
            if self.inject_empty_think and not enable_thinking:
                suffix += "<think>\n\n</think>\n\n"
            parts.append(suffix)
        return "".join(parts)

    def __call__(self, text: str, *, add_special_tokens: bool = False):
        # Simple deterministic whitespace/punctuation tokenization for unit tests
        tokens = re.findall(r"\S+", text)
        return {"input_ids": list(range(len(tokens)))}


def test_gate6_config_defaults_enforce_qwen3_1_7b_and_neftune_off():
    cfg = Qwen3QLoRAConfig()
    assert cfg.model_label == "1.7b"
    assert cfg.base_model_name == "unsloth/Qwen3-1.7B-unsloth-bnb-4bit"
    assert cfg.neftune_noise_alpha is None
    assert cfg.lora_dropout == 0.0
    assert cfg.enable_thinking is False
    assert cfg.lora_r == 32
    assert cfg.lora_alpha == 32
    assert cfg.max_seq_length == 3072
    assert cfg.max_seq_length_cap == 4096
    assert "Kaggle T4" in cfg.expected_t4_hours_note


def test_gate6_train_and_chat_format_parity_and_think_stripping():
    msgs = [
        {"role": "system", "content": "You are Hunar."},
        {"role": "user", "content": "Build an outline for Rust."},
        {"role": "assistant", "content": '{"title": "Rust Outline"}'},
    ]
    tok = _FakeQwen3Tokenizer(inject_empty_think=True, break_parity=False)
    parity = assert_train_chat_format_match(tok, msgs)
    assert parity["matched"] is True
    rendered = format_qwen3_messages(tok, msgs, add_generation_prompt=False)
    assert "<think>" not in rendered
    assert "</think>" not in rendered

    drifted_tok = _FakeQwen3Tokenizer(inject_empty_think=False, break_parity=True)
    with pytest.raises(ValueError, match="Train/chat format mismatch"):
        assert_train_chat_format_match(drifted_tok, msgs)


def test_gate6_real_token_counting_and_seq_length_cap():
    tok = _FakeQwen3Tokenizer(inject_empty_think=False)
    rows = [
        {
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": " ".join(["word"] * n)},
                {"role": "assistant", "content": "answer ok"},
            ]
        }
        for n in (20, 40, 80, 120)
    ]
    stats = count_dataset_tokens(tok, rows, max_seq_length=100)
    assert stats["count"] == 4
    assert stats["max"] > 120
    assert stats["over_max_seq_length"] == 1
    assert resolve_effective_max_seq_length(stats, default=3072, cap=4096) == 3072
    assert resolve_effective_max_seq_length({"max": 3400}, default=3072, cap=4096) == 3584
    assert resolve_effective_max_seq_length({"max": 5000}, default=3072, cap=4096) == 4096


def test_gate6_response_masking_validator():
    class _FakeTrainer:
        def __init__(self, dataset):
            self.train_dataset = dataset

    good = _FakeTrainer([{"labels": [-100, -100, -100, 10, 20, 30]}])
    out = assert_response_masking_valid(good, sample_count=1)
    assert out["checked"] == 1
    assert out["assistant_token_ratios"] == [0.5]

    all_masked = _FakeTrainer([{"labels": [-100, -100, -100]}])
    with pytest.raises(ValueError, match="Response masking broken"):
        assert_response_masking_valid(all_masked, sample_count=1)

    none_masked = _FakeTrainer([{"labels": [1, 2, 3]}])
    with pytest.raises(ValueError, match="Response masking broken"):
        assert_response_masking_valid(none_masked, sample_count=1)


def test_gate6_sft_config_t4_fp16_and_neftune_off():
    cfg = Qwen3QLoRAConfig()
    kw = build_sft_config_kwargs(cfg, output_dir="/tmp/ckpts", gpu_major=7, effective_max_seq_length=3072)
    assert kw["fp16"] is True
    assert kw["bf16"] is False
    assert "neftune_noise_alpha" not in kw
    assert kw["max_seq_length"] == 3072
    assert kw["save_steps"] == 100
    assert kw["eval_steps"] == 100
    assert kw["num_train_epochs"] == 1
    assert kw["learning_rate"] == 1e-4
    assert kw["load_best_model_at_end"] is True
    assert kw["padding_free"] is False


def test_gate6_checkpoint_discovery_and_secret_safety(tmp_path, monkeypatch):
    (tmp_path / "checkpoint-200").mkdir()
    (tmp_path / "checkpoint-200" / "trainer_state.json").write_text("{}", encoding="utf-8")
    (tmp_path / "checkpoint-200" / "optimizer.pt").write_text("bin", encoding="utf-8")
    (tmp_path / "checkpoint-600").mkdir()
    (tmp_path / "checkpoint-600" / "trainer_state.json").write_text("{}", encoding="utf-8")
    (tmp_path / "checkpoint-600" / "optimizer.pt").write_text("bin", encoding="utf-8")

    latest = find_latest_checkpoint(tmp_path)
    assert latest is not None and latest.endswith("checkpoint-600")
    assert is_full_trainer_checkpoint(latest) is True

    monkeypatch.setenv("HF_FULL_ACCESS", "enter_your_token_here")
    monkeypatch.delenv("HF_WRITE_TOKEN", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    assert resolve_hf_token() is None

    monkeypatch.setenv("HF_FULL_ACCESS", "secret_test_value_123")
    assert resolve_hf_token() == "secret_test_value_123"


def test_gate6_standalone_demo_cases_cover_4_required_scenarios_and_notebook_ready():
    kinds = [c["kind"] for c in STANDALONE_DEMO_CASES]
    assert kinds == [
        "clarify",
        "outline_brief",
        "module_topics",
        "topic_teach_and_mcq",
        "general_qa",
        "abstain",
    ]

    abstain_res = validate_demo_case_output(
        STANDALONE_DEMO_CASES[5],
        "<think>internal</think>I don't have reliable info on this offline; connect to the internet for a better answer.",
    )
    assert abstain_res["passed"] is True

    strat = make_stratified_subset(
        [{"task_type": "a", "i": i} for i in range(10)] + [{"task_type": "b", "i": i} for i in range(10)],
        max_samples=6,
    )
    assert len(strat) == 6
    assert {r["task_type"] for r in strat} == {"a", "b"}

    nb = json.loads((ROOT / "model.ipynb").read_text(encoding="utf-8"))
    k_nb = json.loads((ROOT / "hunar_lm" / "kaggle" / "hunar_qwen_qlora.ipynb").read_text(encoding="utf-8"))
    assert nb["cells"] == k_nb["cells"]

    last_code = "".join(nb["cells"][-1]["source"])
    assert "run_standalone_hf_demo" in last_code
    assert "START_OPTIONAL_TUNNEL = False" in last_code
    ast.parse(last_code, filename="model.ipynb#final_demo_cell")
