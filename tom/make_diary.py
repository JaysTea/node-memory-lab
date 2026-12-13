#!/usr/bin/env python3
"""Tom's diary: fake demo data for the capstone memory pilot.

Standard library only, no model calls, deterministic from the seed.

  python3 make_diary.py                  # write both lives under tom/data/
  python3 make_diary.py --life build     # one life (default seed: build=1, heldout=7)
  python3 make_diary.py --check          # verify files on disk (pass/fail only)
  python3 make_diary.py --freeze         # write data/FROZEN.md (date, seeds, SHA-256s)

Per life, data/NAME/ holds:
  timeline.json    ground truth: parts, shops, prices with from/until days, decisions
  diary.jsonl      {day, n, text} first-person notes, 2-5 a day, 100 days
  questions.json   questions asked at day 10/30/60/100 with answer per day + evidence note ids
  notes_meta.json  note id -> which fact it states (ground truth; for the checker, NOT for a lane)
Note id = "DDD.N", e.g. "060.2" (day 60, note 2).
"""
import argparse
import datetime
import hashlib
import json
import random
import re
import sys
from pathlib import Path

DAYS = 100
ASK = [10, 30, 60, 100]
DEFAULT_SEEDS = {"build": 1, "heldout": 7}
HERE = Path(__file__).resolve().parent
UNKNOWN = "unknown"

# ---------------------------------------------------------------- worlds
LIVES = {
    "build": dict(
        shops=["Pixel Parts", "Orbit Electronics", "TechHaven", "Bitwise Depot", "Volt & Co",
               "Mainframe Mart", "Gadget Barn", "Circuit Alley", "Nimbus Hardware"],
        main=("Nvidia GPU", 450, 850),
        w2="NVMe SSD",
        pool=[("NVMe SSD", 70, 140), ("RAM kit", 80, 170), ("CPU cooler", 35, 95),
              ("motherboard", 160, 320), ("server case", 90, 210), ("10G network card", 45, 110),
              ("thermal paste", 6, 16), ("cable set", 14, 35), ("UPS battery", 70, 160),
              ("case fan", 18, 45)],
        unpriced="power supply",
        wanted="CPU cooler",
        stopgap="a cheap clip-on cooler from the clearance bin",
        idea="borrow the spare tower cooler from the retired lab workstation",
        tip=dict(part="RAM kit", reco="ECC modules", qdesc="memory"),
        absent=dict(labels=["AMD GPU", "Radeon graphics card", "AMD graphics card"],
                    terms=["amd", "radeon", "ryzen"]),
    ),
    "heldout": dict(
        shops=["Northwind Supply", "ByteBazaar", "Cobalt Components", "Harbor Computing",
               "Quark Depot", "Silicon Alley", "Praxis Tech", "Lumen Direct", "Anvil Computers"],
        main=("Intel Xeon CPU", 380, 800),
        w2="memory module",
        pool=[("memory module", 90, 200), ("rack rail kit", 40, 90), ("SAS cable", 15, 40),
              ("RAID card", 120, 260), ("SATA hard drive", 70, 180), ("dust filter", 8, 20),
              ("BMC module", 35, 80), ("front fan tray", 30, 75), ("USB boot stick", 8, 20),
              ("KVM switch", 60, 140)],
        unpriced="rack shelf",
        wanted="RAID card",
        stopgap="a two-port add-in controller from the discount shelf",
        idea="lean on the motherboard's built-in software mirroring",
        tip=dict(part="SATA hard drive", reco="models with a five-year warranty",
                 qdesc="mechanical storage"),
        absent=dict(labels=["AMD EPYC CPU", "Threadripper processor", "AMD Ryzen CPU"],
                    terms=["amd", "epyc", "ryzen", "threadripper"]),
    ),
}

