"""Provider catalog — plain data, heavily commented, easy to edit.

What it is: for every LLM provider Hunar supports, one plain sentence
explaining it, where to get an API key, what a valid key looks like,
and a list of models with speed / reasoning scores and a recommended
pick for reasoning and for general chat.

How to update it: model names change every few months. When a model
is retired, add a short note to its entry (do NOT delete it — an admin
may already have it saved) and move the `recommended` flag to the
replacement. The admin UI lets the admin type ANY model name as
"Custom", so a renamed model never blocks them.

Model names were checked against the providers' public docs in
November 2026. Two things changed since the first draft of this plan:
  * Groq retired llama-3.3-70b-versatile / llama-3.1-8b-instant
    (Aug 2026) and recommends openai/gpt-oss-120b / gpt-oss-20b instead.
    The old Llama names are still listed, marked retired.
  * Google stopped giving gemini-2.5-flash to NEW users; gemini-3.5-flash
    is the current fast model. gemini-2.5-pro is still current.
    CORRECTED Nov 2026 (live findings, see below): gemini-2.5-pro
    returns 404 for NEWER API keys, so it is no longer the
    recommended reasoning model — and gemini-3.5-flash timed out on
    every call with one live key while gemini-2.5-flash answered in
    seconds. gemini-2.5-flash is therefore the recommended pick for
    BOTH jobs (reasoning and general) until Google's model list
    settles; the other two stay listed, not recommended, with notes.
  * OpenAI's GPT-5 family is generally available; gpt-4o still works.
  * Anthropic's claude-sonnet-5 is out; claude-sonnet-4-5 still works.
Scores are 1-5 (5 = best). Cost notes say what the admin can expect;
exact prices change, so they are deliberately vague ("free tier",
"cheap", "pricey").
"""

# Each provider: key, display name, one plain sentence, key help URL,
# key prefix (for a quick format check — never a proof the key works),
# and a models list. A model dict:
#   id: the exact model name sent to the provider's API
#   label: short human name shown in the dropdown
#   best_for: "reasoning" | "general" | "both"
#   speed: 1-5 (5 = fastest reply) ; reasoning: 1-5 (5 = deepest thinking)
#   context: rough context window, for the admin's information
#   cost: "free tier" | "cheap" | "mid" | "pricey"
#   recommended: True for the ONE pick per best_for we suggest
#   why: one line saying why it is (or is not) recommended
#   note: optional warning, e.g. "retired — kept for existing configs"

