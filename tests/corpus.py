"""Deterministic differential-test corpus shared by diff_test.py and
split/chunked tests.  Records use tag + u32le length + payload framing
understood by src/main.anl and tests/diff/src/main.rs."""
import struct
import random

try:
    from vectors import REQUESTS, CHUNKS, CHUNK_ERRORS, RS
except ImportError:
    from .vectors import REQUESTS, CHUNKS, CHUNK_ERRORS, RS


def rec(tag, payload):
    if isinstance(payload, str):
        payload = payload.encode("latin1")
    return bytes([tag]) + struct.pack("<I", len(payload)) + payload


def pack(records):
    return b"".join(rec(t, p) for t, p in records)


class Rng:
    """xorshift64* as used by verilith-http's tests."""

    def __init__(self, seed):
        self.s = seed & ((1 << 64) - 1)

    def next(self):
        x = self.s
        x ^= x >> 12
        x ^= (x << 25) & ((1 << 64) - 1)
        x ^= x >> 27
        self.s = x & ((1 << 64) - 1)
        return (self.s * 0x2545F4914F6CDD1D) & ((1 << 64) - 1)

    def below(self, n):
        return self.next() % n

    def pick(self, xs):
        return xs[self.below(len(xs))]

    def piece(self, good, bad):
        return self.pick(bad) if self.below(16) == 0 else self.pick(good)


def fixed_records():
    out = []
    for _name, tag, payload, _exp in REQUESTS:
        out.append((tag, payload))
    for _name, payload, keep, _exp in CHUNKS:
        out.append((8 if keep else 5, payload))
    for payload in CHUNK_ERRORS:
        out.append((5, payload))
    # pico/verilith style every-prefix partial checks for the main request
    for k in range(len(RS)):
        out.append((0, RS[:k]))
    resp = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nX: y\r\n\r\n"
    for k in range(len(resp)):
        out.append((1, resp[:k]))
    return out


def _gen_msg(r):
    m = bytearray()
    if r.below(16) == 0:
        m += r.pick([b"\r\n", b"\n", b"\r\n\r\n"])
    m += r.piece([b"GET", b"POST", b"M-SEARCH", b"PUT", b"x!#$%&'*+-.^_`|~9"],
                 [b"", b"G T", b"g\0", b"{x}", b"G\xc3\xa9"])
    m += r.piece([b" "], [b"  ", b"\t", b""])
    m += r.piece([b"/", b"/a?b=c", b"*", b"http://x/y", b"/%20~!$&'()*+,;=:@"],
                 [b"/\xff", b"/\x7f", b"", b"/a b", b"/\0"])
    m += r.piece([b" "], [b"  ", b"\t"])
    m += r.piece([b"HTTP/1.1", b"HTTP/1.0"],
                 [b"HTTP/1.9", b"HTTP/2.0", b"HTTP/1.", b"http/1.1", b"HTTP/1.1 "])
    m += r.piece([b"\r\n"], [b"\n", b"\r", b"\r\r\n"])
    for _ in range(r.below(6)):
        m += r.piece([b"Host", b"X-A", b"content-length", b"a_b", b"!#$%&'*+-.^_`|~"],
                     [b"", b" X", b"X ", b"\xc3\xa9", b"{", b"a\0"])
        m += r.piece([b":", b": ", b":\t", b":  \t "], [b" :", b""])
        m += r.piece([b"v", b"", b"a b", b"pad  \t ", b"\xff\xfe", b"x\ty", b"12", b'"q"'],
                     [b"\0", b"\x7f", b"\x1b", b"a\rb"])
        m += r.piece([b"\r\n"], [b"\n", b"\r", b"\r\n ", b"\r\n\t"])
    m += r.piece([b"\r\n"], [b"\n", b""])
    if r.below(8) == 0 and m:
        m[r.below(len(m))] = r.next() & 0xFF
    return bytes(m)


def _gen_valid_request(r):
    method = r.pick([b"GET", b"POST", b"HEAD", b"PUT", b"DELETE", b"PATCH"])
    target = r.pick([b"/", b"/index.html", b"/a/b?c=d&e=f", b"*", b"/%20x"])
    ver = r.pick([b"HTTP/1.1", b"HTTP/1.0"])
    lines = [method + b" " + target + b" " + ver]
    if r.below(4) != 0 or ver == b"HTTP/1.1":
        lines.append(b"Host: " + r.pick([b"example.com", b"a", b"x.y:8080"]))
    for i in range(r.below(8)):
        lines.append(r.pick([b"X-", b"Accept", b"User-Agent", b"Cookie", b"Connection", b"Content-Type"])
                     + str(i).encode() + b": "
                     + r.pick([b"value", b"a b c", b"x/y;z=1", b""]))
    if r.below(5) == 0:
        lines.append(b"Content-Length: " + str(r.below(1000)).encode())
    if r.below(10) == 0:
        lines.append(b"Transfer-Encoding: chunked")
    return b"\r\n".join(lines) + b"\r\n\r\n"


