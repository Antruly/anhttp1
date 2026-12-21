#!/usr/bin/env python3
"""Differential tests for the full-message streaming HTTP/1 parser.

Compares build/stream_trace (anhttp1 streaming C ABI) against
build/llhttp_stream_oracle (llhttp 9.5.0) at event level:

1. whole-feed event traces on the explicit vectors, deterministic corpus,
   streaming-specific messages and a random lenient-flag mask sample;
2. an explicit matrix covering all eleven llhttp LENIENT_* flags;
3. split-feed normalized traces, final status, finish status and absolute
   error position on deterministic random split points.

Every difference must either match the llhttp oracle or fall into the
documented `split_error_span` whitelist (an in-progress token on an error
feed is flushed by llhttp only depending on the feed boundary; final
errno, finish and absolute error position still match).
"""
import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus
from vectors import REQUESTS, CHUNKS, CHUNK_ERRORS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORACLE = os.environ.get("LLHTTP_STREAM_ORACLE",
                        os.path.join(ROOT, "build", "llhttp_stream_oracle"))
TRACE = os.environ.get("ANHTTP1_STREAM_TRACE",
                       os.path.join(ROOT, "build", "stream_trace"))

CHUNK_PRE = b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n"


def pack(records):
    out = struct.pack("<I", len(records))
    for _name, tag, mode, flags, payload in records:
        out += struct.pack("<IIII", tag, flags, mode, len(payload)) + payload
    return out


def run(exe, bundle):
    p = subprocess.run([exe], input=bundle, capture_output=True)
    if p.returncode != 0:
        raise SystemExit("%s failed rc=%d %s" %
                         (exe, p.returncode, p.stderr[:300].decode(errors="replace")))
    return p.stdout.decode("latin1").splitlines()


def req_record(tag):
    if tag == 2:
        return 1, 4  # response to HEAD
    if tag == 3:
        return 1, 2  # response to CONNECT
    return (0, 0) if tag == 0 else (1, 0)


def corpus_records():
    recs = []
    for name, tag, payload, exp in REQUESTS:
        rtag, mode = req_record(tag)
        recs.append((name, rtag, mode, 0, payload))
    for name, payload, _keep, exp in CHUNKS:
        if exp[0] == "K":
            recs.append(("chunk_" + name, 0, 0, 0, CHUNK_PRE + payload))
    for i, payload in enumerate(CHUNK_ERRORS):
        recs.append(("chunk_err_%d" % i, 0, 0, 0, CHUNK_PRE + payload))
    fixed = corpus.fixed_records()
    for i, (tag, payload) in enumerate(fixed):
        if tag in (0, 1, 2, 3):
            rtag, mode = req_record(tag)
            recs.append(("fixed_%d" % i, rtag, mode, 0, payload))
        elif tag in (5, 8):
            recs.append(("fixed_%d" % i, 0, 0, 0, CHUNK_PRE + payload))
    gen = corpus.generated_records()
    for i, (tag, payload) in enumerate(gen):
        if tag in (0, 1, 2, 3):
            rtag, mode = req_record(tag)
            recs.append(("gen_%d" % i, rtag, mode, 0, payload))
        elif tag in (5, 8):
            recs.append(("gen_%d" % i, 0, 0, 0, CHUNK_PRE + payload))
    return recs


