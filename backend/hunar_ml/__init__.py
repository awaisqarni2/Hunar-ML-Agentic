"""HunarML: Hunar's local ML stack for the no-external-API build.

This package replaces external LLM/search APIs with small models and
retrieval code that the team can explain in viva:

- intent.py: a trainable text classifier for chat routing.
- corpus.py: a local evidence corpus built from stored roadmaps.
- research.py: manual web/evidence research with the same return
  shapes the old Tavily module used.
- generator.py: the local language component behind agents/llm.py.

No function in this package calls Gemini, Groq, OpenAI, Anthropic, or
Tavily. Public web pages may be fetched by the crawler when online;
offline, the stored corpus is used.
"""

from .generator import generate_text, generate_with_source
from .intent import classify_chat_brain, classify_intent
from .research import deep_research, quick_search, research_goal

__all__ = [
    "classify_chat_brain",
    "classify_intent",
    "deep_research",
    "generate_text",
    "generate_with_source",
    "quick_search",
    "research_goal",
]
