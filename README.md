# N.O.V.A. memory lab

**Note, Organise, Visit, Admit.** A memory for an AI assistant that consolidates over nights.

An assistant that remembers what you told it, keeps what you use close, lets the rest fade, and says
"I don't know" when it has nothing, instead of guessing. You type a question; the memory fetches the notes it
thinks matter; a language model answers from those notes only.

| | what it does |
|---|---|
| **N**ote | stores what it is told, as nodes, without the filler words |
| **O**rganise | every night, links that were walked grow stronger and the rest fade a little |
| **V**isit | to recall, it finds starting notes, then follows their links to related notes |
| **A**dmit | when nothing is close enough, it says "I don't know" |

This is a capstone pilot for an AI bootcamp (December 2026), written solo in ten days. It is a pilot, not a
product.

## Problem statement

Most assistants with a memory use retrieval (RAG): every question searches everything that was ever stored and
hands the closest few notes to the model. That has three weak points this project looks at:

1. **It always answers.** The closest notes are returned even when nothing relevant exists, so the model is
   handed something that looks like evidence. Asked the price of a part that was never mentioned, it finds the
   nearest part and answers with that.
2. **Old and new look the same.** When a price changes, the first mention and the newest one are equally "close".
3. **Nothing is learned from use.** The hundredth time you ask about the same thing costs as much as the first.

The question of the project: can a memory that links related notes, strengthens the links it uses and lets the
others fade each night do better on those three, and can it be measured fairly against two textbook retrieval
systems on the same data?

## Technology stack

- **Python 3.10+**, standard library and **numpy**
- **A language model behind an OpenAI-style API** (`/v1/chat/completions`): a local model (Ollama, llama.cpp,
  vLLM) or a hosted one; set in `.env`
- **An embedding model** (nomic-embed-text-v1.5 behind `/v1/embeddings`), used to judge how related two notes are
- **No database**: the memory lives in Python objects and is rebuilt from the log on start
- A single-page **node viewer** in plain HTML and JavaScript, no libraries (`view/graph.html`)

## Setup

1. Clone the repository and enter it.

       git clone https://github.com/JaysTea/node-memory-lab.git
       cd node-memory-lab

2. Install the two dependencies.

       pip install -r requirements.txt

