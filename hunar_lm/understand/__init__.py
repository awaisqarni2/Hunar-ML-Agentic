"""Hunar V2 Understand step: typo normalizer, <5 MB intent router, kb_lookup, clarifier, and 10-tool registry."""

from hunar_lm.understand.clarifier import understand_message
from hunar_lm.understand.kb_lookup import extract_goal_phrase, kb_lookup
from hunar_lm.understand.normalizer import detect_language_flag, normalize_user_message
from hunar_lm.understand.router import ROUTER_INTENTS, IntentRouter, reconcile_intent_and_tool
from hunar_lm.understand.tool_registry import TOOL_SCHEMAS, ToolRegistry, safe_calculator

__all__ = [
    "IntentRouter",
    "ROUTER_INTENTS",
    "TOOL_SCHEMAS",
    "ToolRegistry",
    "detect_language_flag",
    "extract_goal_phrase",
    "kb_lookup",
    "normalize_user_message",
    "reconcile_intent_and_tool",
    "safe_calculator",
    "understand_message",
]