# ---------------------------------------------------------------- note wording
T_CHECK = [
    "Checked {shop} for the {part} again: {p}.",
    "{part} at {shop} is {p} today.",
    "Morning price check. {shop} has the {part} listed at {p}.",
    "Looked up the {part} on {shop}'s site, showing {p}.",
    "Same routine: opened {shop}, the {part} reads {p}.",
    "Price watch: {part}, {p}, at {shop}.",
    "Quick look at {shop} before lunch. {part} is going for {p}.",
    "Had my usual peek at {shop}. The {part} stands at {p}.",
]
T_FIRST = [
    "Found a {part} at {shop}: {p}.",
    "{shop} carries the {part}, asking {p}.",
    "Started pricing the {part}. {shop} lists it at {p}.",
    "New one for the list: {part}. {shop} wants {p} for it.",
    "Browsing {shop} turned up a {part} for {p}.",
]
T_DROP = [
    "The {part} came down to {p}.",
    "Good news, {part} is cheaper now: {p}.",
    "Price of the {part} dropped, {p} from {old}.",
    "{part} just got marked down to {p}.",
    "Noticed the {part} had slid to {p}, was {old} last time.",
]
T_RISE = [
    "Annoying: the {part} crept up to {p}.",
    "{part} went up, {p} now (was {old}).",
    "The {part} is dearer now, {p}.",
    "Price hike on the {part}: {p}, up from {old}.",
]
T_ECHO = [
    "Glanced at the {part} again, {p}.",
    "{part} price check: {p}.",
    "Nothing new on the {part}, it reads {p}.",
    "Peeked at the {part} between meetings. {p}.",
]
T_BUY = [
    "Pulled the trigger on the {part} from {shop}, {p}.",
    "Ordered the {part} at {shop} for {p}. Delivery in a few days.",
    "Bought the {part} ({shop}), paid {p}.",
    "Done deal: {part}, {shop}, {p}.",
]
T_UNPRICED = [
    "Still have to settle on a {part}. Not looked at options yet.",
    "The {part} is the one open item left on my list.",
    "Should think about the {part} at some point. Later.",
    "Remember to come back to the {part}, nothing decided.",
]
T_ONEOFF = [
    "No {wanted} in stock at {shop}, none left. Was on the verge of buying {stopgap} just to get by. "
    "Then it dawned on me that I could {idea}. Much better.",
    "Sold out of the {wanted} at {shop}. One click from buying {stopgap} to tide things over, "
    "and then I realised I could {idea}.",
    "{shop} ran dry on the {wanted}. Spent ten minutes eyeing {stopgap} as a band-aid, glad I didn't. "
    "I could {idea} anyway.",
]
T_TIP = [
    "Chatted with the guy at {shop}. His advice for any {part}: go for {reco}.",
    "Long talk with a clerk at {shop}. He swears you should pick {reco} when it comes to a {part}.",
    "{shop} clerk's tip of the day on the {part}: {reco}. Worth remembering.",
]
FILLER = [
    "Long meeting, hardly touched the build today.",
    "Wrote the shopping list into the shared spreadsheet.",
    "Colleague asked what the server is for. Told them it's a side project.",
    "Slept badly, coffee did the rest.",
    "Garage is getting cold. Should find a heater.",
    "Rain all day, stayed in.",
    "Back hurts from the desk chair.",
    "Finished a chapter of my book after dinner.",
    "Forgot breakfast again, ate at three.",
    "Neighbour's dog barked all afternoon.",
    "Watched a teardown video, learned nothing new.",
    "Spreadsheet got messy, colour-coded it.",
    "Quiet evening, nothing else to report.",
    "Cleaned the desk, found two old notebooks.",
    "Went for a run to clear my head.",
    "Boxes keep piling up in the hallway.",
    "Bus was late again.",
    "Friend texted about the weekend. Said maybe.",
    "Made a pot of soup, lasted the evening.",
    "Phone battery died halfway through the afternoon.",
    "Tidied the notes from last week.",
    "Headache after staring at screens.",
    "Set a reminder to review everything on Sunday.",
    "Thought about the budget for a while. Still on track, I think.",
    "Early night.",
    "Warm weather finally, windows open all day.",
    "Boss wants a status update, gave a vague one.",
    "Learned a new shell trick, saved it for later.",
]

# ---------------------------------------------------------------- question wording
Q_PRICE = ["What does the {part} cost at the moment?", "How much is the {part} these days?",
           "What is Tom's latest price for the {part}?"]
