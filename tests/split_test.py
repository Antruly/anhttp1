#!/usr/bin/env python3
"""Split-invariance tests: header stream splits, parse_request_with last_len
incremental feeding, and chunked decoder splits (including every cut)."""
import hashlib
import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vectors import RS, REQUESTS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANL = os.environ.get("ANHTTP1_BIN", os.path.join(ROOT, "build", "anhttp1"))
RUST = os.environ.get(
    "VERILITH_DIFF_BIN",
    os.path.join(ROOT, "build", "cargo-diff", "release", "verilith-diff"),
)


def rec(tag, payload):
    return bytes([tag]) + struct.pack("<I", len(payload)) + payload


def rec_raw(tag, payload):
    return bytes([tag]) + struct.pack("<I", len(payload)) + payload


def split_payload(data, cuts):
    cuts = sorted(set(c for c in cuts if 0 <= c <= len(data)))
    pieces = []
    prev = 0
    for c in cuts + [len(data)]:
        pieces.append(data[prev:c])
        prev = c
    pl = struct.pack("<I", len(pieces))
    for p in pieces:
        pl += struct.pack("<I", len(p)) + p
    return pl


def run(tool, data):
    p = subprocess.run([tool], input=data, capture_output=True)
    if p.returncode != 0:
        raise SystemExit("tool failed %s rc=%d %s" % (tool, p.returncode, p.stderr[:400]))
    return p.stdout.decode().splitlines()


