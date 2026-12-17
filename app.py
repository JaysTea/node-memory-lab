#!/usr/bin/env python3
"""N.O.V.A. assistant: ask Tom's memory a question and get an answer written from the notes it fetched.

    python3 app.py                                  # terminal chat, node-memory lane, memory replayed to day 100
    python3 app.py --lane plain-rag --day 60        # another lane, an earlier day
    python3 app.py --ask "How much is the 4070 Super GPU?"     # one question, then exit
    python3 app.py --web                            # a small page at http://127.0.0.1:8000
                                                    # (node-memory lane: "Show the walk" draws how it reached its notes)

What happens to a question:
  1. memory: Tom's build log is replayed through the chosen lane day by day (tell / ask per entry, a night per
     day), the same way runner/run.py does, up to the chosen day.
  2. fetch:  the lane hands over the notes that match the question (lane.probe: nothing in the memory changes).
  3. answer: a language model writes the answer FROM THOSE NOTES ONLY, and the notes are shown with it.
     No notes fetched = "I don't know", and the model is not called (there is nothing to write from).

Settings come from the environment or a .env file: MODEL_URL, MODEL_NAME, MODEL_API_KEY, EMBED_URL
(see .env.example). Python 3.10+ and numpy; python-dotenv is used when installed.
"""

# The system prompt. Each line has one job:
#   1. who the model is answering and about what
#   2. write from the fetched notes only, and keep their facts exactly as they are
#   3. never invent a value; the model's own knowledge from training is not allowed in
#   4. notes carry dates: the question decides whether the newest or an older fact is wanted (newest if it does not say)
#   5. a note marked "question from Tom" is context, not a fact: answer from the other notes
#   6. the "Admit" rule: no answer in the notes, or unrelated notes = say so
SYSTEM_PROMPT = """You answer Tom's questions about his PC build.

Generate your reply using only the notes you are given. Do not change any of the information in them.

Never make up a value. You can only use the information in the notes given to you.

Each note has a date. From the question, work out whether Tom needs the most recent information or older information, and answer from that. If the question does not say, use the most recent.

Some notes are marked as a question from Tom. Take into account that he asked, but do not use them as an answer. Use the notes that are not marked as a question from Tom.

If you do not know the answer, or the notes are unrelated to the question, say that you do not know."""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import http.client
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DATA = HERE / "tom" / "data" / "v2" / "build"
LANE_CHOICES = ["node-memory", "plain-rag", "graph-rag"]
NO_NOTES_ANSWER = "I don't know. My memory holds no notes about that."

# Used when neither the environment nor .env sets them: a local Ollama, which anyone can run.
DEFAULTS = {
    "MODEL_URL": "http://localhost:11434/v1/chat/completions",
    "MODEL_NAME": "llama3.2",
    "MODEL_API_KEY": "",
    "MODEL_TIMEOUT": "60",
    "MODEL_MAX_TOKENS": "400",
    "MODEL_NO_THINKING": "",
}


# ---- settings ---------------------------------------------------------------------------------------

def load_env(path=HERE / ".env"):
    """Load KEY=value lines from .env into the environment (python-dotenv if installed, else a small reader)."""
    try:
        from dotenv import load_dotenv
        load_dotenv(path)
        return
    except ImportError:
        pass
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)       # a variable already set in the shell wins, like python-dotenv


def setting(name):
    """Return one setting from the environment, or its default."""
    return os.environ.get(name) or DEFAULTS.get(name, "")


load_env()                                      # before the lanes are imported: embed.py reads EMBED_URL at import
sys.path.insert(0, str(HERE / "runner"))
sys.path.insert(0, str(HERE))                   # so the node-memory lane can `import memory`
from lanes import LANES                         # noqa: E402


# ---- the memory -------------------------------------------------------------------------------------

def read_build(folder):
    """Return the log entries and the timeline of a data folder (only start and days are used)."""
    folder = Path(folder).resolve()
    if "heldout" in folder.parts:
        raise SystemExit("The heldout data is for the final marking run only (runner/run.py --final), not for the app.")
    with open(folder / "log.jsonl") as f:
        log = [json.loads(line) for line in f]
    with open(folder / "timeline.json") as f:
        timeline = json.load(f)
    return log, timeline


def day_date(timeline, day):
    """Return the calendar date (YYYY-MM-DD) of a day number of the log."""
    return (date.fromisoformat(timeline["start"]) + timedelta(days=day - 1)).isoformat()


def replay(lane_name, upto_day, folder=DEFAULT_DATA):
    """Build a lane and feed it the log up to the given day, the way runner/run.py does; return the memory."""
    log, timeline = read_build(folder)
    upto_day = max(1, min(int(upto_day), timeline["days"]))
    lane = LANES[lane_name]()
    by_day, kinds = {}, {}
    for entry in log:
        by_day.setdefault(entry["day"], []).append(entry)
        kinds[f"{entry['day']:03d}.{entry['n']}"] = entry["kind"]      # ask | tell | chatter, to label a fetched note
    for day in range(1, upto_day + 1):
        for entry in by_day.get(day, []):
            note_id = f"{entry['day']:03d}.{entry['n']}"
            if entry["kind"] == "ask":
                lane.ask(note_id, entry["ts"], entry["text"])
            else:
                lane.tell(note_id, entry["ts"], entry["kind"], entry["text"])
        lane.night(day_date(timeline, day))
    return {"lane": lane, "name": lane_name, "day": upto_day, "today": day_date(timeline, upto_day),
            "timeline": timeline, "kinds": kinds}


def note_date(memory, note_id):
    """Return the date a note was written, from its id ("060.2" is day 60), or "" when the id has no day."""
    try:
        return day_date(memory["timeline"], int(str(note_id).split(".")[0]))
    except (ValueError, TypeError):
        return ""


def note_label(memory, note_id):
    """Say what a fetched note is, for the model: a question of Tom's, an earlier reply, or something he said."""
    note_id = str(note_id)
    if note_id.endswith("r"):
        return "earlier reply"
    return "question from Tom" if memory.get("kinds", {}).get(note_id) == "ask" else "Tom said"


def shown_notes(memory, outcome):
    """Turn what a lane handed over into the notes the screen shows and the model receives."""
    notes, seen = [], set()
    for n in outcome.get("notes") or []:
        if n.get("id") in seen:          # a lane may reach the same note by two paths: show and send it once
            continue
        seen.add(n.get("id"))
        if note_label(memory, n.get("id")) == "question from Tom":
            continue                     # a question of Tom's is not an answer: it is neither shown nor sent to the model
        notes.append({"id": n.get("id"), "date": note_date(memory, n.get("id")), "text": n.get("text", ""),
                      "score": n.get("score"), "label": note_label(memory, n.get("id"))})
    return notes


def fetch(memory, question):
    """Ask the lane for the notes that match the question; nothing in the memory changes."""
    return shown_notes(memory, memory["lane"].probe(question))


# ---- the walk (node-memory lane, web page only) -----------------------------------------------------
# The page can draw how the node memory reached its notes. memory.py is not changed for this: for the length
# of one probe, Link.get_connected_node is wrapped so that every link the hop loop travels is written down
# (from note, to note, link weight) in the order it happened, and then it is put back.

WALK_LINKS_DRAWN = 40                   # the page draws at most this many links and says "and N more"


def fetch_with_walk(memory, question):
    """Fetch like fetch() and also record the links the node memory travelled; return (notes, walk or None)."""
    import memory as memory_module      # the same module the node-memory lane uses
    calls = []
    original = memory_module.Link.get_connected_node

    def recording(link, node):
        other = original(link, node)
        try:
            calls.append((node, other, float(link.weight)))
        except Exception:
            calls.append(None)          # never disturb the walk itself; build_walk gives up on a None
        return other

    memory_module.Link.get_connected_node = recording
    try:
        outcome = memory["lane"].probe(question)
    finally:
        memory_module.Link.get_connected_node = original
    notes = shown_notes(memory, outcome)
    try:
        walk = build_walk(memory, calls, outcome, notes)
    except Exception:                   # the drawing is an extra: without it the page shows the plain answer
        walk = None
    return notes, walk


