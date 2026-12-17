# N.O.V.A. memory lab

**Note, Organise, Visit, Admit.** A memory that consolidates over nights.

| | what it does |
|---|---|
| **N**ote | stores what it is told, as nodes |
| **O**rganise | every night, links that were used grow stronger and the rest fade a little |
| **V**isit | to recall, it follows the links between nodes |
| **A**dmit | when nothing is close enough, it says "I don't know" |

So what is used often comes back fast, what was mentioned once is still findable, and a question with no answer
gets an honest "I don't know".

It is a capstone pilot for an AI bootcamp (December 2026), written solo. It is a pilot, not a product: the
numbers are small and the interesting part is the curve over days, not one score.

## The idea in one picture

Three memory systems ("lanes") read the same 100-day conversation log, one day at a time, and are asked the same
evaluation questions on day 10, 30, 60 and 100:

| lane | what it is |
|---|---|
| `plain-rag` | every message is a note with an embedding; a question fetches the closest few |
| `graph-rag` | the same store plus a graph of shared entities |
| `node-memory` | the system under test: nodes and links that change with use and with each night |

The two RAG lanes are textbook recipes, kept simple on purpose, so the system under test is compared against
something its author did not tune.

## The test data: Tom

Tom is a made-up engineer buying parts for a home server over 100 days. His log is synthetic, so every right
answer is known. Planted in it on purpose:

- things he checks daily (should come back at once)
- facts that change (a price that drops later: the newest one is the right one)
- something said once, early (a thin thread that should still be found)
- questions with no answer (a part he never priced, a part he never mentioned): the right reply is nothing

There are two logs made by the same recipe with different parts and prices: `build` for developing, and
`heldout` for the final numbers. Both were frozen with a date before the system under test was tuned
(`tom/data/v2/FROZEN.md`). The runner refuses the heldout folder unless `--final` is given.

## Run it

Python 3 and numpy, nothing else.

    python3 runner/run.py tom/data/v2/build                        # the two RAG lanes
    python3 runner/run.py tom/data/v2/build --lanes node-memory    # the system under test

The first run needs an embedding server (nomic-embed-text-v1.5 behind an OpenAI-style `/v1/embeddings`).
The address in `runner/embed.py` is a private one: **set `EMBED_URL` to your own**, for example

    EMBED_URL=http://localhost:8191/v1/embeddings python3 runner/run.py tom/data/v2/build

Results are written to `runner/results/v2-build.json`.

## Where things are

| path | what |
|---|---|
| `memory.py` | the node memory itself |
| `runner/lanes/node_memory.py` | the adapter that plugs it into the runner |
| `runner/` | the runner, the marking rules and the two RAG lanes ([details](runner/README.md)) |
| `tom/` | the generators for Tom's log, and the frozen data |
| `tom/view/build-log.md` | the build log in readable form |
| `view/` | a single-page viewer for nodes and links ([details](view/README.md)) |

## How it is marked

A question is right when all the notes that hold its answer were fetched (for a changed fact, the newest one),
or, for a question with no answer, when nothing was fetched. Besides right and wrong, each question records how
many notes were handed over, how many stored notes were examined, and the time taken. The full rules are in
`runner/README.md`.

## Who wrote what

The node memory (`memory.py` and its adapter) is written by hand by the author. The test harness around it
(Tom's log generators, the runner, the two RAG lanes and the viewer) was written with AI assistance and read
by the author.

## Licence

MIT, see [LICENSE](LICENSE).
