#!/usr/bin/env python3
"""Assert explicit expected results from tests/vectors.py against the
AnLang verdict CLI binary."""
import hashlib
import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vectors import REQUESTS, CHUNKS, CHUNK_ERRORS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.environ.get("ANHTTP1_BIN", os.path.join(ROOT, "build", "anhttp1"))


def rec(tag, payload):
    return bytes([tag]) + struct.pack("<I", len(payload)) + payload


def main():
    records = []
    checks = []
    for name, tag, payload, exp in REQUESTS:
        records.append(rec(tag, payload))
        checks.append(("req", name, exp))
    for name, payload, keep, exp in CHUNKS:
        records.append(rec(8 if keep else 5, payload))
        checks.append(("chunk", name, exp))
    for i, payload in enumerate(CHUNK_ERRORS):
        records.append(rec(5, payload))
        checks.append(("chunk", "err%d" % i, ("K", 2, 0, 0, None)))

    data = b"".join(records)
    p = subprocess.run([TOOL], input=data, capture_output=True)
    if p.returncode != 0:
        print("tool failed:", p.stderr.decode(errors="replace"))
        return 1
    lines = p.stdout.decode().splitlines()
    if len(lines) != len(checks):
        print("line count mismatch", len(lines), len(checks))
        return 1
    failures = 0
    for (kind, name, exp), line in zip(checks, lines):
        if kind == "req":
            got = {}
            for tok in line.split():
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    got[k] = v
            if exp[0] == "P":
                ok = got["status"] == "P" and got["err"] == "0"
            elif exp[0] == "E":
                ok = got["status"] == "E" and got["err"] == str(exp[1])
            else:
                _, head_len, bk, bl, nh = exp
                ok = (got["status"] == "C" and got["err"] == "0"
                      and int(got["head"]) == head_len
                      and got["body"] == ("%d:%d" % (bk, bl))
                      and int(got["nh"]) == nh)
            if not ok:
                failures += 1
                print("FAIL req", name, "got:", line, "expected:", exp)
        else:
            got = {}
            for tok in line.split():
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    got[k] = v
            _, st, outn, rest, body = exp
            status = {0: "more", 1: "done", 2: "invalid"}[st]
            ok = (got["status"] == status and int(got["out"]) == outn and int(got["rest"]) == rest)
            if body is not None:
                ok = ok and got["sha"] == hashlib.sha256(body).hexdigest()
            else:
                ok = ok and got["sha"] == "-" if st == 2 else ok
            if not ok:
                failures += 1
                print("FAIL chunk", name, "got:", line, "expected:", exp)
    if failures:
        print("vectors_test: %d failures" % failures)
        return 1
    print("vectors_test: %d vectors ok" % len(checks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
