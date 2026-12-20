#!/usr/bin/env python3
"""Differential test: anhttp1 vs llhttp 9.5.0 strict-mode oracle.

Compares the explicit vectors from tests/vectors.py plus the generated/mutated
corpus from tests/corpus.py record by record.  Every difference must fall in
one of the documented llhttp-vs-RFC whitelist categories in
tests/compliance.py (summarised in docs/COMPLIANCE.md).
"""
import json
import os
import re
import struct
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compliance
import corpus
from vectors import REQUESTS, CHUNKS, CHUNK_ERRORS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANL = os.environ.get("ANHTTP1_BIN", os.path.join(ROOT, "build", "anhttp1"))
ORACLE = os.environ.get("LLHTTP_ORACLE", os.path.join(ROOT, "build", "llhttp_oracle"))


def record_list():
    recs = []
    seen = set()

    def add(tag, payload):
        key = (tag, payload)
        if key not in seen:
            seen.add(key)
            recs.append(key)

    for _name, tag, payload, _exp in REQUESTS:
        add(tag, payload)
    for _name, payload, keep, _exp in CHUNKS:
        add(8 if keep else 5, payload)
    for payload in CHUNK_ERRORS:
        add(5, payload)
    for tag, payload in corpus.generated_records():
        add(tag, payload)
    for tag, payload in corpus.fixed_records():
        add(tag, payload)
    return recs


def fetch_upstream_vectors():
    """Best-effort fetch of nodejs/llhttp *.http test vectors.

    The upstream main branch no longer ships a test/ directory with *.http
    files, so this probe normally returns an empty list and the run reports it
    as skipped.  It never aborts the test.
    """
    try:
        url = ("https://api.github.com/repos/nodejs/llhttp/git/trees/main"
               "?recursive=1")
        req = urllib.request.Request(url, headers={"User-Agent": "anhttp1-tests"})
        with urllib.request.urlopen(req, timeout=5) as r:
            tree = json.load(r)
        paths = [x["path"] for x in tree.get("tree", [])
                 if x["path"].endswith(".http")]
        out = []
        for p in paths[:64]:
            raw = ("https://raw.githubusercontent.com/nodejs/llhttp/main/"
                   + p)
            req = urllib.request.Request(raw, headers={"User-Agent": "anhttp1-tests"})
            with urllib.request.urlopen(req, timeout=5) as r:
                out.append((p, r.read()))
        return out
    except Exception as e:
        return ("skip", str(e))


def main():
    if not os.path.exists(ORACLE):
        print("llhttp_diff: skipped (oracle binary not built)")
        return 0
    recs = record_list()
    data = corpus.pack(recs)
    outs = []
    for tool in (ANL, ORACLE):
        p = subprocess.run([tool], input=data, capture_output=True)
        if p.returncode != 0:
            print("tool failed", tool, p.returncode,
                  p.stderr[:400].decode(errors="replace"))
            return 1
        outs.append(p.stdout.decode("latin1").splitlines())
    a, b = outs
    if len(a) != len(b):
        print("line count mismatch", len(a), len(b))
        return 1

    counts = {}
    mismatches = 0
    unexpected = []
    for i, (x, y) in enumerate(zip(a, b)):
        if x == y:
            continue
        mismatches += 1
        tag, payload = recs[i]
        cat = compliance.classify_llhttp_diff(tag, payload, x, y)
        if cat is None:
            unexpected.append((i, tag, payload, x, y))
        else:
            counts[cat] = counts.get(cat, 0) + 1

    upstream = fetch_upstream_vectors()
    if isinstance(upstream, tuple):
        print("llhttp_diff: upstream llhttp *.http vectors skipped: %s" %
              upstream[1])
    elif not upstream:
        print("llhttp_diff: upstream llhttp *.http vectors skipped "
              "(none found in nodejs/llhttp main tree)")
    else:
        print("llhttp_diff: fetched %d upstream .http files (not executed)"
              % len(upstream))

    print("llhttp_diff: %d records, %d exact matches, %d whitelisted "
          "differences, %d unexpected" %
          (len(a), len(a) - mismatches, mismatches - len(unexpected),
           len(unexpected)))
    for cat in sorted(counts):
        print("  whitelist[%s]=%d: %s" %
              (cat, counts[cat], compliance.WHITELIST_DOC.get(cat, "")))
    if unexpected:
        for i, tag, payload, x, y in unexpected[:20]:
            print("UNEXPECTED record", i, "tag", tag,
                  "payload", repr(payload[:160]))
            print("  anhttp1:", x)
            print("  llhttp :", y)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
