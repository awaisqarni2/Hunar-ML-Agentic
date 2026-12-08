"""Gate G1 tests: L1-L8 training fixes, GGUF sibling-dir bug fix, honest eval harness, and 12-cell Kaggle notebooks."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from hunar_lm.eval.eval_hunar_qwen import (
    DEFAULT_EVAL_LIMIT,
    DEFAULT_OUTLINE_MAX_NEW_TOKENS,
    build_context_test_cases,
    detect_truncation,
    evaluate_predictions,
    evaluate_unseen_goals,
    generate_context_test_report,
    select_stratified_test_samples,
)
from hunar_lm.model.qlora_config import Qwen3QLoRAConfig, STANDALONE_DEMO_CASES
from hunar_lm.model.train_qlora import (
    assert_token_lengths_within_limit,
    build_sft_config_kwargs,
    create_early_stopping_callback,
    export_q4_km_gguf_via_tmp,
    extract_best_checkpoint_summary,
    find_q4_km_gguf_files,
    validate_demo_case_output,
)

ROOT = Path(__file__).resolve().parents[2]


def test_g1_config_l1_l6_l7_l8_defaults(monkeypatch):
    import sys

    cfg = Qwen3QLoRAConfig()
    assert cfg.model_label == "1.7b"
    assert cfg.num_train_epochs == 1
    assert cfg.learning_rate == 1e-4
    assert cfg.eval_steps == 100
    assert cfg.save_steps == 100
    assert cfg.load_best_model_at_end is True
    assert cfg.metric_for_best_model == "eval_loss"
    assert cfg.greater_is_better is False
    assert cfg.early_stopping_patience == 3
    assert cfg.padding_free is False
    assert cfg.fail_on_seq_overflow is True
    assert cfg.neftune_noise_alpha is None
    assert cfg.lora_dropout == 0.0
    assert cfg.enable_thinking is False
    assert cfg.lang_roman_urdu is False
    assert cfg.eval_test_samples >= 300
    assert cfg.outline_max_new_tokens >= 1500
    assert cfg.gguf_min_size_mb == 700.0

    kw = build_sft_config_kwargs(cfg, output_dir="/tmp/ckpts", gpu_major=7, effective_max_seq_length=3072)
    assert kw["load_best_model_at_end"] is True
    assert kw["padding_free"] is False
    assert kw["eval_steps"] == 100
    assert kw["save_steps"] == 100

    class _FakeEarlyStoppingCallback:
        def __init__(self, early_stopping_patience=1, early_stopping_threshold=0.0):
            self.early_stopping_patience = early_stopping_patience
            self.early_stopping_threshold = early_stopping_threshold

    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(EarlyStoppingCallback=_FakeEarlyStoppingCallback))
    cb = create_early_stopping_callback(cfg)
    assert cb.early_stopping_patience == 3
    assert cb.early_stopping_threshold == 0.005


def test_g1_token_overflow_guard_and_best_checkpoint_summary():
    assert_token_lengths_within_limit({"max": 3072}, 3072, split_name="train")
    with pytest.raises(ValueError, match="exceeds effective max_seq_length"):
        assert_token_lengths_within_limit({"max": 4200}, 4096, split_name="train")

    fake_trainer = SimpleNamespace(
        state=SimpleNamespace(
            global_step=600,
            best_metric=0.2812,
            best_model_checkpoint="/kaggle/working/hunar_qwen3_1_7b_checkpoints/checkpoint-400",
            log_history=[
                {"step": 100, "eval_loss": 0.42},
                {"step": 400, "eval_loss": 0.2812},
                {"step": 500, "eval_loss": 0.305},
            ],
        )
    )
    summary = extract_best_checkpoint_summary(fake_trainer)
    assert summary["best_step"] == 400
    assert summary["best_eval_loss"] == 0.2812
    assert summary["final_step"] == 600
    assert summary["eval_points_count"] == 3


def test_g1_gguf_export_recovers_from_unsloth_gguf_sibling_and_enforces_min_size(tmp_path):
    """Reproduces the Kaggle bug: Unsloth writes to <tmp>_gguf sibling instead of <tmp>."""
    tmp_dir = tmp_path / "tmp_staging" / "hunar_qwen3_1_7b_gguf"
    sibling_dir = tmp_path / "tmp_staging" / "hunar_qwen3_1_7b_gguf_gguf"
    work_dir = tmp_path / "working"

    class _FakeTok:
        def save_pretrained(self, out_dir):
            Path(out_dir, "tokenizer.json").write_text("{}", encoding="utf-8")

    class _SiblingWritingModel:
        def __init__(self, size_bytes: int | None):
            self.size_bytes = size_bytes

        def save_pretrained(self, out_dir):
            Path(out_dir, "adapter_config.json").write_text("{}", encoding="utf-8")

        def save_pretrained_gguf(self, out_dir, tokenizer, quantization_method="q4_k_m"):
            # Mimic Unsloth appending _gguf beside out_dir!
            if self.size_bytes is not None:
                sibling_dir.mkdir(parents=True, exist_ok=True)
                with open(sibling_dir / "Qwen3-1.7B.Q4_K_M.gguf", "wb") as f:
                    f.write(b"\x00" * self.size_bytes)

    cfg_small_threshold = Qwen3QLoRAConfig(
        work_dir=str(work_dir),
        gguf_tmp_dir=str(tmp_dir),
        gguf_min_size_mb=1.0,
    )
    # 1. File written to sibling _gguf dir >= threshold -> found, copied, cleaned up, smoke_ok=True
    ok_res = export_q4_km_gguf_via_tmp(
        _SiblingWritingModel(2 * 1024 * 1024),
        _FakeTok(),
        cfg_small_threshold,
        work_dir=work_dir,
        search_root=tmp_path / "tmp_staging",
    )
    assert ok_res["smoke_ok"] is True, ok_res
    assert Path(ok_res["gguf_file"]).exists()
    assert ok_res["gguf_size_mb"] == 2.0
    assert not sibling_dir.exists()

    # 2. Missing GGUF must yield smoke_ok=False (never falsely True!)
    cfg_real_threshold = Qwen3QLoRAConfig(
        work_dir=str(work_dir),
        gguf_tmp_dir=str(tmp_dir),
        gguf_min_size_mb=700.0,
    )
    missing_res = export_q4_km_gguf_via_tmp(
        _SiblingWritingModel(None),
        _FakeTok(),
        cfg_real_threshold,
        work_dir=work_dir / "missing",
        search_root=tmp_path / "tmp_staging",
    )
    assert missing_res["smoke_ok"] is False
    assert missing_res["gguf_file"] == ""

    # 3. Undersized GGUF (< 700 MB) must yield smoke_ok=False
    undersized_res = export_q4_km_gguf_via_tmp(
        _SiblingWritingModel(1024 * 1024),
        _FakeTok(),
        cfg_real_threshold,
        work_dir=work_dir / "undersized",
        search_root=tmp_path / "tmp_staging",
    )
    assert undersized_res["smoke_ok"] is False
    assert "below minimum" in undersized_res["smoke_reason"]
    assert find_q4_km_gguf_files([work_dir])[0].name == "Qwen3-1.7B.Q4_K_M.gguf"


def test_g1_eval_unseen_goals_stratified_truncation_and_context_report(tmp_path):
    unseen = json.loads((ROOT / "hunar_lm" / "eval" / "unseen_goals.json").read_text(encoding="utf-8"))
    kb = json.loads((ROOT / "hunar_lm" / "data" / "verified_kb_v3.json").read_text(encoding="utf-8"))
    kb_ids = {r["id"].lower() for r in kb["roadmaps"]}
    assert len(unseen) >= 60
    assert {"new_tool", "niche_skill", "blended_goal", "misspelled_goal"} <= {u.get("category") for u in unseen}
    assert all(u["id"].lower() not in kb_ids for u in unseen)

    test_rows = [
        json.loads(line)
        for line in (ROOT / "hunar_lm" / "data" / "qwen_sft_test.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    strat = select_stratified_test_samples(test_rows, limit=DEFAULT_EVAL_LIMIT)
    assert len(strat) == 320
    assert len({r["task_type"] for r in strat}) >= 10

    trunc_hit, reason1 = detect_truncation('{"phases": [', gen_tokens=1500, max_new_tokens=1500, expect_json=True)
    assert trunc_hit is True and "hit_max_new_tokens" in (reason1 or "")
    trunc_json, reason2 = detect_truncation('{"phases": [{"title": "P1"}', gen_tokens=400, max_new_tokens=1500, expect_json=True)
    assert trunc_json is True and reason2 == "unclosed_json_brackets"

    valid_outline = json.dumps(
        {
            "goal": "Custom Goal",
            "level": "Intermediate",
            "phases": [
                {
                    "phase_number": 1,
                    "title": "Foundations",
                    "modules": [
                        {
                            "module_number": 1,
                            "title": "Core Architecture",
                            "brief": "Learn core architecture patterns and verifiable workflows for this goal.",
                            "difficulty": "intermediate",
                            "est_hours": 8,
                            "prerequisites": [],
                            "must_have": True,
                        },
                        {
                            "module_number": 2,
                            "title": "Practical Testing",
                            "brief": "Build automated checks and measurable benchmarks from context modules.",
                            "difficulty": "intermediate",
                            "est_hours": 10,
                            "prerequisites": ["Core Architecture"],
                            "must_have": True,
                        },
                    ],
                }
            ],
        }
    )

    def _fake_predict(msgs, max_new_tokens=DEFAULT_OUTLINE_MAX_NEW_TOKENS):
        return valid_outline, 0.05, 180

    raw_test_path = tmp_path / "raw_test.jsonl"
    eval_metrics = evaluate_predictions(strat[:12], _fake_predict, max_new_tokens=1500, raw_outputs_path=raw_test_path)
    assert raw_test_path.exists()
    assert len(raw_test_path.read_text(encoding="utf-8").splitlines()) == 12
    assert "truncation_rate" in eval_metrics
    assert "top_failure_reasons" in eval_metrics

    raw_unseen_path = tmp_path / "raw_unseen.jsonl"
    unseen_summary = evaluate_unseen_goals(unseen[:8], _fake_predict, max_new_tokens=1500, raw_outputs_path=raw_unseen_path)
    assert unseen_summary["unseen_goals_count"] == 8
    assert raw_unseen_path.exists()
    assert len(raw_unseen_path.read_text(encoding="utf-8").splitlines()) == 8

    cases = build_context_test_cases()
    assert len(cases) == 36
    assert {c["bucket"] for c in cases} == {"in_kb", "close_to_kb", "not_in_kb"}
    assert {c["context_mode"] for c in cases} == {"kb_only", "web_only", "kb_plus_web"}

    md_path = tmp_path / "context_test_report.md"
    ctx_summary = generate_context_test_report(_fake_predict, output_md_path=md_path)
    assert ctx_summary["goals_count"] == 12
    assert ctx_summary["cases_count"] == 36
    assert md_path.exists()
    md_text = md_path.read_text(encoding="utf-8")
    assert "kb_only" in md_text and "web_only" in md_text and "kb_plus_web" in md_text


def test_g1_demo_validators_and_notebook_upload_order():
    clarify_ok = validate_demo_case_output(
        STANDALONE_DEMO_CASES[0],
        "I understand you want a personalised AI Engineer roadmap tailored to your level. Is that right?",
    )
    assert clarify_ok["passed"] is True

    clarify_bad = validate_demo_case_output(
        STANDALONE_DEMO_CASES[0],
        '<tool_call>{"name": "kb_lookup", "arguments": {"goal": "AI Engineer"}}</tool_call>',
    )
    assert clarify_bad["passed"] is False

    qa_ok = validate_demo_case_output(
        STANDALONE_DEMO_CASES[4],
        "uv resolves dependencies quickly using lockfiles, whereas requirements.txt is manual [ctx:c1]. See [[doc:d1]].",
    )
    assert qa_ok["passed"] is True

    nb = json.loads((ROOT / "model.ipynb").read_text(encoding="utf-8"))
    k_nb = json.loads((ROOT / "hunar_lm" / "kaggle" / "hunar_qwen_qlora.ipynb").read_text(encoding="utf-8"))
    assert nb["cells"] == k_nb["cells"]

    code_cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) == 12
    for idx, src in enumerate(code_cells):
        clean_src = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith(("!", "%")))
        ast.parse(clean_src, filename=f"model.ipynb#code-{idx}")

    assert "upload_lora_to_hf(" in code_cells[8]
    assert "export_q4_km_gguf_via_tmp(" in code_cells[9]
    assert "upload_gguf_to_hf(" in code_cells[10]
    joined = "\n".join(code_cells)
    assert joined.index("upload_lora_to_hf(") < joined.index("export_q4_km_gguf_via_tmp(") < joined.index("upload_gguf_to_hf(")
    assert "START_OPTIONAL_TUNNEL = False" in code_cells[-1]
    assert "context_test_report.md" in joined
    assert "create_early_stopping_callback(" in joined