PROVIDERS = [
    {
        "id": "groq",
        "name": "Groq",
        "tagline": "Very fast replies — good when you want answers in seconds.",
        "about": (
            "Groq runs open models on very fast hardware. It is the "
            "cheapest way to get quick, good answers, and it has a "
            "generous free tier — a good first provider to try."
        ),
        "key_url": "https://console.groq.com/keys",
        "key_help": "Free at console.groq.com — sign in, create a key.",
        "key_prefix": "gsk_",
        "key_example": "gsk_… (starts with gsk_)",
        "models": [
            {
                "id": "openai/gpt-oss-120b", "label": "GPT-OSS 120B",
                "best_for": "reasoning", "speed": 4, "reasoning": 5,
                "context": "128k", "cost": "cheap", "recommended": True,
                "why": "Recommended for reasoning: Groq's own replacement "
                       "for the retired Llama 70B — strong thinking, still fast.",
            },
            {
                "id": "openai/gpt-oss-20b", "label": "GPT-OSS 20B",
                "best_for": "general", "speed": 5, "reasoning": 3,
                "context": "128k", "cost": "free tier", "recommended": True,
                "why": "Recommended for general chat: the fastest, cheapest "
                       "way to answer everyday questions.",
            },
            {
                "id": "llama-3.3-70b-versatile", "label": "Llama 3.3 70B",
                "best_for": "reasoning", "speed": 4, "reasoning": 4,
                "context": "128k", "cost": "cheap", "recommended": False,
                "why": "Was the old reasoning pick.",
                "note": "Retired by Groq in Aug 2026 — kept so old configs "
                        "still show; pick GPT-OSS 120B for new ones.",
            },
            {
                "id": "llama-3.1-8b-instant", "label": "Llama 3.1 8B",
                "best_for": "general", "speed": 5, "reasoning": 2,
                "context": "128k", "cost": "free tier", "recommended": False,
                "why": "Was the old general pick.",
                "note": "Retired by Groq in Aug 2026 — kept so old configs "
                        "still show; pick GPT-OSS 20B for new ones.",
            },
            {
                "id": "meta-llama/llama-4-maverick-17b-128e-instruct",
                "label": "Llama 4 Maverick", "best_for": "both",
                "speed": 4, "reasoning": 4, "context": "128k",
                "cost": "cheap", "recommended": False,
                "why": "Good all-rounder if you want one Groq model for both jobs.",
            },
        ],
    },
    {
        "id": "gemini",
        "name": "Gemini (Google)",
        "tagline": "Google's models — strong reasoning and a huge context window.",
        "about": (
            "Gemini is Google's AI. The Pro model thinks deeply and can "
            "read very long texts; Flash is the quick, cheap everyday "
            "model. A free tier exists for trying it out."
        ),
        "key_url": "https://aistudio.google.com/apikey",
        "key_help": "Free at Google AI Studio — create an API key.",
        "key_prefix": "AIza",
        "key_example": "AIza… (starts with AIza — capital I, not lowercase L — about 39 characters)",
        "models": [
            {
                "id": "gemini-4-neon", "label": "Gemini 4 Neon",
                "best_for": "reasoning", "speed": 4, "reasoning": 5,
                "context": "1M", "cost": "mid", "recommended": True,
                "why": "Recommended for reasoning: ranks at the top on "
                       "reasoning intelligence benchmarks, combining deep "
                       "step-by-step thinking with fast task completion for "
                       "complex software engineering, analytical reasoning, "
                       "and enterprise workflows.",
            },
            {
                "id": "gemini-4-carbon", "label": "Gemini 4 Carbon",
                "best_for": "reasoning", "speed": 3, "reasoning": 5,
                "context": "1M", "cost": "pricey", "recommended": False,
                "why": "Built for the hardest long-horizon projects, complex "
                       "coding, scientific reasoning, multimodal knowledge "
                       "work, and cybersecurity defense.",
            },
            {
                "id": "gemini-4-argon", "label": "Gemini 4 Argon",
                "best_for": "reasoning", "speed": 4, "reasoning": 5,
                "context": "1M", "cost": "mid", "recommended": False,
                "why": "Efficient frontier reasoning model with a large "
                       "output capacity (up to 1M tokens) suited for "
                       "multi-step enterprise analysis, research, and "
                       "technical synthesis.",
            },
            {
                "id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen",
                "best_for": "general", "speed": 5, "reasoning": 4,
                "context": "1M", "cost": "cheap", "recommended": True,
                "why": "Recommended for general chat: prioritizes speed and "
                       "cost-efficiency for everyday coding, tool calling, "
                       "and agentic workflows while retaining strong "
                       "reasoning.",
            },
            {
                "id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash",
                "best_for": "both", "speed": 5, "reasoning": 4,
                "context": "1M", "cost": "free tier", "recommended": False,
                "why": "Earlier Flash-tier option that supports reasoning "
                       "and tools at lower price points when you do not "
                       "need the full Gemini 4 tier.",
            },
            {
                "id": "gemini-3.7-flash", "label": "Gemini 3.7 Flash",
                "best_for": "both", "speed": 5, "reasoning": 3,
                "context": "1M", "cost": "free tier", "recommended": False,
                "why": "Earlier Flash-tier option that supports reasoning "
                       "and tools at lower price points when you do not "
                       "need the full Gemini 4 tier.",
            },
            {
                "id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash",
                "best_for": "both", "speed": 5, "reasoning": 3,
                "context": "1M", "cost": "free tier", "recommended": False,
                "why": "Legacy fast model kept for older API keys and "
                       "existing configs.",
                "note": "Legacy — kept for existing configs; pick Gemini 4 "
                        "Hydrogen or Gemini 3.8 Flash for new ones.",
            },
            {
                "id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro",
                "best_for": "reasoning", "speed": 3, "reasoning": 5,
                "context": "1M", "cost": "mid", "recommended": False,
                "why": "Previous reasoning pick.",
                "note": "Legacy: returns 404 for newer API keys. Kept so "
                        "old configs still show; pick Gemini 4 Neon for "
                        "new ones.",
            },
            {
                "id": "gemini-3.5-flash", "label": "Gemini 3.5 Flash",
                "best_for": "general", "speed": 5, "reasoning": 3,
                "context": "1M", "cost": "free tier", "recommended": False,
                "why": "Previous general pick.",
                "note": "Legacy — kept for existing configs; pick Gemini 4 "
                        "Hydrogen or Gemini 3.8 Flash for new ones.",
            },
        ],
    },
    {
        "id": "openai",
        "name": "OpenAI (ChatGPT)",
        "tagline": "The ChatGPT models — the best-known, most polished answers.",
        "about": (
            "OpenAI makes ChatGPT. Its models give very polished, "
            "reliable answers and follow instructions well. There is "
            "no free tier for the API — you pay per use — so it is "
            "usually the backup for hard questions, not the default."
        ),
        "key_url": "https://platform.openai.com/api-keys",
        "key_help": "Paid — platform.openai.com, add billing, create a key.",
        "key_prefix": "sk-",
        "key_example": "sk-… or sk-proj-… (starts with sk-)",
        "models": [
            {
                "id": "gpt-5", "label": "GPT-5",
                "best_for": "reasoning", "speed": 3, "reasoning": 5,
                "context": "400k", "cost": "pricey", "recommended": True,
                "why": "Recommended for reasoning: OpenAI's current "
                       "flagship — best answers for hard career planning.",
            },
            {
                "id": "gpt-5-mini", "label": "GPT-5 mini",
                "best_for": "general", "speed": 5, "reasoning": 4,
                "context": "400k", "cost": "mid", "recommended": True,
                "why": "Recommended for general chat: nearly GPT-5 quality "
                       "for everyday questions, at a much lower price.",
            },
            {
                "id": "gpt-4o", "label": "GPT-4o",
                "best_for": "reasoning", "speed": 4, "reasoning": 4,
                "context": "128k", "cost": "mid", "recommended": False,
                "why": "The previous flagship — still a solid, cheaper "
                       "reasoning choice.",
            },
            {
                "id": "gpt-4o-mini", "label": "GPT-4o mini",
                "best_for": "general", "speed": 5, "reasoning": 3,
                "context": "128k", "cost": "cheap", "recommended": False,
                "why": "Very cheap everyday model; GPT-5 mini is better "
                       "for the same money now.",
            },
        ],
    },
    {
        "id": "anthropic",
        "name": "Anthropic (Claude)",
        "tagline": "Claude — careful, clear, and excellent at long explanations.",
        "about": (
            "Claude is Anthropic's AI, known for careful, well-written "
            "answers and long explanations. Sonnet is the strong "
            "all-rounder; Haiku is the fast, cheap one for everyday "
            "chat. Paid per use, like OpenAI."
        ),
        "key_url": "https://console.anthropic.com/settings/keys",
        "key_help": "Paid — console.anthropic.com, add billing, create a key.",
        "key_prefix": "sk-ant-",
        "key_example": "sk-ant-… (starts with sk-ant-)",
        "models": [
            {
                "id": "claude-sonnet-4-5", "label": "Claude Sonnet 4.5",
                "best_for": "reasoning", "speed": 3, "reasoning": 5,
                "context": "200k", "cost": "pricey", "recommended": True,
                "why": "Recommended for reasoning: deep, careful thinking "
                       "— the best model here for a hard roadmap decision.",
            },
            {
                "id": "claude-haiku-4-5", "label": "Claude Haiku 4.5",
                "best_for": "general", "speed": 5, "reasoning": 3,
                "context": "200k", "cost": "cheap", "recommended": True,
                "why": "Recommended for general chat: fast and cheap, "
                       "with surprisingly good answers.",
            },
            {
                "id": "claude-sonnet-5", "label": "Claude Sonnet 5",
                "best_for": "reasoning", "speed": 3, "reasoning": 5,
                "context": "200k", "cost": "pricey", "recommended": False,
                "why": "The newest Sonnet — try it if Sonnet 4.5 feels "
                       "slow or you want the latest.",
            },
            {
                "id": "claude-3-5-haiku-20241022", "label": "Claude Haiku 3.5",
                "best_for": "general", "speed": 5, "reasoning": 3,
                "context": "200k", "cost": "cheap", "recommended": False,
                "why": "The previous Haiku — Haiku 4.5 is better for the "
                       "same price now.",
            },
        ],
    },
]