3. Copy the example settings and fill them in.

       cp .env.example .env

   | setting | what it is |
   |---|---|
   | `MODEL_URL` | the chat endpoint, for example `http://localhost:11434/v1/chat/completions` for Ollama |
   | `MODEL_NAME` | the model to ask, for example `llama3.2` |
   | `MODEL_API_KEY` | the key, if the endpoint needs one (a local model does not) |
   | `EMBED_URL` | the embedding endpoint, for example `http://localhost:11434/v1/embeddings` |
   | `EMBED_MODEL` | the name the embedding server uses, `nomic-embed-text` on Ollama |

   The example file is set up for [Ollama](https://ollama.com) on your own computer. With Ollama installed,
   fetch the two models once:

       ollama pull llama3.2
       ollama pull nomic-embed-text

   The `.env` file is ignored by git. Never commit a key.

4. Run the app, in the terminal or as a small local page.

       python3 app.py              # a chat in the terminal
       python3 app.py --web        # a page at http://127.0.0.1:8000

   The first start takes about half a minute: every note is embedded once and saved in `runner/cache/`.

5. Optional: run the comparison of the three memory systems on the test data.

       python3 runner/run.py tom/data/v2/build --lanes plain-rag,graph-rag,node-memory

## Usage examples

The app first lets the memory live through Tom's 100-day log (see "The test data" below), then takes questions.

**1. A question the memory can answer**

    > How much is the 4070 Super GPU?

The memory fetches the notes about that GPU and the model answers from them, with the notes shown underneath.

**2. A question with no answer (the trap)**

    > How much was the AMD GPU?

Tom never mentions an AMD GPU. The memory fetches nothing and the app says it does not know. Run the same
question with `--lane plain-rag` to see a textbook system return the nearest GPU notes instead.

**3. Compare the lanes**

    python3 app.py --lane plain-rag
    python3 app.py --lane node-memory --day 30

`--lane` picks the memory system (`node-memory`, `plain-rag`, `graph-rag`); `--day` stops the log early, to ask
the same question of a younger memory. Inside the chat, `/lane NAME` and `/day N` switch without restarting.
`--ask "..."` answers one question and exits. On the web page, "Ask all three lanes" shows the three side by side.

## The test data: Tom

Tom is a made-up engineer buying parts for a home server over 100 days. His log is synthetic, so every right
answer is known. Planted in it on purpose: things he checks daily, prices that change, something said once and
early, and questions with no answer.

There are two logs made by the same recipe with different parts and prices: `build` for developing and `heldout`
for the final numbers. Both were frozen with a date before the node memory was tuned (`tom/data/v2/FROZEN.md`).
The runner refuses the heldout folder unless `--final` is given.

A question is marked right when all the notes that hold its answer were fetched (for a changed fact, the newest
one), or, for a question with no answer, when nothing was fetched. The full rules are in
[runner/README.md](runner/README.md).

## Results

The final run on the **heldout log** (never opened before the run; the code was committed and pushed first).
26 evaluation questions asked on day 10, 30, 60 and 100: 104 in all, 76 with an answer and 28 with none.
A lane is right on a question with an answer when it fetches the notes that hold it, and right on a question
with no answer when it fetches nothing. No language model is involved in these numbers.

| lane | has an answer (of 76) | no answer (of 28) | right in total (of 104) |
|---|---|---|---|
| plain RAG | 32 | 1 | 33 |
| graph RAG | 27 | 1 | 28 |
| node memory, before filler words were dropped | 22 | 23 | 45 |
| **node memory (this version)** | **25** | **22** | **47** |

- On things Tom checks every day the node memory fetches the right note 9 times of 12; both textbook lanes 6.
- It hands the model about 19 tokens per question on day 100; the textbook lanes about 400 and 340.
- It is weakest late: on day 100 it finds 1 of 22 answers. Questions asked in other words than the notes
  (said-once and two-hop questions) it does not find at all.

The files are `runner/results/v2-heldout.json` (this version and the two textbook lanes) and
`runner/results/v2-heldout-main.json` (the version before filler words). The build log's results are in
`runner/results/v2-build.json`.

## Where things are

| path | what |
|---|---|
| `app.py` | the app: question in, memory fetches, the model answers from the notes |
| `memory.py` | the node memory itself |
| `runner/lanes/node_memory.py` | the adapter that plugs it into the runner |
| `runner/` | the runner, the marking rules and the two textbook lanes ([details](runner/README.md)) |
| `tom/` | the generators for Tom's log, and the frozen data |
| `view/` | the node and link viewer ([details](view/README.md)) |

## Known limitations

- **It is a pilot.** One synthetic person, 238 log entries, 26 evaluation questions asked at four points in time.
  The numbers are small.
- **It is blind to questions asked in other words.** The way into the memory is by shared words. A question that
  describes something without using the words of the note ("what did he nearly buy as a stopgap?") finds no
  starting point, so the memory says "I don't know" to something it holds. On the build log it refuses about four
  in ten questions that do have an answer; on those it does answer it is right about as often as the textbook lanes.
- **Cheap to ask, expensive to grow.** A question usually needs no embedding and hands the model a fraction of the
  text the textbook lanes do. But each new note is compared with every stored note, which grows with the square
  of the memory. Fine for a few hundred notes, a wall at a million.
- **It forgets too eagerly.** Every link fades each night whether or not it was ever useful, so by day 100 most
  of the memory is behind links too faint to walk. Its late answers are its weakest.
- **A near neighbour is caught by plain word rules, not by understanding.** Asked about an AMD GPU when only an
  Nvidia one exists, the memory refuses because "amd" matches nothing once filler words are dropped. A trap
  written in words the notes do use could still get in; in the app the system prompt is the second guard.
- **Thresholds were chosen on the build log.** The bar for linking two notes and the bar for answering are
  numbers picked while developing. On the heldout log the results kept their shape (see Results), which is
  one unseen log, not proof.
- **Related is not the same as similar.** Two notes written the same way about different parts can be linked.
- **Nothing is saved.** The memory is rebuilt from the log on every start.
- **The answer is only as good as the notes.** The model is told to use the fetched notes only; a wrong note
  gives a wrong answer said confidently.

## Future improvements

- Let meaning, not only shared words, find the starting notes, so a question asked in other words is not refused
- Walk more than one link from a starting note, and two gears of recall: a quick one along the strongest links,
  and a deep one that follows the thin threads
- A date range on each fact (when it started and stopped being true), so the memory itself can tell an old
  price from the current one
- Link a new note only against likely candidates instead of every stored note
- A bar for "close enough" that is derived from the memory itself instead of chosen by hand
- Save and load the memory, so nights can run as real nights
- A clarification step: when a question is too vague, ask before searching
- More than one synthetic life, and a real one

## Who wrote what

The node memory (`memory.py` and its adapter) and the system prompt are written by hand by the author. The
harness around them (Tom's log generators, the runner, the two textbook lanes, the app shell and the viewer) was
written with AI assistance and read by the author.

## Licence

MIT, see [LICENSE](LICENSE).
