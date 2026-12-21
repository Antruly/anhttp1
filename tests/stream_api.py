#!/usr/bin/env python3
"""C ABI tests for the streaming HTTP/1 parser (limits, pause/resume, finish,
upgrade/CONNECT/WebSocket, reset, ownership and error metadata)."""
import ctypes as C
import os
import struct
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

u64p = C.POINTER(C.c_uint64)
u64 = C.c_uint64
i64 = C.c_int64
u8p = C.POINTER(C.c_uint8)

def decl(name, restype, argtypes):
    fn = getattr(lib, name)
    fn.restype = restype
    fn.argtypes = argtypes
    return fn

new_p = decl("anhttp1_stream_new", i64, [u64])
free_p = decl("anhttp1_stream_free", None, [i64])
reset_p = decl("anhttp1_stream_reset", None, [i64])
set_lenient_mask = decl("anhttp1_stream_set_lenient_mask", None, [i64, u64])
get_lenient_mask = decl("anhttp1_stream_get_lenient_mask", u64, [i64])
set_headers = decl("anhttp1_stream_set_lenient_headers", None, [i64, C.c_bool])
set_chunked_len = decl("anhttp1_stream_set_lenient_chunked_length", None, [i64, C.c_bool])
set_limits = decl("anhttp1_stream_set_limits", None, [i64, u64, u64, u64, u64])
set_skip = decl("anhttp1_stream_set_skip_body", None, [i64, C.c_bool])
set_connect = decl("anhttp1_stream_set_connect_request", None, [i64, C.c_bool])
set_ext = decl("anhttp1_stream_set_allow_extension_methods", None, [i64, C.c_bool])
set_method = decl("anhttp1_stream_set_method", None, [i64, u64])
feed = decl("anhttp1_stream_feed", i64, [i64, C.c_void_p, C.c_size_t, u64p])
finish = decl("anhttp1_stream_finish", i64, [i64])
pause = decl("anhttp1_stream_pause", None, [i64])
resume = decl("anhttp1_stream_resume", None, [i64])
resume_up = decl("anhttp1_stream_resume_after_upgrade", None, [i64])
errno_fn = decl("anhttp1_stream_errno", i64, [i64])
error_pos = decl("anhttp1_stream_error_pos", u64, [i64])
error_pos_feed = decl("anhttp1_stream_error_pos_feed", u64, [i64])
error_stage = decl("anhttp1_stream_error_stage", u64, [i64])
phase = decl("anhttp1_stream_phase", u64, [i64])
pause_kind = decl("anhttp1_stream_pause_kind", u64, [i64])
ptype = decl("anhttp1_stream_type", u64, [i64])
http_major = decl("anhttp1_stream_http_major", u64, [i64])
http_minor = decl("anhttp1_stream_http_minor", u64, [i64])
method_fn = decl("anhttp1_stream_method", u64, [i64])
status_fn = decl("anhttp1_stream_http_status", u64, [i64])
upgrade_fn = decl("anhttp1_stream_upgrade", u64, [i64])
flags_fn = decl("anhttp1_stream_flags", u64, [i64])
cl_fn = decl("anhttp1_stream_content_length", u64, [i64])
keepalive_fn = decl("anhttp1_stream_should_keep_alive", u64, [i64])
needseof_fn = decl("anhttp1_stream_message_needs_eof", u64, [i64])
ev_count = decl("anhttp1_stream_event_count", u64, [i64])
ev_cursor = decl("anhttp1_stream_event_cursor", u64, [i64])
ev_next = decl("anhttp1_stream_event_next", i64, [i64, C.POINTER(Event)])
ev_buf = decl("anhttp1_stream_event_buffer", i64,
              [i64, C.POINTER(C.POINTER(Event)), C.POINTER(C.c_size_t)])
error_reason = decl("anhttp1_stream_error_reason", i64, [i64, C.c_void_p, C.c_size_t, u64p])
errno_name = decl("anhttp1_stream_errno_name", i64, [i64, C.c_void_p, C.c_size_t, u64p])
method_name = decl("anhttp1_stream_method_name", i64, [u64, C.c_void_p, C.c_size_t, u64p])

