#!/usr/bin/env python3
"""Differential tests for the direct/borrowed streaming C ABI.

Runs the same whole-feed, lenient-flag matrix, mask-sample and split-feed
corpora as stream_diff.py against the llhttp 9.5.0 oracle, but drives the
streaming parser through anhttp1_stream_new_direct / _feed_direct /
_finish_direct (borrowed input views, llhttp-parity event stream).
"""
import os
import sys

os.environ["ANHTTP1_DIRECT"] = "1"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus  # noqa: E402
import stream_diff as sd  # noqa: E402
from vectors import REQUESTS, CHUNKS  # noqa: E402


def main():
    for path in (sd.ORACLE, sd.TRACE):
        if not os.path.exists(path):
            print("direct_diff: skipped (%s unavailable)" % path)
            return 0
    recs = sd.corpus_records() + sd.extra_records()
    whole = sd.compare_exact("direct-whole", recs)
    flags = sd.compare_exact(
        "direct-flags", [("flag_" + n, t, 0, f, p) for n, f, t, p in sd.FLAG_MATRIX])
    rng = corpus.Rng(0x7A11)
    base = sd.corpus_records()
    mask_recs = []
    for i, (name, tag, mode, _flags, payload) in enumerate(base[:700]):
        mask_recs.append(("%s#mask" % name, tag, mode, rng.below(2048), payload))
    masks = sd.compare_exact("direct-masks", mask_recs)

    split_src = []
    for name, tag, payload, exp in REQUESTS:
        if exp[0] == "C":
            rtag, mode = sd.req_record(tag)
            split_src.append((name, rtag, mode, 0, payload))
    for i, (tag, payload) in enumerate(corpus.generated_records()[:500]):
        if tag in (0, 1, 2, 3):
            rtag, mode = sd.req_record(tag)
            split_src.append(("split_gen_%d" % i, rtag, mode, 0, payload))
        elif tag in (5, 8):
            split_src.append(("split_chunk_%d" % i, 0, 0, 0, sd.CHUNK_PRE + payload))
    for name, payload, _keep, exp in CHUNKS:
        if exp[0] == "K" and exp[1] == 1:
            split_src.append(("split_" + name, 0, 0, 0, sd.CHUNK_PRE + payload))
    sexact, swhite = sd.compare_split(split_src)

    print("direct_diff: whole-feed %d records exact, flag matrix %d exact, "
          "mask sample %d exact" % (whole, flags, masks))
    print("direct_diff: split-feed %d normalized exact, %d whitelisted[split_error_span]"
          % (sexact, swhite))
    print("direct_diff: 0 unexpected differences")
    return 0


if __name__ == "__main__":
    sys.exit(main())
