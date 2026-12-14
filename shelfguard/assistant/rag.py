"""Retrieval over the agreements and the project docs, in two stages.

Stage 1 is BM25 over chunks (one agreement or one markdown section each), with
codes normalised so "A 014", "A-014" and "A014" are the same token.
Stage 2 re-ranks the top candidates on signals BM25 does not see: how many of
the question's terms a chunk covers, how close together they sit, an exact
agreement / store / promo id, and a hit in the title. When a model is given, it
may re-order the short list instead (one small call).

Local only: no embeddings service, no vector database.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from contract.model import Message, Model, ModelError

_CODE = re.compile(r"\b(A|PC|S|P|D|R|V)[\s-]?(\d{2,6})\b", re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9_]+")
_STOP = set(
    [
        "a",
        "an",
        "the",
        "of",
        "to",
        "in",
        "on",
        "for",
        "and",
        "or",
        "is",
        "are",
        "was",
        "were",
        "be",
        "by",
        "with",
        "at",
        "from",
        "this",
        "that",
        "it",
        "its",
        "as",
        "what",
        "which",
        "who",
        "how",
        "why",
        "when",
        "where",
        "do",
        "does",
        "did",
        "can",
        "i",
        "we",
        "you",
        "our",
        "show",
        "me",
        "give",
        "list",
    ]
)
_ID = re.compile(r"^(a\d{3,4}|pc\d{4}|s\d{3,5}|p\d{3,5}|d\d{3,4}|r\d{2,3}|nv\w*)$")

DOCS = (
    "README.md",
    "data/SCHEMA.md",
    "research/decision_note.md",
    "research/benchmark.md",
    "research/scorecard.md",
    "docs/PROMOPE_REVIEW.md",
    "docs/SECURITY.md",
    "docs/AI_ENGINEERING.md",
    "docs/CHECKLIST.md",
    "usecase/rules.yaml",
    "data/generator.yaml",
)


def tokens(text: str) -> list[str]:
    text = _CODE.sub(lambda m: f"{m.group(1)}{m.group(2)}", text)
    return [word for word in _WORD.findall(text.lower()) if word not in _STOP]


@dataclass
class Chunk:
    id: str
    source: str
    title: str
    text: str
    terms: list[str] = field(default_factory=list)


@dataclass
class Hit:
    chunk: Chunk
    bm25: float
    score: float
    why: list[str]

    def as_dict(self, chars: int = 500) -> dict[str, Any]:
        return {
            "id": self.chunk.id,
            "source": self.chunk.source,
            "title": self.chunk.title,
            "score": round(self.score, 3),
            "why": ", ".join(self.why),
            "text": self.chunk.text[:chars],
        }


def _sections(path: str, text: str, limit: int = 900) -> list[Chunk]:
    chunks: list[Chunk] = []
    title = Path(path).name
    buffer: list[str] = []

    def flush() -> None:
        body = "\n".join(buffer).strip()
        if body:
            for start in range(0, len(body), limit):
                chunks.append(
                    Chunk(
                        id=f"{path}#{len(chunks) + 1}",
                        source=path,
                        title=title,
                        text=body[start : start + limit],
                    )
                )

    for line in text.splitlines():
        if line.startswith("#") and not line.startswith("#!"):
            flush()
            buffer = []
            title = line.lstrip("#").strip() or title
        buffer.append(line)
    flush()
    return chunks


class Index:
    """BM25 index plus the re-ranking stage."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.4, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1, self.b = k1, b
        for chunk in chunks:
            chunk.terms = tokens(f"{chunk.title} {chunk.text}")
        self.df: Counter[str] = Counter()
        for chunk in chunks:
            self.df.update(set(chunk.terms))
        self.avg = sum(len(chunk.terms) for chunk in chunks) / max(1, len(chunks))

    def _bm25(self, query: list[str], chunk: Chunk) -> float:
        counts = Counter(chunk.terms)
        size = len(chunk.terms) or 1
        total = len(self.chunks)
        score = 0.0
        for term in set(query):
            tf = counts.get(term, 0)
            if not tf:
                continue
            idf = math.log(1 + (total - self.df[term] + 0.5) / (self.df[term] + 0.5))
            score += (
                idf
                * tf
                * (self.k1 + 1)
                / (tf + self.k1 * (1 - self.b + self.b * size / self.avg))
            )
        return score

    def search(
        self, question: str, k: int = 4, *, model: Model | None = None, pool: int = 20
    ) -> list[Hit]:
        query = tokens(question)
        if not query:
            return []
        first = sorted(
            ((self._bm25(query, chunk), chunk) for chunk in self.chunks),
            key=lambda item: -item[0],
        )
        candidates = [(score, chunk) for score, chunk in first[:pool] if score > 0]
        if not candidates:
            return []
        top = candidates[0][0]
        ids = {term for term in query if _ID.match(term)}
        hits: list[Hit] = []
        for score, chunk in candidates:
            terms = set(chunk.terms)
            coverage = len(set(query) & terms) / len(set(query))
            why = [f"bm25 {score:.1f}", f"covers {coverage:.0%}"]
            rerank = 0.45 * (score / top) + 0.30 * coverage
            if ids and ids & terms:
                rerank += 0.20
                why.append("exact id")
            if set(query) & set(tokens(chunk.title)):
                rerank += 0.05
                why.append("title")
            span = _span(query, chunk.terms)
            if span and span <= 3 * len(set(query)):
                rerank += 0.05
                why.append("terms close together")
            hits.append(Hit(chunk, score, rerank, why))
        hits.sort(key=lambda hit: -hit.score)
        if model is not None and len(hits) > 1:
            hits = _model_rerank(question, hits[:8], model) + hits[8:]
        return hits[:k]


