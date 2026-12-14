#!/usr/bin/env python3
"""The runner: feeds Tom's log to each lane in date order and marks the lanes at days 10, 30, 60 and 100.

    python3 runner/run.py tom/data/v2/build                        # plain-rag and graph-rag
    python3 runner/run.py tom/data/v2/build --lanes node-memory    # only his lane (merged into the same results file)

Day by day, for every lane:
  - each log entry in time order: a tell or chatter goes to lane.tell(), an ask goes to lane.ask()
  - at the end of the day: lane.night(date)    (empty days too)
  - on a checkpoint day, after the night: the 26 marking questions go to lane.probe(), which changes nothing
The marking questions are never in the log. See runner/README.md for the interface and the results file.

The heldout life is refused unless --final is given. That run is for Wednesday, with him.
"""
import argparse
import json
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))        # the lab folder, so a lane can `import memory`

import embed                                # noqa: E402
from lanes import LANES                     # noqa: E402
from marking import mark                    # noqa: E402


def read_json(path):
    with open(path) as f:
        return json.load(f)


def read_log(path):
    with open(path) as f:
        return [json.loads(line) for line in f]


def timed(function, *args):
    """Call function(*args). Returns (result, milliseconds the lane itself took, milliseconds the embedding took).
    The embedding time is what the server took when the text was first embedded (the cache remembers it); time
    spent waiting on the server right now is taken out of the first number, so a cold cache changes nothing."""
    embed.take_ms()
    start = time.perf_counter()
    result = function(*args)
    wall = (time.perf_counter() - start) * 1000
    embed_ms, live_ms = embed.take_ms()
    return result, wall - live_ms, embed_ms


def note_summary(notes):
    return [{"id": n["id"], "text": n["text"], "score": n.get("score")} for n in notes]


def one_result(item, answer, evidence, outcome, ms, embed_ms, reply_quotes):
    notes = outcome["notes"]
    steps = outcome.get("steps")
    result = {"id": item["id"], "kind": item["kind"], "question": item["question"], "answer": answer,
              "evidence": evidence}
    result.update(mark(answer, evidence, notes, reply_quotes))
    result.update({"time_ms": round(ms, 2), "embed_ms": round(embed_ms, 2),
                   "total_ms": round(ms + embed_ms, 2), "examined": outcome.get("examined"), "n_steps": len(steps) if steps is not None else None,
                   "notes": note_summary(notes), "steps": steps})
    return result


def summarise(results):
    """Numbers for one checkpoint: how many right, by kind, and what it cost."""
    by_kind = {}
    for r in results:
        right, total = by_kind.get(r["kind"], (0, 0))
        by_kind[r["kind"]] = (right + r["correct"], total + 1)
    steps = [r["n_steps"] for r in results if r["n_steps"] is not None]
    return {
        "correct": sum(r["correct"] for r in results),
        "questions": len(results),
        "by_kind": {k: {"correct": c, "questions": n} for k, (c, n) in by_kind.items()},
        "mean_notes": round(statistics.mean(r["n_notes"] for r in results), 2),
        "mean_tokens": round(statistics.mean(r["tokens"] for r in results), 1),
        "median_total_ms": round(statistics.median(r["total_ms"] for r in results), 2),
        "mean_steps": round(statistics.mean(steps), 2) if steps else None,
    }


def work_summary(results, memory_size):
    """The work count of one checkpoint: memory size, and notes examined per marking question (None = unknown)."""
    def stats(rs):
        values = [r["examined"] for r in rs if r.get("examined") is not None]
        if not values:
            return {"questions": len(rs), "mean_examined": None, "median_examined": None}
        return {"questions": len(rs), "mean_examined": round(statistics.mean(values), 2),
                "median_examined": statistics.median(values)}
    out = {"memory_size": memory_size}
    out.update(stats(results))
    kinds = sorted({r["kind"] for r in results})
    out["by_kind"] = {k: stats([r for r in results if r["kind"] == k]) for k in kinds}
    return out


