"""Turn text into a vector of 768 numbers, with a cache on disk so reruns are quick.

The embedding server (nomic-embed-text) lives on theclowder. It wants a prefix on every text:
  "search_query: "     for a question
  "search_document: "  for a note that is stored

    from embed import embed_query, embed_document, take_ms
    v = embed_document("Found the GPU at Circuit Alley, S$910")   # a numpy vector, length 768, unit length
    v = embed_query("how much was the GPU?")

Every vector is saved in runner/cache/embeddings.jsonl the first time. The cache also remembers how long
the server took, so `take_ms()` can report the real embedding time even when the vector came from the cache.
"""
import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path

import numpy as np

# CHANGE THIS to your own embedding server: any OpenAI-style /v1/embeddings endpoint serving nomic-embed-text-v1.5.
# The default is a private address on the author's own network; nobody else can reach it.
# Either edit the line, or set EMBED_URL, e.g.  EMBED_URL=http://localhost:8191/v1/embeddings python3 runner/run.py ...
URL = os.environ.get("EMBED_URL", "http://100.95.1.12:8191/v1/embeddings")
# The name the server knows the model by. Ollama calls it "nomic-embed-text": set EMBED_MODEL=nomic-embed-text.
MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text-v1.5")
CACHE_FILE = Path(__file__).resolve().parent / "cache" / "embeddings.jsonl"

_cache = None          # key -> (vector, ms), filled from the file on first use
_ms_used = 0.0         # embedding time (as first measured) of every text used since the last take_ms()
_ms_live = 0.0         # of that, the time really spent waiting on the server now (0 when all came from the cache)


def _load_cache():
    global _cache
    _cache = {}
    if CACHE_FILE.exists():
        with open(CACHE_FILE) as f:
            for line in f:
                row = json.loads(line)
                _cache[row["k"]] = (np.array(row["v"], dtype=np.float32), row["ms"])


def _ask_server(text):
    body = json.dumps({"model": MODEL, "input": [text]}).encode()
    request = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    start = time.perf_counter()
    with urllib.request.urlopen(request, timeout=30) as reply:
        data = json.load(reply)
    ms = (time.perf_counter() - start) * 1000
    return data["data"][0]["embedding"], ms


def _embed(prefix, text):
    global _ms_used, _ms_live
    if _cache is None:
        _load_cache()
    full = prefix + text
    key = hashlib.sha1((MODEL + "|" + full).encode()).hexdigest()
    if key not in _cache:
        try:
            raw, ms = _ask_server(full)
        except OSError as problem:
            raise RuntimeError(f"embedding server not reachable ({URL}): {problem}")
        vector = np.array(raw, dtype=np.float32)
        vector = vector / np.linalg.norm(vector)          # unit length: a dot product is then the cosine
        _cache[key] = (vector, ms)
        _ms_live += ms
        CACHE_FILE.parent.mkdir(exist_ok=True)
        with open(CACHE_FILE, "a") as f:
            f.write(json.dumps({"k": key, "v": [round(float(x), 6) for x in vector], "ms": round(ms, 2)}) + "\n")
    vector, ms = _cache[key]
    _ms_used += ms
    return vector


def preload():
    """Read the cache file now, so the first timed call does not pay for it."""
    if _cache is None:
        _load_cache()


def embed_query(text):
    return _embed("search_query: ", text)


def embed_document(text):
    return _embed("search_document: ", text)


def take_ms():
    """Since the last call, then reset. Returns (embedding time as first measured, time spent waiting on the
    server just now). The second is 0 when everything came from the cache."""
    global _ms_used, _ms_live
    used, live = _ms_used, _ms_live
    _ms_used = _ms_live = 0.0
    return used, live