EVT_MESSAGE_BEGIN = 1
EVT_METHOD = 2
EVT_URL = 3
EVT_STATUS = 4
EVT_PROTOCOL = 5
EVT_VERSION = 6
EVT_HEADER_FIELD = 7
EVT_HEADER_VALUE = 8
EVT_HEADER_FIELD_COMPLETE = 9
EVT_HEADER_VALUE_COMPLETE = 10
EVT_HEADERS_COMPLETE = 11
EVT_BODY = 12
EVT_BODY_END = 13
EVT_CHUNK_HEADER = 14
EVT_CHUNK_COMPLETE = 15
EVT_CHUNK_EXTENSION_NAME = 16
EVT_CHUNK_EXTENSION_NAME_COMPLETE = 17
EVT_CHUNK_EXTENSION_VALUE = 18
EVT_CHUNK_EXTENSION_VALUE_COMPLETE = 19
EVT_TRAILER_FIELD = 20
EVT_TRAILER_VALUE = 21
EVT_MESSAGE_COMPLETE = 22
EVT_UPGRADE = 23
EVT_FINISH = 24
EVT_ERROR = 25
EVT_PAUSED = 26
EVT_RESUMED = 27
EVT_RESET = 28
EVT_PROTOCOL_COMPLETE = 29
EVT_URL_COMPLETE = 30
EVT_METHOD_COMPLETE = 31
EVT_VERSION_COMPLETE = 32
EVT_STATUS_COMPLETE = 33

F_CONNECTION_KEEP_ALIVE = 0x1
F_CONNECTION_CLOSE = 0x2
F_CONNECTION_UPGRADE = 0x4
F_CHUNKED = 0x8
F_UPGRADE = 0x10
F_CONTENT_LENGTH = 0x20
F_SKIPBODY = 0x40
F_TRAILING = 0x80
F_TRANSFER_ENCODING = 0x200

PHASE_START = 0
PHASE_HEAD = 1

checks = 0
fails = 0

def check(cond, msg):
    global checks, fails
    checks += 1
    if not cond:
        fails += 1
        print("FAIL:", msg)

def feed_bytes(s, data):
    buf = C.create_string_buffer(data, len(data))
    consumed = C.c_uint64(0)
    rc = feed(s, buf, len(data), C.byref(consumed))
    return rc, consumed.value, buf

def drain(s):
    evs = []
    ev = Event()
    while True:
        r = ev_next(s, C.byref(ev))
        if r != 1:
            break
        data = None
        if ev.data and ev.len:
            data = C.string_at(ev.data, ev.len)
        elif ev.data and ev.len == 0:
            data = b""
        evs.append((ev.type, ev.flags, ev.method, data, ev.len, ev.aux, ev.aux2, ev.data))
    return evs

def ev_types(evs):
    return [e[0] for e in evs]

def text_copy(fn, *args):
    out = C.create_string_buffer(128)
    n = C.c_uint64(0)
    rc = fn(*args, out, 128, C.byref(n))
    return rc, out.value[:n.value]

# ---- Basic request / response events and accessors ----
s = new_p(1)
rc, cons, _buf = feed_bytes(s, b"POST /x?y=1 HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\nhello")
evs = drain(s)
ts = ev_types(evs)
check(rc == 0 and cons == 57, "basic feed consumes full message")
check(ts[0] == EVT_MESSAGE_BEGIN and EVT_HEADERS_COMPLETE in ts and EVT_BODY in ts and EVT_MESSAGE_COMPLETE in ts, "basic event sequence")
check(any(e[0] == EVT_METHOD and e[3] == b"POST" and e[4] == 4 for e in evs), "method span")
check(any(e[0] == EVT_URL and e[3] == b"/x?y=1" for e in evs), "url span")
check(any(e[0] == EVT_STATUS for e in evs) is False, "request has no status event")
check(any(e[0] == EVT_PROTOCOL and e[3] == b"HTTP" for e in evs), "protocol span")
check(any(e[0] == EVT_VERSION and e[3] == b"1.1" for e in evs), "version span")
hc = [e for e in evs if e[0] == EVT_HEADERS_COMPLETE][0]
check((hc[1] & F_CONTENT_LENGTH) != 0 and (hc[1] & F_CHUNKED) == 0, "headers_complete flags")
check(hc[2] == 3 and hc[5] == 5, "headers_complete method and content_length")
check(((hc[6] >> 8) & 0xff, hc[6] & 0xff) == (1, 1), "headers_complete version aux2")
body = [e for e in evs if e[0] == EVT_BODY][0]
check(body[3] == b"hello", "body bytes")
check(hc[1] == F_CONTENT_LENGTH and hc[5] == 5, "headers_complete flags/content_length")
check(method_fn(s) == 3 and status_fn(s) == 0 and flags_fn(s) == 0 and cl_fn(s) == 0, "request scalar accessors after complete match llhttp reset")
check(keepalive_fn(s) == 1 and needseof_fn(s) == 0, "request keep-alive/needs-eof")
check(ev_count(s) == len(evs) and ev_cursor(s) == len(evs), "event count/cursor")
check(ev_next(s, C.byref(Event())) == 0, "event_next returns 0 when drained")
check(ev_next(0, C.byref(Event())) == -1 and ev_next(s, None) == -1, "event_next invalid args")
check(ev_count(0) == 0 and errno_fn(0) == -1 and error_pos(0) == 0, "invalid handle accessors")
free_p(s)