def run_lane(lane, log, questions, asks_truth, meta):
    checkpoints = meta["ask_days"]
    start = date.fromisoformat(meta["start"])
    by_day = {}
    for entry in log:
        by_day.setdefault(entry["day"], []).append(entry)

    reply_quotes = {}           # reply id -> ids of the notes it quoted
    log_asks = []
    out = {"checkpoints": {}, "log_asks": log_asks,
           "timing_ms": {"tell": 0.0, "ask": 0.0, "night": 0.0, "tell_embed": 0.0}}

    for day in range(1, meta["days"] + 1):
        for entry in by_day.get(day, []):
            note_id = f"{entry['day']:03d}.{entry['n']}"
            if entry["kind"] == "ask":
                outcome, ms, embed_ms = timed(lane.ask, note_id, entry["ts"], entry["text"])
                reply_quotes[note_id + "r"] = [n["id"] for n in outcome["notes"]]
                truth = asks_truth[note_id]
                item = {"id": note_id, "kind": "in-log ask", "question": entry["text"]}
                log_asks.append(one_result(item, truth["answer"], truth["evidence"], outcome, ms, embed_ms,
                                           reply_quotes))
                log_asks[-1].update({"day": day, "ts": entry["ts"]})
                out["timing_ms"]["ask"] += ms
            else:
                _, ms, embed_ms = timed(lane.tell, note_id, entry["ts"], entry["kind"], entry["text"])
                out["timing_ms"]["tell"] += ms
                out["timing_ms"]["tell_embed"] += embed_ms
        _, ms, _ = timed(lane.night, (start + timedelta(days=day - 1)).isoformat())
        out["timing_ms"]["night"] += ms

        if day in checkpoints:
            results = []
            for q in questions:
                truth = q["as_of"][str(day)]
                outcome, ms, embed_ms = timed(lane.probe, q["question"])
                results.append(one_result(q, truth["answer"], truth["evidence"], outcome, ms, embed_ms, reply_quotes))
            out["checkpoints"][str(day)] = {"summary": summarise(results), "questions": results,
                                           "work": work_summary(results, len(lane.notes) if hasattr(lane, "notes") else None)}

    out["timing_ms"] = {k: round(v, 1) for k, v in out["timing_ms"].items()}
    out["log_asks_correct"] = {"correct": sum(r["correct"] for r in log_asks), "asks": len(log_asks)}
    return out


def print_table(life, lanes_out, checkpoints):
    print(f"\nlife: {life}   right answers out of the marking questions (mean notes fetched / mean tokens / median ms incl. embedding)")
    print(f"{'lane':<13}" + "".join(f"{'day ' + str(d):>26}" for d in checkpoints))
    for name, out in lanes_out.items():
        row = f"{name:<13}"
        for d in checkpoints:
            s = out["checkpoints"][str(d)]["summary"]
            cell = f"{s['correct']}/{s['questions']}  {s['mean_notes']:.1f} / {s['mean_tokens']:.0f} / {s['median_total_ms']:.1f}"
            row += f"{cell:>26}"
        print(row)
    for name, out in lanes_out.items():
        print(f"{name}: in-log asks fetched right {out['log_asks_correct']['correct']}/{out['log_asks_correct']['asks']}")


def main():
    parser = argparse.ArgumentParser(description="Run the lanes over Tom's conversation log.")
    parser.add_argument("data", help="a data folder, e.g. tom/data/v2/build")
    parser.add_argument("--lanes", default="plain-rag,graph-rag", help="comma list; known: " + ", ".join(LANES))
    parser.add_argument("--out", help="results file (default runner/results/v2-build.json)")
    parser.add_argument("--final", action="store_true", help="needed for the heldout folder (Wednesday, with him)")
    args = parser.parse_args()

    embed.preload()
    folder = Path(args.data).resolve()
    if folder.name == "heldout" and not args.final:
        sys.exit("heldout is only run on the final run with him: add --final")
    log = read_log(folder / "log.jsonl")
    questions = read_json(folder / "questions.json")
    asks_truth = read_json(folder / "asks_truth.json")
    meta = read_json(folder / "timeline.json")      # the runner reads only: life, start, days, ask_days

    out_path = Path(args.out) if args.out else HERE / "results" / f"{folder.parent.name}-{folder.name}.json"
    results = read_json(out_path) if out_path.exists() else {"lanes": {}}
    results.update({"life": meta["life"], "data": str(args.data), "checkpoints": meta["ask_days"],
                    "note": "marking questions are asked after the night of the checkpoint day"})

    for name in args.lanes.split(","):
        name = name.strip()
        if name not in LANES:
            sys.exit(f"unknown lane {name!r}; known: {', '.join(LANES)}")
        start = time.perf_counter()
        try:
            results["lanes"][name] = run_lane(LANES[name](), log, questions, asks_truth, meta)
        except NotImplementedError as why:
            print(f"{name}: skipped ({why})")
            continue
        print(f"{name}: done in {time.perf_counter() - start:.1f} s")

    out_path.parent.mkdir(exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    shown = {n: o for n, o in results["lanes"].items() if n in [x.strip() for x in args.lanes.split(",")]}
    if shown:
        print_table(meta["life"], shown, meta["ask_days"])
    print(f"results: {out_path}")


if __name__ == "__main__":
    main()
