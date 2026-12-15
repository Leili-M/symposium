"""Search over an episode's notes: embedding similarity first, then the reranker."""

from __future__ import annotations

import numpy as np

from symposium.llm import LLM
from symposium.schemas import Note


class NoteIndex:
    def __init__(self, notes: list[Note], llm: LLM):
        self.notes = notes
        self.llm = llm
        self.by_id = {n.note_id: n for n in notes}
        vecs = np.array(llm.embed([n.text for n in notes]), dtype=np.float32) if notes else np.zeros((0, 1))
        norms = np.linalg.norm(vecs, axis=1, keepdims=True) if len(vecs) else 1.0
        self.vecs = vecs / np.maximum(norms, 1e-9)

    def search(self, query: str, k: int = 6, prefer: list[str] | None = None, pool: int = 20) -> list[Note]:
        """The k notes most relevant to `query`. Notes in `prefer` (e.g. the segment's own
        notes) always enter the candidate pool."""
        if not self.notes:
            return []
        q = np.array(self.llm.embed([query])[0], dtype=np.float32)
        q /= max(float(np.linalg.norm(q)), 1e-9)
        sims = self.vecs @ q
        order = list(np.argsort(-sims)[:pool])
        cands = [self.notes[i] for i in order]
        for nid in prefer or []:
            n = self.by_id.get(nid)
            if n is not None and n not in cands:
                cands.append(n)
        scores = self.llm.rerank(query, [n.text for n in cands])
        ranked = sorted(zip(scores, cands, strict=True), key=lambda x: x[0], reverse=True)
        return [n for _, n in ranked[:k]]