# response with reason/status
s = new_p(2)
rc, _cons, _buf = feed_bytes(s, b"HTTP/1.1 201 Created\r\nContent-Length: 2\r\n\r\nok")
evs = drain(s)
check(any(e[0] == EVT_STATUS and e[3] == b"Created" and e[5] == 201 for e in evs), "status event data/aux")
hc = [e for e in evs if e[0] == EVT_HEADERS_COMPLETE][0]
check(((hc[6] >> 32) & 0xffff) == 201 and status_fn(s) == 201 and http_major(s) == 1 and http_minor(s) == 1, "response status/version accessors")
free_p(s)

# ---- Borrowed spans: body and upgrade point into the caller feed buffer ----
s = new_p(2)
rc, _cons, buf = feed_bytes(s, b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\nWSDATA")
evs = drain(s)
up = [e for e in evs if e[0] == EVT_UPGRADE][0]
check(rc == 2 and errno_fn(s) == 22 and pause_kind(s) == 2, "101 upgrade pauses with HPE_PAUSED_UPGRADE")
check(up[3] == b"WSDATA" and up[5] == 1, "upgrade event carries remaining borrowed bytes and kind")
addr = C.cast(buf, C.c_void_p).value
check(up[7] == addr + len(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n"), "upgrade data pointer borrowed from feed buffer")
check(upgrade_fn(s) == 1 and status_fn(s) == 101 and keepalive_fn(s) == 1, "upgrade accessors")
resume_up(s)
check(errno_fn(s) == 0 and pause_kind(s) == 0, "resume_after_upgrade clears pause")
rc, _cons, _buf2 = feed_bytes(s, b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\n\r\nx")
evs2 = drain(s)
check(rc == 0 and any(e[0] == EVT_MESSAGE_BEGIN for e in evs2) and any(e[0] == EVT_MESSAGE_COMPLETE for e in evs2), "parser resumes for next message after upgrade")
free_p(s)

# request upgrade pause and resume_after_upgrade resets to request parsing
s = new_p(1)
rc, _cons, buf = feed_bytes(s, b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\nFRAME")
evs = drain(s)
up = [e for e in evs if e[0] == EVT_UPGRADE][0]
check(rc == 2 and errno_fn(s) == 22 and up[3] == b"FRAME" and up[5] == 1, "request upgrade pauses and returns remaining bytes")
resume_up(s)
rc, _cons, _buf2 = feed_bytes(s, b"GET /next HTTP/1.1\r\nHost: a\r\n\r\n")
evs2 = drain(s)
check(rc == 0 and any(e[0] == EVT_MESSAGE_COMPLETE for e in evs2), "request parser resumes next request after upgrade")
free_p(s)

# body borrow pointer check (CL body)
s = new_p(1)
rc, _cons, buf = feed_bytes(s, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\n\r\nxyz")
evs = drain(s)
b = [e for e in evs if e[0] == EVT_BODY][0]
body_start = len(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\n\r\n")
check(b[7] == C.cast(buf, C.c_void_p).value + body_start and b[3] == b"xyz", "CL body span borrowed from input")
free_p(s)

# chunked body split across feeds: body spans borrowed per feed, events drained per feed
s = new_p(1)
evs_all = []
for chunk in [b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n",
              b"4;x=y\r\nab", b"cd\r\n0\r\nX-T: 1\r\n\r\n"]:
    rc, _cons, buf = feed_bytes(s, chunk)
    ev = drain(s)
    evs_all.extend(ev)
    for e in ev:
        if e[0] == EVT_BODY:
            base = C.cast(buf, C.c_void_p).value
            check(base <= e[7] < base + len(chunk), "chunk body span borrowed from current feed")
        if e[0] in (EVT_CHUNK_EXTENSION_NAME, EVT_CHUNK_EXTENSION_VALUE, EVT_TRAILER_FIELD, EVT_TRAILER_VALUE):
            check(e[7] is not None, "arena span pointer non-null")
check(b"".join(e[3] for e in evs_all if e[0] == EVT_BODY) == b"abcd", "chunk body concatenation")
check(any(e[0] == EVT_CHUNK_EXTENSION_NAME and e[3] == b"x" for e in evs_all), "chunk extension name")
check(any(e[0] == EVT_CHUNK_EXTENSION_VALUE and e[3] == b"y" for e in evs_all), "chunk extension value")
check(any(e[0] == EVT_TRAILER_FIELD and e[3] == b"X-T" for e in evs_all), "trailer field")
check(any(e[0] == EVT_MESSAGE_COMPLETE and (e[1] & F_TRAILING) != 0 for e in evs_all), "trailing flag in message_complete")
free_p(s)

# ---- CONNECT tunnel / H2 preface ----
s = new_p(1)
rc, _cons, _buf = feed_bytes(s, b"CONNECT host:443 HTTP/1.1\r\nHost: host:443\r\n\r\nRAW")
evs = drain(s)
check(rc == 2 and errno_fn(s) == 22 and method_fn(s) == 5, "CONNECT request pauses")
up = [e for e in evs if e[0] == EVT_UPGRADE][0]
check(up[3] == b"RAW" and up[5] == 1, "CONNECT upgrade event carries raw bytes")
free_p(s)

s = new_p(0)
rc, _cons, _buf = feed_bytes(s, b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\nBIN")
evs = drain(s)
check(rc == 3 and errno_fn(s) == 23 and pause_kind(s) == 3, "HTTP/2 preface pauses H2 upgrade")
up = [e for e in evs if e[0] == EVT_UPGRADE][0]
check(up[3] == b"BIN" and up[5] == 2, "H2 upgrade event kind 2 and bytes")
free_p(s)

# ---- EOF-terminated response and finish ----
s = new_p(2)
rc, _cons, _buf = feed_bytes(s, b"HTTP/1.0 200 OK\r\n\r\nbody-eof")
evs = drain(s)
check(rc == 0 and needseof_fn(s) == 1 and keepalive_fn(s) == 0 and phase(s) == 7, "HTTP/1.0 EOF response phase")
check(any(e[0] == EVT_BODY and e[3] == b"body-eof" for e in evs), "EOF body event")
check(finish(s) == 0, "finish returns 0 for EOF message")
evf = drain(s)
check(any(e[0] == EVT_BODY_END for e in evf) and any(e[0] == EVT_MESSAGE_COMPLETE for e in evf) and any(e[0] == EVT_FINISH for e in evf), "finish emits body_end/message_complete/finish")
check(finish(s) == 0, "second finish on complete parser returns 0")
free_p(s)

s = new_p(1)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: a\r\n")
check(rc == 0, "partial head feed ok")
check(finish(s) == 14, "finish on partial head returns HPE_INVALID_EOF_STATE")
evf = drain(s)
check(any(e[0] == EVT_ERROR and e[5] == 14 for e in evf), "finish EOF error event")
free_p(s)

# ---- Limits ----
s = new_p(1)
set_limits(s, 2, 0, 0, 0)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: a\r\nX: 1\r\nY: 2\r\n\r\n")
evs = drain(s)
check(rc == 4 and errno_fn(s) == 101 and any(e[0] == EVT_ERROR and e[5] == 101 for e in evs), "max_headers limit error 101")
rcn, msg = text_copy(error_reason, s)
check(rcn == 0 and b"header count" in msg, "limit_headers error_reason readable")
free_p(s)

s = new_p(1)
set_limits(s, 0, 40, 0, 0)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: " + b"a" * 80 + b"\r\n\r\n")
evs = drain(s)
check(rc == 4 and errno_fn(s) == 100 and error_pos(s) > 0, "max_header_bytes limit error 100")
free_p(s)

s = new_p(1)
set_limits(s, 0, 0, 20, 0)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: " + b"a" * 40 + b"\r\n\r\n")
check(rc == 4 and errno_fn(s) == 102, "max_line limit error 102")
free_p(s)

s = new_p(1)
set_limits(s, 0, 0, 0, 5)
rc, _cons, _buf = feed_bytes(s, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 10\r\n\r\n12345")
evs = drain(s)
check(rc == 0 and errno_fn(s) == 0, "body within limit accepted")
rc, _cons, _buf = feed_bytes(s, b"67890")
evs = drain(s)
check(rc == 4 and errno_fn(s) == 103 and any(e[0] == EVT_ERROR and e[5] == 103 for e in evs), "max_body limit error 103")
free_p(s)

# ---- Pause and resume ----
s = new_p(1)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: a\r\n")
check(rc == 0, "pre-pause partial feed")
pause(s)
check(errno_fn(s) == 21 and pause_kind(s) == 1, "pause sets HPE_PAUSED")
rc, _cons, _buf = feed_bytes(s, b"\r\n")
evs = drain(s)
check(rc == 1 and any(e[0] == EVT_PAUSED for e in evs), "feed while paused returns PAUSED status and event")
resume(s)
check(errno_fn(s) == 0 and pause_kind(s) == 0, "resume clears pause state")
rc, _cons, _buf = feed_bytes(s, b"")
evs = drain(s)
check(rc == 0 and any(e[0] == EVT_RESUMED for e in evs), "resume emits EVT_RESUMED on next feed")
rc, _cons, _buf = feed_bytes(s, b"\r\n")
evs = drain(s)
check(rc == 0 and any(e[0] == EVT_MESSAGE_COMPLETE for e in evs), "message completes after resume")
resume(s)  # no-op when not paused
check(errno_fn(s) == 0, "resume no-op")
free_p(s)

# ---- Reset reuse, lenient mask and limits preservation ----
s = new_p(1)
set_lenient_mask(s, 0x55)
set_headers(s, True)
check((get_lenient_mask(s) & 0x55) == 0x55, "lenient mask set/get")
set_limits(s, 7, 1000, 500, 999)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: a\r\n")
reset_p(s)
check(errno_fn(s) == 0 and phase(s) == PHASE_START and ev_count(s) == 0, "reset clears parse state and events")
check((get_lenient_mask(s) & 0x55) == 0x55, "reset preserves lenient mask")
# limits persist: 8 headers should error 101 after reset
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\n" + b"".join(b"X%d: v\r\n" % i for i in range(8)) + b"\r\n")
check(rc == 4 and errno_fn(s) == 101, "reset preserves limits")
reset_p(s)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
evs = drain(s)
check(rc == 0 and any(e[0] == EVT_MESSAGE_COMPLETE for e in evs), "reusable after reset")
free_p(s)

# ---- Batch borrowed event buffer API ----
s = new_p(1)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: a\r\nContent-Length: 4\r\n\r\nbody")
evp = C.POINTER(Event)()
evn = C.c_size_t(0)
r = ev_buf(s, C.byref(evp), C.byref(evn))
evs = []
for i in range(evn.value):
    e = evp[i]
    data = C.string_at(e.data, e.len) if e.data and e.len else None
    evs.append((e.type, e.flags, e.method, data, e.len, e.aux, e.aux2))
ts = ev_types(evs)
check(r == 0 and evn.value > 0 and ts[0] == EVT_MESSAGE_BEGIN and
      EVT_BODY in ts and EVT_MESSAGE_COMPLETE in ts, "event_buffer returns all events")
check(any(e[0] == EVT_HEADER_FIELD and e[3] == b"Host" for e in evs) and
      any(e[0] == EVT_HEADER_VALUE and e[3] == b"a" for e in evs) and
      any(e[0] == EVT_BODY and e[3] == b"body" for e in evs),
      "event_buffer spans and body bytes")
ev = Event()
check(ev_next(s, C.byref(ev)) == 0, "event_next empty after event_buffer")
r2 = ev_buf(s, C.byref(evp), C.byref(evn))
check(r2 == 0 and evn.value == 0, "event_buffer empty after consuming")
check(ev_buf(0, C.byref(evp), C.byref(evn)) == -1 and
      ev_buf(s, None, C.byref(evn)) == -1, "event_buffer invalid arguments")
check(finish(s) == 0, "finish after event_buffer")
r3 = ev_buf(s, C.byref(evp), C.byref(evn))
ftypes = [evp[i].type for i in range(evn.value)]
check(r3 == 0 and EVT_FINISH in ftypes, "event_buffer returns finish events")
free_p(s)

# ---- Skip body, extension methods, CONNECT request flag, method setting ----
s = new_p(1)
set_skip(s, True)
rc, _cons, _buf = feed_bytes(s, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\n")
evs = drain(s)
check(rc == 0 and not any(e[0] == EVT_BODY for e in evs) and any(e[0] == EVT_MESSAGE_COMPLETE for e in evs), "skip_body suppresses body and completes at headers")
mc = [e for e in evs if e[0] == EVT_MESSAGE_COMPLETE][0]
check((mc[1] & F_SKIPBODY) != 0, "skip_body reflected in message_complete flags")
free_p(s)

s = new_p(1)
rc, _cons, _buf = feed_bytes(s, b"FOO / HTTP/1.1\r\nHost: a\r\n\r\n")
check(rc == 4 and errno_fn(s) == 6, "extension method rejected by default")
free_p(s)
s = new_p(1)
set_ext(s, True)
rc, _cons, _buf = feed_bytes(s, b"FOO / HTTP/1.1\r\nHost: a\r\n\r\n")
evs = drain(s)
check(rc == 0 and any(e[0] == EVT_METHOD and e[3] == b"FOO" for e in evs), "allow_extension_methods accepts FOO")
free_p(s)

s = new_p(2)
set_method(s, 2)  # HEAD
rc, _cons, _buf = feed_bytes(s, b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n")
evs = drain(s)
check(rc == 0 and any(e[0] == EVT_HEADERS_COMPLETE and e[2] == 2 for e in evs), "set_method HEAD reflected in headers_complete")
free_p(s)

s = new_p(0)
rc, _cons, _buf = feed_bytes(s, b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\n\r\nx")
evs = drain(s)
check(rc == 0 and status_fn(s) == 200, "BOTH type auto-detects response")
free_p(s)
s = new_p(0)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
check(rc == 0 and method_fn(s) == 1, "BOTH type auto-detects request")
free_p(s)

# ---- Error metadata / name copy helpers ----
s = new_p(1)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nBad Header: x\r\n\r\n")
evs = drain(s)
check(rc == 4 and errno_fn(s) == 10 and error_pos(s) == 19 and error_pos_feed(s) == 19 and error_stage(s) == 1, "error position/stage metadata")
errs = [e for e in evs if e[0] == EVT_ERROR][0]
check(errs[5] == 10 and errs[6] == 19, "error event aux errno/position")
rcn, msg = text_copy(error_reason, s)
check(rcn == 0 and msg == b"Invalid header token", "error_reason text")
rcn, nm = text_copy(errno_name, 10)
check(rcn == 0 and nm == b"HPE_INVALID_HEADER_TOKEN", "errno_name text")
rcn, mn = text_copy(method_name, 5)
check(rcn == 0 and mn == b"CONNECT", "method_name text")
out = C.create_string_buffer(2)
n = C.c_uint64(0)
check(errno_name(10, out, 2, C.byref(n)) == -3 and n.value == len(b"HPE_INVALID_HEADER_TOKEN"), "copy buffer_too_small reports required length")
free_p(s)

# ---- Lenient setter helpers reflect mask bits ----
s = new_p(1)
for fn in [set_headers, set_chunked_len]:
    fn(s, True)
check((get_lenient_mask(s) & 0x3) == 0x3, "lenient bool setters set bits")
set_headers(s, False)
check((get_lenient_mask(s) & 0x1) == 0, "lenient bool setter clears bit")
free_p(s)

# ---- Batch event_buffer vs per-event poll equivalence (direct event flow) ----
def drain_batch(s):
    evp = C.POINTER(Event)()
    evn = C.c_size_t(0)
    r = ev_buf(s, C.byref(evp), C.byref(evn))
    check(r == 0, "batch drain returns 0")
    out = []
    for i in range(evn.value):
        e = evp[i]
        data = None
        if e.data and e.len:
            data = C.string_at(e.data, e.len)
        elif e.data and e.len == 0:
            data = b""
        out.append((e.type, e.flags, e.method, data, e.len, e.aux, e.aux2))
    return out

def run_pair(tag, mask, feeds):
    a = new_p(tag)
    b = new_p(tag)
    if mask:
        set_lenient_mask(a, mask)
        set_lenient_mask(b, mask)
    ea = []
    eb = []
    for chunk in feeds:
        buf = C.create_string_buffer(chunk, len(chunk))
        cons = C.c_uint64(0)
        ra = feed(a, buf, len(chunk), C.byref(cons))
        ea.extend([e[:7] for e in drain(a)])
        buf2 = C.create_string_buffer(chunk, len(chunk))
        cons2 = C.c_uint64(0)
        rb = feed(b, buf2, len(chunk), C.byref(cons2))
        eb.extend(drain_batch(b))
        check(ra == rb and cons.value == cons2.value, "batch/poll feed status and consumed match")
    fina = finish(a)
    finb = finish(b)
    ea.extend([e[:7] for e in drain(a)])
    eb.extend(drain_batch(b))
    check(fina == finb, "batch/poll finish match")
    check(ea == eb, "batch/poll event flow identical")
    check(ev_count(a) == ev_count(b) and ev_cursor(a) == ev_cursor(b),
          "batch/poll event counters match")
    evp = C.POINTER(Event)()
    evn = C.c_size_t(0)
    check(ev_buf(b, C.byref(evp), C.byref(evn)) == 0 and evn.value == 0,
          "batch buffer empty on second call")
    free_p(a)
    free_p(b)

run_pair(0, 0, [b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"])
run_pair(0, 0, [b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 9\r\n\r\n", b"hello", b"world"])
run_pair(0, 0, [b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n5;x=y\r\nhello\r\n0\r\nX-T: 1\r\n\r\n"])
run_pair(0, 0x541, [b"POST /lenient HTTP/1.1\r\nHost: a\r\nTransfer-Encoding : chunked\r\nX-Fold: a\r\n b\r\n\r\n5 ;a=b\nhello\r\n0\n\n"])
run_pair(0, 0, [b"GET /a HTTP/1.1\r\nHost: a\r\n\r\nGET /b HTTP/1.1\r\nHost: b\r\n\r\n"])
run_pair(0, 0, [b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\nFRAME"])
run_pair(0, 0, [b"GET / HTTP/1.1\r\nBad Header: x\r\n\r\n"])
big = b"x" * 8192
run_pair(0, 0, [b"POST /big HTTP/1.1\r\nHost: a\r\nContent-Length: 8192\r\n\r\n" + big[:2048],
                big[2048:4096], big[4096:6144], big[6144:]])
# Mixed-case Host is accepted by the inline word compare.
run_pair(0, 0, [b"GET / HTTP/1.1\r\nhOsT: example.com\r\n\r\n"])
# Head larger than the initial copy window, plus a header block whose event
# count exceeds the default 512-event capacity (growth path).
longval = b"v" * 300
run_pair(0, 0, [b"GET /long HTTP/1.1\r\nHost: a\r\nX-Long: " + longval + b"\r\n\r\n"])
many = b"GET /many HTTP/1.1\r\nHost: a\r\n" + b"".join(
    b"X-H-%03d: v%03d\r\n" % (i, i) for i in range(140)) + b"\r\n"
run_pair(0, 0, [many])
s = new_p(1)
rc, _cons, _buf = feed_bytes(s, b"GET / HTTP/1.1\r\nHOST: mixed.example\r\n\r\n")
evs = drain(s)
check(rc == 0 and any(e[0] == EVT_HEADERS_COMPLETE for e in evs),
      "mixed-case Host accepted by strict stream path")
free_p(s)

print("stream_api: %d checks, %d failed" % (checks, fails))
if fails:
    sys.exit(1)
print("stream_api: PASS")