def build_walk(memory, calls, outcome, notes):
    """Describe one recorded walk for the page: starting notes, each travelled link in order, what was kept.

    What the hop loop in memory.py does, and how it is read back here from the outside:
      - a note the lane returned that was never the far end of a hop is a STARTING note (found by words);
      - a far end of type "ask" is one of Tom's questions: it is queued and walked THROUGH, never kept;
      - any other far end is kept when (its closeness to the question) x (link weight) x (the weight of the
        link that led into the question it was reached through, if any) is above c_mean. The lane returns a
        note once for every hop that passed, so when a note was reached several times the hops with the
        largest weights are the ones that passed.
    """
    lane = memory["lane"]
    if any(call is None for call in calls):
        raise ValueError("a link could not be recorded")
    name = lambda node: str(lane.note_dict[node])
    returned, returned_text, times = [], {}, {}
    for n in outcome.get("notes") or []:
        note_id = str(n.get("id"))
        times[note_id] = times.get(note_id, 0) + 1
        if note_id not in returned_text:
            returned.append(note_id)
            returned_text[note_id] = n.get("text", "")

    text, is_ask = dict(returned_text), {}
    for a, b, _ in calls:
        for node in (a, b):
            text[name(node)] = node.original
            is_ask[name(node)] = node.type == "ask"
    walked_from = {name(a) for a, _, _ in calls}
    hopped = {name(b) for _, b, _ in calls if b.type != "ask" and name(b) not in walked_from}
    starts = [note_id for note_id in returned if note_id not in hopped]
    for note_id in walked_from:         # only starting notes and queued questions are ever walked from
        if note_id not in starts and not is_ask[note_id]:
            raise ValueError("the recorded walk does not match the notes returned")

    steps, led_in, reached = [], {}, {}
    for a, b, weight in calls:
        origin, far = name(a), name(b)
        step = {"from": origin, "to": far, "w": round(weight, 3), "strength": weight * led_in.get(origin, 1.0)}
        if b.type == "ask":
            led_in[far] = weight        # his question_link: the weight of the link that led into this question
            step["result"] = "already" if far in starts else "through"
        elif far in starts:
            step["result"] = "already"
        else:
            reached.setdefault(far, []).append(len(steps))
        steps.append(step)
    for far, positions in reached.items():
        passed = set(sorted(positions, key=lambda i: -steps[i]["strength"])[:times.get(far, 0)])
        for i in positions:
            steps[i]["result"] = "kept" if i in passed else "rejected"

    sent = {str(note["id"]): number for number, note in enumerate(notes, 1)}
    kind = {}
    for note_id in starts:
        kind[note_id] = "start"
    for step in steps:
        if step["to"] not in kind:
            kind[step["to"]] = "through" if step["result"] == "through" else \
                               ("kept" if times.get(step["to"], 0) else "rejected")

    # The links the page draws (at most WALK_LINKS_DRAWN, in the order they were travelled). First the ones the
    # result needs: the hop that kept each note, and the hops into the questions it was reached through. Then
    # the first hop to some rejected notes, then whatever else fits.
    first_into, chosen = {}, set()
    for i, step in enumerate(steps):
        if step["result"] in ("kept", "through", "rejected"):
            first_into.setdefault((step["to"], step["result"]), i)

    def with_way_in(i):
        """The step and the earlier hops that lead from a starting note to where it leaves from."""
        chain, origin = {i}, steps[i]["from"]
        while origin not in starts:
            j = first_into[(origin, "through")]
            if j in chain:
                break
            chain.add(j)
            origin = steps[j]["from"]
        return chain

    for wanted, some in (("kept", len(steps)), ("rejected", 10)):
        for (far, result), i in sorted(first_into.items(), key=lambda item: item[1]):
            if result == wanted and some > 0 and len(chosen | with_way_in(i)) <= WALK_LINKS_DRAWN:
                chosen |= with_way_in(i)
                some -= 1
    drawn, on_page = [], set(starts)
    for i, step in enumerate(steps):
        if step["from"] not in on_page:
            continue
        if i not in chosen:
            if len(chosen) >= WALK_LINKS_DRAWN:
                continue
            chosen.add(i)
        on_page.add(step["to"])
        drawn.append({"from": step["from"], "to": step["to"], "w": step["w"], "result": step["result"]})
    nodes = {note_id: {"text": text.get(note_id, ""), "date": note_date(memory, note_id), "kind": kind[note_id],
                       "ask": bool(is_ask.get(note_id, note_label(memory, note_id) == "question from Tom")),
                       "sent": sent.get(note_id, 0)}
             for note_id in kind if note_id in on_page}
    return {"threshold": round(float(lane.memory.c_mean), 3), "starts": starts, "nodes": nodes, "steps": drawn,
            "links": len(steps), "more": len(steps) - len(drawn),
            "kept": sum(1 for k in kind.values() if k == "kept"),
            "rejected": sum(1 for k in kind.values() if k == "rejected"),
            "through": sum(1 for k in kind.values() if k == "through")}


# ---- what a fetch cost, and the textbook lanes' search (web page only) -------------------------------

def timed_probe(memory, question):
    """Probe the lane and write down what it cost, the way runner/run.py's timed() does: the lane's own
    milliseconds (time spent waiting on the embedding server right now taken out) and the embedding
    milliseconds as first measured (the cache remembers them). Kept in memory["cost"]; returns the outcome."""
    try:
        import embed
        embed.take_ms()
    except Exception:
        embed = None
    start = time.perf_counter()
    outcome = memory["lane"].probe(question)
    wall = (time.perf_counter() - start) * 1000
    if embed is not None:
        try:
            embed_ms, live_ms = embed.take_ms()
            memory["cost"] = {"lane_ms": round(max(0.0, wall - live_ms), 2), "embed_ms": round(embed_ms, 2)}
        except Exception:
            pass
    return outcome


FIELD_EDGES_DRAWN = 40                  # the page draws at most this many seed-to-neighbour links


def build_field(memory, question, outcome, notes):
    """Describe a textbook lane's search for the page. The lane is not changed: the similarity of the question
    to every stored note is recomputed here from the lane's own stored vectors (scores_for), and for graph-rag
    the entity neighbours of its seeds are recomputed with the lane's own tables and weights."""
    lane = memory["lane"]
    scores = lane.scores_for(question)
    order = [int(i) for i in (-scores).argsort()]
    where = {str(note["id"]): i for i, note in enumerate(lane.notes)}
    sent = {str(note["id"]): number for number, note in enumerate(notes, 1)}
    kept = {}
    for n in outcome.get("notes") or []:
        if str(n.get("id")) in where:
            kept[where[str(n.get("id"))]] = sent.get(str(n.get("id")), 0)     # 0: picked by the lane, left out by the app
    field = {"scores": [round(float(x), 3) for x in scores], "bar": lane.min_score, "k": lane.k,
             "top": order[:lane.k], "kept": kept}
    if hasattr(lane, "entities_of"):                                           # graph-rag
        from lanes.graph_rag import NEIGHBOUR_DISCOUNT
        seeds = [i for i in order[:lane.seeds] if scores[i] >= lane.min_score]
        edges, neighbours = [], set()
        for seed in seeds:
            weight = {entity: lane._weight(entity) for entity in sorted(lane.entities_of[seed])}
            total = sum(weight.values())
            if total == 0:
                continue
            shared = {}
            for entity, w in weight.items():
                if w == 0:
                    continue
                for other in lane.notes_with[entity]:
                    if other != seed:
                        shared[other] = shared.get(other, 0.0) + w
            for other, w in shared.items():
                if other not in seeds:
                    neighbours.add(other)
                edges.append([seed, int(other), round(float(scores[seed]) * NEIGHBOUR_DISCOUNT * w / total, 3)])
        edges.sort(key=lambda edge: (-edge[2], edge[0], edge[1]))
        must = [edge for edge in edges if edge[1] in kept]                     # the links to what was handed over come first
        rest = [edge for edge in edges if edge[1] not in kept]
        field.update({"top": order[:lane.seeds], "seeds": seeds, "seed_count": lane.seeds,
                      "edges": (must + rest)[:FIELD_EDGES_DRAWN], "neighbours": len(neighbours)})
    return field


# ---- the model --------------------------------------------------------------------------------------

class ModelError(Exception):
    """The model could not give an answer; the message says why in plain words."""


def model_message(question, notes, today):
    """Write the user message for the model: today's date, the fetched notes (with dates), the question."""
    lines = [f"Today is {today}.", "", "Notes from memory (best match first):"]
    for number, note in enumerate(notes, 1):
        when = f"{note['date']}: " if note["date"] else ""
        lines.append(f"[{number}] ({note.get('label', 'Tom said')}) {when}{note['text']}")
    lines += ["", f"Question: {question}"]
    return "\n".join(lines)


