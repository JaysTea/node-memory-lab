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
        walk = None
        if with_walk and memory["name"] == "node-memory":
            try:
                result["notes"], walk = fetch_with_walk(memory, question)
            except Exception:               # recording failed: fetch the plain way, as if it had not been asked for
                result["notes"] = fetch(memory, question)
        else:
            result["notes"] = fetch(memory, question)
        if walk:
            result["walk"] = walk
    except Exception as problem:            # a lane is research code: any failure becomes one clear message
        result["error"] = f"The memory lane could not search ({type(problem).__name__}: {problem})."
        return result
    if not result["notes"]:
        result["answer"] = NO_NOTES_ANSWER
    else:
        result["model_called"] = True
        try:
            result["answer"] = call_model(SYSTEM_PROMPT, model_message(question, result["notes"], memory["today"]))
        except ModelError as problem:
            result["error"] = str(problem)
    result["seconds"] = round(time.perf_counter() - start, 2)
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
<html lang="en"><head><meta charset="utf-8"><title>N.O.V.A. assistant</title>
<style>
 body{font-family:system-ui,sans-serif;font-size:22px;max-width:1300px;margin:24px auto;padding:0 20px;
      background:#16181d;color:#e8e8e8;line-height:1.4}
 h1{font-size:34px;margin:0 0 4px} .sub{color:#aab;margin-bottom:18px}
 .how{display:flex;gap:12px;margin:12px 0 22px} .how div{flex:1;background:#22252c;border-radius:10px;padding:12px 14px}
 .how b{color:#ffd479} input,select,button{font-size:22px;padding:8px 12px;border-radius:8px;border:1px solid #555;
      background:#0f1115;color:#eee} input[type=text]{width:100%;box-sizing:border-box;margin:6px 0 10px}
 button{background:#3a6df0;border:none;cursor:pointer} button.alt{background:#555}
 .grid{display:flex;gap:16px;margin-top:20px;flex-wrap:wrap} .card{flex:1;min-width:340px;background:#22252c;
      border-radius:12px;padding:16px} .card h2{font-size:22px;margin:0 0 8px;color:#9cc3ff}
 .ans{font-size:26px;margin:8px 0 12px} .err{color:#ff8c8c} .muted{color:#99a;font-size:18px}
 .note{font-size:18px;border-left:4px solid #3a6df0;padding:4px 10px;margin:6px 0;background:#1b1e24}
 .idk{border-left:6px solid #ffd479;padding-left:10px}
 .walk canvas{display:block;border-radius:10px;margin:6px 0} .cap{font-size:24px;min-height:68px;margin:8px 0;color:#fff}
 .more button{margin-right:14px}
 .legend{font-size:22px;color:#aab;display:flex;flex-wrap:wrap;gap:6px 22px;margin-bottom:8px}
 .legend i{display:inline-block;width:18px;height:18px;border-radius:50%;margin-right:8px;vertical-align:-2px}
 .legend i.ring{box-sizing:border-box;border:3px solid #ffd479;background:none} .more{font-size:22px;color:#aab;margin-bottom:8px}
 #walkbox input{width:22px;height:22px;vertical-align:-3px;margin-left:14px}
</style></head><body>
<h1>N.O.V.A. assistant</h1>
<div class="sub">Note, Organise, Visit, Admit. Ask about Tom's PC build; it answers only from what Tom told it.</div>
<div class="how">
 <div><b>1. Memory</b><br>Tom's 100-day diary is fed in, day by day, up to the day you pick.</div>
 <div><b>2. Fetch</b><br>The memory lane picks the notes that match your question.</div>
 <div><b>3. Answer</b><br>A language model writes the answer from those notes only. You see the notes it used.</div>
 <div><b>4. Admit</b><br>No matching notes = "I don't know". The model is not even asked, so it cannot guess.</div>
</div>
<form id="f">
 <label>Your question<input type="text" id="q" placeholder="How much is the 4070 Super GPU?" autofocus></label>
 Lane <select id="lane">LANE_OPTIONS</select>
 &nbsp;Memory up to day <input type="number" id="day" min="1" max="100" value="DAY" style="width:90px">
 &nbsp;<button type="submit">Ask</button> <button type="button" class="alt" id="all">Ask all three lanes</button>
 <label id="walkbox"><input type="checkbox" id="walk" checked> Show the walk</label>
</form>
<div class="grid" id="out"></div>
<script>
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function card(r){
  let h = `<h2>${esc(r.lane)} &middot; day ${r.day} (${esc(r.today)})</h2>`;
  if (r.error) h += `<div class="ans err">${esc(r.error)}</div>`;
  if (r.answer) h += `<div class="ans ${r.model_called ? "" : "idk"}">${esc(r.answer)}</div>`;
  if (r.model_called && !r.error) h += `<div class="muted">written by the model in ${r.seconds} s, from ${r.notes.length} note${r.notes.length === 1 ? "" : "s"}</div>`;
  if (r.notes.length){
    const one = (n, i) => {
      const s = typeof n.score === "number" ? ` &middot; score ${n.score.toFixed(2)}` : "";
      return `<div class="note"><span class="muted">${i + 1} &middot; ${esc(n.date)}${s}</span><br>${esc(n.text)}</div>`;
    };
    const SHOWN = 3;                                             // the first few in view, the rest one click away
    h += `<div class="muted">Notes the memory fetched (${r.notes.length}):</div>`;
    h += r.notes.slice(0, SHOWN).map(one).join("");
    if (r.notes.length > SHOWN) h += `<details><summary class="muted" style="cursor:pointer;margin:8px 0">and ${r.notes.length - SHOWN} more</summary>`
      + r.notes.slice(SHOWN).map((n, i) => one(n, i + SHOWN)).join("") + `</details>`;
  } else if (!r.error) h += `<div class="muted">No notes matched, so the model was not asked.</div>`;
  return h;
}

// ---- the walk: how the node memory reached its notes (drawn from what the lane really did) ----
// r.walk comes from build_walk() in app.py: starts (found by words), steps (each link travelled, in order,
// with its weight and what happened at the far end), nodes (every note on the drawing).
// If anything here fails, the drawing is taken away and the plain answer is shown, as without the walk.
const wantWalk = () => { const b = document.getElementById("walk"); return !!(b && b.checked); };
function startWalk(box, r){
  const w = r.walk, head = box.querySelector("h2");
  const rest = document.createElement("div");
  while (head.nextSibling) rest.appendChild(head.nextSibling);
  const wrap = document.createElement("div");
  wrap.className = "walk";
  wrap.innerHTML = `<canvas></canvas><div class="cap"></div>
    <div class="legend"><span><i style="background:#ffd479"></i>your question</span>
    <span><i style="background:#4f8dff"></i>found by words</span>
    <span><i style="background:#4fd18b"></i>kept</span>
    <span><i style="background:#8a8f9c"></i>not close enough</span>
    <span><i class="ring"></i>Tom's earlier question: walked through, never sent</span></div>
    <div class="more"><button type="button" class="alt">Replay the walk</button> <span></span></div>`;
  box.appendChild(wrap); box.appendChild(rest);
  rest.style.display = "none";
  let raf = 0, safety = 0, dead = false;
  const reveal = () => { rest.style.display = ""; };
  const fail = () => { dead = true; cancelAnimationFrame(raf); clearTimeout(safety); wrap.remove(); box.style.minHeight = ""; reveal(); };
  try {
    const cv = wrap.querySelector("canvas"), cap = wrap.querySelector(".cap");
    const W = Math.max(300, Math.floor(wrap.clientWidth)), H = W < 700 ? 380 : 430;
    const dpr = window.devicePixelRatio || 1;
    cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px";
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const steps = w.steps, nodes = w.nodes, starts = w.starts.filter(id => nodes[id]), n = steps.length;
    if (w.more > 0) wrap.querySelector(".more span").textContent = `Drawn: ${n} of the ${w.links} links it travelled, and ${w.more} more.`;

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
    const xq = 64, colW = (W - xq - 30) / maxDepth, top = 34, usable = H - 68;
    const maxRows = Math.max(3, Math.floor(usable / 52));
    const pos = {}, qp = {x: xq, y: H / 2};
    let R = 18;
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
    // (17 Dec, after his first look: it felt slow. About half the first timings; a click on the drawing skips to the end.)
    const stepMs = n ? Math.min(650, Math.max(70, 2800 / n)) : 0;
    const T1 = 500, T2 = T1 + (starts.length ? 800 : 1100), T3 = T2 + n * stepMs, T4 = T3 + 700;
    const COL = {start: "#4f8dff", kept: "#4fd18b", rejected: "#8a8f9c", through: "#ffd479", already: "#4f8dff"};
    const FADE = {kept: 0.9, through: 0.45, rejected: 0.3, already: 0.3};
    const FONT = "bold 22px system-ui, sans-serif";
    const circle = (p, rad, color, hollow, alpha) => {
      g.globalAlpha = alpha; g.beginPath(); g.arc(p.x, p.y, rad, 0, 6.2832);
      if (hollow){ g.fillStyle = "#1b1e24"; g.fill(); g.lineWidth = 3; g.strokeStyle = color; g.stroke(); }
      else { g.fillStyle = color; g.fill(); }
      g.globalAlpha = 1;
    };
    const line = (a, b, part, color, width, alpha, dash) => {
      g.globalAlpha = alpha; g.strokeStyle = color; g.lineWidth = width; g.setLineDash(dash || []);
      g.beginPath(); g.moveTo(a.x, a.y); g.lineTo(a.x + (b.x - a.x) * part, a.y + (b.y - a.y) * part); g.stroke();
      g.setLineDash([]); g.globalAlpha = 1;
    };
    const label = (text, x, y, color) => {
      g.font = FONT; g.textAlign = "center"; g.textBaseline = "middle";
      const tw = g.measureText(text).width + 12;
      x = Math.min(W - tw / 2 - 2, Math.max(tw / 2 + 2, x)); y = Math.min(H - 17, Math.max(17, y));
      g.fillStyle = "rgba(15,17,21,0.88)"; g.fillRect(x - tw / 2, y - 15, tw, 30);
      g.fillStyle = color; g.fillText(text, x, y);
    };
    const link = (s, part) => line(pos[s.from], pos[s.to], part, COL[s.result], 1.5 + s.w * 4, part < 1 ? 0.9 : FADE[s.result]);
    const short = text => text.length > 90 ? text.slice(0, 88) + "..." : text;
    const many = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

    // draw the walk as it stands t milliseconds in, and return the caption for that moment
    function render(t){
      g.clearRect(0, 0, W, H); g.fillStyle = "#1b1e24"; g.fillRect(0, 0, W, H);
      const done = n ? Math.max(0, Math.min(n, Math.floor((t - T2) / stepMs))) : 0;
      const state = {}, since = {};
      if (t >= T1) starts.forEach(id => {
        state[id] = "start"; since[id] = T1;
        line(qp, pos[id], Math.min(1, (t - T1) / 500), "#ffd479", 2, 0.55, [6, 6]);
      });
      const tally = {kept: 0, rejected: 0, through: 0, already: 0};
      for (let i = 0; i < done; i++){
        const s = steps[i], arrived = T2 + (i + 1) * stepMs;
        link(s, 1); tally[s.result]++;
        if (state[s.to] === undefined){ state[s.to] = nodes[s.to].kind === "through" ? "through" : "rejected"; since[s.to] = arrived; }
        if (s.result === "kept" && state[s.to] === "rejected"){ state[s.to] = "kept"; since[s.to] = arrived; }
      }
      const now = n && t >= T2 && done < n ? steps[done] : null, part = now ? (t - T2) / stepMs - done : 0;
      if (now) link(now, part);
      circle(qp, R + 5, "#ffd479", false, Math.min(1, t / 400));
      g.globalAlpha = Math.min(1, t / 400); g.font = FONT; g.textAlign = "center"; g.textBaseline = "middle";
      g.fillStyle = "#16181d"; g.fillText("?", qp.x, qp.y + 1); g.globalAlpha = 1;
      if (!starts.length && t >= T1 && t < T2){                      // looking for the words: a ring goes out and finds nothing
        const out = (t - T1) / (T2 - T1);
        g.globalAlpha = 1 - out; g.strokeStyle = "#ffd479"; g.lineWidth = 3;
        g.beginPath(); g.arc(qp.x, qp.y, R + 5 + out * (W - xq), 0, 6.2832); g.stroke(); g.globalAlpha = 1;
      }
      for (const id in state){
        const kind = state[id], age = t - since[id], p = pos[id];
        const alpha = kind === "rejected" ? Math.max(0.42, 1 - age / 800) : 1;
        circle(p, R * (0.6 + 0.4 * Math.min(1, age / 250)), COL[kind], nodes[id].ask, alpha);
        if (t >= T3 && nodes[id].sent){                              // the notes the model receives, numbered as in the list
          g.strokeStyle = "#fff"; g.lineWidth = 3; g.beginPath(); g.arc(p.x, p.y, R + 4, 0, 6.2832); g.stroke();
          if (R >= 14){ g.font = FONT; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = "#0f1115"; g.fillText(String(nodes[id].sent), p.x, p.y + 1); }
        }
      }
      if (starts.length && t >= T1 && colW >= 230) label("found by words", xq + 30 + colW * 0.5, 17, "#9cc3ff");
      if (now){
        const a = pos[now.from], b = pos[now.to], x = a.x + (b.x - a.x) * part, y = a.y + (b.y - a.y) * part;
        circle({x, y}, 8, "#fff", false, 1);
        label(now.w.toFixed(2), x, y - 30, "#fff");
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

    const cap0 = cap;
    const play = () => {
      cancelAnimationFrame(raf); clearTimeout(safety);
      const t0 = performance.now();
      let last = null;
      safety = setTimeout(reveal, T4 + 1500);                         // the answer shows even if the browser stops drawing
      const frame = at => {
        if (dead) return;
        try {
          const t = Math.max(0, at - t0), text = render(Math.min(t, T4));
          if (text !== last){ cap0.textContent = text; last = text; }
          if (t >= T4){ reveal(); return; }
          raf = requestAnimationFrame(frame);
        } catch (e) { fail(); }
      };
      raf = requestAnimationFrame(frame);
    };
    wrap.querySelector("button").onclick = () => { try { play(); } catch (e) { fail(); } };
    cv.style.cursor = "pointer"; cv.title = "Click to skip to the end";
    cv.onclick = () => {                                            // skip: show the finished walk and the answer now
      try { cancelAnimationFrame(raf); clearTimeout(safety); cap0.textContent = render(T4); reveal(); } catch (e) { fail(); }
    };
    box.style.minHeight = "94vh";                                   // room to bring the card to the top of the screen,
    if (box.scrollIntoView) box.scrollIntoView({block: "start"});   // so the drawing and the answer fit on it
    play();
  } catch (e) { fail(); }
}
function fill(box, r){
  box.innerHTML = card(r);
  if (!r.walk || !wantWalk()) return;
  try { startWalk(box, r); } catch (e) { box.innerHTML = card(r); }
}
let asking = 0;
async function ask(lanes){
  const q = document.getElementById("q").value.trim() || document.getElementById("q").placeholder;
  document.getElementById("q").value = q;
  const out = document.getElementById("out"), mine = ++asking;
  out.innerHTML = "";
  const boxes = lanes.map((l, i) => {
    const box = document.createElement("div");
    box.className = "card";
    box.innerHTML = `<h2>${esc(l)}</h2><div class="muted">${i ? "waiting..." : "thinking..."}</div>`;
    out.appendChild(box);
    return box;
  });
  for (let i = 0; i < lanes.length; i++){
    const lane = lanes[i];
    boxes[i].querySelector(".muted").textContent = "thinking...";
    try {
      const r = await fetch("/ask", {method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({question:q, lane, day:document.getElementById("day").value,
                              walk: lane === "node-memory" && wantWalk()})});
      const result = await r.json();
      if (mine !== asking) return;                                   // a newer question took over the page
      fill(boxes[i], result);
    } catch (e) {
      if (mine !== asking) return;
      boxes[i].innerHTML = `<h2>${esc(lane)}</h2><div class="err">The app did not answer.</div>`;
    }
  }
}
document.getElementById("f").onsubmit = e => { e.preventDefault(); ask([document.getElementById("lane").value]); };
document.getElementById("all").onclick = () => ask(LANES);
const showToggle = () => { document.getElementById("walkbox").style.display = document.getElementById("lane").value === "node-memory" ? "" : "none"; };
document.getElementById("lane").onchange = showToggle;
showToggle();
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
