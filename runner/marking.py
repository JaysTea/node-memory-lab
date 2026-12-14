"""Marking: did the lane fetch the right notes?

For one question we know the evidence: the ids of the log entries that hold the answer (as of the checkpoint),
or an answer of "unknown" when the log holds no answer.

  found    all evidence notes were fetched                       (only for a question with evidence)
  declined the lane fetched nothing = "I don't know"
  correct  answer known                      -> found
           unknown, no evidence at all       -> declined          (the AMD GPU: no note exists)
           unknown, but the log mentions it  -> declined or found (the power supply: mentioned, never priced)

A fetched reply counts as having fetched the notes it quoted (the notes its ask returned), the reply of an ask
with id X has id X + "r". That is how a lane's own mistake comes back later.
"""
from common import count_tokens


def credited_ids(notes, reply_quotes):
    """The ids a fetch counts for: the fetched ids, plus what each fetched reply quoted (and what those quoted)."""
    credited = set()
    pending = [n["id"] for n in notes]
    while pending:
        note_id = pending.pop()
        if note_id in credited:
            continue
        credited.add(note_id)
        pending.extend(reply_quotes.get(note_id, []))
    return credited


def mark(answer, evidence, notes, reply_quotes):
    credited = credited_ids(notes, reply_quotes)
    found_any = any(e in credited for e in evidence)
    found = bool(evidence) and all(e in credited for e in evidence)
    declined = len(notes) == 0
    if answer != "unknown":
        correct = found
    elif not evidence:
        correct = declined
    else:
        correct = declined or found
    return {
        "correct": correct,
        "found": found,
        "found_any": found_any,
        "declined": declined,
        "fetched": [n["id"] for n in notes],
        "credited": sorted(credited & set(evidence)),
        "n_notes": len(notes),
        "tokens": sum(count_tokens(n["text"]) for n in notes),
    }