def _gen_response(r):
    st = r.pick([200, 201, 204, 304, 100, 101, 301, 404, 500])
    lines = [b"HTTP/1." + r.pick([b"0", b"1"]) + b" " + str(st).encode() + b" "
             + r.pick([b"OK", b"Not Found", b"", b"X Y"])]
    for i in range(r.below(5)):
        lines.append(b"X-" + str(i).encode() + b": v")
    if r.below(3) == 0:
        lines.append(b"Content-Length: " + str(r.below(100)).encode())
    if r.below(8) == 0:
        lines.append(b"Transfer-Encoding: chunked")
    return b"\r\n".join(lines) + b"\r\n\r\n"


def _gen_chunked(r):
    m = bytearray()
    for _ in range(r.below(4)):
        sz = r.below(30)
        ext = r.pick([b"", b";a=b", b';q="x"', b" ; e = t ", b";bad"])
        m += format(sz, "x").encode() + ext + b"\r\n"
        m += bytes(r.below(256) for _ in range(sz)) + r.pick([b"\r\n", b"\r\n", b"\r\n", b"\n", b"XX"])
    m += b"0\r\n" + r.pick([b"", b"X-T: 1\r\n"]) + r.pick([b"\r\n", b"\r\n", b"\n"])
    if r.below(3) == 0:
        m += b"TRAIL"
    if r.below(4) == 0 and m:
        m[r.below(len(m))] = r.next() & 0xFF
    return bytes(m)


def _split_payload(data, cuts):
    pieces = []
    prev = 0
    for c in list(cuts) + [len(data)]:
        pieces.append(data[prev:c])
        prev = c
    pl = struct.pack("<I", len(pieces))
    for p in pieces:
        pl += struct.pack("<I", len(p)) + p
    return pl


def generated_records(seed=0x9E3779B97F4A7C15):
    r = Rng(seed)
    out = []
    # hostile grammar mutations (like verilith tests/parse.rs)
    for _ in range(2500):
        out.append((0, _gen_msg(r)))
    # valid-ish requests and truncations
    for _ in range(900):
        m = _gen_valid_request(r)
        out.append((0, m))
        if r.below(4) == 0:
            out.append((0, m[:r.below(len(m) + 1)]))
    # responses with framing flags studied by parse_response
    for _ in range(500):
        m = _gen_response(r)
        for tag in (1, 2, 3):
            out.append((tag, m))
        if r.below(3) == 0:
            out.append((1, m[:r.below(len(m) + 1)]))
    # chunked bodies whole, keep_trailers, and split
    for _ in range(400):
        m = _gen_chunked(r)
        out.append((5, m))
        out.append((8, m))
        if r.below(3) == 0:
            n = len(m)
            c1 = r.below(n + 1)
            c2 = r.below(n + 1)
            cuts = sorted([c1, c2])
            out.append((6, _split_payload(m, cuts)))
            out.append((9, _split_payload(m, cuts)))
    # parse_request_with options (last_len / max_headers)
    options_msgs = [
        b"GET / HTTP/1.1\r\nHost: a\r\n\r\n",
        b"GET / HTTP/1.1\r\nHost: a\r\nX: y\r\n\r\nBODY",
        b"GET / HTTP/1.1\r\nHost: a\r\n",
        b"GET / HTTP/1.0\r\n\r\n",
        b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\n",
    ]
    for m in options_msgs:
        for ll in (0, 1, len(m) // 2, max(0, len(m) - 1), len(m), len(m) + 3):
            for mx in (0, 1, 2, 100, 1000):
                pl = struct.pack("<II", ll, mx) + m
                out.append((4, pl))
    # stream splits (scattered chunks accumulated and re-parsed)
    stream_msgs = [
        b"GET / HTTP/1.1\r\nHost: a\r\n\r\n",
        b"GET / HTTP/1.1\r\nHost: a\r\nX: y\r\n",
        b"GET / HTTP/1.1\nHost: a\r\n\r\n",
        RS,
        b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\nhello",
        b"GET / HTTP/1.1\r\nHost: a\r\n\r\nEXTRA",
    ]
    for m in stream_msgs:
        for _ in range(8):
            n = len(m)
            cuts = sorted(set(r.below(n + 1) for _ in range(r.below(4) + 1)))
            out.append((7, _split_payload(m, cuts)))
    return out


def all_records(seed=0x9E3779B97F4A7C15):
    return fixed_records() + generated_records(seed)
