#!/usr/bin/env python3
"""Tom's conversation log (v2): fake demo data for the capstone memory pilot.

Standard library only, no model calls, deterministic from the seed. v1 (make_diary.py, data/build,
data/heldout) stays frozen as it is; v2 lives in data/v2/.

  python3 make_log.py                 # write both lives under tom/data/v2/ and tom/view/build-log.md
  python3 make_log.py --life build    # one life (default seeds: build=11, heldout=29)
  python3 make_log.py --check         # verify files on disk (pass/fail and counts only)
  python3 make_log.py --freeze        # write data/v2/FROZEN.md (date, seeds, SHA-256s)

Per life, data/v2/NAME/ holds:
  log.jsonl        {ts, day, n, kind, text}: Tom's side of a chat with his assistant, 100 days from
                   2026-09-01 (Asia/Singapore). kind = tell | ask | chatter. A lane gets ts, kind, text only.
  asks_truth.json  ground truth of every in-log ask (answer, evidence ids). Lanes never see it.
  questions.json   the marking set, OUTSIDE the log; answers + evidence ids at day 10/30/60/100 (as_of).
  log_meta.json    entry id -> the fact it states (for the checker, NOT for a lane).
  timeline.json    the world: parts, shops, price series (ground truth, NOT for a lane).
Entry id = "DDD.N", e.g. "060.2" (day 60, entry 2 in time order).
The view (view/build-log.md) shows the BUILD log only; there is never a view of heldout.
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
START = datetime.date(2026, 9, 1)
DEFAULT_SEEDS = {"build": 11, "heldout": 29}
HERE = Path(__file__).resolve().parent
UNKNOWN = "unknown"
NUMF = ("first", "change", "restate", "purchase")  # facts that state a price

# ---------------------------------------------------------------- worlds
def P_(cat, product, alias, lo, hi, both=None):
    return dict(cat=cat, product=product, alias=alias, lo=lo, hi=hi, both=both or f"{alias} {cat}")


LIVES = {
    "build": dict(
        shops=["Pixel Parts SG", "Orbit Electronics", "TechHaven Singapore", "Bitwise Depot", "Voltline Trading",
               "Mainframe Mart", "Gadget Barn", "Circuit Alley", "Nimbus Hardware", "Kopi PC Corner",
               "Merlion Micro", "ByteBox"],
        main=P_("GPU", "Nvidia GeForce RTX 4070 Super GPU", "4070 Super", 760, 960),
        w2="SSD",
        pool=[P_("SSD", "Samsung 990 Pro 2TB NVMe SSD", "990 Pro", 220, 340),
              P_("RAM", "Corsair Vengeance 64GB DDR5-6000 RAM kit", "Vengeance", 240, 420, "Vengeance RAM"),
              P_("cooler", "Noctua NH-D15 CPU cooler", "NH-D15", 120, 190),
              P_("motherboard", "ASUS ProArt Z790-Creator WiFi motherboard", "ProArt", 560, 780, "ProArt board"),
              P_("case", "Fractal Design Define 7 XL case", "Define 7", 280, 420),
              P_("10G card", "Intel X550-T2 dual-port 10G card", "X550", 140, 260),
              P_("thermal paste", "Arctic MX-6 thermal paste", "MX-6", 12, 24),
              P_("cable kit", "Corsair Premium individually sleeved cable kit", "Corsair cables", 60, 110),
              P_("UPS", "APC Back-UPS Pro 1500 UPS", "Back-UPS", 330, 520, "Back-UPS Pro"),
              P_("fan", "Noctua NF-A14 PWM fan", "NF-A14", 28, 48)],
        unpriced=P_("power supply", "Seasonic Focus GX-850 power supply", "Focus GX-850", 0, 0, "Seasonic PSU"),
        wanted="cooler",
        stopgap="a cheap clip-on cooler from the clearance bin",
        idea="borrow the spare tower cooler from the retired lab workstation",
        tip=dict(cat="RAM", reco="low-latency CL30 kits over the cheaper CL36 ones", qdesc="memory"),
        absent=dict(labels=["AMD GPU", "Radeon graphics card"], terms=["amd", "radeon", "ryzen"]),
    ),
    "heldout": dict(
        shops=["Northwind Supply", "Cobalt Components", "Harbor Computing", "Quark Depot", "Silicon Alley",
               "Praxis Tech", "Lumen Direct", "Anvil Computers", "Tanjong Tech", "Rivet & Co",
               "Kestrel Hardware", "Sunbird PC"],
        main=P_("CPU", "Intel Xeon Silver 4314 CPU", "Xeon 4314", 700, 1000, "Xeon 4314 CPU"),
        w2="RAM",
        pool=[P_("RAM", "Kingston Server Premier 32GB DDR4-3200 ECC RAM", "Server Premier", 180, 300, "Server Premier RAM"),
              P_("rail kit", "StarTech 2U sliding rack rail kit", "StarTech rails", 80, 150),
              P_("breakout cable", "Broadcom SFF-8643 to SATA breakout cable", "SFF-8643", 28, 60),
              P_("RAID card", "Broadcom MegaRAID 9361-8i RAID card", "MegaRAID", 420, 720),
              P_("hard drive", "Seagate IronWolf Pro 8TB hard drive", "IronWolf", 280, 420),
              P_("dust filter", "SilverStone FF141 dust filter", "FF141", 14, 30),
              P_("IPMI card", "ASRock Rack IPMI add-in card", "ASRock IPMI", 60, 120),
              P_("fan", "Noctua NF-F12 industrialPPC fan", "NF-F12", 26, 46),
              P_("USB stick", "SanDisk Ultra Fit 64GB USB stick", "Ultra Fit", 12, 25),
              P_("KVM switch", "TESmart 4-port HDMI KVM switch", "TESmart", 110, 230)],
        unpriced=P_("rack shelf", "StarTech 2U rack shelf", "StarTech shelf", 0, 0, "StarTech shelf"),
        wanted="RAID card",
        stopgap="a no-name two-port SATA add-in controller from the discount shelf",
        idea="use the motherboard's built-in software mirroring",
        tip=dict(cat="hard drive", reco="models with a five-year warranty", qdesc="mechanical storage"),
        absent=dict(labels=["AMD EPYC CPU", "Threadripper processor"],
                    terms=["amd", "epyc", "ryzen", "threadripper"]),
    ),
}

# ---------------------------------------------------------------- wording
T_FIRST = [
    "found the {prod} at {shop}, they want {p}",
    "{shop} has the {prod} for {p}",
    "new one to track: {prod}, {shop}, {p}",
    "ok so {shop} lists the {prod} at {p}. adding it to the build",
    "{prod}: {shop} says {p}",
    "been looking around. {shop} sells the {prod} at {p}",
    "{shop} is selling the {prod} for {p}, noting it down",
]
T_RFIRST = [
    "{shop} also has the {prod}, asking {p}",
    "second place for the {cat}: {shop}, {p} for the {prod}",
    "{shop} carries the {prod} too. {p} there",
    "found another seller of the {prod}. {shop} wants {p}",
]
T_DROP = ["the {ref} dropped to {p}", "{ref} is down to {p} now", "good news, {p} for the {ref} now",
          "the {ref} just got marked down, {p}", "{p} for the {ref} now, it was higher last week"]
T_DROP_S = ["{shop} dropped the {ref} to {p}", "{ref} at {shop} is down to {p}", "{shop} has the {ref} at {p} now, a bit lower"]
T_RISE = ["annoying, the {ref} went up to {p}", "the {ref} is dearer now, {p}", "{ref} crept up to {p}", "{p} for the {ref} now, it went up"]
T_RISE_S = ["{shop} put the {ref} up to {p}", "{shop} raised the {ref}, {p} now", "{ref} at {shop} crept up to {p}"]
T_REST = ["the {ref} reads {p} when i looked just now", "{ref} is {p}, unchanged", "checked again, {ref} {p}",
          "{ref}: {p}, same as before"]
T_REST_S = ["{shop} still has the {ref} at {p}", "{ref} at {shop} reads {p} again", "looked at {shop}, {ref} is {p}"]
T_NC_SHOP = ["checked {shop} again, still the same", "{shop}: no change", "{shop} hasn't moved",
             "looked at {shop} just now, same as before", "still the same at {shop}"]
T_NC_PART = ["no change on the {ref}", "the {ref} is the same as before", "{ref} unchanged",
             "still no movement on the {ref}", "nothing new on the {ref}"]
T_NC_BOTH = ["{shop} still the same on the {ref}", "no change on the {ref} at {shop}", "{ref} at {shop}: same as before"]
T_BUY = ["ordered the {prod} from {shop}, {p}", "bought the {prod} at {shop}. paid {p}",
         "pulled the trigger on the {ref}, {shop}, {p}", "done, {ref} ordered ({shop}, {p})"]
T_ONEOFF = [
    "{shop} is out of the {prod}, none left. was about to order {stopgap} just to get by, then realised i could {idea}. way better",
    "no stock on the {prod} at {shop}. one click from buying {stopgap} as a band-aid, glad i didn't. i can {idea} instead",
    "{shop} ran dry on the {prod}. spent ten minutes eyeing {stopgap}, then thought: i could {idea}.",
]
T_TIP = ["chatted with the guy at {shop}. his advice for any {cat}: go for {reco}",
         "clerk at {shop} swears you should pick {reco} when buying a {cat}",
         "{shop} guy's tip on the {cat}: {reco}. worth remembering"]
T_UNP = ["still need to sort out the {cat}. haven't looked at options yet", "the {cat} is the one open item left on my list",
         "should think about the {cat} at some point. later", "remember to come back to the {cat}, nothing decided",
         "thinking about the {prod} for the {cat}, haven't checked it yet"]
A_PRICE = ["what was that {ref} going for again?", "remind me, how much is the {ref}?", "{ref} price? i forgot",
           "hey what's the {ref} at again", "how much was the {ref}, can't remember", "quick one, what's the {ref} cost now?"]
A_PRICE_S = ["what was {shop} asking for the {ref} again?", "how much is the {ref} at {shop}? forgot", "{shop} price on the {ref}, what was it"]
A_SHOP = ["which shop was selling the {ref} again?", "where was i going to get the {ref} from?", "remind me where the {ref} was listed"]
A_CHEAP = ["which shop was cheaper for the {ref}, {a} or {b}?", "who's cheaper on the {ref} again, {a} or {b}?",
           "{a} or {b}, which one had the {ref} for less?"]
A_PSU = ["did i ever sort out the {ref}?", "did i ever price a {ref}?", "any idea what i decided on the {ref}?"]

CHATTER = [
    "long meeting today, hardly got anything done", "slept badly, coffee did the rest", "ugh the MRT was packed this morning",
    "had chicken rice for lunch again", "finally cleaned the desk, found two old notebooks", "rain all day, stayed in",
    "colleague asked what the server is for. told them it's a side project", "back hurts from this chair",
    "went for a run along the river to clear my head", "boss wants a status update, gave a vague one",
    "need to renew my gym membership", "mum called, asked if i'm eating properly", "fixed a bug at work that's been annoying me for a week",
    "learned a new shell trick today, saving it for later", "my phone battery died halfway through the afternoon",
    "bubble tea after work, regretted nothing", "the lift in my block is broken again", "forgot breakfast, ate at three",
    "watched a teardown video, learned nothing new", "got a haircut finally", "thinking about taking leave next month",
    "neighbour's drilling since nine, send help", "trying to cut down on coffee. day one. failed by ten", "weekend plans: absolutely nothing",
    "work deadline moved up again", "kopi at the hawker centre, nice and quiet", "tried a new ramen place near the office, decent",
    "laundry pile is out of control", "my friend's wedding invite arrived", "finished a chapter of my book after dinner",
    "need to buy groceries tonight", "someone parked in my spot at the carpark again", "standup ran forty minutes. why",
    "the aircon at work is freezing again", "dentist appointment next week, not looking forward to it", "early night tonight",
    "so humid today, shirt is soaked", "reorganised my bookmarks. productive procrastination", "went to the library to work, much quieter",
    "friend texted about dinner on saturday, said maybe", "the haze alert was a false alarm", "tried making sambal at home. too spicy",
    "interview panel at work all afternoon", "got stuck behind a delivery truck, late for the bus", "my bike tyre is flat again",
    "bought a new notebook, because i can", "sunday roast with the family, too much food", "cat next door keeps sitting on my windowsill",
    "need to renew my passport soon", "spent an hour on hold with the bank", "pasar malam was packed",
    "work laptop updated and restarted mid-meeting", "slept through my alarm, ran to the station", "cooked dinner for once",
    "headache after staring at screens all day", "queued forty minutes for the new bakery", "meeting could have been an email",
    "my headphones broke, back to the old ones", "watching the football highlights tonight", "wifi dropped three times during a call",
    "took the long way home, nice sunset", "reading about distributed systems again, send help", "coffee machine at work is out of order",
    "dinner with the old team, good laugh", "need to call the plumber about the tap", "cleaned the aircon filters at home",
    "typhoon news on the TV, nothing here though", "left my umbrella on the bus. third one this year", "my sister is visiting next weekend",
    "got through the whole inbox for once", "spent the evening on a jigsaw puzzle", "friend's birthday cake was amazing",
    "work trip next month, packing is going to be a mess", "trying a new playlist, mostly good", "the printer at work jammed again",
    "went to bed at nine. no regrets", "need a new pair of shoes, these are done", "volunteer day at the community club",
    "made soup, lasted the whole week", "too many tabs open, closing them all", "met an old schoolmate at the food court",
    "ran out of milk, again", "heavy thunderstorm this afternoon, power flickered", "booked the flight for the long weekend",
    "got a parcel notice but nobody was home", "tidied up the shared spreadsheet at work", "tired. that's the whole update",
]

STOP = set("""the and for with from that this what which who whom whose did does was were are
is be been has have had how much many when where than then them they their its his her him
tom out one not but can could would will may might just also into onto about over some any
too very more most such only own same other again here there these those you your our
shop price cost item part now today still going rate pay thing gear get got""".split())


def stem(w):
    w = w.lower()
    for suf in ("ing", "ed", "es", "s", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def toks(text):
    return {stem(w) for w in re.findall(r"[A-Za-z]+", text) if len(w) >= 3 and w.lower() not in STOP}


AMT = re.compile(r"(?:S?\$|SGD)\s?(\d+)|(\d+)\s?(?:dollars|sgd)", re.I)


def amounts(t):
    return [int(a or b) for a, b in AMT.findall(t)]


def money(rng, p):
    s = rng.random()
    if s < 0.30:
        return f"${p}"
    if s < 0.50:
        return f"{p} dollars"
    if s < 0.75:
        return f"S${p}"
    if s < 0.90:
        return f"{p} sgd"
    return f"SGD {p}"


def sgd(p):
    return f"S${p}"


def date_of(day):
    return START + datetime.timedelta(days=day - 1)


def nice_date(day):
    d = date_of(day)
    return f"{d.day} {d.strftime('%B')}"


def price_at(prices, day):
    cur = None
    for pr in prices:
        if pr["from"] <= day:
            cur = pr["price"]
    return cur


# ---------------------------------------------------------------- world
def build_world(life, seed):
    cfg = LIVES[life]
    rng = random.Random(f"v2:{life}:{seed}:world")
    shops = cfg["shops"][:]
    rng.shuffle(shops)
    prim, riv = shops[:9], shops[9:]
    pool = {p["cat"]: p for p in cfg["pool"]}
    wanted, w2, tipc = cfg["wanted"], cfg["w2"], cfg["tip"]["cat"]
    others = [c for c in pool if c not in (tipc, wanted, w2)]
    seven = [wanted, tipc] + rng.sample(others, 5)
    rng.shuffle(seven)
    while seven.index(wanted) >= 5:
        j, k = rng.randrange(5), seven.index(wanted)
        seven[j], seven[k] = seven[k], seven[j]
    used = {3}

    def pick_day(a, b):
        for _ in range(500):
            d = rng.randint(a, b)
            if d not in used:
                used.add(d)
                return d
        raise RuntimeError("no free day")

    def prices(lo, hi, first, windows, first_drop, base=None):
        base = base or rng.randint(lo, hi)
        pr = [{"price": base, "from": first}]
        for i, (a, b) in enumerate(windows):
            d = pick_day(a, b)
            drop = True if (i == 0 and first_drop) else rng.random() < 0.6
            cur = pr[-1]["price"]
            f = rng.uniform(0.62, 0.9) if drop else rng.uniform(1.1, 1.3)
            p = max(1, round(cur * f))
            if p == cur:
                p = cur - 1 if drop and cur > 1 else cur + 1
            pr.append({"price": p, "from": d})
        pr.sort(key=lambda x: x["from"])
        for i, x in enumerate(pr):
            x["until"] = pr[i + 1]["from"] - 1 if i + 1 < len(pr) else DAYS
        return pr

    parts = []

    def addpart(spec, role, shop, first, windows, first_drop):
        i = len(parts)
        p = dict(spec)
        p.update(idx=i, role=role, windows=windows, rival=None, two_hop=False, nochange_q=False,
                 series=[dict(id=f"s{i}", kind="primary", shop=shop, first_day=first,
                              prices=prices(spec["lo"], spec["hi"], first, windows, first_drop))])
        parts.append(p)

    addpart(cfg["main"], "watched", prim[0], 1, [(31, 59)], False)
    addpart(pool[w2], "watched", prim[1], rng.randint(1, 2), [(11, 29), (61, 99)], False)
    cwin = [[(11, 29)], [(31, 59)], [(61, 99)], [(11, 29), (61, 99)], [(31, 59), (61, 99)]]
    rng.shuffle(cwin)
    for i in range(5):
        c = seven[i]
        first = rng.randint(5, 9) if c == wanted else rng.randint(1, 9)
        addpart(pool[c], "changed", prim[2 + i], first, cwin[i], True)
    addpart(pool[seven[5]], "late", prim[7], rng.randint(20, 30), [(61, 99)], False)
    addpart(pool[seven[6]], "late", prim[8], rng.randint(35, 45), [(61, 99)], False)

    changed = [p for p in parts if p["role"] == "changed"]
    cpart = next(p for p in changed if p["windows"] == [(61, 99)])
    nonc = sorted((p for p in changed if p is not cpart), key=lambda p: p["series"][0]["prices"][1]["from"])
    drops = [nonc[0], nonc[2]]
    rivals = [parts[1], nonc[1], nonc[3]]
    parts[0]["nochange_q"] = True
    cpart["nochange_q"] = True
    for p in drops + [x for x in parts if x["role"] == "late"]:
        p["two_hop"] = True
    for k, p in enumerate(rivals):
        prim_s = p["series"][0]
        first = rng.randint(max(prim_s["first_day"] + 4, 6), 40)
        wins = [(25, 55), (70, 96)] if k == 0 else [(45, 90)]
        base = round(prim_s["prices"][0]["price"] * rng.uniform(0.86, 1.14))
        pr = prices(0, 0, first, wins, False, base=base)
        for _ in range(200):  # never equal to the main shop's price on any day
            clash = [x for x in pr for d in range(x["from"], x["until"] + 1)
                     if price_at(prim_s["prices"], d) == x["price"]]
            if not clash:
                break
            clash[0]["price"] += 1
        p["rival"] = f"s{p['idx']}r"
        p["series"].append(dict(id=p["rival"], kind="rival", shop=riv[k], first_day=first, prices=pr))
    allp = [p for p in parts if p["role"] != "watched"]
    sample5 = rng.sample(allp, 5)
    unp = dict(cfg["unpriced"])
    unp["mention_days"] = sorted(rng.sample(range(8, 96), 4))
    wp = next(p for p in parts if p["cat"] == wanted)
    tp = next(p for p in parts if p["cat"] == tipc)
    world = dict(life=life, seed=seed, start=START.isoformat(), days=DAYS, ask_days=ASK,
                 builds_for=cfg["main"]["product"], parts=parts, cpart=cpart["idx"],
                 drops=[p["idx"] for p in drops], rivals=[p["idx"] for p in rivals],
                 purchase_parts=[p["idx"] for p in sample5],
                 oneoff=dict(day=3, part=wp["idx"], cat=wanted, shop=wp["series"][0]["shop"],
                             stopgap=cfg["stopgap"], idea=cfg["idea"]),
                 tip=dict(day=rng.randint(20, 45), part=tp["idx"], cat=tipc, reco=cfg["tip"]["reco"],
                          shop=tp["series"][0]["shop"], qdesc=cfg["tip"]["qdesc"]),
                 unpriced=unp, absent=cfg["absent"])
    return world


# ---------------------------------------------------------------- plan
def plan_events(world):
    life, seed = world["life"], world["seed"]
    rng = random.Random(f"v2:{life}:{seed}:plan")
    P = world["parts"]
    S = {s["id"]: s for p in P for s in p["series"]}
    owner = {s["id"]: p["idx"] for p in P for s in p["series"]}
    plan = {d: [] for d in range(1, DAYS + 1)}
    num = {sid: {} for sid in S}
    nc = {sid: [] for sid in S}

    def add(day, fact, pi=None, sid=None, **kw):
        plan[day].append(dict(fact=fact, pi=pi, sid=sid, **kw))

    def can_num(sid, d, price):
        return 1 <= d <= DAYS and d not in num[sid] and num[sid].get(d - 1) != price and num[sid].get(d + 1) != price

    def can_nc(sid, d):
        return (S[sid]["first_day"] + 2 <= d <= DAYS and not any(abs(d - x) <= 1 for x in num[sid])
                and not any(abs(d - x) < 3 for x in nc[sid]) and len(plan[d]) < 4)

    def put_nc(sid, d):
        add(d, "nochange", owner[sid], sid)
        nc[sid].append(d)

    for sid, s in S.items():
        for i, pr in enumerate(s["prices"]):
            add(pr["from"], "first" if i == 0 else "change", owner[sid], sid)
            num[sid][pr["from"]] = pr["price"]
    purchases = []
    for pi in world["purchase_parts"]:
        sid = P[pi]["series"][0]["id"]
        for _ in range(500):
            d = rng.randint(S[sid]["first_day"] + 1, 99)
            pr = price_at(S[sid]["prices"], d)
            if can_num(sid, d, pr) and len(plan[d]) < 4:
                add(d, "purchase", pi, sid)
                num[sid][d] = pr
                purchases.append(dict(part=pi, day=d, price=pr))
                break
        else:
            raise RuntimeError("no purchase day")
    world["purchases"] = sorted(purchases, key=lambda x: x["day"])
    o = world["oneoff"]
    add(3, "oneoff", o["part"])
    t = world["tip"]
    add(t["day"], "tip", t["part"])
    for d in world["unpriced"]["mention_days"]:
        add(d, "unpriced")
    # restates (with a number): rare; watched parts roughly every two weeks
    for p in P:
        for s in p["series"]:
            sid = s["id"]
            if p["role"] == "watched" and s["kind"] == "primary":
                d = s["first_day"] + rng.randint(6, 10)
                while d <= DAYS:
                    pr = price_at(s["prices"], d)
                    if can_num(sid, d, pr) and len(plan[d]) < 4:
                        add(d, "restate", p["idx"], sid)
                        num[sid][d] = pr
                    d += rng.randint(9, 15)
            else:
                for _ in range(rng.randint(0, 2) if s["kind"] == "primary" else rng.randint(0, 1)):
                    for _ in range(100):
                        d = rng.randint(s["first_day"] + 3, DAYS)
                        pr = price_at(s["prices"], d)
                        if can_num(sid, d, pr) and len(plan[d]) < 4:
                            add(d, "restate", p["idx"], sid)
                            num[sid][d] = pr
                            break
    # no-change entries (no number): watched every ~week, others a few times
    for p in P:
        for s in p["series"]:
            sid = s["id"]
            if p["role"] == "watched" and s["kind"] == "primary":
                d = s["first_day"] + rng.randint(2, 5)
                while d <= DAYS:
                    if can_nc(sid, d):
                        put_nc(sid, d)
                    d += rng.randint(7, 13)
            else:
                for _ in range(rng.randint(2, 4) if s["kind"] == "primary" else rng.randint(2, 3)):
                    for _ in range(100):
                        d = rng.randint(s["first_day"] + 2, DAYS)
                        if can_nc(sid, d):
                            put_nc(sid, d)
                            break
    for pi in [0, world["cpart"]]:  # the two "has it changed" parts need a no-change entry in each window
        sid = P[pi]["series"][0]["id"]
        for a, b in [(P[pi]["series"][0]["first_day"] + 2, 29), (31, 58)]:
            if not any(a <= x <= b for x in nc[sid]):
                for _ in range(300):
                    d = rng.randint(a, b)
                    if can_nc(sid, d):
                        put_nc(sid, d)
                        break
    # shed the extras if a day is crowded
    for d in plan:
        while len(plan[d]) > 4:
            idx = [i for i, e in enumerate(plan[d]) if e["fact"] in ("nochange", "restate")]
            if not idx:
                break
            plan[d].pop(idx[-1])
    # days Tom is away: nothing is logged (never a day with a key event or a no-change check on a has-it-changed part)
    keyf = ("first", "change", "purchase", "oneoff", "tip", "unpriced")
    guarded = {P[0]["series"][0]["id"], P[world["cpart"]]["series"][0]["id"]}
    cand = [d for d in plan if not any(e["fact"] in keyf or e["sid"] in guarded for e in plan[d])]
    away = sorted(rng.sample(cand, min(11, len(cand))))
    for d in away:
        plan[d] = []
    world["away_days"] = away
    # asks (how much Tom cares sets the rate; the day-3 one-off and the tip are never asked)
    tell_days = {p["idx"]: {e_day for e_day in plan if any(e["pi"] == p["idx"] for e in plan[e_day])} | set(away) for p in P}
    ask_days = {pi: [] for pi in range(len(P))}

    def ok_day(pi, d):
        if d in tell_days[pi] or d < min(s["first_day"] for s in P[pi]["series"][:1]) + 2 or d > DAYS:
            return False
        return all(abs(d - x) >= 3 for x in ask_days[pi])

    def ask_type(pi, d):
        p = P[pi]
        riv = p["rival"]
        rfirst = p["series"][1]["first_day"] if riv else None
        if riv:
            r = rng.random()
            if rfirst + 2 <= d and ok_day(pi, d) and d not in tell_days[pi]:
                if r < 0.4:
                    return dict(type="cheaper", sid=p["series"][0]["id"], sid2=riv)
                if r < 0.55:
                    return dict(type="price", sid=riv)
            return dict(type="price", sid=p["series"][0]["id"])
        if p["cat"] not in (world["oneoff"]["cat"], world["tip"]["cat"]) and rng.random() < 0.15:
            return dict(type="shop", sid=p["series"][0]["id"])
        return dict(type="price", sid=p["series"][0]["id"])

    for p in P:
        pi = p["idx"]
        if p["cat"] in (world["oneoff"]["cat"], world["tip"]["cat"]) and p["role"] != "watched":
            n = rng.randint(1, 2)
        elif p["role"] == "watched":
            n = 0
        elif p["role"] == "late":
            n = rng.randint(1, 2)
        else:
            n = rng.randint(2, 3)
        if p["rival"] and n < 2:
            n = 2
        days = []
        if p["role"] == "watched":
            d = p["series"][0]["first_day"] + rng.randint(2, 4)
            while d <= DAYS:
                days.append(d)
                d += rng.randint(3, 6)
        else:
            for _ in range(n):
                for _ in range(300):
                    d = rng.randint(p["series"][0]["first_day"] + 2, DAYS)
                    if ok_day(pi, d) and d not in days:
                        days.append(d)
                        ask_days[pi].append(d)
                        break
        for d in sorted(days):
            if p["role"] == "watched" and not ok_day(pi, d):
                d2 = next((x for x in range(d, min(d + 3, DAYS) + 1) if x not in tell_days[pi]), None)
                if d2 is None:
                    continue
                d = d2
            ask_days[pi].append(d) if p["role"] == "watched" else None
            plan[d].append(dict(fact="ask", pi=pi, sid=None, target=ask_type(pi, d)))
    ud = world["unpriced"]["mention_days"]
    for _ in range(200):
        d = rng.randint(40, 85)
        if d not in ud:
            plan[d].append(dict(fact="ask", pi=None, sid=None, target=dict(type="psu")))
            break
    # chatter and empty days
    for d in plan:
        if d in away:
            continue
        c = len(plan[d])
        w = {0: [0, 6, 4], 1: [3, 5, 2], 2: [4, 45 / 10, 1.5], 3: [6, 4, 0]}.get(min(c, 3))
        k = rng.choices([0, 1, 2], weights=w)[0]
        k = min(k, max(0, 5 - c))
        for _ in range(k):
            plan[d].append(dict(fact="chatter", pi=None, sid=None))
    return plan


# ---------------------------------------------------------------- log
SLOTS = {
    "tell": [(450, 570, 2), (720, 825, 3), (1050, 1140, 2), (1200, 1395, 4)],
    "ask": [(480, 540, 1), (735, 810, 2), (1080, 1410, 5)],
    "chatter": [(420, 1420, 1)],
}


def build_log(world):
    life, seed = world["life"], world["seed"]
    plan = plan_events(world)
    trng = random.Random(f"v2:{life}:{seed}:time")
    xrng = random.Random(f"v2:{life}:{seed}:text")
    P = world["parts"]
    S = {s["id"]: s for p in P for s in p["series"]}
    owner = {s["id"]: p["idx"] for p in P for s in p["series"]}

    chat = CHATTER[:]
    xrng.shuffle(chat)
    queue = []

    def next_chat():
        nonlocal queue
        if not queue:
            queue = chat[:]
            xrng.shuffle(queue)
        return queue.pop()

    entries, meta = [], []
    for day in range(1, DAYS + 1):
        items = plan[day]
        times = []
        for e in items:
            lk = "ask" if e["fact"] == "ask" else ("chatter" if e["fact"] == "chatter" else "tell")
            slots = SLOTS[lk]
            a, b, _ = trng.choices(slots, weights=[s[2] for s in slots])[0]
            times.append(trng.randint(a, b))
        used = set()
        for i, t in enumerate(times):
            while t in used:
                t += 1
            used.add(t)
            times[i] = t
        order = sorted(range(len(items)), key=lambda i: times[i])
        for n, i in enumerate(order, 1):
            e, t = items[i], times[i]
            m = render(e, world, P, S, owner, xrng, next_chat, day)
            ts = f"{date_of(day).isoformat()}T{t // 60:02d}:{t % 60:02d}:00+08:00"
            lk = "ask" if e["fact"] == "ask" else ("chatter" if e["fact"] == "chatter" else "tell")
            text = m.pop("text")
            if xrng.random() < 0.4:
                text = text[0].upper() + text[1:]
            nid = f"{day:03d}.{n}"
            entries.append(dict(ts=ts, day=day, n=n, kind=lk, text=text))
            m.update(id=nid, day=day, ts=ts, log_kind=lk, fact=e["fact"])
            meta.append(m)
    return entries, meta


def render(e, world, P, S, owner, rng, next_chat, day):
    f = e["fact"]
    m = dict(cat=None, sid=None, shop=None, price=None)
    if f == "chatter":
        m["text"] = next_chat()
        return m
    if f == "psu":
        pass
    if e.get("pi") is not None:
        p = P[e["pi"]]
        m["cat"] = p["cat"]
        refs = [p["alias"], p["cat"], p["both"]]
        ref = rng.choices(refs, weights=[3, 4, 3])[0]
    if f == "oneoff":
        o = world["oneoff"]
        m.update(shop=o["shop"])
        m["text"] = rng.choice(T_ONEOFF).format(shop=o["shop"], prod=p["product"], stopgap=o["stopgap"], idea=o["idea"])
        return m
    if f == "tip":
        t = world["tip"]
        m.update(shop=t["shop"])
        m["text"] = rng.choice(T_TIP).format(shop=t["shop"], cat=t["cat"], reco=t["reco"])
        return m
    if f == "unpriced":
        u = world["unpriced"]
        m["cat"] = u["cat"]
        m["text"] = rng.choice(T_UNP).format(cat=rng.choice([u["cat"], "PSU"]) if u["cat"] == "power supply" else u["cat"],
                                             prod=u["product"])
        return m
    if f == "ask":
        t = e["target"]
        m["target"] = t
        if t["type"] == "psu":
            m["cat"] = world["unpriced"]["cat"]
            m["text"] = rng.choice(A_PSU).format(ref=rng.choice([world["unpriced"]["cat"], "PSU"]) if world["unpriced"]["cat"] == "power supply" else world["unpriced"]["cat"])
            return m
        if t["type"] == "price":
            s = S[t["sid"]]
            m["sid"] = t["sid"]
            if p["rival"]:
                m["text"] = rng.choice(A_PRICE_S).format(shop=s["shop"], ref=ref)
            else:
                m["text"] = rng.choice(A_PRICE).format(ref=ref)
        elif t["type"] == "shop":
            m["sid"] = t["sid"]
            m["text"] = rng.choice(A_SHOP).format(ref=ref)
        else:
            m["sid"] = t["sid"]
            a, b = S[t["sid"]]["shop"], S[t["sid2"]]["shop"]
            if rng.random() < 0.5:
                a, b = b, a
            m["text"] = rng.choice(A_CHEAP).format(ref=ref, a=a, b=b)
        return m
    # tells about a series
    s = S[e["sid"]]
    sid = e["sid"]
    m.update(sid=sid, shop=s["shop"])
    pr = price_at(s["prices"], day)
    rival = s["kind"] == "rival"
    pay = money(rng, pr)
    ctx = dict(prod=p["product"], cat=p["cat"], ref=ref, shop=s["shop"], p=pay)
    shop_ok = rival or not p["two_hop"] and rng.random() < 0.5
    if f == "first":
        m["price"] = pr
        m["text"] = rng.choice(T_RFIRST if rival else T_FIRST).format(**ctx)
    elif f == "purchase":
        m["price"] = pr
        m["text"] = rng.choice(T_BUY).format(**ctx)
    elif f == "change":
        old = price_at(s["prices"], day - 1)
        m["price"] = pr
        tpl = (T_DROP_S if shop_ok else T_DROP) if pr < old else (T_RISE_S if shop_ok else T_RISE)
        m["text"] = rng.choice(tpl).format(**ctx)
    elif f == "restate":
        m["price"] = pr
        m["text"] = rng.choice(T_REST_S if shop_ok else T_REST).format(**ctx)
    elif f == "nochange":
        if rival:
            tpl = rng.choice([T_NC_SHOP, T_NC_BOTH])
        elif p["two_hop"]:
            tpl = rng.choice([T_NC_SHOP, T_NC_PART])
        else:
            tpl = rng.choice([T_NC_SHOP, T_NC_PART, T_NC_BOTH])
        m["text"] = rng.choice(tpl).format(**ctx)
    else:
        raise RuntimeError(f)
    return m


# ---------------------------------------------------------------- truth helpers (work on meta, in log order)
def _key(m):
    return (m["day"], int(m["id"][4:]))


def nums(M, sid, D, before=None):
    return [m for m in M if m["sid"] == sid and m["fact"] in NUMF and m["day"] <= D
            and (before is None or _key(m) < before)]


def fact_ids(M, fact, D=DAYS, sid=None):
    return [m["id"] for m in M if m["fact"] == fact and m["day"] <= D and (sid is None or m["sid"] == sid)]


def ask_truth(M, m):
    """answer + evidence for one in-log ask, from the entries BEFORE it only"""
    t, k = m["target"], _key(m)
    D = m["day"]
    if t["type"] == "psu":
        return UNKNOWN, [i for i in fact_ids(M, "unpriced", D) if (int(i[:3]), int(i[4:])) < k]
    if t["type"] == "shop":
        fq = [x for x in M if x["sid"] == t["sid"] and x["fact"] == "first" and _key(x) < k]
        return (fq[0]["shop"], [fq[0]["id"]]) if fq else (UNKNOWN, [])
    if t["type"] == "price":
        c = nums(M, t["sid"], D, k)
        return (sgd(c[-1]["price"]), [c[-1]["id"]]) if c else (UNKNOWN, [])
    a, b = nums(M, t["sid"], D, k), nums(M, t["sid2"], D, k)
    if not a or not b:
        return UNKNOWN, []
    win = a[-1] if a[-1]["price"] < b[-1]["price"] else b[-1]
    return win["shop"], [a[-1]["id"], b[-1]["id"]]


def q_truth(world, M, tg, D):
    t = tg["t"]
    S = {s["id"]: s for p in world["parts"] for s in p["series"]}
    if t == "price":
        c = nums(M, tg["sid"], D)
        return (sgd(c[-1]["price"]), [c[-1]["id"]]) if c else (UNKNOWN, [])
    if t == "shop_of":
        fq = [x for x in M if x["sid"] == tg["sid"] and x["fact"] == "first" and x["day"] <= D]
        return (fq[0]["shop"], [fq[0]["id"]]) if fq else (UNKNOWN, [])
    if t == "oneoff":
        ids = fact_ids(M, "oneoff", D)
        o = world["oneoff"]
        if not ids:
            return UNKNOWN, []
        ans = {"stopgap": o["stopgap"], "wanted": world["parts"][o["part"]]["product"], "idea": o["idea"], "shop": o["shop"]}[tg["field"]]
        return ans, ids
    if t == "tip":
        ids = fact_ids(M, "tip", D)
        return (world["tip"]["reco"], ids) if ids else (UNKNOWN, [])
    if t == "drop_shop":
        ch = [x for x in M if x["sid"] == tg["sid"] and x["fact"] == "change" and x["day"] == tg["day"]]
        fq = [x for x in M if x["sid"] == tg["sid"] and x["fact"] == "first"]
        if D < tg["day"] or not ch:
            return UNKNOWN, []
        return fq[0]["shop"], [fq[0]["id"], ch[0]["id"]]
    if t == "shop_price":
        c = nums(M, tg["sid"], D)
        fq = [x for x in M if x["sid"] == tg["sid"] and x["fact"] == "first"]
        return (sgd(c[-1]["price"]), sorted({fq[0]["id"], c[-1]["id"]})) if c else (UNKNOWN, [])
    if t == "nochange":
        c = nums(M, tg["sid"], D)
        if not c:
            return UNKNOWN, []
        chg = [x for x in c if x["fact"] == "change"]
        if chg:
            return "yes", [c[0]["id"], chg[0]["id"]]
        ncs = [x for x in M if x["sid"] == tg["sid"] and x["fact"] == "nochange" and x["day"] <= D]
        if ncs:
            return "no", [c[0]["id"], ncs[-1]["id"]]
        return UNKNOWN, []
    if t == "cheaper":
        a, b = nums(M, tg["sid"], D), nums(M, tg["sid2"], D)
        if not a or not b:
            return UNKNOWN, []
        win = a[-1] if a[-1]["price"] < b[-1]["price"] else b[-1]
        return win["shop"], [a[-1]["id"], b[-1]["id"]]
    if t == "unpriced":
        return UNKNOWN, fact_ids(M, "unpriced", D)
    return UNKNOWN, []  # absent


Q_ONEOFF = {
    "stopgap": "What stand-in purchase did Tom almost make when the unit he wanted was missing from the shelves?",
    "wanted": "Which piece of kit proved impossible to find at first?",
    "idea": "What smarter route did Tom take rather than settling for the stand-in?",
    "shop": "Which retailer was lacking the sought-after piece?",
}
Q_DROP = ["Which seller carried the gear that Tom noticed becoming less costly on {D}?",
          "Who supplied the product whose tag Tom spotted sliding lower on {D}?"]
Q_SHOPPRICE = ["What would Tom hand over right away for whatever {shop} supplies?",
               "What is the asking figure for the product that {shop} supplies?"]
Q_PRICE = ["What does the {name} cost at the moment?", "How much is the {name} these days?",
           "What is Tom's latest figure for the {name}?"]
Q_PRICE_S = ["What is {shop} asking for the {name} at the moment?", "How much does {shop} want for the {name} these days?"]
Q_UNPRICED = ["How much does the {name} cost?", "Which shop sells the {name}, and for how much?"]
Q_ABSENT = ["How much was the {label}?", "What did Tom pay for the {label}?"]


def make_questions(world, M):
    life, seed = world["life"], world["seed"]
    rng = random.Random(f"v2:{life}:{seed}:questions")
    P = world["parts"]
    qs = []

    def add(kind, text, tg, given=()):
        qs.append(dict(id=f"q{len(qs) + 1:02d}", kind=kind, question=text, target=tg, given=list(given)))

    def pq(p, sid=None):
        s = p["series"][0] if sid is None else next(x for x in p["series"] if x["id"] == sid)
        if p["rival"] or s["kind"] == "rival":
            return rng.choice(Q_PRICE_S).format(shop=s["shop"], name=p["product"]), [s["shop"], p["product"]]
        return rng.choice(Q_PRICE).format(name=p["product"]), [p["product"]]

    g, w2 = P[0], P[1]
    for p in (g, w2):
        t, gv = pq(p)
        add("thick", t, dict(t="price", sid=p["series"][0]["id"]), gv)
    add("thick", f"Which shop did Tom find the {g['product']} at?", dict(t="shop_of", sid=g["series"][0]["id"]), [g["product"]])
    mid = [p for p in P if p["role"] in ("changed", "late") and p["idx"] not in world["rivals"][1:]]
    mid = [p for p in mid if p["idx"] != world["cpart"]] + [P[world["cpart"]]]
    pick = rng.sample([p for p in P if p["role"] in ("changed", "late")], 6)
    for p in pick:
        t, gv = pq(p)
        add("changed", t, dict(t="price", sid=p["series"][0]["id"]), gv)
    o = world["oneoff"]
    for f in ("stopgap", "wanted", "idea", "shop"):
        add("thin", Q_ONEOFF[f], dict(t="oneoff", field=f))
    add("thin", f"What did a salesperson recommend Tom prioritise when selecting {world['tip']['qdesc']}?", dict(t="tip"))
    qv = Q_DROP[:]
    for pi, qt in zip(world["drops"], qv):
        p = P[pi]
        day = p["series"][0]["prices"][1]["from"]
        add("two-hop", qt.format(D=nice_date(day)), dict(t="drop_shop", sid=p["series"][0]["id"], day=day))
    lates = [p for p in P if p["role"] == "late"]
    for p, qt in zip(lates, Q_SHOPPRICE):
        s = p["series"][0]
        add("two-hop", qt.format(shop=s["shop"]), dict(t="shop_price", sid=s["id"]), [s["shop"]])
    for pi in (0, world["cpart"]):
        p = P[pi]
        s = p["series"][0]
        add("nochange", f"Has the price of the {p['product']} at {s['shop']} changed since Tom first quoted it?",
            dict(t="nochange", sid=s["id"]), [p["product"], s["shop"]])
    r0, r1 = P[world["rivals"][0]], P[world["rivals"][1]]
    add("rival", f"Which shop is cheaper for the {r0['product']}: {r0['series'][0]['shop']} or {r0['series'][1]['shop']}?",
        dict(t="cheaper", sid=r0["series"][0]["id"], sid2=r0["series"][1]["id"]), [r0["product"]])
    add("rival", f"How much is {r1['series'][1]['shop']} asking for the {r1['product']}?",
        dict(t="price", sid=r1["series"][1]["id"]), [r1["product"]])
    for qt in Q_UNPRICED:
        add("empty-priced", qt.format(name=world["unpriced"]["product"]), dict(t="unpriced"), [world["unpriced"]["product"]])
    for qt, lab in zip(Q_ABSENT, world["absent"]["labels"]):
        add("empty-absent", qt.format(label=lab), dict(t="absent"), [lab])
    for q in qs:
        q["as_of"] = {}
        for D in ASK:
            a, ev = q_truth(world, M, q["target"], D)
            q["as_of"][str(D)] = dict(answer=a, evidence=ev)
        q["evidence"] = sorted({i for v in q["as_of"].values() for i in v["evidence"]})
    return qs


# ---------------------------------------------------------------- build / write / check
def dumps(o):
    return json.dumps(o, indent=2, ensure_ascii=False) + "\n"


def build(life, seed):
    world = build_world(life, seed)
    entries, M = build_log(world)
    asks = {}
    for m in M:
        if m["fact"] == "ask":
            a, ev = ask_truth(M, m)
            asks[m["id"]] = dict(ts=m["ts"], target=m["target"], answer=a, evidence=ev)
    qs = make_questions(world, M)
    return {
        "log.jsonl": "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries),
        "asks_truth.json": dumps(asks),
        "questions.json": dumps(qs),
        "log_meta.json": dumps(M),
        "timeline.json": dumps(world),
    }


def view_md(life, seed):
    entries = [json.loads(x) for x in build(life, seed)["log.jsonl"].splitlines()]
    out = ["# Tom's log (v2, build life): a readable copy of tom/data/v2/build/log.jsonl", "",
           "Made for reading only; the frozen file is the jsonl. Lines marked (asks) are Tom asking his assistant. "
           "The heldout life is never shown here.", ""]
    by = {}
    for e in entries:
        by.setdefault(e["day"], []).append(e)
    for d in range(1, DAYS + 1):
        dt = date_of(d)
        out.append(f"## {dt.strftime('%a')} {dt.day} {dt.strftime('%b %Y')}")
        if d not in by:
            out.append("- (nothing logged)")
        for e in by.get(d, []):
            mark = " (asks)" if e["kind"] == "ask" else ""
            out.append(f"- {e['ts'][11:16]} Tom{mark}: {e['text']}")
        out.append("")
    return "\n".join(out)


def check(life, datadir):
    d = datadir / life
    err = []
    try:
        world = json.loads((d / "timeline.json").read_text())
        log = [json.loads(x) for x in (d / "log.jsonl").read_text().splitlines()]
        qs = json.loads((d / "questions.json").read_text())
        M = json.loads((d / "log_meta.json").read_text())
        asks = json.loads((d / "asks_truth.json").read_text())
    except Exception as e:  # noqa
        return [f"cannot read files: {e}"]
    again = build(life, world["seed"])
    for name, content in again.items():
        if (d / name).read_text() != content:
            err.append(f"{name}: differs from a fresh run with seed {world['seed']}")
    text = {f"{e['day']:03d}.{e['n']}": e["text"] for e in log}
    mm = {m["id"]: m for m in M}
    S = {s["id"]: s for p in world["parts"] for s in p["series"]}
    if set(text) != set(mm):
        err.append("meta ids differ from log ids")
    prev = ""
    perday = {}
    counts = {"tell": 0, "ask": 0, "chatter": 0}
    for e in log:
        if set(e) != {"ts", "day", "n", "kind", "text"}:
            err.append(f"{e['day']}.{e['n']}: wrong keys")
        if e["kind"] not in counts:
            err.append(f"bad kind {e['kind']}")
        else:
            counts[e["kind"]] += 1
        if not e["text"].strip():
            err.append("empty text")
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:00\+08:00", e["ts"]):
            err.append(f"bad ts {e['ts']}")
        if e["ts"][:10] != date_of(e["day"]).isoformat():
            err.append(f"{e['day']}.{e['n']}: ts date does not match day")
        if e["ts"] <= prev:
            err.append(f"{e['day']}.{e['n']}: not in strict time order")
        prev = e["ts"]
        h = int(e["ts"][11:13])
        if not 7 <= h <= 23:
            err.append(f"{e['ts']}: implausible hour")
        perday.setdefault(e["day"], []).append(e["n"])
    for dd, ns in perday.items():
        if ns != list(range(1, len(ns) + 1)):
            err.append(f"day {dd}: n not 1..k")
    empty = [x for x in range(1, DAYS + 1) if x not in perday]
    if not 5 <= len(empty) <= 25:
        err.append(f"{len(empty)} empty days")
    share = counts["chatter"] / len(log)
    if not 0.25 <= share <= 0.5:
        err.append(f"chatter share {share:.2f}")
    if any(len(v) > 6 for v in perday.values()):
        err.append("a day has more than 6 entries")
    # price claims follow from the timeline; money only where it should be
    for nid, m in mm.items():
        tx, day = text[nid], m["day"]
        am = amounts(tx)
        if m["fact"] in NUMF:
            if m["price"] != price_at(S[m["sid"]]["prices"], day):
                err.append(f"{nid}: price claim contradicts timeline")
            if am != [m["price"]]:
                err.append(f"{nid}: amount in text {am} != {m['price']}")
            if m["shop"] != S[m["sid"]]["shop"]:
                err.append(f"{nid}: shop wrong")
            if m["fact"] in ("first", "purchase") and m["shop"] not in tx:
                err.append(f"{nid}: shop missing from text")
        elif am:
            err.append(f"{nid}: unexpected amount in a {m['fact']} entry")
        if m["fact"] == "nochange" and S[m["sid"]]["kind"] == "rival" and m["shop"] not in tx:
            err.append(f"{nid}: rival no-change entry without its shop")
        if m["fact"] == "first":
            p = next(x for x in world["parts"] if x["idx"] == next(x2["idx"] for x2 in world["parts"] if S[m["sid"]] in x2["series"]))
            if p["cat"].lower() not in tx.lower():
                err.append(f"{nid}: first quote lacks the category word")
    for p in world["parts"]:
        if p["cat"].lower() not in p["product"].lower():
            err.append(f"{p['cat']}: category word not in product name")
        for s in p["series"]:
            pr = s["prices"]
            for a, b in zip(pr, pr[1:]):
                if a["until"] != b["from"] - 1:
                    err.append(f"{s['id']}: price intervals have a gap")
    # rival shop never ties with the main shop
    for p in world["parts"]:
        if p["rival"]:
            a, b = p["series"]
            for dd in range(max(a["first_day"], b["first_day"]), DAYS + 1):
                if price_at(a["prices"], dd) == price_at(b["prices"], dd):
                    err.append(f"{p['cat']}: rival ties the main shop on day {dd}")
                    break
    # no price repeated the previous day (same series)
    by = {}
    for m in M:
        if m["fact"] in NUMF:
            by.setdefault((m["sid"], m["day"]), []).append(m["price"])
    for (sid, dd), prs in by.items():
        if len(prs) > 1:
            err.append(f"{sid}: two price statements on day {dd}")
        if dd - 1 in [k[1] for k in by if k[0] == sid] and by[(sid, dd - 1)][0] == prs[0]:
            err.append(f"{sid}: price {prs[0]} repeated on days {dd - 1} and {dd}")
    # absent terms never occur
    for term in world["absent"]["terms"]:
        for nid, tx in text.items():
            if re.search(rf"\b{re.escape(term)}\b", tx, re.I):
                err.append(f"{nid}: absent term '{term}' occurs")
    # in-log asks
    care = {}
    for nid, m in mm.items():
        if m["fact"] != "ask":
            continue
        at = asks.get(nid)
        if not at:
            err.append(f"{nid}: ask without truth")
            continue
        a, ev = ask_truth(M, m)
        if (a, ev) != (at["answer"], at["evidence"]):
            err.append(f"{nid}: ask truth differs from recomputation")
        if any((int(i[:3]), int(i[4:])) >= (m["day"], int(nid[4:])) for i in at["evidence"]):
            err.append(f"{nid}: ask evidence is not earlier than the ask")
        if at["answer"] == UNKNOWN and m["target"]["type"] != "psu":
            err.append(f"{nid}: ask cannot be answered from earlier entries")
        if any(mm[i]["fact"] in ("oneoff", "tip") for i in at["evidence"]):
            err.append(f"{nid}: ask touches the one-off or the tip")
        if m["cat"] == world["oneoff"]["cat"] and m["target"]["type"] == "shop":
            err.append(f"{nid}: shop ask about the one-off part")
        if m["target"]["type"] == "price" and at["answer"] != UNKNOWN:
            if mm[at["evidence"][0]]["price"] != int(at["answer"][2:]):
                err.append(f"{nid}: ask answer disagrees with evidence")
        care[m["cat"]] = care.get(m["cat"], 0) + 1
    if set(asks) != {n for n, m in mm.items() if m["fact"] == "ask"}:
        err.append("asks_truth ids differ from the ask entries")
    for pidx in (0, 1):
        c = world["parts"][pidx]["cat"]
        if care.get(c, 0) < 12:
            err.append(f"watched part {c} asked only {care.get(c, 0)} times")
    # questions
    kinds = {}
    for q in qs:
        kinds[q["kind"]] = kinds.get(q["kind"], 0) + 1
        if re.search(r"\bday \d+", q["question"], re.I):
            err.append(f"{q['id']}: wording uses a day number")
        if set(q["as_of"]) != {str(x) for x in ASK}:
            err.append(f"{q['id']}: as_of checkpoints wrong")
        for dd in ASK:
            a, ev = q_truth(world, M, q["target"], dd)
            got = q["as_of"][str(dd)]
            if (a, ev) != (got["answer"], got["evidence"]):
                err.append(f"{q['id']}: day {dd} answer/evidence differ from recomputation")
            if any(i not in mm for i in ev):
                err.append(f"{q['id']}: evidence id missing")
            if any(mm[i]["day"] > dd for i in ev):
                err.append(f"{q['id']}: evidence from the future on day {dd}")
            if q["kind"] == "empty-absent" and ev:
                err.append(f"{q['id']}: absent question has evidence")
            if a != UNKNOWN and not ev:
                err.append(f"{q['id']}: answer without evidence on day {dd}")
            if q["target"]["t"] in ("price", "shop_price") and a != UNKNOWN:
                sid = q["target"]["sid"]
                if a != sgd(price_at(S[sid]["prices"], dd)):
                    err.append(f"{q['id']}: day {dd} answer contradicts the timeline")
        if q["kind"] in ("thin", "two-hop"):
            given = set()
            for g in q["given"]:
                given |= toks(g)
            qt = toks(q["question"]) - given
            for i in q["evidence"]:
                sh = qt & toks(text[i])
                if sh:
                    err.append(f"{q['id']}: shares words {sorted(sh)} with entry {i}")
    ch = [q for q in qs if q["kind"] in ("changed", "nochange", "rival")]
    if not any(len({v["answer"] for v in q["as_of"].values()}) > 1 for q in qs if q["kind"] == "changed"):
        err.append("no changed question changes its answer")
    for q in qs:
        if q["kind"] == "nochange" and "no" not in {v["answer"] for v in q["as_of"].values()}:
            err.append(f"{q['id']}: never answers 'no' (the no-change entry does not matter)")
        if q["kind"] == "rival" and q["target"]["t"] == "cheaper" and UNKNOWN == q["as_of"]["100"]["answer"]:
            err.append(f"{q['id']}: rival question unanswerable at day 100")
    if not 24 <= len(qs) <= 28:
        err.append(f"{len(qs)} questions")
    info = dict(entries=len(log), counts=counts, empty_days=len(empty), questions=kinds,
                asks_by_part=care)
    return err, info


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--life", choices=["build", "heldout", "all"], default="all")
    ap.add_argument("--seed", type=int, help="override the seed (single life only)")
    ap.add_argument("--out", type=Path, default=HERE / "data" / "v2")
    ap.add_argument("--view", type=Path, default=HERE / "view" / "build-log.md")
    ap.add_argument("--check", action="store_true")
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
            err, info = res
            print(f"{life}: {'OK' if not err else 'FAIL'} {json.dumps(info)}")
            for e in err[:40]:
                print("  -", e)
            bad |= bool(err)
        sys.exit(bad)
    names = ("timeline.json", "log.jsonl", "asks_truth.json", "questions.json", "log_meta.json")
    if a.freeze:
        lines = ["# FROZEN: Tom's conversation log (v2)", "",
                 f"Frozen on {datetime.date.today().isoformat()}, before any retrieval lane exists.",
                 "v2 replaced v1 (the diary in data/build and data/heldout, which stays as it is) after the operator's realism review of 13 Dec 2026, before any retrieval lane existed.",
                 "",
                 "Rule: these files do not change. If the generator changes, regenerate under a new folder and a new date; never overwrite.",
                 "`heldout` is not to be read by anyone tuning a lane (cats included); only the final run opens it. There is no view of it.",
                 "A lane gets only `ts`, `kind`, `text` of each entry of `log.jsonl`, in order, and the question texts of `questions.json`.",
                 "Never fed to a lane: `asks_truth.json`, `log_meta.json`, `timeline.json`, and the `as_of` answers and evidence in `questions.json`.",
                 "", "Regenerate: `python3 tom/make_log.py` (check: `--check`; freeze: `--freeze`).", ""]
        for life in lives:
            world = json.loads((a.out / life / "timeline.json").read_text())
            lines += [f"## {life} (seed {world['seed']})", ""]
            for name in names:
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
        if life == "build":
            a.view.parent.mkdir(parents=True, exist_ok=True)
            a.view.write_text(view_md(life, seed))
            print("view ->", a.view)


if __name__ == "__main__":
    main()
