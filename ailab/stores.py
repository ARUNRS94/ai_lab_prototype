"""Document and dataset stores behind the MCP servers. Agents never touch these directly.

KnowledgeStore: indexes on-premises documents for retrieval (RAG). Every
document carries a classification label, and search is *security-trimmed*: a
user never retrieves a passage above their clearance, so an agent cannot leak
it into an answer. In production this is Agentic Retrieval in Foundry Local or
a vector DB (pgvector / Qdrant / Azure AI Search on-prem); here it is a pure
Python TF-IDF index so the prototype runs anywhere.

DatasetStore: governed access to tabular data (CSV here; SQL Server on Azure
Local in production) for the analytics agent.
"""
from __future__ import annotations

import csv
import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .core import Citation, Classification

_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = set("the and for are with that this from have has was were will its into their they them than then also which about over such can not but our you your all any per may".split())


def _terms(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


@dataclass
class Chunk:
    doc: str
    text: str
    classification: Classification
    checksum: str


class KnowledgeStore:
    def __init__(self, folder: str | Path, chunk_words: int = 90):
        self.folder = Path(folder)
        self.chunk_words = chunk_words
        self.chunks: list[Chunk] = []
        self.df: Counter = Counter()
        self.vectors: list[dict[str, float]] = []
        self.reindex()

    @staticmethod
    def _read(path: Path) -> tuple[Classification, str]:
        raw = path.read_text(encoding="utf-8")
        level = Classification.INTERNAL
        m = re.match(r"---\s*\nclassification:\s*(\w+)\s*\n---\s*\n", raw)
        if m:
            level = Classification.parse(m.group(1))
            raw = raw[m.end():]
        return level, raw

    def reindex(self) -> None:
        self.chunks.clear()
        for path in sorted(self.folder.glob("*.md")) + sorted(self.folder.glob("*.txt")):
            level, text = self._read(path)
            checksum = hashlib.sha256(text.encode()).hexdigest()[:16]
            paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
            buf: list[str] = []
            for p in paras:
                buf.append(p)
                if sum(len(b.split()) for b in buf) >= self.chunk_words:
                    self.chunks.append(Chunk(path.name, "\n".join(buf), level, checksum))
                    buf = []
            if buf:
                self.chunks.append(Chunk(path.name, "\n".join(buf), level, checksum))
        self.df = Counter()
        tfs = []
        for c in self.chunks:
            tf = Counter(_terms(c.text))
            tfs.append(tf)
            self.df.update(tf.keys())
        n = max(1, len(self.chunks))
        self.vectors = []
        for tf in tfs:
            vec = {t: (1 + math.log(f)) * math.log((n + 1) / (self.df[t] + 0.5)) for t, f in tf.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            self.vectors.append({t: v / norm for t, v in vec.items()})

    def search(self, query: str, clearance: Classification, k: int = 4) -> tuple[list[Citation], int]:
        """Return top-k passages the caller is cleared for, plus how many
        better-matching passages were withheld by security trimming."""
        q = Counter(_terms(query))
        n = max(1, len(self.chunks))
        qv = {t: (1 + math.log(f)) * math.log((n + 1) / (self.df.get(t, 0) + 0.5)) for t, f in q.items()}
        scored = []
        for chunk, vec in zip(self.chunks, self.vectors):
            s = sum(w * vec.get(t, 0.0) for t, w in qv.items())
            if s > 0:
                scored.append((s, chunk))
        scored.sort(key=lambda x: -x[0])
        allowed, withheld = [], 0
        for s, c in scored:
            if c.classification > clearance:
                withheld += 1
                continue
            allowed.append(Citation(source=c.doc, excerpt=c.text, score=round(s, 3)))
            if len(allowed) == k:
                break
        return allowed, withheld

    def level_of(self, doc: str) -> Classification:
        for c in self.chunks:
            if c.doc == doc:
                return c.classification
        return Classification.INTERNAL


class DatasetStore:
    """CSV datasets; classification comes from a `<name>.label` sidecar file."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)

    def list(self) -> list[str]:
        return sorted(p.stem for p in self.folder.glob("*.csv"))

    def classification(self, name: str) -> Classification:
        label = self.folder / f"{name}.label"
        return Classification.parse(label.read_text().strip()) if label.exists() else Classification.INTERNAL

    def load(self, name: str, clearance: Classification) -> list[dict[str, str]]:
        if self.classification(name) > clearance:
            raise PermissionError(f"Dataset '{name}' is above the user's clearance")
        with open(self.folder / f"{name}.csv", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
