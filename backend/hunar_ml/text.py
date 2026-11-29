"""Small text tools used by HunarML.

The code is intentionally plain: tokenising, stopword removal, and a
BM25 ranker. BM25 is a classic information-retrieval model: documents
that contain rare query words score higher, very long documents are
penalised a little, and repeated words give diminishing returns.
"""

import math
import re
from collections import Counter

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.-]*")

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "how", "i", "in", "is", "it", "me", "my", "of", "on",
    "or", "should", "that", "the", "this", "to", "what", "when", "where",
    "which", "who", "why", "with", "you", "your",
}


def tokenize(text, *, keep_stopwords=False):
    """Split text into simple lowercase tokens.

    Receives: any text. Returns: a list of tokens. Stopwords are
    removed by default because words like "the" do not help ranking.
    """
    tokens = TOKEN_RE.findall(str(text or "").lower())
    if keep_stopwords:
        return tokens
    return [t for t in tokens if t not in STOPWORDS and len(t) > 1]


def chunk_text(text, *, width=650, overlap=90):
    """Split long text into overlapping chunks for retrieval."""
    clean = " ".join(str(text or "").split()).strip()
    if not clean:
        return []
    if len(clean) <= width:
        return [clean]
    chunks = []
    step = max(1, width - overlap)
    for start in range(0, len(clean), step):
        part = clean[start:start + width].strip()
        if part:
            chunks.append(part)
        if start + width >= len(clean):
            break
    return chunks


class BM25Index:
    """A tiny BM25 index over dictionaries with a ``text`` field."""

    def __init__(self, documents, *, text_key="text"):
        self.documents = list(documents or [])
        self.text_key = text_key
        self.doc_tokens = [tokenize(d.get(text_key, "")) for d in self.documents]
        self.doc_lengths = [len(tokens) for tokens in self.doc_tokens]
        self.avg_length = (
            sum(self.doc_lengths) / len(self.doc_lengths)
            if self.doc_lengths else 0.0
        )
        self.term_freqs = [Counter(tokens) for tokens in self.doc_tokens]
        doc_freq = Counter()
        for tokens in self.doc_tokens:
            doc_freq.update(set(tokens))
        total = len(self.documents) or 1
        self.idf = {
            term: math.log(1 + (total - freq + 0.5) / (freq + 0.5))
            for term, freq in doc_freq.items()
        }

    def search(self, query, *, top_k=8):
        """Return [(score, document), ...] sorted by BM25 score."""
        query_terms = tokenize(query)
        if not query_terms or not self.documents:
            return []
        k1 = 1.5
        b = 0.75
        scored = []
        for idx, doc in enumerate(self.documents):
            score = 0.0
            length = self.doc_lengths[idx] or 1
            freqs = self.term_freqs[idx]
            for term in query_terms:
                tf = freqs.get(term, 0)
                if not tf:
                    continue
                idf = self.idf.get(term, 0.0)
                denom = tf + k1 * (1 - b + b * length / (self.avg_length or 1))
                score += idf * (tf * (k1 + 1)) / denom
            if score > 0:
                scored.append((round(score, 4), doc))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[:top_k]