def extra_records():
    return [
        ("upgrade_req", 0, 0, 0,
         b"GET / HTTP/1.1\r\nHost: a\r\nConnection: upgrade\r\nUpgrade: websocket\r\n\r\nRAW"),
        ("upgrade_101", 1, 0, 0,
         b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\nWSFRAME"),
        ("h2c_upgrade", 0, 0, 0,
         b"GET / HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: h2c\r\n\r\nHTTP2BIN"),
        ("connect_req", 0, 2, 0,
         b"CONNECT host:443 HTTP/1.1\r\nHost: host:443\r\n\r\nRAW"),
        ("connect_2xx", 1, 2, 0,
         b"HTTP/1.1 200 Connection established\r\nContent-Length: 5\r\n\r\nhelloNEXT"),
        ("head_resp", 1, 4, 0,
         b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhelloNEXT"),
        ("h2_preface", 0, 0, 0, b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\nBIN"),
        ("pipelined_3", 0, 0, 0,
         b"GET /1 HTTP/1.1\r\nHost: a\r\n\r\n"
         b"POST /2 HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\n\r\nabc"
         b"GET /3 HTTP/1.1\r\nHost: a\r\n\r\n"),
        ("eof_resp_10", 1, 0, 0, b"HTTP/1.0 200 OK\r\n\r\nbody-eof"),
        ("eof_resp_gzip_te", 1, 0, 0, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\ngzipbytes"),
        ("http09_req", 0, 0, 0, b"GET /\r\n\r\n"),
        ("skip_req_cl", 0, 1, 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\nhelloNEXT"),
        ("skip_resp_cl", 1, 1, 0, b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhelloNEXT"),
        ("skip_resp_chunk", 1, 1, 0,
         b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\nNEXT"),
        ("trailer_empty", 0, 0, 0,
         CHUNK_PRE + b"5\r\nhello\r\n0\r\nX-Empty:\r\nX-T: 1\r\n\r\nNEXT"),
        ("cl_then_connection", 0, 0, 0,
         b"POST /u HTTP/1.1\r\nHost: a\r\nContent-Length: 4\r\n"
         b"Connection: keep-alive\r\n\r\nbody"),
        ("cl_then_upgrade", 0, 0, 0,
         b"POST /u HTTP/1.1\r\nHost: a\r\nContent-Length: 4\r\n"
         b"Upgrade: h2c\r\nConnection: Upgrade\r\n\r\nbody"),

        ("chunk_ext_quoted", 0, 0, 0,
         CHUNK_PRE + b'5;a="b\\"c";e=\r\nhello\r\n0\r\n\r\n'),
        ("lenient_lf_chunk", 0, 0, 256,
         CHUNK_PRE + b"5\nhello\r\n0\n\n"),
        ("lenient_combined", 0, 0, 256 | 64,
         CHUNK_PRE + b"5\nhello\r\n0\n\n"),
        ("lenient_spaces_chunk", 0, 0, 512,
         CHUNK_PRE + b"5 ;a=b\r\nhello\r\n0\r\n\r\n"),
        ("lenient_no_crlf_chunk", 0, 0, 128,
         CHUNK_PRE + b"5\r\nhello0\r\n\r\n"),
        ("lenient_headers_obs", 0, 0, 1,
         b"GET / HTTP/1.1\r\nX: a\r\n b\r\n\r\n"),
        ("lenient_headers_space_colon", 0, 0, 1,
         b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding : chunked\r\n\r\n0\r\n\r\n"),
        ("lenient_cl_te", 0, 0, 2,
         b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"),
        ("lenient_te_gzip", 0, 0, 8,
         b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: gzip\r\n\r\nabc"),
        ("lenient_version", 0, 0, 16,
         b"GET / HTTP/1.9\r\nHost: a\r\n\r\n"),
        ("lenient_data_close", 0, 0, 32,
         b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\nGARBAGE"),
        ("lenient_cr_startline", 0, 0, 64,
         b"GET / HTTP/1.1\rHost: a\r\n\r\n"),
        ("lenient_value_relaxed", 0, 0, 1024,
         b"GET / HTTP/1.1\r\nHost: a\r\nX: a\x01b\r\n\r\n"),
    ]


FLAG_MATRIX = [
    ("none_obs_fold", 0, 0, b"GET / HTTP/1.1\r\nX: a\r\n b\r\n\r\n"),
    ("headers_obs_fold", 1, 0, b"GET / HTTP/1.1\r\nX: a\r\n b\r\n\r\n"),
    ("headers_obs_tab", 1, 0, b"GET / HTTP/1.1\r\nX: a\r\n\tb\r\n\r\n"),
    ("headers_space_colon_special", 1, 0,
     b"POST / HTTP/1.1\r\nContent-Length : 5\r\n\r\nhello"),
    ("headers_space_colon_generic_rejected", 1, 0,
     b"GET / HTTP/1.1\r\nX : y\r\n\r\n"),
    ("headers_leading_space", 1, 0, b"GET / HTTP/1.1\r\n X: y\r\n\r\n"),
    ("headers_leading_tab_rejected", 1, 0, b"GET / HTTP/1.1\r\n\tX: y\r\n\r\n"),
    ("headers_empty_then_obs", 1, 0, b"GET / HTTP/1.1\r\nX:\r\n b\r\n\r\n"),
    ("headers_empty_cr", 1, 0, b"GET / HTTP/1.1\r\nX: \rY: b\r\n\r\n"),
    ("chunked_length_cl_te", 2, 0,
     b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"),
    ("chunked_length_resp_cl_te", 2, 1,
     b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"),
    ("chunked_length_te_cl", 2, 0,
     b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\nContent-Length: 1\r\n\r\n0\r\n\r\n"),
    ("keep_alive_close_pipeline", 4, 0,
     b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\nGET / HTTP/1.1\r\nHost: a\r\n\r\n"),
    ("keep_alive_http10_pipeline", 4, 0,
     b"GET / HTTP/1.0\r\n\r\nGET / HTTP/1.0\r\n\r\n"),
    ("transfer_encoding_gzip_req", 8, 0,
     b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: gzip\r\n\r\nabc"),
    ("transfer_encoding_gzip_resp", 8, 1,
     b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\nabc"),
    ("transfer_encoding_list", 8, 0,
     b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked, identity\r\n\r\n0\r\n\r\n"),
    ("transfer_encoding_duplicate", 8, 0,
     b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"),
    ("version_1_9", 16, 0, b"GET / HTTP/1.9\r\nHost: a\r\n\r\n"),
    ("version_2_0_req", 16, 0, b"GET / HTTP/2.0\r\nHost: a\r\n\r\n"),
    ("version_1_9_resp", 16, 1, b"HTTP/1.9 200 OK\r\n\r\n"),
    ("data_after_close", 32, 0,
     b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\nGARBAGE"),
    ("data_after_close_pipeline", 32, 0,
     b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\nGET / HTTP/1.1\r\nHost: b\r\n\r\n"),
    ("optional_lf_reqline_cr", 64, 0, b"GET / HTTP/1.1\rHost: a\r\n\r\n"),
    ("optional_lf_resp_cr", 64, 1, b"HTTP/1.1 200 OK\rX: y\r\n\r\n"),
    ("optional_lf_resp_noreason_cr", 64, 1, b"HTTP/1.1 200\rX: y\r\n\r\n"),
    ("optional_lf_header_cr_rejected", 64, 0, b"GET / HTTP/1.1\r\nHost: a\rX: b\r\n\r\n"),
    ("optional_crlf_chunk_data", 128, 0, CHUNK_PRE + b"5\r\nhello0\r\n\r\n"),
    ("optional_cr_before_lf_req", 256, 0, b"GET / HTTP/1.1\r\nHost: a\n\r\n"),
    ("optional_cr_before_lf_chunk_256", 256, 0, CHUNK_PRE + b"5\nhello\r\n0\n\n"),
    ("optional_cr_before_lf_chunk_256_64", 256 | 64, 0, CHUNK_PRE + b"5\nhello\r\n0\n\n"),
    ("optional_cr_before_lf_ext", 256, 0, CHUNK_PRE + b"5;a\nhello\r\n0\n\n"),
    ("spaces_after_chunk_size", 512, 0, CHUNK_PRE + b"5 \r\nhello\r\n0\r\n\r\n"),
    ("spaces_after_chunk_size_ext", 512, 0, CHUNK_PRE + b"5 ;a=b\r\nhello\r\n0\r\n\r\n"),
    ("header_value_relaxed_ctl", 1024, 0, b"GET / HTTP/1.1\r\nHost: a\r\nX: a\x01b\r\n\r\n"),
    ("header_value_relaxed_cr", 1024, 0, b"GET / HTTP/1.1\r\nHost: a\r\nX: a\rb\r\n\r\n"),
    ("header_value_relaxed_tab", 1024, 0, b"GET / HTTP/1.1\r\nHost: a\r\nX: a\tb\r\n\r\n"),
    ("optional_lf_after_cr_chunk_ext", 64, 0, CHUNK_PRE + b"5;a\rXhello\r\n0\r\n\r\n"),
    ("optional_lf_after_cr_chunk_128", 128, 0, CHUNK_PRE + b"5;a\rXhello\r\n0\r\n\r\n"),
]


def compare_exact(label, recs):
    bundle = pack(recs)
    a = run(ORACLE, bundle)
    b = run(TRACE, bundle)
    if len(a) != len(b):
        raise SystemExit("%s: trace line count differs %d vs %d" % (label, len(a), len(b)))
    bad = [(i, recs[i], a[i], b[i]) for i in range(len(recs)) if a[i] != b[i]]
    if bad:
        for i, rec, ll, an in bad[:10]:
            sys.stderr.write("-- %s %s flags=%d\n  LL: %s\n  AN: %s\n" %
                             (label, rec[0], rec[3], ll[:300], an[:300]))
        raise SystemExit("%s: %d/%d records differ" % (label, len(bad), len(recs)))
    return len(recs)


def pack_split(payload, cuts):
    pieces = []
    prev = 0
    for c in cuts + [len(payload)]:
        pieces.append(payload[prev:c])
        prev = c
    out = struct.pack("<I", len(pieces))
    for p in pieces:
        out += struct.pack("<I", len(p)) + p
    return out


def normalize(line):
    j = line.rfind(" END:")
    ev = line[:j]
    end = line[j + 1:].split()
    out = []
    for t in ev.split():
        if ":" in t:
            k, v = t.split(":", 1)
            if k in ("M", "U", "P", "V", "S", "HF", "HV", "B", "XN", "XV"):
                if v == "":
                    continue
                if out and isinstance(out[-1], tuple) and out[-1][0] == k:
                    out[-1] = (k, out[-1][1] + v)
                else:
                    out.append((k, v))
            else:
                out.append((k, v))
        else:
            out.append(t)
    return out, end


def split_error_span(na, nb):
    """True when event lists differ only in a trailing in-progress token."""
    if na == nb:
        return True
    if len(na) == len(nb):
        if na[:-1] != nb[:-1]:
            return False
        x, y = na[-1], nb[-1]
        if not (isinstance(x, tuple) and isinstance(y, tuple)):
            return False
        return x[0] == y[0] and (x[1].startswith(y[1]) or y[1].startswith(x[1]))
    if len(nb) == len(na) + 1:
        return nb[:len(na)] == na and isinstance(nb[-1], tuple)
    if len(na) == len(nb) + 1:
        return na[:len(nb)] == nb and isinstance(na[-1], tuple)
    return False


def compare_split(recs):
    rng = corpus.Rng(0x51F1D)
    srecs = []
    for name, tag, mode, flags, payload in recs:
        n = len(payload)
        if n == 0:
            continue
        cuts = sorted(set(rng.below(n + 1) for _ in range(min(n, rng.below(8) + 1))))
        srecs.append((name, tag, mode | 8, flags, pack_split(payload, cuts)))
    bundle = pack(srecs)
    a = run(ORACLE, bundle)
    b = run(TRACE, bundle)
    exact = 0
    whitelisted = 0
    for i, rec in enumerate(srecs):
        na, pa = normalize(a[i])
        nb, pb = normalize(b[i])
        if pa != pb:
            sys.stderr.write("-- split %s END/status differs: %s vs %s\n" %
                             (rec[0], pa, pb))
            raise SystemExit("split-feed status/position mismatch")
        if na == nb:
            exact += 1
            continue
        err = pa[0].split(":")[1]
        if err != "0" and split_error_span(na, nb):
            whitelisted += 1
            continue
        sys.stderr.write("-- split %s events differ:\n  LL: %s\n  AN: %s\n" %
                         (rec[0], na, nb))
        raise SystemExit("split-feed event mismatch")
    return exact, whitelisted


def main():
    for path in (ORACLE, TRACE):
        if not os.path.exists(path):
            print("stream_diff: skipped (%s unavailable)" % path)
            return 0
    recs = corpus_records() + extra_records()
    whole = compare_exact("whole", recs)
    flags = compare_exact("flags", [("flag_" + n, t, 0, f, p) for n, f, t, p in FLAG_MATRIX])

    # Random lenient-flag masks over a deterministic corpus sample.
    rng = corpus.Rng(0x7A11)
    base = corpus_records()
    mask_recs = []
    for i, (name, tag, mode, _flags, payload) in enumerate(base[:700]):
        mask_recs.append(("%s#mask" % name, tag, mode, rng.below(2048), payload))
    masks = compare_exact("masks", mask_recs)

    # Split feeds over complete vector messages plus a corpus slice.
    split_src = []
    for name, tag, payload, exp in REQUESTS:
        if exp[0] == "C":
            rtag, mode = req_record(tag)
            split_src.append((name, rtag, mode, 0, payload))
    for i, (tag, payload) in enumerate(corpus.generated_records()[:500]):
        if tag in (0, 1, 2, 3):
            rtag, mode = req_record(tag)
            split_src.append(("split_gen_%d" % i, rtag, mode, 0, payload))
        elif tag in (5, 8):
            split_src.append(("split_chunk_%d" % i, 0, 0, 0, CHUNK_PRE + payload))
    for name, payload, _keep, exp in CHUNKS:
        if exp[0] == "K" and exp[1] == 1:
            split_src.append(("split_" + name, 0, 0, 0, CHUNK_PRE + payload))
    sexact, swhite = compare_split(split_src)

    print("stream_diff: whole-feed %d records exact, flag matrix %d exact, "
          "mask sample %d exact" % (whole, flags, masks))
    print("stream_diff: split-feed %d normalized exact, %d whitelisted[split_error_span]"
          % (sexact, swhite))
    print("stream_diff: 0 unexpected differences")
    return 0


if __name__ == "__main__":
    sys.exit(main())