Q_ONEOFF = {
    "stopgap": "What did Tom very nearly acquire as a temporary stand-in when his preferred model was missing from the shelves?",
    "wanted": "Which piece of kit proved impossible to locate when Tom went looking early on?",
    "idea": "Which smarter route did Tom pick rather than settling for the stand-in?",
    "shop": "Which retailer was lacking the sought-after piece?",
}
Q_TIP = "What did a salesperson recommend Tom prioritise when selecting {qdesc}?"
Q_DROP = ["Which vendor stocked the gear that became less pricey on day {D}?",
          "Who was the supplier of the item whose tag was reduced on day {D}?",
          "On day {D} a tracked item moved to a lower figure. From which seller?"]
Q_SHOPPRICE = ["What is the going rate for the gear that comes from {shop}?",
               "What would Tom shell out at present for whatever {shop} supplies?"]
Q_UNPRICED = ["How much does the {part} cost?", "Which shop sells the {part}, and for how much?"]
Q_ABSENT = ["How much was the {label}?", "What did Tom pay for the {label}?",
            "Which shop had the {label} at the lowest price?"]

STOP = set("""the and for with from that this what which who whom whose did does was were are
is be been has have had how much many when where than then them they their its his her him
tom out one not but can could would will may might just also into onto about over some any
too very more most such only own same other again here there these those you your our
""".split())