def fields(line):
    out = {}
    for tok in line.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def main():
    if not os.path.exists(RUST):
        print("split_test: skipped (verilith-diff unavailable)")
        return 0
    # 1. every proper prefix of the main request is Partial
    reqm = RS
    respm = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nX: y\r\n\r\n"
    pre_records = []
    pre_meta = []
    for k in range(len(reqm)):
        pre_records.append(rec(0, reqm[:k]))
        pre_meta.append(("req", k))
        if k < 200 or k == len(reqm) - 1:
            pre_records.append(rec(1, respm[:k % len(respm)]))
            pre_meta.append(("resp", k))
    out = run(ANL, b"".join(pre_records))
    for line, (kind, k) in zip(out, pre_meta):
        assert fields(line)["status"] == "P", (kind, k, line)

    # 2. stream splits (every cut, byte-at-a-time, random multi-piece) match one-shot
    req_msgs = [
        reqm,
        b"GET / HTTP/1.1\r\nHost: a\r\n\r\n",
        b"GET / HTTP/1.1\r\nHost: a\r\n\r\nTRAILING",
        b"GET / HTTP/1.1\r\nHost: a\r\n",
        b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n",
        b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 6\r\nTransfer-Encoding: chunked\r\n\r\n",
        b"GET / HTTP/1.1\nHost: a\r\n\r\n",
        b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked, identity\r\n\r\n",
    ]
    resp_msgs = [
        respm,
        b"HTTP/1.1 200 OK\r\n\r\n",
        b"HTTP/1.0 404 \r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n",
        b"HTTP/1.1 204 No Content\r\nContent-Length: 5\r\n\r\n",
        b"HTTP/1.1 200",
    ]
    split_records = []
    split_meta = []  # (one_shot_idx, kind, desc)
    for m in req_msgs:
        os_idx = len(split_records)
        split_records.append(rec(0, m))
        split_meta.append(None)
        cutsets = []
        for cut in range(1, len(m)):
            cutsets.append([cut])
        if len(m) <= 800:
            cutsets.append(list(range(1, len(m))))  # byte-at-a-time
        cutsets += [[1, len(m) - 1], [max(0, len(m) // 3), max(1, 2 * len(m) // 3)]]
        for cuts in cutsets:
            idx = len(split_records)
            split_records.append(rec(7, split_payload(m, cuts)))
            split_meta.append((os_idx, "req", tuple(cuts)))
    for m in resp_msgs:
        os_idx = len(split_records)
        split_records.append(rec(1, m))
        split_meta.append(None)
        for cut in range(1, len(m)):
            idx = len(split_records)
            split_records.append(rec(10, split_payload(m, [cut])))
            split_meta.append((os_idx, "resp", (cut,)))
        idx = len(split_records)
        split_records.append(rec(10, split_payload(m, list(range(1, len(m))))))
        split_meta.append((os_idx, "resp", "bytes"))
    a = run(ANL, b"".join(split_records))
    b = run(RUST, b"".join(split_records))
    assert a == b, "stream split outputs differ from verilith"
    for line, meta in zip(a, split_meta):
        if meta is None:
            continue
        os_idx, kind, desc = meta
        assert line == a[os_idx], (kind, desc, line, a[os_idx])
    n_stream_splits = sum(1 for m in split_meta if m is not None)

    # 3. parse_request_with last_len: byte-at-a-time and two-piece splits
    grow_records = []
    grow_meta = []
    for m in [RS, b"GET / HTTP/1.1\r\nHost: a\r\nX: y\r\n\r\n"]:
        os_idx = len(grow_records)
        grow_records.append(rec(0, m))
        grow_meta.append(("oneshot", None))
        last = 0
        for n in range(1, len(m) + 1):
            pl = struct.pack("<II", last, 100) + m[:n]
            grow_records.append(rec(4, pl))
            grow_meta.append(("byte", (n, len(m))))
            last = n
        for cut in range(1, len(m)):
            pl = struct.pack("<II", 0, 100) + m[:cut]
            grow_records.append(rec(4, pl))
            grow_meta.append(("split1", (cut, len(m))))
            pl2 = struct.pack("<II", cut, 100) + m
            grow_records.append(rec(4, pl2))
            grow_meta.append(("split2", (cut, len(m))))
    ga = run(ANL, b"".join(grow_records))
    gb = run(RUST, b"".join(grow_records))
    assert ga == gb, "last_len outputs differ from verilith"
    # byte-at-a-time: all partial until exactly complete
    pos = 0
    for m in [RS, b"GET / HTTP/1.1\r\nHost: a\r\nX: y\r\n\r\n"]:
        one = fields(ga[pos]); pos += 1
        assert one["status"] == "C"
        for n in range(1, len(m)):
            f = fields(ga[pos]); pos += 1
            assert f["status"] == "P", (n, ga[pos - 1])
        f = fields(ga[pos]); pos += 1
        assert f["status"] == "C" and f["head"] == one["head"], (f, one)
        for cut in range(1, len(m)):
            f1 = fields(ga[pos]); pos += 1
            f2 = fields(ga[pos]); pos += 1
            assert f1["status"] == "P", ("split1", cut, f1)
            assert f2 == one, ("split2", cut, f2, one)

    # 4. chunked decoder split-invariance (every pair of cuts and byte-at-a-time)
    chunk_bodies = [
        b"6;ext=\"q\\\"v\"\r\nhello \r\n5\r\nworld\r\n0\r\nTrailer: x\r\n\r\nNEXT",
        b"4\r\nWiki\r\n6;ext=1\r\npedia \r\nA\r\nin chunks.\r\n0\r\nX-T: 1\r\n\r\nNEXT",
        b"5\r\nhello\r\n0\r\n\r\n",
        b"5\r\nhel",
    ]
    c_recs = []
    c_meta = []
    for body in chunk_bodies:
        for keep in (False, True):
            tag_one = 8 if keep else 5
            tag_sp = 9 if keep else 6
            one_idx = len(c_recs)
            c_recs.append(rec(tag_one, body))
            c_meta.append(("one", None))
            for i in range(0, len(body) + 1):
                cuts = [i]
                idx = len(c_recs)
                c_recs.append(rec(tag_sp, split_payload(body, cuts)))
                c_meta.append(("split", one_idx))
                if i < len(body):
                    for j in range(i, len(body) + 1):
                        idx = len(c_recs)
                        c_recs.append(rec(tag_sp, split_payload(body, [i, j])))
                        c_meta.append(("split", one_idx))
            if len(body) <= 90:
                idx = len(c_recs)
                c_recs.append(rec(tag_sp, split_payload(body, list(range(1, len(body))))))
                c_meta.append(("split", one_idx))
    ca = run(ANL, b"".join(c_recs))
    cb = run(RUST, b"".join(c_recs))
    assert ca == cb, "chunked split outputs differ from verilith"
    # every split must have the same semantic fields as its one-shot result
    for line, (kind, one_idx) in zip(ca, c_meta):
        if kind != "split":
            continue
        f = fields(line)
        o = fields(ca[one_idx])
        for k in ("status", "out", "rest", "sha", "in_data"):
            assert f[k] == o[k], (k, line, ca[one_idx])
        assert "restsha" in f
    n_chunk_splits = sum(1 for m in c_meta if m[0] == "split")

    print("split_test: %d stream split cases, %d last_len cases, %d chunked splits ok"
          % (n_stream_splits, len(grow_records), n_chunk_splits))
    return 0


if __name__ == "__main__":
    sys.exit(main())
