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

import memory as Memory

class NodeMemoryLane:
    name = "node-memory"

    def __init__(self):
        self.memory = Memory.NodeMemory()
        self.note_dict = {}

    def tell(self, note_id, ts, kind, text):
        new_node = self.memory.addNode(text,kind,ts)
        self.note_dict[new_node] = note_id


    def ask(self, note_id, ts, text):
        data = self.memory.getBestMatch(text, ts)
        self.note_dict[data[0]] = note_id

        #Create a empty reply first
        reply_dict ={
            "notes": [],
            "steps": []
        }

        # Loop through data to get the notes and ID
        for match in data[1]:
            match_node = match[0]
            match_score = match[1]
            reply_dict["notes"].append({
                "id": self.note_dict[match_node], 
                "text": match_node.original,
                "score": match_score})

        return reply_dict

    def probe(self, text):
        data = self.memory.getBestMatch(text, 0, "probe")

        #Create a empty reply first
        reply_dict ={
            "notes": [],
            "steps": []
        }

        # Loop through data to get the notes and ID
        for match in data[1]:
            match_node = match[0]
            match_score = match[1]
            reply_dict["notes"].append({
                "id": self.note_dict[match_node], 
                "text": match_node.original,
                "score": match_score})

        return reply_dict

    def night(self, date):
        self.memory.nightlyConsolidation()
        pass 