def call_model(system_prompt, user_message):
    """Send one chat to the OpenAI-style /v1/chat/completions endpoint and return the reply text, or raise ModelError."""
    url, name, key = setting("MODEL_URL"), setting("MODEL_NAME"), setting("MODEL_API_KEY")
    try:
        timeout = float(setting("MODEL_TIMEOUT"))
        max_tokens = int(setting("MODEL_MAX_TOKENS"))
    except ValueError:
        raise ModelError("MODEL_TIMEOUT and MODEL_MAX_TOKENS in .env must be numbers.")
    body = {"model": name, "temperature": 0.2, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system_prompt},
                         {"role": "user", "content": user_message}]}
    if setting("MODEL_NO_THINKING"):            # llama.cpp only: skip the hidden "thinking" of reasoning models
        body["chat_template_kwargs"] = {"enable_thinking": False}
    headers = {"Content-Type": "application/json", "User-Agent": "nova-memory-lab/1.0"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            raw = reply.read()
    except urllib.error.HTTPError as problem:
        if problem.code in (401, 403):
            raise ModelError(f"The model service refused the key (HTTP {problem.code}). Check MODEL_API_KEY in .env.")
        if problem.code == 404:
            raise ModelError(f"Not found (HTTP 404): check MODEL_URL ({url}) and MODEL_NAME ({name}) in .env.")
        if problem.code == 429:
            raise ModelError("The model service says too many requests (HTTP 429). Wait a minute and ask again.")
        raise ModelError(f"The model service answered with an error (HTTP {problem.code}).")
    except TimeoutError:
        raise ModelError(f"The model did not answer within {timeout:.0f} seconds (MODEL_TIMEOUT). Try again.")
    except urllib.error.URLError as problem:
        if isinstance(problem.reason, TimeoutError):
            raise ModelError(f"The model did not answer within {timeout:.0f} seconds (MODEL_TIMEOUT). Try again.")
        raise ModelError(f"The model service is not reachable at {url} ({problem.reason}). Is it running? Check MODEL_URL.")
    except (OSError, http.client.HTTPException) as problem:
        raise ModelError(f"The connection to the model service broke ({problem}). Try again.")
    except ValueError:
        raise ModelError(f"MODEL_URL is not a valid address: {url!r}")
    try:
        message = json.loads(raw)["choices"][0]["message"]
        text = (message.get("content") or "").strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ModelError("The model service sent back something that is not a chat reply. Check MODEL_URL.")
    if not text:
        if message.get("reasoning_content"):
            raise ModelError("The model spent its whole reply thinking. Raise MODEL_MAX_TOKENS or set MODEL_NO_THINKING=1.")
        raise ModelError("The model sent back an empty reply. Ask again, or try another model.")
    return text


# ---- one question, start to end ---------------------------------------------------------------------

def answer(memory, question, with_walk=False):
    """Fetch notes for the question and have the model answer from them; return everything the screen shows.
    with_walk (the web page, node-memory lane): also record the walk through the links, as result["walk"]."""
    result = {"question": question, "lane": memory["name"], "day": memory["day"], "today": memory["today"],
              "notes": [], "answer": "", "error": "", "model_called": False, "seconds": 0.0}
    start = time.perf_counter()
    try:
        walk = field = None
        memory.pop("cost", None)
        if with_walk and memory["name"] == "node-memory":
            try:
                timed_probe(memory, question)   # the time shown: one plain probe (a probe changes nothing), nothing recorded
                result["notes"], walk = fetch_with_walk(memory, question)
            except Exception:               # recording failed: fetch the plain way, as if it had not been asked for
                result["notes"] = fetch(memory, question)
        elif with_walk:
            outcome = timed_probe(memory, question)
            result["notes"] = shown_notes(memory, outcome)
            try:
                field = build_field(memory, question, outcome, result["notes"])
            except Exception:               # the drawing is an extra: without it the page shows the plain answer
                field = None
        else:
            result["notes"] = fetch(memory, question)
        if walk:
            result["walk"] = walk
        if field:
            result["field"] = field
    except Exception as problem:            # a lane is research code: any failure becomes one clear message
        result["error"] = f"The memory lane could not search ({type(problem).__name__}: {problem})."
        return result
    if not result["notes"]:
        result["answer"] = NO_NOTES_ANSWER
    else:
        result["model_called"] = True
        model_start = time.perf_counter()
        try:
            result["answer"] = call_model(SYSTEM_PROMPT, model_message(question, result["notes"], memory["today"]))
        except ModelError as problem:
            result["error"] = str(problem)
        result["model_seconds"] = round(time.perf_counter() - model_start, 3)
    result["seconds"] = round(time.perf_counter() - start, 2)
    if with_walk and memory.get("cost"):    # the page's race: real numbers of this very question
        try:
            from common import count_tokens
            cost = dict(memory["cost"])
            cost["tokens"] = count_tokens(" ".join(n["text"] for n in result["notes"])) if result["notes"] else 0
            cost["model_s"] = result.get("model_seconds", 0.0)
            result["cost"] = cost
        except Exception:
            pass
    return result


def load_memory(lane_name, day, folder):
    """Replay the log into a lane and report how long it took; return (memory, error text)."""
    start = time.perf_counter()
    try:
        memory = replay(lane_name, day, folder)
    except SystemExit:
        raise
    except Exception as problem:
        return None, f"The {lane_name} lane could not load the log ({type(problem).__name__}: {problem})."
    memory["load_seconds"] = round(time.perf_counter() - start, 1)
    return memory, ""


# ---- terminal ---------------------------------------------------------------------------------------

def show(result):
    """Print one answer and the notes it used, readable in a terminal."""
    print()
    if result["error"]:
        print(f"  ! {result['error']}")
    if result["answer"]:
        print(f"  Answer: {result['answer']}")
    if result["notes"]:
        label = "Notes the memory fetched" if result["error"] else "Notes used"
        print(f"\n  {label} ({len(result['notes'])}, from the {result['lane']} lane):")
        for number, note in enumerate(result["notes"], 1):
            score = f"score {note['score']:.2f}  " if isinstance(note["score"], (int, float)) else ""
            print(f"   [{number}] {note['date']}  {score}{note['text']}")
    elif not result["error"]:
        print(f"  (the {result['lane']} lane fetched no notes, so the model was not asked)")
    if result["model_called"] and not result["error"]:
        print(f"\n  ({setting('MODEL_NAME')}, {result['seconds']} s)")
    print()


def terminal(lane_name, day, folder):
    """Run the question loop in the terminal: /lane NAME and /day N reload the memory, /quit leaves."""
    memory, error = load_memory(lane_name, day, folder)
    print("N.O.V.A. assistant. Ask about Tom's PC build. Commands: /lane NAME, /day N, /quit")
    print(f"Lanes: {', '.join(LANE_CHOICES)}.  Model: {setting('MODEL_NAME')} at {setting('MODEL_URL')}")
    while True:
        if memory:
            print(f"[{memory['name']}, memory up to day {memory['day']} = {memory['today']}]")
        else:
            print(f"  ! {error}\n  Pick another lane with /lane NAME.")
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not text:
            continue
        if text in ("/quit", "/exit", "quit", "exit"):
            return
        if text.startswith("/lane") or text.startswith("/day"):
            word, _, value = text.partition(" ")
            value = value.strip()
            if word == "/lane" and value in LANE_CHOICES:
                lane_name = value
            elif word == "/day" and value.isdigit():
                day = int(value)
            else:
                print(f"  Use /lane {'|'.join(LANE_CHOICES)}  or  /day 1-100")
                continue
            memory, error = load_memory(lane_name, day, folder)
            continue
        if not memory:
            continue
        show(answer(memory, text))


# ---- web page ---------------------------------------------------------------------------------------

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>N.O.V.A. memory</title>
<style>
 :root{--paper:#f7f1e6;--card:#fffaf1;--ink:#2d2924;--soft:#6d6356;--line:#e2d4bb;
  --tea:#8a5a2b;--tea2:#b5834f;--matcha:#5c7c3a;--amber:#d9822b;--rose:#b0493b;
  --sans:"Adwaita Sans","Inter","Noto Sans","Liberation Sans",system-ui,sans-serif;
  --serif:"C059","Century Schoolbook","Georgia",serif}
 *{box-sizing:border-box}
 html,body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--sans);font-size:22px;line-height:1.4}
 body::after{content:"";position:fixed;left:0;right:0;bottom:0;height:10px;z-index:3;
  background:linear-gradient(90deg,var(--tea) 0 25%,var(--tea2) 25% 50%,var(--matcha) 50% 75%,var(--amber) 75% 100%)}
 .top{display:flex;align-items:flex-end;gap:44px;padding:16px 48px 12px;background:var(--card);border-bottom:2px solid var(--line)}
 .kicker{font-size:16px;letter-spacing:.12em;text-transform:uppercase;color:var(--tea);font-weight:600}
 .brand h1{font-family:var(--serif);font-size:54px;line-height:1;margin:2px 0 0;letter-spacing:.02em;white-space:nowrap}
 .brand h1 small{font-family:var(--sans);font-size:24px;font-weight:600;color:var(--soft);letter-spacing:0;margin-left:10px}
 .letters{flex:1;display:flex;gap:16px}
 .letters div{flex:1;border-top:8px solid var(--line);padding:6px 12px 4px;border-radius:0 0 14px 14px;opacity:.5;
  transition:opacity .25s ease-out,background .25s ease-out,transform .25s ease-out,border-color .25s ease-out}
 .letters div:nth-child(1){--c:var(--tea)} .letters div:nth-child(2){--c:var(--tea2)}
 .letters div:nth-child(3){--c:var(--matcha)} .letters div:nth-child(4){--c:var(--amber)}
 .letters b{font-family:var(--serif);font-size:44px;line-height:1;color:var(--c)}
 .letters span{font-size:24px;font-weight:700;margin-left:8px}
 .letters em{display:block;font-style:normal;font-size:17px;color:var(--soft);line-height:1.25}
 .letters div.done{opacity:1;border-color:var(--c)}
 .letters div.on{opacity:1;border-color:var(--c);background:#fbefe0;transform:translateY(-3px);box-shadow:0 6px 18px #8a5a2b22}
 main{padding:16px 48px 46px}
 form{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
 input,select,button{font:inherit;font-size:22px;padding:10px 14px;border-radius:14px;border:2px solid var(--line);
  background:var(--card);color:var(--ink)}
 input:focus,select:focus{outline:none;border-color:var(--tea2)}
 #q{flex:1;min-width:420px;font-size:28px;padding:10px 18px}
 #day{width:92px}
 button{background:var(--tea);border-color:var(--tea);color:#fffaf1;font-weight:700;cursor:pointer}
 button.alt{background:var(--card);color:var(--tea)}
 button.ghost{background:none;border-color:var(--line);color:var(--soft);font-size:17px;font-weight:600;padding:4px 12px}
 button:hover{filter:brightness(1.06)}
 .opts{display:flex;gap:10px;align-items:center;margin:8px 0 0;font-size:18px;color:var(--soft);flex-wrap:wrap}
 .opts label{margin-right:8px} .opts select,.opts input{font-size:18px;padding:5px 10px}
 .chip{border:2px solid var(--line);background:var(--card);color:var(--soft);border-radius:999px;padding:3px 14px;
  font-size:17px;font-weight:600;cursor:pointer}
 .chip:hover{border-color:var(--tea2);color:var(--tea)}
 #walkbox input{width:20px;height:20px;vertical-align:-3px;padding:0}
 .grid{display:flex;gap:18px;margin-top:14px;align-items:flex-start}
 .panel{flex:1;min-width:0;background:var(--card);border:2px solid var(--line);border-radius:22px;padding:14px 22px 18px}
 .panel h2{font-size:17px;letter-spacing:.12em;text-transform:uppercase;color:var(--tea);font-weight:700;margin:0 0 8px}
 .panel h2{display:flex;align-items:baseline;gap:10px} .panel h2 .clock{margin-left:auto;letter-spacing:0;text-transform:none;color:var(--ink)}
 .panel h2 small{letter-spacing:0;text-transform:none;font-weight:500;color:var(--soft);font-size:17px;margin-left:10px}
 .stagebox canvas{display:block;border-radius:16px;background:#fbf5e9;border:2px solid var(--line)}
 .cap{font-size:25px;line-height:1.3;min-height:66px;margin:10px 2px 4px;color:var(--ink)}
 .race .cap{font-size:20px;min-height:78px}
 .legend{font-size:17px;color:var(--soft);display:flex;flex-wrap:wrap;gap:4px 20px;align-items:center}
 .legend i{display:inline-block;width:15px;height:15px;border-radius:50%;margin-right:7px;vertical-align:-2px}
 .legend i.ring{border:3px solid var(--tea2);background:none} .legend .grow{flex:1}
 .track{display:flex;gap:14px;align-items:center;margin:0 0 8px}
 .segs{flex:1;display:flex;gap:4px;min-width:0}
 .seg{position:relative;background:#f0e6d2;border-radius:9px;overflow:hidden;min-width:0;font-size:17px;font-weight:700;white-space:nowrap}
 .seg i{position:absolute;left:0;top:0;bottom:0;width:0;background:var(--tea2);opacity:.5}
 .seg.s i{background:var(--matcha)} .seg.m i{background:var(--amber)}
 .seg span{position:relative;display:block;padding:5px 10px;overflow:hidden;text-overflow:ellipsis}
 .seg{min-width:max-content}
 .seg.none{flex:0 0 auto;background:none;border:2px dashed var(--matcha);color:var(--matcha)}
 .seg.none span{padding:3px 10px}
 .clock{font-family:var(--serif);font-size:32px;font-weight:700;line-height:1;min-width:120px;text-align:right;white-space:nowrap}
 .race .legend{display:none}
 .nums{display:flex;gap:10px;margin:4px 0 10px}
 .nums div{flex:1;background:#f6eedf;border-radius:14px;padding:8px 12px;min-width:0}
 .nums b{display:block;font-family:var(--serif);font-size:38px;line-height:1.05;white-space:nowrap}
 .nums em{display:block;font-style:normal;font-size:16px;color:var(--soft)}
 .race .nums b{font-size:29px} .race .nums div{padding:8px 10px}
 .nums div.good b,.nums div.good em{color:var(--matcha)} .nums div.good em{font-weight:700} .nums div.bad b{color:var(--rose)}
 .first{display:inline-block;background:var(--matcha);color:#fffaf1;border-radius:999px;padding:2px 12px;font-size:16px;
  font-weight:700;letter-spacing:.06em;text-transform:uppercase;margin-bottom:8px}
 #claims{margin:12px 4px 0;font-size:22px;line-height:1.3;border-left:10px solid var(--matcha);padding:4px 0 4px 18px;
  transition:opacity .4s ease-out} #claims.wait{opacity:0} #claims:empty{display:none}
 #claims small{display:block;font-size:16px;color:var(--soft)}
 .hint{border:3px dashed var(--line);border-radius:16px;padding:26px 30px;color:var(--soft);font-size:24px;text-align:center}
 .result{margin-top:12px;transition:opacity .35s ease-out,transform .35s ease-out}
 .result.wait{opacity:0;transform:translateY(8px)}
 .ans{font-family:var(--serif);font-size:40px;line-height:1.2;border-left:10px solid var(--matcha);padding:4px 0 4px 22px;margin:6px 0 8px}
 .ans.idk{border:3px dashed var(--amber);background:#fff3e2;border-radius:18px;padding:12px 22px}
 .ans.err{border-color:var(--rose);color:var(--rose);font-family:var(--sans);font-size:26px}
 .race .ans{font-size:28px;border-left-width:8px;padding-left:16px} .race .ans.idk{padding:10px 16px}
 .muted{color:var(--soft);font-size:19px}
 .count{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}
 .count span{border-radius:999px;padding:3px 12px;font-size:18px;font-weight:700;background:#f0e6d2;color:var(--tea)}
 .count span.yes{background:#f6d9d4;color:var(--rose)} .count span.no{background:#e3ecd6;color:var(--matcha)}
 .note{font-size:19px;border-left:6px solid var(--tea2);border-radius:0 12px 12px 0;padding:6px 14px;margin:6px 0;background:#f6eedf}
 details summary{cursor:pointer;margin:8px 0}
 @media (prefers-reduced-motion: reduce){.letters div,.result{transition:none}}
</style></head><body>
<div class="top">
 <div class="brand"><div class="kicker">Tom's PC build, 100 days of notes</div><h1>N.O.V.A. <small>memory</small></h1></div>
 <div class="letters" id="letters">
  <div><b>N</b><span>Note</span><em>keep what Tom says, as he says it</em></div>
  <div><b>O</b><span>Organise</span><em>find where to start, by his words</em></div>
  <div><b>V</b><span>Visit</span><em>walk the links between notes</em></div>
  <div><b>A</b><span>Admit</span><em>answer from the notes, or say "I don't know"</em></div>
 </div>
</div>
<main>
<form id="f">
 <input type="text" id="q" placeholder="How much is the 4070 Super GPU?" autofocus aria-label="Your question">
 <button type="submit">Ask</button> <button type="button" class="alt" id="all">Ask all three lanes</button>
</form>
<div class="opts">
 <label>Lane <select id="lane">LANE_OPTIONS</select></label>
 <label>Memory up to day <input type="number" id="day" min="1" max="100" value="DAY"></label>
 <label id="walkbox"><input type="checkbox" id="walk" checked> Show how it fetches</label>
 <span class="grow" style="flex:1"></span>
 <span class="chip">Where did I order the Corsair Vengeance RAM from?</span>
 <span class="chip">How much was the AMD GPU?</span>
 <span class="chip">How much is the 4070 Super GPU?</span>
</div>
<div class="grid" id="out">
 <div class="panel"><h2>The stage</h2><div class="hint">Ask a question. This stage shows what the memory really does to fetch its notes;
 the answer is written from those notes only.</div></div>
</div>
<div id="claims"></div>
</main>
<script>
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const fmt = ms => ms < 1000 ? `${ms < 10 ? ms.toFixed(1) : Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`;
const realMs = r => { const c = r.cost || {}; return (c.embed_ms || 0) + (c.lane_ms || 0) + (r.model_called ? (c.model_s || 0) * 1000 : 0); };
const many = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const C = {paper:"#fbf5e9", ink:"#2d2924", soft:"#6d6356", line:"#e2d4bb", tea:"#8a5a2b", tea2:"#b5834f",
           matcha:"#5c7c3a", amber:"#d9822b", rose:"#b0493b", dim:"#cfc3ab"};
let stepNow = -1;
function setStep(k){                                               // the four letters: earlier ones stay lit, the current one stands out
  if (k === stepNow) return;
  stepNow = k;
  document.querySelectorAll("#letters div").forEach((d, i) => { d.className = i + 1 < k ? "done" : i + 1 === k ? "on" : ""; });
}
function resultHtml(r, opts){
  let h = "";
  if (r.error) h += `<div class="ans err">${esc(r.error)}</div>`;
  if (r.answer) h += `<div class="ans ${r.model_called ? "" : "idk"}">${esc(r.answer)}</div>`;
  if (r.model_called && !r.error && !opts.race) h += `<div class="muted">written by the model in ${r.seconds} s, from ${many(r.notes.length, "note")}</div>`;
  if (opts.race && r.cost){                                        // the race ends in each lane's own real numbers
    h = `<div class="nums"><div class="${opts.first ? "good" : ""}"><b>${fmt(realMs(r))}</b><em>${opts.first ? "finished first" : "time to answer"}</em></div>`
      + `<div><b>${r.cost.tokens}</b><em>tokens to the model, ${many(r.notes.length, "note")}</em></div>`
      + `<div class="${r.model_called ? "bad" : "good"}"><b>${r.model_called ? (r.error ? "no reply" : "called") : "not called"}</b><em>the model</em></div></div>` + h;
  }
  if (r.notes.length){
    const one = (n, i) => {
      const s = typeof n.score === "number" ? ` &middot; score ${n.score.toFixed(2)}` : "";
      return `<div class="note"><span class="muted">${i + 1} &middot; ${esc(n.date)}${s}</span><br>${esc(n.text)}</div>`;
    };
    const SHOWN = opts.race ? 0 : 3;                               // the first few in view, the rest one click away (a race: all folded)
    if (SHOWN) h += `<div class="muted">Notes the memory fetched (${r.notes.length}):</div>`;
    h += r.notes.slice(0, SHOWN).map(one).join("");
    if (r.notes.length > SHOWN) h += `<details><summary class="muted">${SHOWN ? `and ${r.notes.length - SHOWN} more` : `the ${many(r.notes.length, "note")} it fetched`}</summary>`
      + r.notes.slice(SHOWN).map((n, i) => one(n, i + SHOWN)).join("") + `</details>`;
  } else if (!r.error && !opts.race) h += `<div class="muted">No notes matched, so the model was not asked.</div>`;
  return h;
}

// ---- the stage: one drawing area per lane, always drawn from what that lane really did ----
// If anything in a stage fails, the drawing is taken away and the plain answer is shown.
const wantWalk = () => { const b = document.getElementById("walk"); return !!(b && b.checked); };
const ease = x => x < 0.5 ? 2 * x * x : 1 - (2 - 2 * x) * (2 - 2 * x) / 2;
const pop = age => { const p = Math.min(1, Math.max(0, age / 300)) - 1; return 1 + 2.7 * p * p * p + 1.7 * p * p; };
function makeStage(stage, res, r, opts, legend){
  const c = r.cost || null, called = !!r.model_called;
  const real = c ? [c.embed_ms || 0, c.lane_ms || 0, called ? (c.model_s || 0) * 1000 : 0] : [0, 0, 0];
  const seg = (cls, text) => `<div class="seg ${cls}"><i></i><span>${text}</span></div>`;
  const track = !c ? "" : `<div class="track"><div class="segs">`
    + (real[0] > 0 ? seg("e", `${opts.race ? "embed" : "embed the question"} ${fmt(real[0])}`) : seg("none", opts.race ? "no embedding" : "no embedding call"))
    + seg("s", `search ${fmt(real[1])}`)
    + (called ? seg("m", `${opts.race ? "model" : "model writes"} ${fmt(real[2])}`) : seg("none", opts.race ? "no model call" : "model not called"))
    + `</div><div class="clock">0 ms</div></div>`;
  stage.innerHTML = track + `<canvas></canvas><div class="cap"></div><div class="legend">${legend}<span class="grow"></span>`
    + `<span class="more"></span><button type="button" class="ghost">Replay</button></div>`;
  const cv = stage.querySelector("canvas");
  const W = Math.max(300, Math.floor(stage.clientWidth)), H = opts.race ? 220 : 380, dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px";
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  const clock = stage.querySelector(".clock"), head = stage.parentNode ? stage.parentNode.querySelector("h2") : null;
  if (opts.race && clock && head) head.appendChild(clock);         // in a race the clock sits beside the lane's name
  const S = {g, W, H, cap: stage.querySelector(".cap"), more: stage.querySelector(".more"), raf: 0, safety: 0, dead: false};
  let told = false;
  S.reveal = () => { res.classList.remove("wait"); if (!told){ told = true; if (opts.done) opts.done(); } };
  S.fail = () => { S.dead = true; cancelAnimationFrame(S.raf); clearTimeout(S.safety); stage.innerHTML = ""; S.reveal(); };
  S.step = k => { if (opts.strip) setStep(k); };
  // nativeTotal: how long the drawing takes at its own pace; nativeEmbed: the part of it that is the embedding call.
  S.run = (nativeTotal, render, nativeEmbed) => {
    nativeEmbed = nativeEmbed || 0;
    // The three phases on the clock: embed, search, model. Alone, the drawing keeps its own pace. In a race the
    // whole length grows with the lane's REAL time (square root, so short ones can still be seen: the order of
    // finishing is the real order), and each phase gets a share by its real time, with a floor to stay visible.
    let lens = [real[0] > 0 ? nativeEmbed : 0, nativeTotal - (real[0] > 0 ? nativeEmbed : 0), called && c ? 900 : 0];
    const sum = real[0] + real[1] + real[2];
    if (opts.race && c && opts.maxMs > 0 && sum > 0){
      const whole = 2200 + 3800 * Math.sqrt(sum / opts.maxMs);
      const w = [real[0] > 0 ? 0.15 + real[0] / sum : 0, 0.3 + real[1] / sum, called ? 0.15 + real[2] / sum : 0];
      const all = w[0] + w[1] + w[2];
      lens = w.map(x => whole * x / all);
    }
    const fetchLen = lens[0] + lens[1], total = fetchLen + lens[2];
    const fills = [...stage.querySelectorAll(".seg")].map(el => el.classList.contains("none") ? null : el.querySelector("i"));
    stage.querySelectorAll(".seg").forEach((el, i) => {            // a bar's width: its share of the real time, with a floor to stay readable
      if (!el.classList.contains("none")) el.style.flex = `${0.2 + (sum > 0 ? real[i] / sum : 0)} 1 0`;
    });
    const stageTime = t => {
      if (!nativeEmbed || !lens[0]) return (real[0] > 0 ? 0 : nativeEmbed) + Math.min(1, t / fetchLen) * (nativeTotal - (real[0] > 0 ? 0 : nativeEmbed));
      return t < lens[0] ? t / lens[0] * nativeEmbed : nativeEmbed + Math.min(1, (t - lens[0]) / lens[1]) * (nativeTotal - nativeEmbed);
    };
    let last = null;
    const show = t => {
      let text = render(stageTime(t)), spent = 0, from = 0;
      for (let i = 0; i < 3; i++){                                   // the track fills, the clock counts the real time
        const part = lens[i] ? Math.min(1, Math.max(0, (t - from) / lens[i])) : 1;
        if (fills[i]) fills[i].style.width = (part * 100) + "%";
        spent += real[i] * part; from += lens[i];
      }
      if (clock) clock.textContent = fmt(spent);
      if (lens[2] && t >= fetchLen && t < total)
        text = `The model reads ${many(r.notes.length, "note")}, about ${c.tokens} tokens, and writes the answer: ${fmt(real[2])}.`;
      if (text !== last){ S.cap.textContent = text; last = text; }
    };
    const play = () => {
      cancelAnimationFrame(S.raf); clearTimeout(S.safety);
      const t0 = performance.now();
      S.safety = setTimeout(S.reveal, total + 1500);                 // the answer shows even if the browser stops drawing
      const frame = at => {
        if (S.dead) return;
        try {
          const t = Math.max(0, at - t0);
          show(Math.min(t, total));
          if (t >= total){ S.reveal(); return; }
          S.raf = requestAnimationFrame(frame);
        } catch (e) { S.fail(); }
      };
      S.raf = requestAnimationFrame(frame);
    };
    stage.querySelector("button").onclick = () => { try { play(); } catch (e) { S.fail(); } };
    cv.style.cursor = "pointer"; cv.title = "Click to skip to the end";
    cv.onclick = () => {                                             // skip: show the finished drawing and the answer now
      try { cancelAnimationFrame(S.raf); clearTimeout(S.safety); show(total); S.reveal(); } catch (e) { S.fail(); }
    };
    res.classList.add("wait");
    play();
  };
  return S;
}
function tools(S){                                                  // small drawing helpers shared by the stages
  const g = S.g, FONT = "bold 20px system-ui, sans-serif";
  const T = {FONT};
  T.circle = (p, rad, color, hollow, alpha) => {
    g.globalAlpha = alpha; g.beginPath(); g.arc(p.x, p.y, Math.max(0.5, rad), 0, 6.2832);
    if (hollow){ g.fillStyle = C.paper; g.fill(); g.lineWidth = 3.5; g.strokeStyle = color; g.stroke(); }
    else { g.fillStyle = color; g.fill(); }
    g.globalAlpha = 1;
  };
  T.glow = (p, rad, color) => {
    g.save(); g.shadowColor = color; g.shadowBlur = 26; g.fillStyle = color;
    g.beginPath(); g.arc(p.x, p.y, rad, 0, 6.2832); g.fill(); g.fill(); g.restore();
    g.fillStyle = "#fffaf1"; g.beginPath(); g.arc(p.x, p.y, rad * 0.45, 0, 6.2832); g.fill();
  };
  T.ring = (p, rad, color, alpha, width) => {
    g.globalAlpha = Math.max(0, alpha); g.strokeStyle = color; g.lineWidth = width || 3;
    g.beginPath(); g.arc(p.x, p.y, Math.max(0.5, rad), 0, 6.2832); g.stroke(); g.globalAlpha = 1;
  };
  T.line = (a, b, part, color, width, alpha, dash) => {
    g.globalAlpha = alpha; g.strokeStyle = color; g.lineWidth = width; g.lineCap = "round"; g.setLineDash(dash || []);
    g.beginPath(); g.moveTo(a.x, a.y); g.lineTo(a.x + (b.x - a.x) * part, a.y + (b.y - a.y) * part); g.stroke();
    g.setLineDash([]); g.globalAlpha = 1;
  };
  T.label = (text, x, y, color) => {
    g.font = FONT; g.textAlign = "center"; g.textBaseline = "middle";
    const tw = g.measureText(text).width + 14;
    x = Math.min(S.W - tw / 2 - 2, Math.max(tw / 2 + 2, x)); y = Math.min(S.H - 16, Math.max(16, y));
    g.fillStyle = "rgba(255,250,241,0.92)"; g.fillRect(x - tw / 2, y - 14, tw, 28);
    g.fillStyle = color; g.fillText(text, x, y + 1);
  };
  T.text = (text, p, color) => {
    g.font = FONT; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = color; g.fillText(text, p.x, p.y + 1);
  };
  return T;
}

// ---- node-memory: the walk (r.walk comes from build_walk() in app.py: starts found by words, each link
// travelled in order with its weight and what happened at the far end, every note on the drawing) ----
const LEGEND_WALK = `<span><i style="background:${C.amber}"></i>your question</span>
  <span><i style="background:${C.tea}"></i>found by words</span>
  <span><i style="background:${C.matcha}"></i>kept</span>
  <span><i style="background:${C.dim}"></i>not close enough</span>
  <span><i class="ring"></i>Tom's earlier question: walked through, never sent</span>`;
function startWalk(stage, res, r, opts){
  const w = r.walk, S = makeStage(stage, res, r, opts, LEGEND_WALK);
  try {
    const g = S.g, W = S.W, H = S.H, T = tools(S);
    const steps = w.steps, nodes = w.nodes, starts = w.starts.filter(id => nodes[id]), n = steps.length;
    if (w.more > 0) S.more.textContent = `Drawn: ${n} of the ${w.links} links it travelled.`;

    // where each note sits: a column per hop away from the starting notes, in the order they were reached
    const depth = {};
    starts.forEach(id => { depth[id] = 1; });
    for (const s of steps){
      if (!nodes[s.from] || !nodes[s.to] || depth[s.from] === undefined) throw new Error("walk");
      if (depth[s.to] === undefined) depth[s.to] = depth[s.from] + 1;
    }
    const cols = [];
    for (const id of Object.keys(depth)) (cols[depth[id]] = cols[depth[id]] || []).push(id);
    const maxDepth = Math.max(1, cols.length - 1);
    const xq = 70, colW = (W - xq - 30) / maxDepth, top = 38, usable = H - 72;
    const maxRows = Math.max(3, Math.floor(usable / 52));
    const pos = {}, qp = {x: xq, y: H / 2};
    let R = 20;
    for (let d = 1; d <= maxDepth; d++){
      const ids = cols[d] || [], count = ids.length;
      if (!count) continue;
      const sub = Math.ceil(count / maxRows), rows = Math.ceil(count / sub), cx = xq + 30 + colW * (d - 0.5);
      const spread = Math.min(colW * 0.72, 90 * (sub - 1));
      ids.forEach((id, k) => {
        const side = sub > 1 ? (k % sub) / (sub - 1) - 0.5 : 0, row = Math.floor(k / sub);
        pos[id] = {x: cx + side * spread, y: top + usable * (row + 0.5) / rows + side * usable / rows * 0.5};
      });
      R = Math.min(R, usable / rows * 0.36, sub > 1 ? spread / (sub - 1) * 0.36 : 99);
    }
    R = Math.max(6, R);

    // the clock, in milliseconds: question, starting notes, one beat per link, then the kept notes settle
    // (about 3 s for a typical walk, 5 s for a long one; a click on the drawing skips to the end)
    const stepMs = n ? Math.min(650, Math.max(70, 2800 / n)) : 0;
    const T1 = 500, T2 = T1 + (starts.length ? 800 : 1100), T3 = T2 + n * stepMs, T4 = T3 + 700;
    const COL = {start: C.tea, kept: C.matcha, rejected: C.dim, through: C.tea2, already: C.tea};
    const FADE = {kept: 0.85, through: 0.5, rejected: 0.45, already: 0.25};
    const link = (s, part) => T.line(pos[s.from], pos[s.to], part, COL[s.result], 2 + s.w * 4, part < 1 ? 0.95 : FADE[s.result]);
    const short = text => text.length > 90 ? text.slice(0, 88) + "..." : text;

    // draw the walk as it stands t milliseconds in, and return the caption for that moment
    function render(t){
      g.clearRect(0, 0, W, H);
      S.step(t < T1 ? 1 : t < T2 ? 2 : t < T3 ? 3 : 4);
      const done = n ? Math.max(0, Math.min(n, Math.floor((t - T2) / stepMs))) : 0;
      const state = {}, since = {};
      if (t >= T1) starts.forEach(id => {
        state[id] = "start"; since[id] = T1;
        T.line(qp, pos[id], ease(Math.min(1, (t - T1) / 500)), C.amber, 2.5, 0.6, [7, 7]);
      });
      const tally = {kept: 0, rejected: 0, through: 0, already: 0};
      for (let i = 0; i < done; i++){
        const s = steps[i], arrived = T2 + (i + 1) * stepMs;
        link(s, 1); tally[s.result]++;
        if (state[s.to] === undefined){ state[s.to] = nodes[s.to].kind === "through" ? "through" : "rejected"; since[s.to] = arrived; }
        if (s.result === "kept" && state[s.to] === "rejected"){ state[s.to] = "kept"; since[s.to] = arrived; }
      }
      const now = n && t >= T2 && done < n ? steps[done] : null, part = now ? ease((t - T2) / stepMs - done) : 0;
      if (now) link(now, part);
      const breathe = 1 + 0.06 * Math.sin(t / 260);
      T.ring(qp, (R + 12) * breathe, C.amber, 0.25 * Math.min(1, t / 400), 6);
      T.circle(qp, (R + 6) * pop(t), C.amber, false, Math.min(1, t / 300));
      g.globalAlpha = Math.min(1, t / 300); T.text("?", qp, "#fffaf1"); g.globalAlpha = 1;
      if (!starts.length && t >= T1 && t < T2 + 400){                // looking for the words: rings go out and find nothing
        for (let k = 0; k < 3; k++){
          const out = (t - T1 - k * 260) / (T2 - T1);
          if (out > 0 && out < 1) T.ring(qp, R + 6 + ease(out) * (W - xq), C.amber, 0.7 * (1 - out), 3);
        }
      }
      for (const id in state){
        const kind = state[id], age = t - since[id], p = pos[id];
        const alpha = kind === "rejected" ? Math.max(0.5, 1 - age / 700) : 1;
        if (kind === "kept" && age < 600) T.ring(p, R + 4 + age / 600 * R * 1.6, C.matcha, 0.7 * (1 - age / 600), 3);
        T.circle(p, R * pop(age), COL[kind], nodes[id].ask, alpha);
        if (t >= T3 && nodes[id].sent){                              // the notes the model receives, numbered as in the list
          const settle = pop(t - T3);
          T.ring(p, (R + 5) * settle, C.ink, 1, 3);
          if (R >= 13) T.text(String(nodes[id].sent), p, nodes[id].ask ? C.ink : "#fffaf1");
        }
      }
      if (starts.length && t >= T1 && colW >= 210) T.label("found by words", xq + 30 + colW * 0.5, 16, C.tea);
      if (now){
        const a = pos[now.from], b = pos[now.to], x = a.x + (b.x - a.x) * part, y = a.y + (b.y - a.y) * part;
        T.glow({x, y}, 10, C.amber);
        T.label(now.w.toFixed(2), x, y - 30, C.ink);
      }
      if (t < T1) return "The question arrives.";
      if (!starts.length) return t < T2 ? "Looking through Tom's notes for the words of the question..."
        : "No note shares enough of its words. Nothing lights up, so the model is not asked.";
      if (t < T2 || !n){
        const asks = starts.filter(id => nodes[id].ask).length;
        if (t < T2) return `Found by words: ${many(starts.length, "starting note")}`
          + (asks ? ` (${asks} of them ${asks === 1 ? "an earlier question" : "earlier questions"} of Tom's).` : ".")
          + (n ? ` Next it travels every link at least ${w.threshold.toFixed(2)} thick.` : "");
      }
      if (now){
        if (stepMs < 600) return `Link ${done + 1} of ${n}, ${now.w.toFixed(2)} thick. So far: ${tally.kept} kept, `
          + `${tally.rejected} not close enough, ${tally.through} led to earlier questions of Tom's (walked through).`;
        const text = `"${short(nodes[now.to].text)}"`, thick = `A link ${now.w.toFixed(2)} thick leads to `;
        if (now.result === "kept") return thick + text + ". Close enough to the question: kept.";
        if (now.result === "rejected") return thick + text + ". Not close enough to the question: left behind.";
        if (now.result === "through") return thick + "an earlier question of Tom's, " + text + ". Not an answer: it walks through it.";
        return thick + "a note it already holds.";
      }
      const sent = r.notes.length, byWords = starts.filter(id => nodes[id].sent).length;
      return sent ? `${many(sent, "note")} ${sent === 1 ? "goes" : "go"} to the model, numbered as in the list: ${byWords} found by words, `
        + `${sent - byWords} reached by links. It answers from ${sent === 1 ? "that note" : "those notes"} only.`
        : "No note was kept, so the model is not asked.";
    }
    S.run(T4, render, 0);
  } catch (e) { S.fail(); }
}

// ---- plain-rag and graph-rag: how the textbook lanes fetch. r.field comes from build_field() in app.py:
// the similarity of the question to EVERY stored note (recomputed from the lane's own stored vectors),
// the best few, the lane's bar, what it handed over; for graph-rag also its seeds and their entity neighbours ----
const LEGEND_FIELD = `<span><i style="background:${C.amber}"></i>your question</span>
  <span><i style="background:${C.dim}"></i>every stored note (darker = closer in meaning)</span>
  <span><i style="background:${C.tea}"></i>best match / seed</span>
  <span><i style="background:${C.matcha}"></i>handed to the model</span>`;
function startField(stage, res, r, opts){
  const f = r.field, S = makeStage(stage, res, r, opts, LEGEND_FIELD);
  try {
    const g = S.g, W = S.W, H = S.H, T = tools(S), sc = f.scores, N = sc.length, graph = !!f.seeds;
    if (!N) throw new Error("field");
    const x0 = 150, y0 = 40, aw = W - x0 - 24, ah = H - y0 - 20;
    const rows = Math.max(1, Math.round(Math.sqrt(N * ah / aw))), cols = Math.ceil(N / rows);
    const cw = aw / cols, ch = ah / rows, R = Math.max(2, Math.min(12, Math.min(cw, ch) * 0.34));
    const P = i => ({x: x0 + (Math.floor(i / rows) + 0.5) * cw, y: y0 + (i % rows + 0.5) * ch});
    const qp = {x: 70, y: H / 2};
    let lo = 1, hi = -1;
    sc.forEach(s => { lo = Math.min(lo, s); hi = Math.max(hi, s); });
    const near = s => hi > lo ? Math.pow((s - lo) / (hi - lo), 2) : 0;
    const mix = v => `rgb(${Math.round(207 - 69 * v)},${Math.round(195 - 105 * v)},${Math.round(171 - 128 * v)})`;
    const top = f.top || [], kept = f.kept || {}, seeds = f.seeds || [], edges = f.edges || [];
    const keptIds = Object.keys(kept).map(Number), embed = (r.cost || {}).embed_ms || 0;
    const T1 = 700, T2 = T1 + 1500, T3 = T2 + 700, T4 = T3 + (graph ? 1100 : 0), T5 = T4 + 700;
    const BIG = Math.max(R * 1.9, 13);

    function render(t){
      g.clearRect(0, 0, W, H);
      S.step(t < T1 ? 1 : t < T4 ? 3 : 4);
      const sweep = t < T1 ? 0 : Math.min(1, (t - T1) / (T2 - T1)), sx = x0 + ease(sweep) * aw;
      for (let i = 0; i < N; i++){                                  // the whole memory: one dot per stored note, oldest on the left
        const p = P(i), seen = t >= T1 && p.x <= sx, v = seen ? near(sc[i]) : 0;
        T.circle(p, R * (seen ? 0.75 + 0.6 * v : 0.7), seen ? mix(v) : C.line, false, seen ? 0.45 + 0.55 * v : 0.85);
      }
      if (sweep > 0 && sweep < 1){                                  // the scan line: the question meets every note
        g.save(); g.shadowColor = C.amber; g.shadowBlur = 22; g.strokeStyle = C.amber; g.lineWidth = 4; g.globalAlpha = 0.9;
        g.beginPath(); g.moveTo(sx, y0 - 8); g.lineTo(sx, y0 + ah + 4); g.stroke(); g.restore();
        T.line(qp, {x: sx, y: qp.y}, 1, C.amber, 2, 0.35, [7, 7]);
      }
      T.label(`every stored note: ${N}`, x0 + aw / 2, 16, C.soft);
      const breathe = 1 + 0.06 * Math.sin(t / 260);
      T.ring(qp, 32 * breathe, C.amber, 0.25 * Math.min(1, t / 400), 6);
      T.circle(qp, 26 * pop(t), C.amber, false, Math.min(1, t / 300));
      g.globalAlpha = Math.min(1, t / 300); T.text("?", qp, "#fffaf1"); g.globalAlpha = 1;
      if (t < T1) for (let k = 0; k < 2; k++){                       // embedding the question: it is sent away and comes back a vector
        const out = ((t + k * 350) % 700) / 700;
        T.ring(qp, 26 + out * 34, C.tea2, 0.8 * (1 - out), 3);
      }
      if (t >= T2){                                                  // the best few by similarity (graph-rag: its seeds)
        top.forEach(i => {
          const over = sc[i] >= f.bar, age = t - T2;
          T.ring(P(i), BIG * pop(age), over ? C.tea : C.dim, 1, 3.5);
          T.circle(P(i), R * 1.3, over ? C.tea : C.dim, false, 1);
        });
      }
      if (graph && t >= T3){                                         // the graph walk: entity neighbours of each seed are pulled in
        const part = ease(Math.min(1, (t - T3) / (T4 - T3)));
        edges.forEach(e => {
          const a = P(e[0]), b = P(e[1]);
          T.line(a, b, part, C.tea2, 1.6, 0.55);
          if (part < 1) T.circle({x: a.x + (b.x - a.x) * part, y: a.y + (b.y - a.y) * part}, 3.5, C.amber, false, 0.9);
          else T.circle(b, R * 1.25, C.tea2, false, 1);
        });
      }
      if (t >= T4) keptIds.forEach(i => {                            // what the lane hands over, numbered as in the list
        const age = t - T4, p = P(i);
        if (age < 600) T.ring(p, BIG + 4 + age / 600 * BIG * 1.4, C.matcha, 0.7 * (1 - age / 600), 3);
        T.circle(p, BIG * pop(age), C.matcha, false, 1);
        T.ring(p, (BIG + 4) * pop(age), C.ink, 1, 2.5);
        if (kept[i]) T.text(String(kept[i]), p, "#fffaf1");
      });
      const picked = keptIds.length, sent = r.notes.length, tokens = (r.cost || {}).tokens;
      if (t < T1) return "First the question is turned into a vector: one embedding call" + (embed ? `, ${fmt(embed)}.` : ".");
      if (t < T2) return `Then it is compared with every stored note, all ${N}. Darker means closer in meaning.`;
      if (!graph && t < T4) return `The best ${f.k} are picked; ${picked} of them ${picked === 1 ? "scores" : "score"} at least ${f.bar}, its bar.`;
      if (graph && t < T3) return `Seeds: the ${f.seed_count} closest notes; ${seeds.length} ${seeds.length === 1 ? "scores" : "score"} at least ${f.bar}, its bar.`;
      if (graph && t < T4) return seeds.length ? `From each seed it pulls in the notes that share its names and model numbers: ${many(f.neighbours, "neighbour")}.`
        : "No seed, so there is nothing to walk from.";
      if (sent) return `${many(sent, "note")} ${sent === 1 ? "goes" : "go"} to the model`
        + (picked > sent ? ` (the lane picked ${picked}; Tom's own questions are left out)` : "")
        + (typeof tokens === "number" ? `: about ${tokens} tokens to read.` : ".");
      return picked ? "Only Tom's own questions matched. They are not answers, so the model is not asked."
        : "Nothing scores above its bar, so the model is not asked.";
    }
    S.run(T5, render, T1);
  } catch (e) { S.fail(); }
}

function panel(lane, text){
  const box = document.createElement("div");
  box.className = "panel";
  box.innerHTML = `<h2>${esc(lane)}</h2><div class="stagebox"><div class="hint">${esc(text)}</div></div><div class="result"></div>`;
  return box;
}
function fill(box, r, opts){
  box.querySelector("h2").innerHTML = `${esc(r.lane)} <small>${opts.race ? "" : "memory up to "}day ${r.day}${r.today && !opts.race ? " (" + esc(r.today) + ")" : ""}</small>`;
  const stage = box.querySelector(".stagebox"), res = box.querySelector(".result");
  res.className = "result";
  res.innerHTML = resultHtml(r, opts);
  stage.innerHTML = "";
  const plain = () => { stage.innerHTML = ""; res.className = "result"; if (opts.strip) setStep(4); if (opts.done) opts.done(); };
  if (!wantWalk()) return plain();
  try {
    if (r.walk) startWalk(stage, res, r, opts);
    else if (r.field) startField(stage, res, r, opts);
    else plain();
  } catch (e) { plain(); }
}
// under a race: what is really cheaper for THIS question, said only when the numbers on screen show it
function claims(results){
  const mine = results.find(r => r && r.lane === "node-memory" && r.cost), others = results.filter(r => r && r.lane !== "node-memory" && r.cost);
  if (!mine || !others.length) return "";
  const said = [];
  if (!mine.cost.embed_ms && others.every(o => o.cost.embed_ms > 0))
    said.push(`<b>No embedding call</b> for this question in node-memory; the textbook lanes each made one (${others.map(o => fmt(o.cost.embed_ms)).join(", ")}).`);
  if (!mine.model_called && others.some(o => o.model_called))
    said.push(`<b>The model is not called</b> by node-memory: it found no notes and says so. ${others.filter(o => o.model_called).map(o => esc(o.lane)).join(" and ")} called it.`);
  else if (mine.model_called && others.every(o => o.model_called && o.cost.tokens > mine.cost.tokens))
    said.push(`<b>Fewer tokens for the model to read</b>: about ${mine.cost.tokens} from node-memory, against ${others.map(o => o.cost.tokens).join(" and ")}.`);
  if (!said.length) return "";
  return said.join("<br>") + `<small>All three lanes look at every stored note once to start. Times are the real ones of this question; the bars are stretched so short phases can be seen.</small>`;
}
let asking = 0;
async function ask(lanes){
  const q = document.getElementById("q").value.trim() || document.getElementById("q").placeholder;
  document.getElementById("q").value = q;
  const out = document.getElementById("out"), mine = ++asking, race = lanes.length > 1;
  out.innerHTML = ""; out.className = race ? "grid race" : "grid";
  const told = document.getElementById("claims");
  told.innerHTML = ""; told.className = "";
  const boxes = lanes.map((l, i) => out.appendChild(panel(l, i ? "Waiting..." : "Fetching...")));
  setStep(1);
  const results = [];
  for (let i = 0; i < lanes.length; i++){
    const lane = lanes[i];
    boxes[i].querySelector(".hint").textContent = "Fetching...";
    try {
      const r = await fetch("/ask", {method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({question:q, lane, day:document.getElementById("day").value, walk: wantWalk()})});
      results[i] = await r.json();
      if (mine !== asking) return;                                   // a newer question took over the page
    } catch (e) {
      if (mine !== asking) return;
      results[i] = null;
    }
    if (race) boxes[i].querySelector(".hint").textContent = "Ready. Waiting for the other lanes, to start together...";
  }
  const stripLane = lanes.indexOf("node-memory") >= 0 ? "node-memory" : lanes[0];
  const timed = results.filter(r => r && r.cost && !r.error), maxMs = Math.max(0, ...timed.map(realMs));
  const first = race && timed.length === lanes.length ? timed.reduce((a, b) => realMs(b) < realMs(a) ? b : a) : null;
  let left = results.filter(r => r).length;
  if (race){ try { told.innerHTML = claims(results); told.className = "wait"; } catch (e) { told.innerHTML = ""; } }
  const done = () => { if (--left <= 0) told.className = ""; };
  results.forEach((result, i) => {                                   // a race: every stage starts at the same moment
    if (result) fill(boxes[i], result, {race, strip: lanes[i] === stripLane, maxMs, first: result === first, done});
    else boxes[i].innerHTML = `<h2>${esc(lanes[i])}</h2><div class="ans err">The app did not answer.</div>`;
  });
}
document.getElementById("f").onsubmit = e => { e.preventDefault(); ask([document.getElementById("lane").value]); };
document.getElementById("all").onclick = () => ask(LANES);
document.querySelectorAll(".chip").forEach(c => { c.onclick = () => { document.getElementById("q").value = c.textContent; ask([document.getElementById("lane").value]); }; });
const LANES = LANE_JSON;
</script></body></html>"""


def web(lane_name, day, folder, port):
    """Serve the one-page front end on 127.0.0.1; memories are built once per (lane, day) and kept."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    memories = {}
    options = "".join(f'<option{" selected" if l == lane_name else ""}>{l}</option>' for l in LANE_CHOICES)
    page = (PAGE.replace("LANE_OPTIONS", options).replace("DAY", str(day))
            .replace("LANE_JSON", json.dumps(LANE_CHOICES))).encode()

    class Handler(BaseHTTPRequestHandler):
        """Answers GET / with the page and POST /ask with one answer as JSON."""

        def send(self, code, body, kind):
            """Send one complete reply."""
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            """Serve the page."""
            if self.path in ("/", "/index.html"):
                self.send(200, page, "text/html; charset=utf-8")
            else:
                self.send(404, b"not found", "text/plain")

        def do_POST(self):
            """Answer one question for one lane and day."""
            try:
                asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                question = str(asked["question"]).strip()[:500]
                lane = asked["lane"] if asked["lane"] in LANE_CHOICES else lane_name
                wanted = int(asked.get("day") or day)
            except (ValueError, KeyError, TypeError):
                self.send(400, b'{"error": "bad request"}', "application/json")
                return
            key = (lane, wanted)
            if key not in memories:
                memory, error = load_memory(lane, wanted, folder)
                if not memory:
                    result = {"question": question, "lane": lane, "day": wanted, "today": "", "notes": [],
                              "answer": "", "error": error, "model_called": False, "seconds": 0}
                    self.send(200, json.dumps(result).encode(), "application/json")
                    return
                memories[key] = memory
            result = answer(memories[key], question, with_walk=bool(asked.get("walk")))
            self.send(200, json.dumps(result, ensure_ascii=False).encode(), "application/json")

        def log_message(self, *args):
            """Keep the terminal quiet."""

    try:
        server = HTTPServer(("127.0.0.1", port), Handler)
    except OSError as problem:
        raise SystemExit(f"Cannot open port {port} ({problem.strerror}). Pick another with --port, e.g. --port 8010.")
    print(f"N.O.V.A. page: http://127.0.0.1:{port}   (Ctrl+C to stop)")
    print(f"Model: {setting('MODEL_NAME')} at {setting('MODEL_URL')}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


def main():
    """Read the command line and start the terminal loop, one question, or the web page."""
    parser = argparse.ArgumentParser(description="Ask Tom's memory a question; a model answers from the fetched notes.")
    parser.add_argument("--lane", default="node-memory", choices=LANE_CHOICES, help="the memory lane (default node-memory)")
    parser.add_argument("--day", type=int, default=100, help="replay the log up to this day (default 100)")
    parser.add_argument("--data", default=str(DEFAULT_DATA), help="the log folder (default tom/data/v2/build)")
    parser.add_argument("--ask", metavar="QUESTION", help="answer one question and exit")
    parser.add_argument("--web", action="store_true", help="serve the page at http://127.0.0.1:PORT")
    parser.add_argument("--port", type=int, default=8000, help="port for --web (default 8000)")
    args = parser.parse_args()

    if args.web:
        web(args.lane, args.day, args.data, args.port)
    elif args.ask:
        memory, error = load_memory(args.lane, args.day, args.data)
        if not memory:
            print(f"  ! {error}")
            sys.exit(1)
        print(f"[{memory['name']}, memory up to day {memory['day']} = {memory['today']}]  You: {args.ask}")
        show(answer(memory, args.ask))
    else:
        terminal(args.lane, args.day, args.data)


if __name__ == "__main__":
    main()
