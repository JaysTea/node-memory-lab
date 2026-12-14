"""Lane 2: a simple Graph RAG, the textbook recipe without a language model.

Same store as plain RAG (one note, one embedding), plus a graph on top:
  * every note is linked to the ENTITIES it mentions (names, models, abbreviations; found by simple rules);
  * two notes that mention the same entity are therefore two steps apart in the graph.
To answer a question:
  1. vector search, as in plain RAG: the best SEEDS notes are the entry points;
  2. walk the graph: every other note that shares entities with a seed is a neighbour and gets a score,
     the seed's score times how much of the seed's entity weight it shares (rare entities weigh more);
  3. hand over the best K of seeds and neighbours that score at least MIN_SCORE.
An entity that is in a large share of all notes ("GPU") is too common to link anything and is ignored.
"""
import math
import re

import numpy as np

from common import Steps, reply_text
from lanes.plain_rag import PlainRag

K = 5
SEEDS = 3               # how many vector hits start the walk
MIN_SCORE = 0.55
NEIGHBOUR_DISCOUNT = 0.9    # a neighbour never scores above 0.9 x its seed
COMMON_SHARE = 0.12         # an entity in more than this share of notes (and at least 5 notes) is ignored


def find_entities(text):
    """The entities of one note: a set of lowercase words. Simple rules, no model:
      - ALL-CAPS words (GPU, UPS)            - words with a letter and a digit (990, NF-A14, DDR5-6000)
      - words with a capital inside (ProArt, NVMe)
      - Capitalised words in the middle of a sentence (Nvidia, Merlion)
      - a Capitalised first word only when the next word is capitalised or has a digit ("Arctic MX-6")
    Prices ("S$910", "34") are not entities."""
    words = [w.strip(".,;:!?()\"'") for w in text.split()]
    found = set()
    start_of_sentence = True
    for position, word in enumerate(words):
        was_start = start_of_sentence
        start_of_sentence = bool(re.search(r"[.!?]$", text.split()[position]))
        if len(word) < 2 or re.fullmatch(r"[sS]?\$?[\d,.]+", word):
            continue
        has_digit = any(c.isdigit() for c in word)
        has_letter = any(c.isalpha() for c in word)
        if word.isupper() and has_letter:
            found.add(word.lower())
        elif has_digit and has_letter:
            found.add(word.lower())
        elif word[0].isupper() and any(c.isupper() for c in word[1:]):
            found.add(word.lower())
        elif word[0].isupper():
            if not was_start and position > 0:
                found.add(word.lower())
            elif position + 1 < len(words) and (words[position + 1][:1].isupper() or any(c.isdigit() for c in words[position + 1])):
                found.add(word.lower())
    return found


class GraphRag(PlainRag):
    name = "graph-rag"

    def __init__(self, k=K, seeds=SEEDS, min_score=MIN_SCORE):
        super().__init__(k=k, min_score=min_score)
        self.seeds = seeds
        self.entities_of = []        # per note: the set of its entities
        self.notes_with = {}         # entity -> list of note positions

    def _store(self, note_id, ts, kind, text):
        super()._store(note_id, ts, kind, text)
        position = len(self.notes) - 1
        entities = find_entities(text)
        self.entities_of.append(entities)
        for entity in entities:
            self.notes_with.setdefault(entity, []).append(position)

    def _weight(self, entity):
        """How much an entity is worth as a link: rare = heavy (0 if it is too common to mean anything)."""
        count = len(self.notes_with.get(entity, []))
        if count > max(5, COMMON_SHARE * len(self.notes)):
            return 0.0
        return math.log(1 + len(self.notes) / count)

    def _fetch(self, text, steps):
        steps.add("embed the question")
        self.last_examined = len(self.notes)     # the seed scan compares the question with every stored note
        if not self.notes:
            steps.add("nothing stored yet")
            return []
        scores = self.scores_for(text)
        steps.add(f"compare with all {len(self.notes)} stored notes")
        seeds = [int(i) for i in np.argsort(-scores)[: self.seeds] if scores[i] >= self.min_score]
        steps.add(f"seeds: the best {self.seeds} that score at least {self.min_score}: {len(seeds)} kept",
                  ids=[self.notes[i]["id"] for i in seeds])
        candidate = {i: float(scores[i]) for i in seeds}
        for seed in seeds:
            seed_weight = {e: self._weight(e) for e in sorted(self.entities_of[seed])}   # sorted: same result every run
            total = sum(seed_weight.values())
            if total == 0:
                continue
            # for every other note: how much of this seed's entity weight does it share?
            shared = {}
            for entity, weight in seed_weight.items():
                if weight == 0:
                    continue
                for other in self.notes_with[entity]:
                    if other != seed:
                        shared[other] = shared.get(other, 0.0) + weight
            self.last_examined += len(shared)    # each neighbour scored from this seed is one more note visited
            for other, weight in shared.items():
                score = float(scores[seed]) * NEIGHBOUR_DISCOUNT * (weight / total)
                if score > candidate.get(other, 0.0):
                    candidate[other] = score
        steps.add(f"walk the graph from the seeds: {len(candidate) - len(seeds)} neighbours found; examined {self.last_examined} notes ({len(self.notes)} in the seed scan + {self.last_examined - len(self.notes)} visited in the walk)",
                  ids=[self.notes[i]["id"] for i in candidate if i not in seeds][:12])
        best = sorted(candidate, key=lambda i: (-candidate[i], i))[: self.k]
        kept = [i for i in best if candidate[i] >= self.min_score]
        notes = [{"id": self.notes[i]["id"], "text": self.notes[i]["text"], "score": round(candidate[i], 4)}
                 for i in kept]
        steps.add(f"keep the best {self.k} that score at least {self.min_score}: {len(notes)} kept",
                  ids=[n["id"] for n in notes])
        return notes