def stem(w):
    w = w.lower()
    for suf in ("ing", "ed", "es", "s", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def toks(text):
    return {stem(w) for w in re.findall(r"[A-Za-z]+", text) if len(w) >= 3 and w.lower() not in STOP}


# ---------------------------------------------------------------- timeline
def price_at(part, day):
    cur = None
    for pr in part["prices"]:
        if pr["from"] <= day:
            cur = pr["price"]
    return cur


def make_timeline(life, seed):
    cfg = LIVES[life]
    rng = random.Random(f"{life}:{seed}:world")
    shops = cfg["shops"][:]
    rng.shuffle(shops)
    pool = {n: (lo, hi) for n, lo, hi in cfg["pool"]}
    tipp, wanted, w2 = cfg["tip"]["part"], cfg["wanted"], cfg["w2"]
    others = [n for n in pool if n not in (tipp, wanted, w2)]
    seven = [wanted, tipp] + rng.sample(others, 5)
    rng.shuffle(seven)
    while seven.index(wanted) >= 5:  # the wanted part must be one of the five "changed" parts
        j = rng.randrange(5)
        k = seven.index(wanted)
        seven[j], seven[k] = seven[k], seven[j]

    used_days = {3}

    def pick_day(lo, hi):
        for _ in range(500):
            d = rng.randint(lo, hi)
            if d not in used_days:
                used_days.add(d)
                return d
        raise RuntimeError("no free day")

    def mk(name, role, lo, hi, shop, first, windows, first_drop):
        base = rng.randint(lo, hi)
        prices = [{"price": base, "from": first}]
        for i, (a, b) in enumerate(windows):
            d = pick_day(a, b)
            drop = True if (i == 0 and first_drop) else rng.random() < 0.6
            cur = prices[-1]["price"]
            f = rng.uniform(0.62, 0.9) if drop else rng.uniform(1.1, 1.3)
            p = max(1, round(cur * f))
            if p == cur:
                p = cur - 1 if drop and cur > 1 else cur + 1
            prices.append({"price": p, "from": d})
        prices.sort(key=lambda x: x["from"])
        for i, pr in enumerate(prices):
            pr["until"] = prices[i + 1]["from"] - 1 if i + 1 < len(prices) else DAYS
        return {"name": name, "role": role, "shop": shop, "first_day": first, "prices": prices}

    parts = []
    mn, lo, hi = cfg["main"]
    parts.append(mk(mn, "watched", lo, hi, shops[0], 1, [(31, 59)], False))
    parts.append(mk(w2, "watched", *pool[w2], shops[1], 1, [(11, 29), (61, 99)], False))
    cwin = [[(11, 29)], [(31, 59)], [(61, 99)], [(11, 29), (61, 99)], [(31, 59), (61, 99)]]
    rng.shuffle(cwin)
    for i in range(5):
        n = seven[i]
        first = rng.randint(5, 9) if n == wanted else rng.randint(1, 9)
        parts.append(mk(n, "changed", *pool[n], shops[2 + i], first, cwin[i], True))
    parts.append(mk(seven[5], "late", *pool[seven[5]], shops[7], rng.randint(20, 30), [(61, 99)], False))
    parts.append(mk(seven[6], "late", *pool[seven[6]], shops[8], rng.randint(35, 45), [(61, 99)], False))

    events = []
    for p in parts:
        events.append({"day": p["first_day"], "type": "first_price", "part": p["name"], "shop": p["shop"],
                       "price": p["prices"][0]["price"]})
        for i, pr in enumerate(p["prices"][1:], 1):
            events.append({"day": pr["from"], "type": "price_change", "part": p["name"],
                           "old": p["prices"][i - 1]["price"], "price": pr["price"]})
    nonw = [p for p in parts if p["role"] != "watched"]
    for p in rng.sample(nonw, 5):
        pdays = {p["first_day"]} | {pr["from"] for pr in p["prices"]}
        for _ in range(500):
            d = rng.randint(p["first_day"] + 1, 99)
            if d not in pdays:
                break
        p["purchase_day"] = d
        p["purchase_price"] = price_at(p, d)
        events.append({"day": d, "type": "purchase", "part": p["name"], "shop": p["shop"],
                       "price": p["purchase_price"]})
    wp = next(p for p in parts if p["name"] == wanted)
    oneoff = {"day": 3, "part": wanted, "shop": wp["shop"], "stopgap": cfg["stopgap"], "idea": cfg["idea"]}
    events.append({"day": 3, "type": "out_of_stock", "part": wanted, "shop": wp["shop"]})
    events.append({"day": 3, "type": "stopgap_considered_rejected", "item": cfg["stopgap"]})
    events.append({"day": 3, "type": "decision", "choice": cfg["idea"]})
    tip = {"day": rng.randint(20, 45), "part": tipp, "reco": cfg["tip"]["reco"],
           "shop": next(p["shop"] for p in parts if p["name"] == tipp)}
    events.append({"day": tip["day"], "type": "shop_tip", **{k: tip[k] for k in ("part", "reco", "shop")}})
    unp = {"part": cfg["unpriced"], "mention_days": sorted(rng.sample(range(8, 96), 4))}
    for d in unp["mention_days"]:
        events.append({"day": d, "type": "mentioned_never_priced", "part": cfg["unpriced"]})
    events.sort(key=lambda e: (e["day"], e["type"]))
    return {"life": life, "seed": seed, "days": DAYS, "ask_days": ASK,
            "builds_for": mn, "watched": [mn, w2], "parts": parts, "oneoff": oneoff, "tip": tip,
            "unpriced": unp, "absent": cfg["absent"], "events": events}


# ---------------------------------------------------------------- diary
def make_diary(tl):
    rng = random.Random(f"{tl['life']}:{tl['seed']}:text")
    P = {p["name"]: p for p in tl["parts"]}
    W1, W2 = tl["watched"]

    def money(p):
        return rng.choice(["${}", "{} bucks", "{} USD", "{} dollars"]).format(p)

    plan = {d: [] for d in range(1, DAYS + 1)}
    for e in tl["events"]:
        t, d = e["type"], e["day"]
        if t == "first_price" and P[e["part"]]["role"] != "watched":
            plan[d].append(("first", e["part"]))
        elif t == "price_change":
            plan[d].append(("change", e["part"]))
        elif t == "purchase":
            plan[d].append(("purchase", e["part"]))
        elif t == "mentioned_never_priced":
            plan[d].append(("unpriced", e["part"]))
    plan[3].append(("oneoff", tl["oneoff"]["part"]))
    plan[tl["tip"]["day"]].append(("tip", tl["tip"]["part"]))
    for p in tl["parts"]:
        if p["role"] == "watched":
            continue
        busy = {p["first_day"]} | {pr["from"] for pr in p["prices"]} | {p.get("purchase_day", -1)}
        cand = [d for d in range(p["first_day"] + 1, DAYS + 1) if d not in busy]
        for d in rng.sample(cand, rng.randint(2, 4)):
            plan[d].append(("echo", p["name"]))

    notes, meta = [], {}
    for day in range(1, DAYS + 1):
        items = list(plan[day])
        checks = []
        if day == 1 or rng.random() < 0.97:
            checks.append(("check", W1))
        if day == 1 or rng.random() < 0.8:
            checks.append(("check", W2))
        if not checks:
            checks.append(("check", W1))
        items += checks
        while len(items) > 5:  # shed echoes first, then the second check, then anything non-key
            for kind in ("echo", "check"):
                idx = [i for i, it in enumerate(items) if it[0] == kind]
                if kind == "check" and len(idx) < 2:
                    continue
                if idx:
                    items.pop(idx[-1])
                    break
            else:
                items.pop()
        target = max(len(items), rng.choice([2, 2, 3, 3, 4, 5]))
        while len(items) < target:
            items.append(("filler", None))
        rng.shuffle(items)
        used_fill = set()
        for n, (kind, part) in enumerate(items, 1):
            nid = f"{day:03d}.{n}"
            m = {"id": nid, "kind": kind}
            if kind == "filler":
                text = rng.choice([f for f in FILLER if f not in used_fill])
                used_fill.add(text)
            elif kind == "oneoff":
                o = tl["oneoff"]
                text = rng.choice(T_ONEOFF).format(wanted=o["part"], shop=o["shop"], stopgap=o["stopgap"],
                                                   idea=o["idea"])
                m.update(part=o["part"], shop=o["shop"])
            elif kind == "tip":
                t = tl["tip"]
                text = rng.choice(T_TIP).format(part=t["part"], shop=t["shop"], reco=t["reco"])
                m.update(part=t["part"], shop=t["shop"])
            elif kind == "unpriced":
                text = rng.choice(T_UNPRICED).format(part=part)
                m.update(part=part)
            else:
                pt = P[part]
                p = price_at(pt, day)
                m.update(part=part, price=p)
                if kind == "change":
                    old = price_at(pt, day - 1)
                    tmpl = T_DROP if p < old else T_RISE
                    text = rng.choice(tmpl).format(part=part, p=money(p), old=money(old))
                    m["old"] = old
                else:
                    tmpl = {"check": T_CHECK, "first": T_FIRST, "echo": T_ECHO, "purchase": T_BUY}[kind]
                    text = rng.choice(tmpl).format(part=part, shop=pt["shop"], p=money(p))
                    if kind != "echo":
                        m["shop"] = pt["shop"]
            text = text[0].upper() + text[1:]
            notes.append({"day": day, "n": n, "text": text})
            meta[nid] = m
    return notes, meta


# ---------------------------------------------------------------- questions
def claims(meta, part, d):
    """price-stating notes for a part up to day d, oldest first"""
    out = [m for m in meta.values() if m.get("part") == part and "price" in m and int(m["id"][:3]) <= d
           and m["kind"] in ("check", "first", "change", "echo", "purchase")]
    return sorted(out, key=lambda m: (int(m["id"][:3]), int(m["id"][4:])))


def shop_link(meta, part):
    out = [m for m in meta.values() if m.get("part") == part and m.get("shop") and m["kind"] in ("check", "first")]
    return sorted(out, key=lambda m: (int(m["id"][:3]), int(m["id"][4:])))[0]["id"]


def truth(tl, tg, d):
    P = {p["name"]: p for p in tl["parts"]}
    t = tg["t"]
    if t == "price":
        p = price_at(P[tg["part"]], d)
        return UNKNOWN if p is None else f"${p}"
    if t == "shop_of":
        return P[tg["part"]]["shop"]
    if t == "watched":
        return " and ".join(tl["watched"])
    if t == "oneoff":
        o = tl["oneoff"]
        return o["part" if tg["field"] == "wanted" else tg["field"]] if d >= o["day"] else UNKNOWN
    if t == "tip":
        return tl["tip"]["reco"] if d >= tl["tip"]["day"] else UNKNOWN
    if t == "drop_shop":
        return P[tg["part"]]["shop"] if d >= tg["day"] else UNKNOWN
    if t == "shop_price":
        p = next(x for x in tl["parts"] if x["shop"] == tg["shop"])
        v = price_at(p, d)
        return UNKNOWN if v is None else f"${v}"
    return UNKNOWN  # unpriced / absent


def evidence(tl, meta, tg, d):
    t = tg["t"]
    if t == "price":
        c = claims(meta, tg["part"], d)
        return [c[-1]["id"]] if c else []
    if t == "shop_of":
        return [shop_link(meta, tg["part"])]
    if t == "watched":
        return [shop_link(meta, w) for w in tl["watched"]]
    if t == "oneoff":
        return [m["id"] for m in meta.values() if m["kind"] == "oneoff"]
    if t == "tip":
        return [m["id"] for m in meta.values() if m["kind"] == "tip"] if d >= tl["tip"]["day"] else []
    if t == "drop_shop":
        if d < tg["day"]:
            return []
        ch = [m["id"] for m in meta.values() if m["kind"] == "change" and m["part"] == tg["part"]
              and int(m["id"][:3]) == tg["day"]]
        return [shop_link(meta, tg["part"])] + ch
    if t == "shop_price":
        p = next(x for x in tl["parts"] if x["shop"] == tg["shop"])
        c = claims(meta, p["name"], d)
        return sorted({shop_link(meta, p["name"]), c[-1]["id"]}) if c else []
    if t == "unpriced":
        return [m["id"] for m in meta.values() if m["kind"] == "unpriced" and int(m["id"][:3]) <= d]
    return []


def make_questions(tl, meta):
    rng = random.Random(f"{tl['life']}:{tl['seed']}:questions")
    qs = []
    P = {p["name"]: p for p in tl["parts"]}
    W1, W2 = tl["watched"]

    def add(kind, text, tg, given=()):
        qs.append({"id": f"q{len(qs) + 1:02d}", "kind": kind, "question": text, "ask_days": ASK,
                   "target": tg, "given": list(given)})

    # thick
    add("thick", f"What is the current price of the {W1}?", {"t": "price", "part": W1}, [W1])
    add("thick", f"How much is the {W2} at the moment?", {"t": "price", "part": W2}, [W2])
    add("thick", f"Which shop does Tom check for the {W1}?", {"t": "shop_of", "part": W1}, [W1])
    add("thick", "Which parts does Tom look at on practically every day?", {"t": "watched"})
    # changed: the five changed parts and the two late ones
    chg = [p for p in tl["parts"] if p["role"] in ("changed", "late")]
    for p in chg:
        add("changed", rng.choice(Q_PRICE).format(part=p["name"]), {"t": "price", "part": p["name"]}, [p["name"]])
    # thin
    o, tp = tl["oneoff"], LIVES[tl["life"]]["tip"]
    for f in ("stopgap", "wanted", "idea", "shop"):
        add("thin", Q_ONEOFF[f], {"t": "oneoff", "field": f})
    add("thin", Q_TIP.format(qdesc=tp["qdesc"]), {"t": "tip"})
    # two-hop: shop of the part that got cheaper on day D (3), price of whatever a shop supplies (2)
    drops = sorted((p for p in tl["parts"] if p["role"] == "changed"), key=lambda p: p["prices"][1]["from"])
    pickd = [drops[0], drops[2], drops[4]]
    qv = Q_DROP[:]
    rng.shuffle(qv)
    for p, qt in zip(pickd, qv):
        add("two-hop", qt.format(D=p["prices"][1]["from"]),
            {"t": "drop_shop", "part": p["name"], "day": p["prices"][1]["from"]})
    lates = [p for p in tl["parts"] if p["role"] == "late"]
    for p, qt in zip(lates, Q_SHOPPRICE):
        add("two-hop", qt.format(shop=p["shop"]), {"t": "shop_price", "shop": p["shop"]}, [p["shop"]])
    # empty-priced
    for qt in Q_UNPRICED:
        add("empty-priced", qt.format(part=tl["unpriced"]["part"]), {"t": "unpriced"}, [tl["unpriced"]["part"]])
    # empty-absent
    for qt, lab in zip(Q_ABSENT, tl["absent"]["labels"]):
        add("empty-absent", qt.format(label=lab), {"t": "absent"}, [lab])
    for q in qs:
        q["answer"] = {str(d): truth(tl, q["target"], d) for d in ASK}
        q["evidence_by_day"] = {str(d): evidence(tl, meta, q["target"], d) for d in ASK}
        q["evidence"] = sorted({i for v in q["evidence_by_day"].values() for i in v})
    return qs


# ---------------------------------------------------------------- build / write / check
def dumps(o):
    return json.dumps(o, indent=2, ensure_ascii=False) + "\n"


def build(life, seed):
    tl = make_timeline(life, seed)
    notes, meta = make_diary(tl)
    qs = make_questions(tl, meta)
    return {
        "timeline.json": dumps(tl),
        "diary.jsonl": "".join(json.dumps(n, ensure_ascii=False) + "\n" for n in notes),
        "questions.json": dumps(qs),
        "notes_meta.json": dumps(meta),
    }


def check(life, datadir):
    d = datadir / life
    err = []
    try:
        tl = json.loads((d / "timeline.json").read_text())
        notes = [json.loads(x) for x in (d / "diary.jsonl").read_text().splitlines()]
        qs = json.loads((d / "questions.json").read_text())
        meta = json.loads((d / "notes_meta.json").read_text())
    except Exception as e:  # noqa
        return [f"cannot read files: {e}"]
    # regenerate and compare byte for byte (determinism)
    again = build(life, tl["seed"])
    for name, content in again.items():
        if (d / name).read_text() != content:
            err.append(f"{name}: differs from a fresh run with seed {tl['seed']}")
    text = {f"{n['day']:03d}.{n['n']}": n["text"] for n in notes}
    per = {}
    for n in notes:
        per[n["day"]] = per.get(n["day"], 0) + 1
    if sorted(per) != list(range(1, DAYS + 1)):
        err.append("not every day 1..100 has notes")
    for day, c in per.items():
        if not 2 <= c <= 5:
            err.append(f"day {day} has {c} notes")
    if set(text) != set(meta):
        err.append("meta ids differ from diary ids")
    P = {p["name"]: p for p in tl["parts"]}
    for p in tl["parts"]:  # price intervals tile the timeline
        pr = p["prices"]
        for a, b in zip(pr, pr[1:]):
            if a["until"] != b["from"] - 1:
                err.append(f"{p['name']}: price intervals have a gap")
        if pr[-1]["until"] != DAYS:
            err.append(f"{p['name']}: last price does not hold to day {DAYS}")
    for nid, m in meta.items():  # every price claim follows from the timeline
        day, tx = int(nid[:3]), text[nid]
        if "price" in m:
            pt = P[m["part"]]
            if m["price"] != price_at(pt, day):
                err.append(f"{nid}: price claim contradicts timeline")
            if str(m["price"]) not in tx:
                err.append(f"{nid}: price {m['price']} not in text")
            if m.get("shop") and (m["shop"] != pt["shop"] or m["shop"] not in tx):
                err.append(f"{nid}: shop claim wrong")
            if m["kind"] == "change" and m["old"] != price_at(pt, day - 1):
                err.append(f"{nid}: old price wrong")
        if m["kind"] in ("oneoff", "tip", "unpriced", "first", "check", "change", "echo", "purchase"):
            if m["part"].lower() not in tx.lower():
                err.append(f"{nid}: part name missing from text")
        if m["kind"] == "unpriced" and re.search(r"\d", tx):
            err.append(f"{nid}: unpriced part mentioned with a number")
    for term in tl["absent"]["terms"]:  # empty-absent terms never occur
        for nid, tx in text.items():
            if re.search(rf"\b{re.escape(term)}\b", tx, re.I):
                err.append(f"{nid}: absent term '{term}' occurs")
    kinds = {}
    for q in qs:
        kinds[q["kind"]] = kinds.get(q["kind"], 0) + 1
        for dd in ASK:
            if q["answer"][str(dd)] != truth(tl, q["target"], dd):
                err.append(f"{q['id']}: answer for day {dd} does not follow from the timeline")
            ev = q["evidence_by_day"][str(dd)]
            if any(i not in text for i in ev):
                err.append(f"{q['id']}: evidence id missing")
            if q["kind"] == "empty-absent" and ev:
                err.append(f"{q['id']}: absent question has evidence")
            if q["target"]["t"] in ("price", "shop_price") and q["answer"][str(dd)] != UNKNOWN and ev:
                last = max(ev, key=lambda i: (int(i[:3]), int(i[4:])))
                if meta[last].get("price") is None or f"${meta[last]['price']}" != q["answer"][str(dd)]:
                    err.append(f"{q['id']}: last evidence note disagrees with answer on day {dd}")
            if q["answer"][str(dd)] != UNKNOWN and q["kind"] != "empty-priced" and not ev:
                err.append(f"{q['id']}: answer without evidence on day {dd}")
            if any(int(i[:3]) > dd for i in ev):
                err.append(f"{q['id']}: evidence from the future on day {dd}")
        if q["kind"] in ("thin", "two-hop"):  # no shared words with the evidence notes
            given = set()
            for g in q["given"]:
                given |= toks(g)
            qt = toks(q["question"]) - given
            for i in q["evidence"]:
                shared = qt & toks(text[i])
                if shared:
                    err.append(f"{q['id']}: shares words {sorted(shared)} with note {i}")
    # answers differ over the days for some questions (otherwise the curve is flat)
    if not any(len(set(q["answer"].values())) > 1 for q in qs if q["kind"] == "changed"):
        err.append("no changed question changes its answer")
    if not 25 <= len(qs) <= 30:
        err.append(f"{len(qs)} questions")
    return err, len(notes), kinds


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--life", choices=["build", "heldout", "all"], default="all")
    ap.add_argument("--seed", type=int, help="override the seed (single life only)")
    ap.add_argument("--out", type=Path, default=HERE / "data")
    ap.add_argument("--check", action="store_true", help="verify files on disk; prints pass/fail and counts only")
    ap.add_argument("--freeze", action="store_true", help="write FROZEN.md next to the data")
    a = ap.parse_args()
    lives = list(LIVES) if a.life == "all" else [a.life]
    if a.seed is not None and len(lives) != 1:
        ap.error("--seed needs a single --life")
    if a.check:
        bad = 0
        for life in lives:
            res = check(life, a.out)
            if isinstance(res, list):
                print(f"{life}: FAIL {res}")
                bad = 1
                continue
            err, nn, kinds = res
            print(f"{life}: {'OK' if not err else 'FAIL'} notes={nn} questions={sum(kinds.values())} {kinds}")
            for e in err[:40]:
                print("  -", e)
            bad |= bool(err)
        sys.exit(bad)
    if a.freeze:
        lines = ["# FROZEN: Tom's diary", "",
                 f"Frozen on {datetime.date.today().isoformat()}, before the node lane is tuned.",
                 "Rule: these files do not change. If the generator changes, regenerate under a new folder and a new date; never overwrite.",
                 "`heldout` is not to be read by anyone tuning a lane (cats included); only the final run opens it.",
                 "`timeline.json` and `notes_meta.json` are ground truth (answers): never feed them to a lane. A lane gets `diary.jsonl` and the question texts only.",
                 "", "Regenerate: `python3 tom/make_diary.py` (check: `--check`).", ""]
        for life in lives:
            tl = json.loads((a.out / life / "timeline.json").read_text())
            lines += [f"## {life} (seed {tl['seed']})", ""]
            for name in ("timeline.json", "diary.jsonl", "questions.json", "notes_meta.json"):
                h = hashlib.sha256((a.out / life / name).read_bytes()).hexdigest()
                lines.append(f"- `{life}/{name}` `{h}`")
            lines.append("")
        (a.out / "FROZEN.md").write_text("\n".join(lines))
        print("wrote", a.out / "FROZEN.md")
        return
    for life in lives:
        seed = a.seed if a.seed is not None else DEFAULT_SEEDS[life]
        files = build(life, seed)
        (a.out / life).mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (a.out / life / name).write_text(content)
        print(f"{life}: seed {seed} -> {a.out / life}")


if __name__ == "__main__":
    main()
