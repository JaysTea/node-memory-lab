"""Small pieces every lane shares: step notes for the racing screen, the stored reply, a token count."""
import time

QUOTE_CHARS = 200      # a note is quoted in a reply up to this many characters


class Steps:
    """A lane writes down what it does, with the time since it started. The racing screen replays these.

        steps = Steps()
        steps.add("embed the question")
        steps.add("compare with 120 stored notes", ids=["001.2", "008.3"])
        steps.items      # [{"t_ms": 0.1, "what": "...", "detail": "", "ids": []}, ...]
    """

    def __init__(self):
        self.start = time.perf_counter()
        self.items = []

    def add(self, what, detail="", ids=None):
        self.items.append({"t_ms": round((time.perf_counter() - self.start) * 1000, 2),
                           "what": what, "detail": detail, "ids": list(ids or [])})


def reply_text(question, notes):
    """The reply a lane stores after an ask: the question plus the fetched notes, quoted. No model writes it.

    `notes` is the list of {"id", "text", ...} the lane fetched. Each is cut at QUOTE_CHARS characters.
    """
    if not notes:
        return f'Assistant: You asked "{question}". I found no notes about that.'
    lines = []
    for number, note in enumerate(notes, 1):
        text = note["text"]
        if len(text) > QUOTE_CHARS:
            text = text[:QUOTE_CHARS] + "..."
        lines.append(f'{number}) "{text}"')
    return f'Assistant: You asked "{question}". I found these notes: ' + " ".join(lines)


def count_tokens(text):
    """Rough token count: one token is about four characters of English. Good enough to compare lanes."""
    return max(1, round(len(text) / 4))