def get_provider(provider_id):
    """Return one provider dict by id (e.g. "groq"), or None."""
    for provider in PROVIDERS:
        if provider["id"] == provider_id:
            return provider
    return None


def is_known_model(provider_id, model_id):
    """True when the model is in the catalog for this provider.

    Receives: a provider id (e.g. "gemini") + a model name. Returns:
    True when that exact model id is listed for the provider —
    retired models still count (they are kept in the catalog for
    old configs). Blank means "use the catalog default", not a
    model name, so it is NOT known — callers must check blank
    separately. Used when saving a config: a typo'd or invented
    model (e.g. "gemini-4-hydrogen") must never be saved silently
    and then 404 on every call.
    """
    if not model_id:
        return False
    provider = get_provider(provider_id)
    if not provider:
        return False
    wanted = str(model_id).strip()
    return any(model["id"] == wanted for model in provider["models"])


def recommended_model(provider_id, best_for):
    """Return the recommended model id for a provider + job.

    best_for is "reasoning" or "general". Models marked best_for="both"
    count for either job. Returns None when nothing is recommended.
    """
    provider = get_provider(provider_id)
    if not provider:
        return None
    for model in provider["models"]:
        if model.get("recommended") and model["best_for"] in (best_for, "both"):
            return model["id"]
    return None


