"""The slot for Tom's own lane (the node system written in memory.py).

This file is the thin adapter between the runner and memory.py. Only the shape is fixed here; the inside is his.
The runner knows this lane by the name "node-memory" and builds it with no arguments: NodeMemoryLane().

The runner calls four methods. `note_id` is a short text id like "060.2" (day 60, entry 2); `ts` is the time
text like "2026-09-01T21:13:00+08:00"; `date` is like "2026-09-10".

  tell(note_id, ts, kind, text)   kind is "tell" or "chatter". Returns nothing.
  ask(note_id, ts, text)          Tom asks a question inside the log. The lane fetches, then stores the question
                                  and its own reply (the text from common.reply_text) under the id note_id + "r".
                                  Returns {"notes": [{"id", "text", "score"}, ...], "steps": [...]}.
                                  An empty "notes" list means "I don't know".
  probe(text)                     A marking question. Same fetch as ask, but nothing is stored and nothing in the
                                  memory changes (no strengthening). Returns the same shape as ask.
  night(date)                     Called once at the end of every day, empty days too, in date order. Returns nothing.

"steps" is optional: a list from common.Steps(), what the lane did, in order, for the racing screen.
Each "id" in "notes" is the id the lane was given in tell/ask (or note_id + "r" for a stored reply).
"""


class NodeMemoryLane:
    name = "node-memory"

    def tell(self, note_id, ts, kind, text):
        raise NotImplementedError("the node-memory lane is not written yet")

    def ask(self, note_id, ts, text):
        raise NotImplementedError("the node-memory lane is not written yet")

    def probe(self, text):
        raise NotImplementedError("the node-memory lane is not written yet")

    def night(self, date):
        raise NotImplementedError("the node-memory lane is not written yet")
