#!/usr/bin/env python3
"""Differential test: AnLang verdict tool vs verilith-http verdict tool over
the deterministic corpus (fixed vectors + generated/mutated messages)."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANL = os.environ.get("ANHTTP1_BIN", os.path.join(ROOT, "build", "anhttp1"))
RUST = os.environ.get(
    "VERILITH_DIFF_BIN",
    os.path.join(ROOT, "build", "cargo-diff", "release", "verilith-diff"),
)


def main():
    records = corpus.all_records()
    data = corpus.pack(records)
    outs = []
    for tool in (ANL, RUST):
        p = subprocess.run([tool], input=data, capture_output=True)
        if p.returncode != 0:
            print("tool failed", tool, p.returncode, p.stderr[:400].decode(errors="replace"))
            return 1
        outs.append(p.stdout.decode().splitlines())
    a, b = outs
    if len(a) != len(b):
        print("line count mismatch", len(a), len(b))
        return 1
    mismatches = 0
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            mismatches += 1
            if mismatches <= 20:
                tag, payload = records[i]
                print("MISMATCH record", i, "tag", tag, "payload", repr(payload[:120]))
                print("  anhttp1:", x)
                print("  verilith:", y)
    if mismatches:
        print("diff_test: FAILED %d/%d" % (mismatches, len(a)))
        return 1
    print("diff_test: %d records agree" % len(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
