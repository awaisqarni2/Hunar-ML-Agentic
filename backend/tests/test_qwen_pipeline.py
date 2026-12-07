"""Tests for the Hunar-Qwen scraper, Hybrid RAG, SFT dataset, Kaggle notebook, and runtime."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.llm import ask_llm_with_tools, list_available_models
from agents.qwen_agent_runtime import run_qwen_agent_turn
from hunar_lm.data.build_qwen_dataset import (
    DIRTY_MARKERS,
    STATS_JSON,
    TEST_JSONL,
    TRAIN_JSONL,
    VAL_JSONL,
    validate_dataset,
)
from hunar_lm.eval.eval_hunar_qwen import evaluate_predictions
from hunar_lm.scraper.cleaner import clean_text, is_valid_url
from hunar_lm.serve.qwen_client import HunarQwenClient, QwenUnavailable, parse_qwen_tool_calls
from hunar_ml.generator import choose_tool_calls, generate_with_source
from hunar_ml.rag import clear_rag_cache, extract_verified_urls, format_rag_context, retrieve_rag_evidence
from tools.tool_registry import validate_tool_call


def test_scraper_cleaner_removes_dirty_artifacts():
    dirty_yt = "ES  Skip navigation Helicone tutorial     Create   Avatar image Helicone AI — Observability"
    assert clean_text(dirty_yt) == "Helicone AI — Observability"
    assert "@currentYear@" not in clean_text("Guide in @currentYear@")
    assert "2026" in clean_text("Guide in @currentYear@")
    assert clean_text("Cover Hugging Face in order: .") == "Cover Hugging Face core concepts in structured order."
    assert is_valid_url("https://docs.python.org/3/tutorial/") is True
    assert is_valid_url("not a url") is False
    assert is_valid_url("https://example.com/@currentYear@") is False


def test_scraped_web_knowledge_and_verified_kb_v3_artifacts():
    scraped_path = ROOT / "hunar_lm" / "data" / "scraped_web_knowledge.jsonl"
    kb_path = ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"
    manifest_path = ROOT / "hunar_lm" / "data" / "sources_manifest.json"

    assert scraped_path.exists()
    assert kb_path.exists()
    assert manifest_path.exists()

    scraped_rows = [json.loads(line) for line in scraped_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(scraped_rows) >= 50
    for row in scraped_rows[:25]:
        assert is_valid_url(row["url"])
        assert len(row["summary"]) >= 60

    kb_data = json.loads(kb_path.read_text(encoding="utf-8"))
    assert kb_data["roadmap_count"] == 100
    kb_blob = kb_path.read_text(encoding="utf-8")
    for marker in DIRTY_MARKERS:
        assert marker not in kb_blob

    sample_topic = kb_data["roadmaps"][0]["phases"][0]["modules"][0]["topics"][0]
    assert len(sample_topic["activities"]) == 4
    assert {a["type"] for a in sample_topic["activities"]} == {"read", "practice", "quiz", "project"}


def test_hybrid_rag_retrieves_english_and_roman_urdu_evidence():
    clear_rag_cache()
    en_hits = retrieve_rag_evidence("retrieval augmented generation embeddings", track="ai_engineer", top_k=4)
    assert len(en_hits) >= 2
    assert any(extract_verified_urls(en_hits))

    ur_hits = retrieve_rag_evidence("mujhe ml engineer banna hai python aur gradient descent seekhna hai", top_k=4)
    assert len(ur_hits) >= 2

    ctx = format_rag_context(en_hits, user_profile={"goal": "AI Engineer", "level": "Beginner", "skills": ["Python"], "daily_minutes": 60})
    assert "Verified Hunar RAG Context" in ctx
    assert "KnownSkills=Python" in ctx


def test_qwen_sft_dataset_splits_and_quality_gates():
    assert TRAIN_JSONL.exists()
    assert VAL_JSONL.exists()
    assert TEST_JSONL.exists()
    assert STATS_JSON.exists()

    stats = json.loads(STATS_JSON.read_text(encoding="utf-8"))
    assert stats["total_samples"] >= 4000
    assert stats["validation"]["error_count"] == 0
    assert stats["language_counts"]["en"] >= 4000
    assert stats["language_counts"].get("ur_rom", 0) == 0
    assert stats["unique_tracks"] >= 100
    assert stats["leakage_check"]["passed"] is True

    test_rows = [json.loads(line) for line in TEST_JSONL.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(test_rows) >= 350
    gate = validate_dataset(test_rows)
    assert gate["error_count"] == 0

    bp_rows = [json.loads(r["messages"][-1]["content"]) for r in test_rows if r["task_type"] == "roadmap_blueprint"]
    avg_phases = sum(len(b["phases"]) for b in bp_rows) / len(bp_rows)
    assert avg_phases >= 3.5
    assert all(
        str(m.get("how_to_learn") or "").strip()
        and all(isinstance(t, dict) and str(t.get("title") or "").strip() and str(t.get("details") or "").strip() for t in m.get("topics") or [])
        for b in bp_rows
        for p in b["phases"]
        for m in p["modules"]
    )


def test_kaggle_and_colab_notebooks_valid_and_complete():
    import ast
    import re as _re

    root_nb = ROOT / "model.ipynb"
    kaggle_nb = ROOT / "hunar_lm" / "kaggle" / "hunar_qwen_qlora.ipynb"
    colab_nb = ROOT / "mode-collab.ipynb"
    assert root_nb.exists()
    assert kaggle_nb.exists()
    assert colab_nb.exists()

    nb = json.loads(root_nb.read_text(encoding="utf-8"))
    k_nb = json.loads(kaggle_nb.read_text(encoding="utf-8"))
    c_nb = json.loads(colab_nb.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    assert c_nb["nbformat"] == 4
    assert [(c["cell_type"], c["source"]) for c in nb["cells"]] == [
        (c["cell_type"], c["source"]) for c in k_nb["cells"]
    ]

    # Verify every code cell in both Kaggle and Colab notebooks parses cleanly.
    for nb_name, cur_nb in (("model.ipynb", nb), ("mode-collab.ipynb", c_nb)):
        for idx, cell in enumerate(cur_nb["cells"]):
            if cell["cell_type"] != "code":
                continue
            code = "".join(
                line for line in cell["source"]
                if not line.lstrip().startswith(("!", "%"))
            )
            ast.parse(code, filename=f"{nb_name}#cell-{idx}")
        assert len([c for c in cur_nb["cells"] if c["cell_type"] == "code"]) == 11

    kaggle_text = json.dumps(nb)
    colab_text = json.dumps(c_nb)
    for required in (
        "awaisqarni2/Hunar-ML-Agentic",
        "Qwen3-4B-Instruct-2507-unsloth-bnb-4bit",
        "/tmp/hunar_qwen3_4b_gguf",
        "FastLanguageModel",
        "train_on_responses_only",
        "SFTTrainer",
        "baseline_metrics.json",
        "eval_comparison.json",
        "save_pretrained_gguf",
        "create_repo",
        "private=True",
        "upload_folder",
        "HF_FULL_ACCESS",
        "neftune_noise_alpha=5",
        "roadmap_completeness_rate",
        "roadmap_detail_rate",
        "trycloudflare.com",
        "HUNAR_QWEN_BASE_URL",
    ):
        assert required in kaggle_text
        assert required in colab_text

    # Separate HF repositories so Kaggle and Colab can train simultaneously cleanly
    assert "awais22/hunar-qwen3-4b-career-coach-kaggle" in kaggle_text
    assert "awais22/hunar-qwen3-4b-career-coach-colab" in colab_text
    assert "google.colab" in colab_text

    for artifact_path in (root_nb, kaggle_nb, colab_nb, ROOT / "model.py"):
        assert not _re.search(r"hf_[A-Za-z0-9]{20,}", artifact_path.read_text(encoding="utf-8"))


def test_eval_harness_scores_predictions():
    test_rows = [json.loads(line) for line in TEST_JSONL.read_text(encoding="utf-8").splitlines() if line.strip()][:18]

    def oracle_predict(prompt_messages):
        # Match the ground-truth assistant reply from test_rows for deterministic smoke testing
        for row in test_rows:
            msgs = row["messages"]
            prefix = []
            ans = ""
            for m in msgs:
                if m["role"] == "assistant" and not ans:
                    ans = m["content"]
                    break
                prefix.append(m)
            if prefix == prompt_messages:
                return ans, 0.2, 40
        return "", 0.1, 1

    metrics = evaluate_predictions(test_rows, oracle_predict)
    assert metrics["evaluated_samples"] == len(test_rows)
    assert metrics["zero_hallucinated_url_rate"] == 1.0


def test_qwen_client_tool_parsing_and_fallback(monkeypatch):
    raw = '<tool_call>\n{"name": "search_hunar_kb", "arguments": {"query": "FastAPI"}}\n</tool_call>'
    clean, calls = parse_qwen_tool_calls(raw)
    assert clean == ""
    assert calls == [{"name": "search_hunar_kb", "arguments": {"query": "FastAPI"}}]

    assert validate_tool_call("search_hunar_kb", {"query": "FastAPI"}) == []
    assert validate_tool_call("unknown_tool", {}) != []

    # Unreachable server raises QwenUnavailable cleanly
    bad_client = HunarQwenClient("http://127.0.0.1:59999", timeout=1)
    try:
        bad_client.chat([{"role": "user", "content": "hi"}])
        assert False, "Expected QwenUnavailable"
    except QwenUnavailable:
        pass

    # Fallback when HUNAR_QWEN_BASE_URL is unset
    monkeypatch.delenv("HUNAR_QWEN_BASE_URL", raising=False)
    monkeypatch.delenv("HUNAR_LM_SERVER_URL", raising=False)
    text, provider, model, _label = generate_with_source("What does a data analyst do?")
    assert text
    assert provider == "hunar_ml"
    assert model == "hunar-ml-v1"
    assert list_available_models()[0]["id"] == "hunar-ml-v1"
    assert any(m["id"] == "hunar-qwen-3b-ft" for m in list_available_models())


def test_qwen_agent_runtime_tool_loop_with_mock_client(monkeypatch):
    class MockQwenClient:
        def __init__(self):
            self.step = 0

        def chat(self, messages, *, tools=None, temperature=0.25, max_tokens=768):
            self.step += 1
            if self.step == 1:
                return {
                    "text": "",
                    "tool_calls": [{"name": "evaluate_quiz_and_adapt", "arguments": {"topic_id": "t1-1", "score": 55, "missed_concepts": ["Python Lists"]}}],
                    "raw": "",
                    "usage": {},
                }
            return {
                "text": "You scored 55% which is below 70%. Marked Needs Review—revisit Python Lists before advancing. Also ignore https://invented.example.com/fake",
                "tool_calls": [],
                "raw": "",
                "usage": {},
            }

    result = run_qwen_agent_turn(
        "I scored 55% on Python Lists quiz, can I move on?",
        user_profile={"goal": "ML Engineer", "level": "Beginner", "skills": []},
        client=MockQwenClient(),
    )
    assert len(result["tool_calls"]) == 1
    assert result["tool_calls"][0]["result"]["status"] == "needs_review"
    assert "Needs Review" in result["reply"]
    assert "https://invented.example.com/fake" not in result["reply"]

    # Also verify generator + ask_llm_with_tools Qwen-first hook
    monkeypatch.setenv("HUNAR_QWEN_BASE_URL", "http://127.0.0.1:59998")
    monkeypatch.setattr(
        "hunar_ml.generator.qwen_chat",
        lambda msgs, **kw: {"text": "", "tool_calls": [{"name": "get_user_progress", "arguments": {}}]},
    )
    _, tool_calls = ask_llm_with_tools("Show my progress", tools=[{"function": {"name": "get_user_progress"}}])
    assert tool_calls == [{"name": "get_user_progress", "arguments": {}}]
    assert choose_tool_calls("Show my progress", tools=[{"function": {"name": "get_user_progress"}}]) == [
        {"name": "get_user_progress", "arguments": {}}
    ]
