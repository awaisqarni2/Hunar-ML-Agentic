"""Pytest environment isolation so local .env URLs never hijack mocked tests."""

import pytest

from hunar_ml.llama_client import clear_qwen_health_cache


@pytest.fixture(autouse=True)
def _isolate_qwen_env_for_tests(monkeypatch):
    monkeypatch.delenv("HUNAR_QWEN_BASE_URL", raising=False)
    monkeypatch.delenv("HUNAR_LM_SERVER_URL", raising=False)
    clear_qwen_health_cache()
