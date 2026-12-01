"""Tests for the sir-approved Gemma QLoRA dataset path."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hunar_lm.data.build_gemma_dataset import build_gemma_sft_samples, build_roadmap_dataset
from knowledge.kb_build import build_kb


def test_gemma_dataset_has_phases_modules_topics_and_links():
    dataset = build_roadmap_dataset(build_kb()[0])
    assert len(dataset) == 100
    entry = next(item for item in dataset if item["roadmap_id"] == "ai_engineer")
    assert entry["description"]
    phase = entry["phases"][0]
    assert phase["description"]
    module = phase["modules"][0]
    assert module["description"]
    assert module["topics"][0]["description"]
    assert any(topic["videos"] for mod in phase["modules"] for topic in mod["topics"])


def test_gemma_dataset_v2_structure():
    dataset = build_roadmap_dataset(build_kb()[0])
    assert all(len(entry["phases"]) >= 4 for entry in dataset)
    modules = [module for entry in dataset for phase in entry["phases"] for module in phase["modules"]]
    assert all(len(module["topics"]) >= 5 for module in modules)
    assert all(module["project"] and module["assessment"] for module in modules)


def test_gemma_sft_samples_are_chat_messages():
    samples = build_gemma_sft_samples(build_kb()[0])
    assert len(samples) >= 900
    assert samples[0]["messages"][0]["role"] == "user"
    assert samples[0]["messages"][1]["role"] == "assistant"
    assert "roadmap" in samples[0]["messages"][1]["content"].lower()
    for sample in samples:
        user_urls = set(re.findall(r"https?://[^)\s]+", sample["messages"][0]["content"]))
        answer_urls = set(re.findall(r"https?://[^)\s]+", sample["messages"][1]["content"]))
        assert answer_urls <= user_urls


def test_gemma_notebook_exists():
    notebook = json.loads((ROOT / "hunar_lm" / "kaggle" / "gemma_qlora.ipynb").read_text(encoding="utf-8"))
    text = json.dumps(notebook)
    assert "google/gemma-2-2b-it" in text
    assert "BitsAndBytesConfig" in text
    assert "SFTTrainer" in text
    assert "CUDA_VISIBLE_DEVICES" in text
    assert "dtype=torch.float16" in text
    assert "fp16=False" in text
    assert "max_length=2048" in text
    assert "PeftModel.from_pretrained" in text
    assert "merge_and_unload" in text
    assert "convert_hf_to_gguf.py" in text
    assert "hunar-gemma-q8.gguf" in text
    assert "fp16=True" not in text
    assert "max_length=1024" not in text
