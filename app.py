#!/usr/bin/env python3
"""N.O.V.A. assistant: ask Tom's memory a question and get an answer written from the notes it fetched.

    python3 app.py                                  # terminal chat, node-memory lane, memory replayed to day 100
    python3 app.py --lane plain-rag --day 60        # another lane, an earlier day
    python3 app.py --ask "How much is the 4070 Super GPU?"     # one question, then exit
    python3 app.py --web                            # a small page at http://127.0.0.1:8000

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


def fetch(memory, question):
    """Ask the lane for the notes that match the question; nothing in the memory changes."""
    outcome = memory["lane"].probe(question)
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

def answer(memory, question):
    """Fetch notes for the question and have the model answer from them; return everything the screen shows."""
    result = {"question": question, "lane": memory["name"], "day": memory["day"], "today": memory["today"],
              "notes": [], "answer": "", "error": "", "model_called": False, "seconds": 0.0}
    start = time.perf_counter()
    try:
        result["notes"] = fetch(memory, question)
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
</form>
<div class="grid" id="out"></div>
<script>
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function card(r){
  let h = `<div class="card"><h2>${esc(r.lane)} &middot; day ${r.day} (${esc(r.today)})</h2>`;
  if (r.error) h += `<div class="ans err">${esc(r.error)}</div>`;
  if (r.answer) h += `<div class="ans ${r.model_called ? "" : "idk"}">${esc(r.answer)}</div>`;
  if (r.notes.length){
    h += `<div class="muted">Notes the memory fetched (${r.notes.length}):</div>`;
    for (const n of r.notes){
      const s = typeof n.score === "number" ? ` &middot; score ${n.score.toFixed(2)}` : "";
      h += `<div class="note"><span class="muted">${esc(n.date)}${s}</span><br>${esc(n.text)}</div>`;
    }
  } else if (!r.error) h += `<div class="muted">No notes matched, so the model was not asked.</div>`;
  if (r.model_called && !r.error) h += `<div class="muted">written by the model in ${r.seconds} s</div>`;
  return h + "</div>";
}
async function ask(lanes){
  const q = document.getElementById("q").value.trim() || document.getElementById("q").placeholder;
  document.getElementById("q").value = q;
  const out = document.getElementById("out");
  out.innerHTML = lanes.map(l => `<div class="card"><h2>${esc(l)}</h2><div class="muted">thinking...</div></div>`).join("");
  const cards = [];
  for (const lane of lanes){
    try {
      const r = await fetch("/ask", {method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({question:q, lane, day:document.getElementById("day").value})});
      cards.push(card(await r.json()));
    } catch (e) { cards.push(`<div class="card"><h2>${esc(lane)}</h2><div class="err">The app did not answer.</div></div>`); }
    out.innerHTML = cards.join("") + lanes.slice(cards.length).map(l => `<div class="card"><h2>${esc(l)}</h2><div class="muted">waiting...</div></div>`).join("");
  }
}
document.getElementById("f").onsubmit = e => { e.preventDefault(); ask([document.getElementById("lane").value]); };
document.getElementById("all").onclick = () => ask(LANES);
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
            result = answer(memories[key], question)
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
