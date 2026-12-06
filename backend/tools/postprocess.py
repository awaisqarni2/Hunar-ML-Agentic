"""Post-process model text before learners see it.

Python substitutes verified placeholders and strips any URL that did
not come from tool results. The model is never trusted with links or
numbers.
"""
import re

_URL_RE = re.compile(r"https?://[^\s)\]}\"'>,;]+")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_FENCE_SPLIT_RE = re.compile(r"(```[\s\S]*?```)")
_PLACEHOLDER_RE = re.compile(r"\[\[(video|doc|stat):([^\]]+)\]\]")


def _clean_urls_in_segment(segment: str, allowed_urls: set[str], *, preserve_indent: bool) -> str:
    def _replace_md_link(match: re.Match[str]) -> str:
        label, url = match.group(1), match.group(2)
        clean_url = url.rstrip(".,;:")
        if clean_url in allowed_urls or url in allowed_urls:
            return match.group(0)
        return label

    def _replace_bare_url(match: re.Match[str]) -> str:
        raw_url = match.group(0)
        clean_url = raw_url.rstrip(".,;:")
        if clean_url in allowed_urls or raw_url in allowed_urls:
            return raw_url
        return raw_url[len(clean_url):]

    out = _MD_LINK_RE.sub(_replace_md_link, segment)
    out = _URL_RE.sub(_replace_bare_url, out)
    if preserve_indent:
        return out

    # Remove empty parentheses left behind if a URL inside (...) was stripped
    out = re.sub(r"\s*\(\s*\)", "", out)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in out.splitlines()]
    joined = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", joined)


def clean_model_text(text, verified=None):
    verified = verified or {}
    allowed_urls = {str(u).rstrip(".,;:") for u in (verified.get("urls") or []) if u}

    def replace_placeholder(match):
        kind, key = match.group(1), match.group(2)
        return str(verified.get(kind, {}).get(key, ""))

    cleaned = _PLACEHOLDER_RE.sub(replace_placeholder, str(text or ""))
    parts = _FENCE_SPLIT_RE.split(cleaned)
    processed: list[str] = []
    for idx, part in enumerate(parts):
        if not part:
            continue
        is_fence = idx % 2 == 1 and part.startswith("```")
        processed.append(_clean_urls_in_segment(part, allowed_urls, preserve_indent=is_fence))
    result = "".join(processed).strip()
    return re.sub(r"\n{3,}", "\n\n", result)