def _span(query: list[str], terms: list[str]) -> int:
    """Shortest window holding one of each query term present in the chunk."""

    wanted = set(query) & set(terms)
    if len(wanted) < 2:
        return 0
    best = len(terms)
    last: dict[str, int] = {}
    for position, term in enumerate(terms):
        if term in wanted:
            last[term] = position
            if len(last) == len(wanted):
                best = min(best, position - min(last.values()) + 1)
    return best


class _Order(BaseModel):
    order: list[int]


def _model_rerank(question: str, hits: list[Hit], model: Model) -> list[Hit]:
    listing = "\n".join(
        f"{number}. [{hit.chunk.title}] {hit.chunk.text[:220]}"
        for number, hit in enumerate(hits)
    )
    try:
        reply = model.complete(
            [
                Message(
                    role="system",
                    content="Order the passages by how well they answer the question. Return their numbers, best first.",
                ),
                Message(role="user", content=f"Question: {question}\n\n{listing}"),
            ],
            schema=_Order,
            max_tokens=80,
            purpose="rag rerank",
        )
    except ModelError:
        return hits
    seen: list[int] = [n for n in reply.parsed.order if 0 <= n < len(hits)]
    ordered = [hits[n] for n in dict.fromkeys(seen)]
    ordered += [hit for hit in hits if hit not in ordered]
    for hit in ordered[: len(seen)]:
        hit.why.append("model rerank")
    return ordered


_INDEXES: dict[tuple[str, str], Index] = {}


def build(
    root: Path, data_dir: Path, agreement_text: dict[str, str], version: str
) -> Index:
    key = (str(data_dir), version)
    cached = _INDEXES.get(key)
    if cached is not None:
        return cached
    chunks: list[Chunk] = []
    for stem, text in sorted(agreement_text.items()):
        chunks.append(
            Chunk(
                id=f"agreements/{stem}.md",
                source=f"agreements/{stem}.md",
                title=f"Agreement {stem}",
                text=text[:1500],
            )
        )
    for name in DOCS:
        path = root / name
        if path.exists():
            chunks += _sections(name, path.read_text(encoding="utf-8"))
    for manifest in sorted((root / "blocks").glob("*/manifest.yaml")):
        name = f"blocks/{manifest.parent.name}/manifest.yaml"
        chunks.append(
            Chunk(
                id=name,
                source=name,
                title=f"Block {manifest.parent.name}",
                text=manifest.read_text(encoding="utf-8")[:1500],
            )
        )
    index = Index(chunks)
    _INDEXES.clear()
    _INDEXES[key] = index
    return index
