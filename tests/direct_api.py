#!/usr/bin/env python3
"""C ABI tests for the direct/borrowed streaming entry points."""
import ctypes as C
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("ANHTTP1_LIB", os.path.join(ROOT, "build", "libanhttp1.so"))
lib = C.CDLL(LIB)


class Event(C.Structure):
    _fields_ = [
        ("type", C.c_uint64),
        ("flags", C.c_uint32),
        ("method", C.c_uint32),
        ("data", C.c_void_p),
        ("len", C.c_size_t),
        ("aux", C.c_uint64),
        ("aux2", C.c_uint64),
    ]


u64 = C.c_uint64
i64 = C.c_int64
u64p = C.POINTER(u64)
evp = C.POINTER(Event)
evpp = C.POINTER(evp)


def decl(name, restype, argtypes):
    fn = getattr(lib, name)
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


new_p = decl("anhttp1_stream_new", i64, [u64])
new_d = decl("anhttp1_stream_new_direct", i64, [u64])
free_p = decl("anhttp1_stream_free", None, [i64])
reset_p = decl("anhttp1_stream_reset", None, [i64])
set_mask = decl("anhttp1_stream_set_lenient_mask", None, [i64, u64])
feed_p = decl("anhttp1_stream_feed", i64, [i64, C.c_void_p, C.c_size_t, u64p])
feed_d = decl("anhttp1_stream_feed_direct", i64,
              [i64, C.c_void_p, C.c_size_t, u64p, evpp, C.POINTER(C.c_size_t)])
finish_p = decl("anhttp1_stream_finish", i64, [i64])
finish_d = decl("anhttp1_stream_finish_direct", i64,
                [i64, evpp, C.POINTER(C.c_size_t)])
ev_next = decl("anhttp1_stream_event_next", i64, [i64, C.POINTER(Event)])
ev_buf = decl("anhttp1_stream_event_buffer", i64,
              [i64, evpp, C.POINTER(C.c_size_t)])
errno_f = decl("anhttp1_stream_errno", i64, [i64])
epos_f = decl("anhttp1_stream_error_pos", u64, [i64])
flags_f = decl("anhttp1_stream_flags", u64, [i64])
status_f = decl("anhttp1_stream_http_status", u64, [i64])
method_f = decl("anhttp1_stream_method", u64, [i64])
evcnt_f = decl("anhttp1_stream_event_count", u64, [i64])

SYNTH = {13, 23, 24, 25, 26, 27, 28}  # BODY_END/UPGRADE/FINISH/ERROR/PAUSED/RESUMED/RESET

checks = 0
fails = 0


def check(cond, msg):
    global checks, fails
    checks += 1
    if not cond:
        fails += 1
        print("FAIL:", msg)


def old_events(s, data, mask, split=False):
    set_mask(s, mask)
    out = []
    pieces = [data[i:i + 7] for i in range(0, len(data), 7)] if split else [data]
    for p in pieces:
        buf = C.create_string_buffer(p, len(p))
        cons = u64(0)
        feed_p(s, buf, len(p), C.byref(cons))
        ev = Event()
        while ev_next(s, C.byref(ev)) == 1:
            out.append((ev.type, ev.flags, ev.method, ev.aux, ev.aux2,
                        C.string_at(ev.data, ev.len) if (ev.data and ev.len) else None))
    finish_p(s)
    ev = Event()
    while ev_next(s, C.byref(ev)) == 1:
        out.append((ev.type, ev.flags, ev.method, ev.aux, ev.aux2,
                    C.string_at(ev.data, ev.len) if (ev.data and ev.len) else None))
    return out


def direct_events(s, data, mask, split=False):
    set_mask(s, mask)
    out = []
    pieces = [data[i:i + 7] for i in range(0, len(data), 7)] if split else [data]
    for p in pieces:
        buf = C.create_string_buffer(p, len(p))
        cons = u64(0)
        ep = evp()
        n = C.c_size_t(0)
        feed_d(s, buf, len(p), C.byref(cons), C.byref(ep), C.byref(n))
        for i in range(n.value):
            e = ep[i]
            check(e.type not in SYNTH, "direct feed emits no synthetic event")
            out.append((e.type, e.flags, e.method, e.aux, e.aux2,
                        C.string_at(e.data, e.len) if (e.data and e.len) else None,
                        e.data, C.cast(buf, C.c_void_p).value if p else 0,
                        len(p)))
    ep = evp()
    n = C.c_size_t(0)
    finish_d(s, C.byref(ep), C.byref(n))
    for i in range(n.value):
        e = ep[i]
        check(e.type not in SYNTH, "direct finish emits no synthetic event")
        out.append((e.type, e.flags, e.method, e.aux, e.aux2,
                    C.string_at(e.data, e.len) if (e.data and e.len) else None,
                    e.data, 0, 0))
    return out


