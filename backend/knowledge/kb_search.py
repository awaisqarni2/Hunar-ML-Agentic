"""Search the bilingual KB with the existing BM25 helper."""
from hunar_ml.text import BM25Index, tokenize


def _text(value):
    if isinstance(value, dict):
        return f"{value.get('en', '')} {value.get('ur_rom', '')}"
    return str(value or "")


def search_kb(query, roadmaps, limit=5):
    docs, owners = [], []
    for roadmap in roadmaps:
        for phase in roadmap.get("phases", []):
            for module in phase.get("modules", []):
                text = " ".join([_text(module.get("title")), _text(module.get("description")),
                                 " ".join(_text(t.get("title")) for t in module.get("topics", []))])
                docs.append({"text": text, "module": module}); owners.append((roadmap, module))
    index = BM25Index(docs)
    return [doc["module"] for _score, doc in index.search(query, top_k=limit)]