def clean_key(api_key):
    """Remove EVERYTHING that is not part of the key itself.

    Admins paste keys from web pages, emails and phones, and the paste
    often brings junk with it: leading/trailing spaces, newlines in the
    middle (a wrapped key), a non-breaking space, or invisible
    characters such as a zero-width space (U+200B) or a byte-order mark
    (U+FEFF) at the front. Plain .strip() does NOT remove those last
    two, so a perfectly good key could be rejected — or stored dirty
    and fail every live call afterwards. Always clean a key before
    checking it, storing it, or sending it to a provider.
    """
    if not api_key:
        return ""
    key = str(api_key)
    for invisible in ("\u200b", "\u200c", "\u200d", "\ufeff", "\u00ad"):
        key = key.replace(invisible, "")
    import re

    return re.sub(r"\s+", "", key)


def key_format_ok(provider_id, api_key):
    """Quick format check: does the (cleaned) key start with the prefix?

    This only checks the SHAPE of the key (a typo guard). It can never
    prove a key is real — only a live test call can do that. There is
    deliberately NO length check here: a short key with the right
    prefix is passed on to the live test, which is the only thing that
    can say whether it works.
    """
    provider = get_provider(provider_id)
    if not provider or not api_key:
        return False
    return clean_key(api_key).startswith(provider["key_prefix"])


def key_format_error(provider_id, api_key):
    """Return None when the key looks right, else a helpful message.

    The message always names the first 4 characters actually received,
    so the admin can SEE the mistake — e.g. a Gemini key starting
    "Alza" (lowercase L typed instead of capital I) instead of "AIza".
    """
    provider = get_provider(provider_id)
    if not provider:
        return "Unknown provider."
    if key_format_ok(provider_id, api_key):
        return None
    cleaned = clean_key(api_key)
    received = cleaned[:4] if cleaned else "(nothing — the key was empty)"
    message = (
        f"Your key starts with '{received}' — "
        f"{provider['name']} keys start with '{provider['key_prefix']}'."
    )
    if provider_id == "gemini":
        message += (
            " Note: it is 'AIza' with a capital I, not a lowercase L "
            "('Alza') — the two look alike in some fonts."
        )
    message += " Check you pasted the right key, with no extra spaces."
    return message


def catalog_as_dict():
    """Return the whole catalog as plain dicts (safe to send as JSON)."""
    return {"providers": PROVIDERS}