samples = [
    (1, 0, b"GET / HTTP/1.1\r\nHost: example.com\r\n\r\n"),
    (1, 0, b"POST /x HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nConnection: keep-alive\r\n\r\nhello"),
    (2, 0, b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabc"),
    (2, 0, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n4;x=y\r\nabcd\r\n0\r\nX-T: 1\r\n\r\n"),
    (1, 0, b"GET / HTTP/1.1\r\nBad Header: x\r\n\r\n"),
    (1, 0x341, b"POST /lenient HTTP/1.1\r\nHost: a\r\nTransfer-Encoding : chunked\r\nX-Fold: a\r\n b\r\n\r\n5 ;a=b\nhello\r\n0\n\n"),
    (1, 0, b"GET /missing-host HTTP/1.1\r\n\r\n"),
    (1, 0, b"POST /x HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n0000000000000005\r\nhello\r\n0\r\n\r\n"),
    (1, 0, b"POST /x HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n0\r\n\r\n"),
    (1, 0, b"POST /x HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n10000000000000000\r\nhello\r\n0\r\n\r\n"),
    (1, 0, b"POST /x HTTP/1.1\r\nHost: a\r\nContent-Length: 12345678\r\n\r\n"),
    (1, 0, b"POST /x HTTP/1.1\r\nHost: a\r\nContent-Length: 12x4\r\n\r\n"),
]

for typ, mask, payload in samples:
    for split in (False, True):
        so = new_p(typ)
        sd = new_d(typ)
        check(sd > 0, "new_direct returns a handle")
        oe = old_events(so, payload, mask, split)
        de = direct_events(sd, payload, mask, split)
        oo = [e for e in oe if e[0] not in SYNTH]
        dd = [e[:6] for e in de]
        check(dd == oo,
              "direct events match old API parity events typ=%d mask=%x split=%s" %
              (typ, mask, split))
        check(errno_f(sd) == errno_f(so), "direct errno matches old")
        check(epos_f(sd) == epos_f(so), "direct error_pos matches old")
        check(flags_f(sd) == flags_f(so), "direct flags matches old")
        check(status_f(sd) == status_f(so), "direct status matches old")
        check(method_f(sd) == method_f(so), "direct method matches old")
        free_p(so)
        free_p(sd)

# Borrowed input pointers: whole-feed strict head spans point into the feed.
payload = b"GET /abc HTTP/1.1\r\nHost: example.com\r\n\r\n"
s = new_d(1)
buf = C.create_string_buffer(payload, len(payload))
base = C.cast(buf, C.c_void_p).value
cons = u64(0)
ep = evp()
n = C.c_size_t(0)
rc = feed_d(s, buf, len(payload), C.byref(cons), C.byref(ep), C.byref(n))
check(rc == 0 and cons.value == len(payload), "whole feed consumed")
seen = {}
for i in range(n.value):
    e = ep[i]
    if e.data and e.len:
        seen[e.type] = bytes(C.string_at(e.data, e.len))
check(seen.get(3) == b"/abc", "URL span borrowed")
check(seen.get(7) == b"Host" and seen.get(8) == b"example.com", "header spans borrowed")
for i in range(n.value):
    e = ep[i]
    if e.type in (3, 7, 8):
        check(base <= e.data < base + len(payload), "strict head span points into input")
check(evcnt_f(s) == n.value, "event_count reflects feed events")
fc = C.c_size_t(0)
fep = evp()
fr = finish_d(s, C.byref(fep), C.byref(fc))
check(fr == 0 and fc.value == 0, "finish_direct on complete message returns no events")
free_p(s)

# Invalid arguments.
sp = new_p(1)
msg = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"
buf = C.create_string_buffer(msg, len(msg))
check(feed_d(sp, buf, len(msg), None, None, None) == -1, "feed_direct requires direct parser")
check(feed_d(0, buf, 26, None, None, None) == -1, "feed_direct invalid handle")
check(finish_d(0, None, None) == -1, "finish_direct invalid handle")
check(new_d(99) > 0, "new_direct accepts unknown type as fallback")
free_p(sp)
s = new_d(1)
ep2 = evp()
n2 = C.c_size_t(0)
check(feed_d(s, None, 0, None, C.byref(ep2), C.byref(n2)) == 0, "empty feed accepted")
check(feed_d(s, None, 1, None, C.byref(ep2), C.byref(n2)) == -1, "null data with len rejected")
check(feed_d(s, buf, len(msg), None, None, C.byref(n2)) == -1, "null event out rejected")
free_p(s)

# Reset reuse and lenient mask preservation on direct parser.
s = new_d(1)
set_mask(s, 0x341)
buf = C.create_string_buffer(payload, len(payload))
feed_d(s, buf, len(payload), None, C.byref(ep2), C.byref(n2))
reset_p(s)
buf2 = C.create_string_buffer(payload, len(payload))
ep3 = evp()
n3 = C.c_size_t(0)
rc = feed_d(s, buf2, len(payload), None, C.byref(ep3), C.byref(n3))
check(rc == 0 and n3.value == 15, "direct parser reusable after reset")
free_p(s)

# Large header block crossing the 512-event default capacity grows correctly.
big = b"GET / HTTP/1.1\r\n" + b"".join(
    b"X-%03d: value-%03d-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\r\n" % (i, i)
    for i in range(150)) + b"\r\n"
s = new_d(1)
buf = C.create_string_buffer(big, len(big))
rc = feed_d(s, buf, len(big), C.byref(cons), C.byref(ep), C.byref(n))
types = [ep[i].type for i in range(n.value)]
check(rc == 0 and n.value == 1 + 8 + 150 * 4 + 2, "direct event array grows past 512")
check(types[-2] == 11 and types[-1] == 22, "grown event array keeps headers/message complete order")
free_p(s)

print("direct_api: %d checks, %d failed" % (checks, fails))
print("direct_api: %s" % ("PASS" if fails == 0 else "FAIL"))
sys.exit(0 if fails == 0 else 1)
