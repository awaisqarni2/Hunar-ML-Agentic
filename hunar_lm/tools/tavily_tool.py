"""Re-export Hunar V2 Tavily wrapper and fallback chain under hunar_lm.tools."""

from __future__ import annotations

from pathlib import Path
import sys

_BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from tools.tavily_tool import (  # noqa: E402
    HONEST_ABSTAIN_MSG,
    TavilyCreditTracker,
    check_online,
    ddgs_search_with_extract,
    get_tavily_api_key_from_env,
    tavily_extract,
    tavily_search,
    web_search_with_fallback,
)

__all__ = [
    "HONEST_ABSTAIN_MSG",
    "TavilyCreditTracker",
    "check_online",
    "ddgs_search_with_extract",
    "get_tavily_api_key_from_env",
    "tavily_extract",
    "tavily_search",
    "web_search_with_fallback",
]
