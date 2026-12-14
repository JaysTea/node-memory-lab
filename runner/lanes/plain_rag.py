"""Lane 1: plain RAG, the textbook recipe.

Every message is stored as one note with its embedding. To answer a question: embed it, compare with every
stored note (cosine), keep the best K that score at least MIN_SCORE. Nothing else. No notes above the
cut-off means the lane says "I don't know" (it returns an empty list).
"""
import numpy as np

from common import Steps, reply_text
from embed import embed_document, embed_query

K = 5               # how many notes to hand over at most
MIN_SCORE = 0.55    # cosine below this counts as "not close enough"


class PlainRag:
    name = "plain-rag"

    def __init__(self, k=K, min_score=MIN_SCORE, store_replies=True):
        self.k = k
        self.min_score = min_score
        self.store_replies = store_replies    # False: questions and replies are not kept as notes
        self.notes = []          # {"id", "kind", "ts", "text"}
        self.vectors = []        # one vector per note, same order
        self._matrix = None      # all vectors stacked, rebuilt when a note was added
        self.last_examined = 0   # work count of the last fetch: stored notes examined (see README)

    # ---- the four methods the runner calls -------------------------------------------------------

    def tell(self, note_id, ts, kind, text):
        self._store(note_id, ts, kind, text)

    def ask(self, note_id, ts, text):
        steps = Steps()
        notes = self._fetch(text, steps)
        examined = self.last_examined
        if self.store_replies:
            self._store(note_id, ts, "ask", text)
            steps.add("store the question as a note")
            reply = reply_text(text, notes)
            self._store(note_id + "r", ts, "reply", reply)
            steps.add("store my reply as a note", reply)
        return {"notes": notes, "steps": steps.items, "examined": examined}

    def probe(self, text):
        """Same search as ask, but nothing is stored."""
        steps = Steps()
        notes = self._fetch(text, steps)
        return {"notes": notes, "steps": steps.items, "examined": self.last_examined}

    def night(self, date):
        pass                     # plain RAG has no night

    # ---- inside -----------------------------------------------------------------------------------

    def _store(self, note_id, ts, kind, text):
        self.notes.append({"id": note_id, "kind": kind, "ts": ts, "text": text})
        self.vectors.append(embed_document(text))
        self._matrix = None

    def scores_for(self, text):
        """Cosine of the question against every stored note (a list as long as self.notes)."""
        if self._matrix is None:
            self._matrix = np.vstack(self.vectors)
        return self._matrix @ embed_query(text)

    def _fetch(self, text, steps):
        steps.add("embed the question")
        self.last_examined = len(self.notes)     # the comparison below looks at every stored note, once
        if not self.notes:
            steps.add("nothing stored yet")
            return []
        scores = self.scores_for(text)
        steps.add(f"compare with all {len(self.notes)} stored notes")
        best = np.argsort(-scores)[: self.k]
        kept = [i for i in best if scores[i] >= self.min_score]
        notes = [{"id": self.notes[i]["id"], "text": self.notes[i]["text"], "score": round(float(scores[i]), 4)}
                 for i in kept]
        steps.add(f"keep the best {self.k} that score at least {self.min_score}: {len(notes)} kept",
                  ids=[n["id"] for n in notes])
        return notes
