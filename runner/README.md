# The runner and the two textbook lanes

Feeds Tom's conversation log to every lane in date order, marks the lanes at days 10, 30, 60 and 100, and writes
the numbers to a JSON file a racing screen can read. Python 3 and numpy; nothing else.

## Run it

    python3 runner/run.py tom/data/v2/build                        # plain-rag and graph-rag
    python3 runner/run.py tom/data/v2/build --lanes node-memory    # only his lane
    python3 runner/run.py tom/data/v2/build --lanes plain-rag,graph-rag,plain-rag-no-replies

Results go to `runner/results/v2-build.json`. A run replaces only the lanes it ran; the others stay in the file.
The first run asks the embedding server and saves every vector in `runner/cache/` (not in git); later runs read
the cache and take about a second. The address in `runner/embed.py` is a private one on the author's network:
point it at your own server (nomic-embed-text-v1.5 behind an OpenAI-style `/v1/embeddings`) by setting `EMBED_URL`.
The heldout folder is refused unless `--final` is given: that is for Wednesday, with him.

## What happens, day by day

1. Each log entry in time order. A `tell` or `chatter` goes to `lane.tell(...)`. An `ask` goes to `lane.ask(...)`.
2. At the end of the day, `lane.night(date)`. Empty days get one too.
3. On day 10, 30, 60 and 100, after that day's night, the 26 marking questions go to `lane.probe(...)`.
   They are not in the log, and `probe` changes nothing.

A lane never sees the answers, the evidence ids or the timeline. It gets `ts`, `kind` and `text` of each entry,
an id for it, and the text of each marking question.

## The interface a lane offers

A class that can be built with no arguments, with a `name` and four methods. `note_id` is a text like `"060.2"`
(day 60, entry 2). `ts` is a text like `"2026-09-01T21:13:00+08:00"`. `date` is a text like `"2026-09-10"`.

| method | receives | returns |
|---|---|---|
| `tell(note_id, ts, kind, text)` | one tell or chatter entry; `kind` is `"tell"` or `"chatter"` | nothing |
| `ask(note_id, ts, text)` | one in-log question of Tom's | `{"notes": [...], "steps": [...]}` |
| `probe(text)` | one marking question | the same shape as `ask` |
| `night(date)` | the date of the day that just ended | nothing |

- `notes` is the list the lane hands over: `{"id": ..., "text": ..., "score": ...}` each, best first. An empty list
  means "I don't know". `id` is the id the lane was given in `tell`/`ask`, or `note_id + "r"` for a stored reply.
- `ask` also stores: the question as a note (id `note_id`) and the lane's own reply (id `note_id + "r"`).
  The reply is the question plus the fetched notes, quoted: `common.reply_text(question, notes)` writes it.
  The runner counts a fetched reply as having fetched the notes that ask returned.
- `probe` changes nothing in the lane: no note stored, nothing strengthened.
- `examined` is optional: an integer, the work count of that `ask` or `probe`: how many stored notes the lane
  examined (compared against the question or visited) to produce the answer. Missing means unknown. The runner
  copies it into each question's result and summarises it per checkpoint (see the results file).
- `steps` is optional: what the lane did, in order, for the racing screen; `common.Steps` makes the list
  (`what`, `detail`, `ids`, `t_ms` each).

`runner/lanes/node_memory.py` is his slot: the class `NodeMemoryLane`, registered as `node-memory`, with these
four methods raising "not written yet". `embed.py` (`embed_query`, `embed_document`) is there if a lane wants vectors.
The lab folder is on the import path, so the adapter can `import memory`.

## Marking (`marking.py`)

Each question has evidence: the log entries that hold the answer as of the checkpoint (or `unknown`).
- answer known: right when ALL evidence notes were fetched (for a changed price: the newest note; an old one is wrong)
- unknown and no note exists (the AMD GPU): right only when nothing was fetched
- unknown but the log mentions it (the power supply): right when nothing was fetched, or the mentions were fetched

Measured per question: notes fetched, tokens handed over (characters / 4), steps, time in ms
(`time_ms` = the lane itself, `embed_ms` = the embedding server time for the question, `total_ms` = both).

## The two lanes

- `plain-rag` (`lanes/plain_rag.py`): every message is a note with an embedding; a question fetches the best 5
  by cosine that score at least 0.55; none above that = "I don't know". `examined` = every stored note (the
  memory size at that moment).
- `graph-rag` (`lanes/graph_rag.py`): the same store plus a graph. Notes are linked to the entities they mention
  (names, models, abbreviations; simple rules, no model). Question: 3 vector hits are the seeds; notes sharing
  entities with a seed are neighbours and score the seed's score times the share of the seed's entity weight
  (rare entities weigh more; very common ones are ignored); best 5 at least 0.55. `examined` = every stored
  note (the seed scan) + for each seed, the neighbour notes scored from it (a note reached from two seeds counts twice).
- `plain-rag-no-replies`: plain RAG that does not store questions and replies. Not in the default run.

## The results file (`results/v2-build.json`)

    life, data, checkpoints, note
    lanes -> NAME ->
        checkpoints -> "10" | "30" | "60" | "100" -> summary, questions[26]
            question: id, kind, question, answer, evidence, fetched, correct, found, declined, n_notes, tokens,
                      time_ms, embed_ms, total_ms, n_steps, notes[{id,text,score}], steps[{t_ms,what,detail,ids}]
        log_asks      the 60 in-log asks, same fields plus day, ts and steps (including "store my reply")
        work          per checkpoint, next to `summary` and `questions`: memory_size (notes the lane holds, from
                      `lane.notes` if it has that list, else null), questions, mean_examined, median_examined,
                      and by_kind -> KIND -> the same three numbers (null when the lane did not report `examined`)
                      each question also has `examined`
        timing_ms     time spent in tell / ask / night over the whole run
        log_asks_correct
