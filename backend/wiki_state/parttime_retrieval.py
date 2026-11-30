"""Lexical retrieval over the append-only note corpus of a single run."""

from collections import Counter
import math
import re
from unicodedata import normalize


_HAN = r"[\u3400-\u4dbf\u4e00-\u9fff]+"
_WORDS = re.compile(rf"({_HAN})|([a-z0-9_]+)", re.ASCII)


def _tokens(text):
    for han, identifier in _WORDS.findall(normalize("NFKC", text).lower()):
        if identifier:
            yield identifier
        elif len(han) == 1:
            yield han
        else:
            yield from (han[i:i + 2] for i in range(len(han) - 1))


def retrieve_notes(query, notes, limit=5):
    """Rank by BM25 (k1=1.2, b=0.75); newer appends break exact ties."""
    if not notes:
        return []
    vectors = [Counter(_tokens(note["content"])) for note in notes]
    lengths = [sum(v.values()) for v in vectors]
    mean_length = sum(lengths) / len(notes) or 1
    weights = {}
    for term in sorted(set(_tokens(query))):
        df = sum(term in vector for vector in vectors)
        if df:
            weights[term] = math.log1p((len(notes) - df + 0.5) / (df + 0.5))
    scores = []
    for vector, length in zip(vectors, lengths):
        norm = 1.2 * (1 - 0.75 + 0.75 * length / mean_length)
        score = sum(idf * vector[t] * 2.2 / (vector[t] + norm)
                    for t, idf in weights.items() if t in vector)
        scores.append(score)
    order = sorted(range(len(notes)), key=lambda i: (scores[i], i), reverse=True)
    return [(notes[i], scores[i]) for i in order[:limit]]
