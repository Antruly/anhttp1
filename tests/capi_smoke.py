#!/usr/bin/env python3
"""ctypes smoke/compliance test for the anhttp1 C ABI shared library."""
import ctypes
import hashlib
import os
import random
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vectors import REQUESTS, CHUNKS, CHUNK_ERRORS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("ANHTTP1_LIB", os.path.join(ROOT, "build", "libanhttp1.so"))
CLI = os.environ.get("ANHTTP1_BIN", os.path.join(ROOT, "build", "anhttp1"))

OK = 0
MORE = 1
INVALID_ARGUMENT = -1
NO_MEMORY = -2
BUFFER_TOO_SMALL = -3
CHUNKED = -4
NO_HEADER = -5

STATUS_PARTIAL = 0
STATUS_COMPLETE = 1
STATUS_ERROR = 2

u8p = ctypes.c_void_p
szp = ctypes.POINTER(ctypes.c_size_t)


class Capi:
    def __init__(self, path):
        self.lib = ctypes.CDLL(path)
        L = self.lib
        L.anhttp1_parse_request.restype = ctypes.c_int64
        L.anhttp1_parse_request.argtypes = [u8p, ctypes.c_size_t, ctypes.c_uint64]
        L.anhttp1_parse_response.restype = ctypes.c_int64
        L.anhttp1_parse_response.argtypes = [u8p, ctypes.c_size_t,
                                             ctypes.c_uint64, ctypes.c_bool,
                                             ctypes.c_bool]
        L.anhttp1_result_free.restype = None
        L.anhttp1_result_free.argtypes = [ctypes.c_int64]
        L.anhttp1_result_status.restype = ctypes.c_int64
        L.anhttp1_result_status.argtypes = [ctypes.c_int64]
        L.anhttp1_result_err.restype = ctypes.c_int64
        L.anhttp1_result_err.argtypes = [ctypes.c_int64]
        for name in ("method_off", "method_len", "target_off", "target_len",
                     "reason_off", "reason_len", "minor_version",
                     "http_status", "head_len", "body_off", "body_kind",
                     "body_len", "header_count"):
            fn = getattr(L, "anhttp1_result_" + name)
            fn.restype = ctypes.c_uint64
            fn.argtypes = [ctypes.c_int64]
        for name in ("method", "target", "reason"):
            fn = getattr(L, "anhttp1_result_" + name)
            fn.restype = ctypes.c_int64
            fn.argtypes = [ctypes.c_int64, u8p, ctypes.c_size_t, szp]
        for name in ("header_name", "header_value"):
            fn = getattr(L, "anhttp1_result_" + name)
            fn.restype = ctypes.c_int64
            fn.argtypes = [ctypes.c_int64, ctypes.c_size_t, u8p,
                           ctypes.c_size_t, szp]
        L.anhttp1_error_name.restype = ctypes.c_int64
        L.anhttp1_error_name.argtypes = [ctypes.c_int64, u8p,
                                         ctypes.c_size_t, szp]
        L.anhttp1_chunked_decode.restype = ctypes.c_int64
        L.anhttp1_chunked_decode.argtypes = [u8p, ctypes.c_size_t, u8p,
                                             ctypes.c_size_t, szp, szp]
        L.anhttp1_chunked_new.restype = ctypes.c_int64
        L.anhttp1_chunked_new.argtypes = [ctypes.c_bool]
        L.anhttp1_chunked_feed.restype = ctypes.c_int64
        L.anhttp1_chunked_feed.argtypes = [ctypes.c_int64, u8p,
                                           ctypes.c_size_t, u8p,
                                           ctypes.c_size_t, szp, szp]
        L.anhttp1_chunked_free.restype = None
        L.anhttp1_chunked_free.argtypes = [ctypes.c_int64]
        L.anhttp1_parser_new.restype = ctypes.c_int64
        L.anhttp1_parser_new.argtypes = []
        L.anhttp1_parser_free.restype = None
        L.anhttp1_parser_free.argtypes = [ctypes.c_int64]
        L.anhttp1_parser_reset.restype = None
        L.anhttp1_parser_reset.argtypes = [ctypes.c_int64]
        L.anhttp1_parser_parse_request.restype = ctypes.c_int64
        L.anhttp1_parser_parse_request.argtypes = [
            ctypes.c_int64, u8p, ctypes.c_size_t, ctypes.c_uint64]
        L.anhttp1_parser_parse_response.restype = ctypes.c_int64
        L.anhttp1_parser_parse_response.argtypes = [
            ctypes.c_int64, u8p, ctypes.c_size_t, ctypes.c_uint64,
            ctypes.c_bool, ctypes.c_bool]
        L.anhttp1_parser_status.restype = ctypes.c_int64
        L.anhttp1_parser_status.argtypes = [ctypes.c_int64]
        L.anhttp1_parser_err.restype = ctypes.c_int64
        L.anhttp1_parser_err.argtypes = [ctypes.c_int64]
        for name in ("method_off", "method_len", "target_off", "target_len",
                     "reason_off", "reason_len", "minor_version",
                     "http_status", "head_len", "body_off", "body_kind",
                     "body_len", "header_count"):
            fn = getattr(L, "anhttp1_parser_" + name)
            fn.restype = ctypes.c_uint64
            fn.argtypes = [ctypes.c_int64]
        for name in ("method", "target", "reason"):
            fn = getattr(L, "anhttp1_parser_" + name)
            fn.restype = ctypes.c_int64
            fn.argtypes = [ctypes.c_int64, u8p, ctypes.c_size_t, szp]
        for name in ("header_name", "header_value"):
            fn = getattr(L, "anhttp1_parser_" + name)
            fn.restype = ctypes.c_int64
            fn.argtypes = [ctypes.c_int64, ctypes.c_size_t, u8p,
                           ctypes.c_size_t, szp]

    @staticmethod
    def _ptr(data):
        if data is None:
            return None, 0
        if isinstance(data, bytes):
            return ctypes.c_char_p(data), len(data)
        b = bytes(data)
        return ctypes.c_char_p(b), len(b)

    def parse_request(self, data, max_headers=100):
        p, n = self._ptr(data)
        return self.lib.anhttp1_parse_request(p, n, max_headers)

    def parse_response(self, data, max_headers=100, head=False, connect=False):
        p, n = self._ptr(data)
        return self.lib.anhttp1_parse_response(p, n, max_headers, head, connect)

    def parser_parse_request(self, p, data, max_headers=100):
        ptr, n = self._ptr(data)
        return self.lib.anhttp1_parser_parse_request(p, ptr, n, max_headers)

    def parser_parse_response(self, p, data, max_headers=100, head=False,
                              connect=False):
        ptr, n = self._ptr(data)
        return self.lib.anhttp1_parser_parse_response(
            p, ptr, n, max_headers, head, connect)

    def parser_parse_for_tag(self, p, tag, payload, max_headers=100):
        if tag == 0:
            return self.parser_parse_request(p, payload, max_headers)
        if tag == 1:
            return self.parser_parse_response(p, payload, max_headers, False, False)
        if tag == 2:
            return self.parser_parse_response(p, payload, max_headers, True, False)
        if tag == 3:
            return self.parser_parse_response(p, payload, max_headers, False, True)
        raise AssertionError("unexpected tag %r" % tag)

    def pstatus(self, p):
        return self.lib.anhttp1_parser_status(p)

    def perr(self, p):
        return self.lib.anhttp1_parser_err(p)

    def pscalar(self, p, name):
        return getattr(self.lib, "anhttp1_parser_" + name)(p)

    def pget_span(self, kind, p, idx=None):
        fn = getattr(self.lib, "anhttp1_parser_" + kind)
        rc, data, n = self.copy_span(fn, p, 4096, "normal", idx)
        assert rc == OK, (kind, rc)
        return data[:n]

    def pcopy_span(self, fn, p, cap, mode="normal", idx=None):
        return self.copy_span(fn, p, cap, mode, idx)

    def status(self, h):
        return self.lib.anhttp1_result_status(h)

    def err(self, h):
        return self.lib.anhttp1_result_err(h)

    def scalar(self, h, name):
        return getattr(self.lib, "anhttp1_result_" + name)(h)

    def _copy(self, fn, args, cap, out_len_mode="normal"):
        """Exercise the generic caller-buffer contract and return (rc, data)."""
        n = ctypes.c_size_t(0xDEAD)
        buf = ctypes.create_string_buffer(b"\xAA" * max(cap + 2, 2))
        if out_len_mode == "null":
            rc = fn(*(args + [None, cap, None]))
            return rc, None, None
        if out_len_mode == "size":
            rc = fn(*(args + [None, 0, ctypes.byref(n)]))
            return rc, None, n.value
        if out_len_mode == "bad_null":
            rc = fn(*(args + [None, cap, ctypes.byref(n)]))
            return rc, None, n.value
        p = ctypes.cast(buf, u8p)
        rc = fn(*(args + [p, cap, ctypes.byref(n)]))
        return rc, buf.raw[:n.value], n.value

    def copy_span(self, fn, h, cap, mode="normal", idx=None):
        n = ctypes.c_size_t(0xDEAD)
        args = [h] if idx is None else [h, idx]
        if mode == "size":
            rc = fn(*(args + [None, 0, ctypes.byref(n)]))
            return rc, b"", n.value
        if mode == "bad_null":
            rc = fn(*(args + [None, max(cap, 1), ctypes.byref(n)]))
            return rc, b"", n.value
        if mode == "null_outlen":
            rc = fn(*(args + [None, 0, None]))
            return rc, b"", 0
        buf = ctypes.create_string_buffer(b"\xAA" * max(cap + 2, 2))
        rc = fn(*(args + [ctypes.cast(buf, u8p), cap, ctypes.byref(n)]))
        return rc, buf.raw[:n.value], n.value

    def get_span(self, kind, h, idx=None):
        fn = getattr(self.lib, "anhttp1_result_" + kind)
        rc, data, n = self.copy_span(fn, h, 4096, "normal", idx)
        assert rc == OK, (kind, rc)
        return data[:n]

    def copy_string(self, kind, h, idx=None):
        fn = getattr(self.lib, "anhttp1_result_" + kind)
        rc, data, n = self.copy_span(fn, h, 4, "size", idx)
        if rc == OK:
            return b"", 0
        assert rc == BUFFER_TOO_SMALL, (kind, rc)
        need = n
        rc, data, n2 = self.copy_span(fn, h, need, "normal", idx)
        assert rc == OK and n2 == need, (kind, rc, n2, need)
        return data, n2

    def error_name(self, code):
        n = ctypes.c_size_t(0)
        rc = self.lib.anhttp1_error_name(code, None, 0, ctypes.byref(n))
        need = n.value
        if rc == OK:
            return b""
        assert rc == BUFFER_TOO_SMALL and need > 0, (code, rc, need)
        buf = ctypes.create_string_buffer(need + 1)
        rc = self.lib.anhttp1_error_name(code, ctypes.cast(buf, u8p),
                                         need + 1, ctypes.byref(n))
        assert rc == OK and n.value == need, (code, rc, n.value, need)
        assert buf.raw[need] == 0
        return buf.raw[:need]

    def chunked_decode(self, data, cap=None, mode="normal"):
        n = ctypes.c_size_t(0xDEAD)
        rest = ctypes.c_size_t(0xDEAD)
        p, ln = self._ptr(data)
        if mode == "size":
            rc = self.lib.anhttp1_chunked_decode(p, ln, None, 0,
                                                 ctypes.byref(n),
                                                 ctypes.byref(rest))
            return rc, b"", n.value, rest.value
        if mode == "null_rest":
            rest_p = None
        else:
            rest_p = ctypes.byref(rest)
        if mode == "bad_null":
            rc = self.lib.anhttp1_chunked_decode(p, ln, None, 4,
                                                 ctypes.byref(n),
                                                 ctypes.byref(rest))
            return rc, b"", n.value, rest.value
        if mode == "null_outlen":
            rc = self.lib.anhttp1_chunked_decode(p, ln, None, 0, None, None)
            return rc, b"", 0, 0
        if cap is None:
            cap = len(data) + 8
        buf = ctypes.create_string_buffer(b"\xAA" * max(cap + 2, 2))
        rc = self.lib.anhttp1_chunked_decode(
            p, ln, ctypes.cast(buf, u8p), cap, ctypes.byref(n), rest_p)
        rv = rest.value if mode != "null_rest" else None
        return rc, buf.raw[:n.value], n.value, rv

    def chunked_feed(self, dec, data, cap=None, mode="normal"):
        n = ctypes.c_size_t(0xDEAD)
        rest = ctypes.c_size_t(0xDEAD)
        p, ln = self._ptr(data)
        if mode == "size":
            rc = self.lib.anhttp1_chunked_feed(dec, p, ln, None, 0,
                                               ctypes.byref(n),
                                               ctypes.byref(rest))
            return rc, b"", n.value, rest.value
        if mode == "normal":
            cap = len(data) + 8 if cap is None else cap
        buf = ctypes.create_string_buffer(b"\xAA" * max(cap + 2, 2))
        rc = self.lib.anhttp1_chunked_feed(
            dec, p, ln, ctypes.cast(buf, u8p), cap,
            ctypes.byref(n), ctypes.byref(rest))
        return rc, buf.raw[:n.value], n.value, rest.value


def fnv_bytes(data):
    h = 14695981039346656037
    for b in data:
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h


def fnv_headers(c, h):
    out = 14695981039346656037
    for i in range(c.scalar(h, "header_count")):
        for part, sep in ((c.get_span("header_name", h, i), 31),
                          (c.get_span("header_value", h, i), 30)):
            for b in part:
                out = ((out ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
            out = ((out ^ sep) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return out


def parse_for_tag(c, tag, payload, max_headers=100):
    if tag == 0:
        return c.parse_request(payload, max_headers)
    if tag == 1:
        return c.parse_response(payload, max_headers, False, False)
    if tag == 2:
        return c.parse_response(payload, max_headers, True, False)
    if tag == 3:
        return c.parse_response(payload, max_headers, False, True)
    raise AssertionError("unexpected tag %r" % tag)


def test_vectors(c):
    # 94 request/response vectors + 8 chunk vectors + 15 chunk errors = 117.
    count = 0
    for name, tag, payload, exp in REQUESTS:
        h = parse_for_tag(c, tag, payload)
        assert h > 0, name
        st, er = c.status(h), c.err(h)
        if exp[0] == "P":
            assert st == STATUS_PARTIAL and er == 0, (name, st, er)
        elif exp[0] == "E":
            assert st == STATUS_ERROR and er == exp[1], (name, st, er, exp)
        else:
            _, head_len, bk, bl, nh = exp
            assert st == STATUS_COMPLETE and er == 0, (name, st, er)
            assert c.scalar(h, "head_len") == head_len, (name, c.scalar(h, "head_len"), head_len)
            assert c.scalar(h, "body_kind") == bk, name
            assert c.scalar(h, "body_len") == bl, name
            assert c.scalar(h, "header_count") == nh, name
            assert c.scalar(h, "body_off") == head_len, name
        c.lib.anhttp1_result_free(h)
        count += 1
    for name, payload, keep, exp in CHUNKS:
        _, st, outn, rest, body = exp
        if keep:
            dec = c.lib.anhttp1_chunked_new(True)
            assert dec > 0
            rc, out, n, restgot = c.chunked_feed(dec, payload, cap=len(payload) + 8)
            c.lib.anhttp1_chunked_free(dec)
        else:
            rc, out, n, restgot = c.chunked_decode(payload, cap=len(payload) + 8)
        if st == 0:
            assert rc == MORE, (name, rc)
        elif st == 1:
            assert rc == OK, (name, rc)
        else:
            assert rc == CHUNKED, (name, rc)
        if rc != CHUNKED:
            assert n == outn and restgot == rest, (name, n, outn, restgot, rest)
            if body is not None:
                assert out[:n] == body, (name, out[:n], body)
        count += 1
    for i, payload in enumerate(CHUNK_ERRORS):
        rc, out, n, rest = c.chunked_decode(payload, cap=len(payload) + 8)
        assert rc == CHUNKED and n == 0 and rest == 0, (i, rc, n, rest)
        count += 1
    assert count == 117, count

    # Cross-check detailed fields and header hashes against the verdict CLI.
    cli_checked = 0
    if os.path.exists(CLI):
        records = []
        checks = []
        for name, tag, payload, exp in REQUESTS:
            records.append(bytes([tag]) + struct.pack("<I", len(payload)) + payload)
            checks.append((name, tag, payload, exp))
        for name, payload, keep, exp in CHUNKS:
            records.append(bytes([8 if keep else 5]) + struct.pack("<I", len(payload)) + payload)
            checks.append((name, None, payload, exp))
        for i, payload in enumerate(CHUNK_ERRORS):
            records.append(bytes([5]) + struct.pack("<I", len(payload)) + payload)
            checks.append(("err%d" % i, None, payload, ("K", 2, 0, 0, None)))
        p = subprocess.run([CLI], input=b"".join(records), capture_output=True)
        assert p.returncode == 0, p.stderr
        lines = p.stdout.decode().splitlines()
        assert len(lines) == len(checks)
        for (name, tag, payload, exp), line in zip(checks, lines):
            got = dict(tok.split("=", 1) for tok in line.split() if "=" in tok)
            if tag is None:
                if exp[0] == "K" and name in ("keep trailers",):
                    dec = c.lib.anhttp1_chunked_new(True)
                    rc, out, n, rest = c.chunked_feed(dec, payload, cap=len(payload) + 8)
                    c.lib.anhttp1_chunked_free(dec)
                else:
                    rc, out, n, rest = c.chunked_decode(payload, cap=len(payload) + 8)
                st = {OK: "done", MORE: "more", CHUNKED: "invalid"}[rc]
                assert got["status"] == st, (name, got, st)
                assert int(got["out"]) == n and int(got["rest"]) == (rest or 0), (name, got, n, rest)
                if rc != CHUNKED:
                    sha = hashlib.sha256(out[:n]).hexdigest()
                    assert got["sha"] == sha or (n == 0 and got["sha"] == hashlib.sha256(b"").hexdigest()), name
                else:
                    assert got["sha"] == "-", name
            else:
                h = parse_for_tag(c, tag, payload)
                st = {STATUS_PARTIAL: "P", STATUS_COMPLETE: "C", STATUS_ERROR: "E"}[c.status(h)]
                assert got["status"] == st, (name, got, st)
                assert int(got["err"]) == c.err(h), (name, got, c.err(h))
                if st == "C":
                    assert int(got["head"]) == c.scalar(h, "head_len"), name
                    assert got["body"] == "%d:%d" % (
                        c.scalar(h, "body_kind"), c.scalar(h, "body_len")), name
                    assert int(got["nh"]) == c.scalar(h, "header_count"), name
                    m_len, m_hash = got["m"].split(":")
                    t_len, t_hash = got["t"].split(":")
                    r_len, r_hash = got["r"].split(":")
                    assert int(m_len) == c.scalar(h, "method_len"), name
                    assert int(t_len) == c.scalar(h, "target_len"), name
                    assert int(r_len) == c.scalar(h, "reason_len"), name
                    assert int(got["code"]) == c.scalar(h, "http_status"), name
                    assert int(got["minor"]) == c.scalar(h, "minor_version"), name
                    assert int(m_hash, 16) == fnv_bytes(c.get_span("method", h)), name
                    assert int(t_hash, 16) == fnv_bytes(c.get_span("target", h)), name
                    assert int(r_hash, 16) == fnv_bytes(c.get_span("reason", h)), name
                    assert got["hh"] == "%x" % fnv_headers(c, h), name
                c.lib.anhttp1_result_free(h)
            cli_checked += 1
    else:
        print("capi_smoke: CLI cross-check skipped (build/anhttp1 missing)")
    print("capi_smoke: %d/117 vectors match expected results%s" % (
        count, "" if not cli_checked else " (%d match CLI verdicts)" % cli_checked))


def test_basic_and_buffers(c):
    req = b"GET /hello HTTP/1.1\r\nHost: example.com\r\nX-Test:  a b \t \r\nX-Empty:\r\n\r\nBODY"
    h = c.parse_request(req)
    assert h > 0
    assert c.status(h) == STATUS_COMPLETE and c.err(h) == 0
    assert c.scalar(h, "method_off") == 0
    assert c.scalar(h, "method_len") == 3
    assert c.scalar(h, "target_off") == 4
    assert c.scalar(h, "target_len") == 6
    assert c.scalar(h, "minor_version") == 1
    assert c.scalar(h, "http_status") == 0
    assert c.scalar(h, "head_len") == 69
    assert c.scalar(h, "body_off") == 69
    assert c.scalar(h, "body_kind") == 0
    assert c.scalar(h, "body_len") == 0
    assert c.scalar(h, "header_count") == 3
    assert c.copy_string("method", h)[0] == b"GET"
    assert c.copy_string("target", h)[0] == b"/hello"
    assert c.copy_string("reason", h)[0] == b""
    assert c.copy_string("header_name", h, 0)[0] == b"Host"
    assert c.copy_string("header_value", h, 0)[0] == b"example.com"
    assert c.copy_string("header_name", h, 1)[0] == b"X-Test"
    assert c.copy_string("header_value", h, 1)[0] == b"a b"
    assert c.copy_string("header_name", h, 2)[0] == b"X-Empty"
    assert c.copy_string("header_value", h, 2)[0] == b""
    # Buffer semantics: size query, too small, exact cap, NUL, null args.
    fn = c.lib.anhttp1_result_header_value
    name_fn = c.lib.anhttp1_result_header_name
    rc, _, need = c.copy_span(fn, h, 0, "size", 1)
    assert rc == BUFFER_TOO_SMALL and need == 3
    rc, data, n = c.copy_span(fn, h, 3, "normal", 1)
    assert rc == OK and n == 3 and data == b"a b"
    rc, data, n = c.copy_span(fn, h, 2, "normal", 1)
    assert rc == BUFFER_TOO_SMALL and n == 3
    rc, _, _ = c.copy_span(fn, h, 4, "bad_null", 1)
    assert rc == INVALID_ARGUMENT
    rc, _, _ = c.copy_span(fn, h, 0, "null_outlen", 1)
    assert rc == INVALID_ARGUMENT
    rc, data, n = c.copy_span(name_fn, h, 4, "normal", 0)
    assert rc == OK and n == 4 and data == b"Host"
    rc, data, n = c.copy_span(name_fn, h, 5, "normal", 0)
    assert rc == OK and n == 4 and data == b"Host"
    # NUL write check with raw buffer.
    buf = ctypes.create_string_buffer(b"\xAA" * 8)
    nl = ctypes.c_size_t(0)
    rc = fn(h, 1, ctypes.cast(buf, u8p), 8, ctypes.byref(nl))
    assert rc == OK and nl.value == 3 and buf.raw[:4] == b"a b\x00" and buf.raw[4] == 0xAA
    buf = ctypes.create_string_buffer(b"\xAA" * 8)
    rc = fn(h, 1, ctypes.cast(buf, u8p), 3, ctypes.byref(nl))
    assert rc == OK and nl.value == 3 and buf.raw[:4] == b"a b\xAA"
    # Empty value size query returns OK/0; exact cap 0 with NULL out is legal.
    rc, _, need = c.copy_span(fn, h, 0, "size", 2)
    assert rc == OK and need == 0
    # header index out of range
    rc, _, n = c.copy_span(fn, h, 8, "normal", 3)
    assert rc == NO_HEADER and n == 0
    rc, _, need = c.copy_span(fn, h, 0, "size", 99)
    assert rc == NO_HEADER and need == 0
    # Input lifetime independent of caller buffer.
    mutable = ctypes.create_string_buffer(req, len(req))
    h2 = c.lib.anhttp1_parse_request(ctypes.cast(mutable, u8p), len(req), 100)
    mutable.value = b"X" * len(req)
    assert c.copy_string("method", h2)[0] == b"GET"
    assert c.copy_string("header_value", h2, 1)[0] == b"a b"
    c.lib.anhttp1_result_free(h2)
    c.lib.anhttp1_result_free(h)
    # invalid/free behavior
    c.lib.anhttp1_result_free(0)
    c.lib.anhttp1_result_free(-7)
    assert c.status(0) == -1 and c.err(0) == -1
    assert c.scalar(0, "method_len") == 0 and c.scalar(-1, "header_count") == 0
    rc, _, n = c.copy_span(c.lib.anhttp1_result_method, 0, 8, "normal")
    assert rc == INVALID_ARGUMENT and n == 0
    # invalid parse arguments
    assert c.lib.anhttp1_parse_request(None, 5, 100) == 0
    h0 = c.lib.anhttp1_parse_request(None, 0, 100)  # empty -> partial
    assert h0 > 0 and c.status(h0) == STATUS_PARTIAL
    c.lib.anhttp1_result_free(h0)
    h0 = c.parse_request(b"")
    assert c.status(h0) == STATUS_PARTIAL and c.err(h0) == 0
    c.lib.anhttp1_result_free(h0)
    print("capi_smoke: basic/header/buffer/ownership ok")


def test_partial_errors_and_headers(c):
    # Partial head and split accumulation.
    req = b"POST /upload HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nX-Mixed: VaL\r\n\r\nhello"
    full = c.parse_request(req)
    assert c.status(full) == STATUS_COMPLETE
    assert c.scalar(full, "body_kind") == 1 and c.scalar(full, "body_len") == 5
    assert c.scalar(full, "body_off") == c.scalar(full, "head_len")
    for cut in (5, len(req) - 6, len(req) - 5, len(req) - 1):
        h = c.parse_request(req[:cut])
        if cut < req.index(b"\r\n\r\n") + 4:
            assert c.status(h) == STATUS_PARTIAL, cut
            assert c.scalar(h, "head_len") == 0 and c.scalar(h, "header_count") == 0
        else:
            # Head-only parse: once the head is complete, status is COMPLETE
            # even before/without body bytes.
            assert c.status(h) == STATUS_COMPLETE, cut
        c.lib.anhttp1_result_free(h)
    # Accumulating stream reaches the same result.
    acc = b""
    h = 0
    for piece in (req[:7], req[7:19], req[19:44], req[44:47], req[47:]):
        acc += piece
        if h:
            c.lib.anhttp1_result_free(h)
        h = c.parse_request(acc)
        if len(acc) < req.index(b"\r\n\r\n") + 4:
            assert c.status(h) == STATUS_PARTIAL
    assert c.status(h) == STATUS_COMPLETE
    assert c.copy_string("method", h)[0] == b"POST"
    assert c.copy_string("target", h)[0] == b"/upload"
    c.lib.anhttp1_result_free(h)
    c.lib.anhttp1_result_free(full)

    # Chunked request head: parser reports framing and head only.
    creq = (b"POST /c HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"5\r\nhello\r\n0\r\n\r\n")
    h = c.parse_request(creq)
    assert c.status(h) == STATUS_COMPLETE
    assert c.scalar(h, "body_kind") == 2 and c.scalar(h, "body_len") == 0
    assert c.scalar(h, "body_off") == creq.index(b"\r\n\r\n") + 4
    c.lib.anhttp1_result_free(h)
    # Malformed chunked body is NOT rejected by parse_request; decoder does.
    badchunk = b"POST /c HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\nZZ\r\n"
    h = c.parse_request(badchunk)
    assert c.status(h) == STATUS_COMPLETE and c.scalar(h, "body_kind") == 2
    c.lib.anhttp1_result_free(h)
    rc, out, n, rest = c.chunked_decode(b"5\nhello\r\n0\r\n\r\n")
    assert rc == CHUNKED

    errors = [
        (b"GE(T / HTTP/1.1\r\nHost: a\r\n\r\n", 1),
        (b"GET /\x00 HTTP/1.1\r\nHost: a\r\n\r\n", 2),
        (b"GET / HTTP/2.0\r\nHost: a\r\n\r\n", 3),
        (b"GET / HTTP/1.1\r\nHost : a\r\n\r\n", 6),
        (b"GET / HTTP/1.1\r\nHost: a\r\nX: a\x00b\r\n\r\n", 7),
        (b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: x\r\n\r\n", 9),
        (b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nContent-Length: 6\r\n\r\n", 9),
        (b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: xchunked\r\n\r\n", 10),
        (b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 6\r\nTransfer-Encoding: chunked\r\n\r\n", 11),
        (b"POST / HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n", 12),
        (b"GET / HTTP/1.1\r\n\r\n", 13),
        (b"GET / HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n", 13),
        (b"GET / HTTP/1.0\n\n", 5),
        (b"HTTP/1.1 200X\r\n\r\n", 4),
    ]
    for payload, code in errors:
        h = c.parse_request(payload) if not payload.startswith(b"HTTP/") else c.parse_response(payload)
        assert c.status(h) == STATUS_ERROR and c.err(h) == code, (payload, c.status(h), c.err(h), code)
        assert c.scalar(h, "head_len") == 0 and c.scalar(h, "body_off") == 0
        assert c.scalar(h, "header_count") == 0
        assert c.error_name(code) != b""
        c.lib.anhttp1_result_free(h)
    assert c.error_name(0) == b"ok"
    assert c.error_name(1) == b"invalid method"
    assert c.error_name(14) == b"invalid chunked body"
    assert c.error_name(99) == b"unknown error"

    # max_headers boundary and too-many headers.
    base = b"GET / HTTP/1.1\r\nHost: a\r\nX: y\r\n\r\n"
    for mx, code in ((2, 0), (1, 8), (0, 8)):
        h = c.parse_request(base, mx)
        assert c.status(h) == STATUS_COMPLETE if code == 0 else c.status(h) == STATUS_ERROR
        assert c.err(h) == code, (mx, c.err(h))
        c.lib.anhttp1_result_free(h)
    h = c.parse_request(b"GET / HTTP/1.1\r\n\r\n", 0)
    assert c.status(h) == STATUS_ERROR and c.err(h) == 13
    c.lib.anhttp1_result_free(h)
    rh = c.parse_response(b"HTTP/1.1 200 OK\r\nX: y\r\n\r\n", 0)
    assert c.status(rh) == STATUS_ERROR and c.err(rh) == 8
    c.lib.anhttp1_result_free(rh)
    rh = c.parse_response(b"HTTP/1.1 200 OK\r\nX: y\r\n\r\n", 1)
    assert c.status(rh) == STATUS_COMPLETE and c.scalar(rh, "header_count") == 1
    c.lib.anhttp1_result_free(rh)

    # Duplicate ordinary headers, uppercase framing names, wire order preserved.
    dup = (b"POST / HTTP/1.1\r\nHost: a\r\nX-Dup: one\r\nx-dup: two\r\n"
           b"CONTENT-LENGTH: 1\r\n\r\nx")
    h = c.parse_request(dup)
    assert c.status(h) == STATUS_COMPLETE and c.scalar(h, "header_count") == 4
    assert c.scalar(h, "body_kind") == 1 and c.scalar(h, "body_len") == 1
    assert c.copy_string("header_name", h, 1)[0] == b"X-Dup"
    assert c.copy_string("header_value", h, 1)[0] == b"one"
    assert c.copy_string("header_name", h, 2)[0] == b"x-dup"
    assert c.copy_string("header_value", h, 2)[0] == b"two"
    assert c.copy_string("header_name", h, 3)[0] == b"CONTENT-LENGTH"
    c.lib.anhttp1_result_free(h)
    print("capi_smoke: partial/errors/max_headers/headers ok")


def test_responses(c):
    r = b"HTTP/1.1 404 Not Found\r\nContent-Length: 3\r\nServer: x\r\n\r\nabc"
    h = c.parse_response(r)
    assert c.status(h) == STATUS_COMPLETE and c.err(h) == 0
    assert c.scalar(h, "http_status") == 404
    assert c.scalar(h, "minor_version") == 1
    assert c.scalar(h, "reason_off") == 13 and c.scalar(h, "reason_len") == 9
    assert c.copy_string("reason", h)[0] == b"Not Found"
    assert c.scalar(h, "body_kind") == 1 and c.scalar(h, "body_len") == 3
    assert c.scalar(h, "head_len") == 56 and c.scalar(h, "body_off") == 56
    assert c.scalar(h, "header_count") == 2
    c.lib.anhttp1_result_free(h)

    # HEAD response has no message body even with Content-Length.
    h = c.parse_response(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n", 100, True, False)
    assert c.status(h) == STATUS_COMPLETE
    assert c.scalar(h, "body_kind") == 0 and c.scalar(h, "body_len") == 0
    c.lib.anhttp1_result_free(h)

    # CONNECT 2xx tunnel has no message body.
    conn = b"HTTP/1.1 200 Connection established\r\nContent-Length: 5\r\n\r\n"
    h = c.parse_response(conn, 100, False, True)
    assert c.status(h) == STATUS_COMPLETE
    assert c.scalar(h, "body_kind") == 0 and c.scalar(h, "http_status") == 200
    c.lib.anhttp1_result_free(h)
    h = c.parse_response(conn, 100, False, False)
    assert c.scalar(h, "body_kind") == 1 and c.scalar(h, "body_len") == 5
    c.lib.anhttp1_result_free(h)

    # 204/100/CL-less/close/chunked framing.
    cases = [
        (b"HTTP/1.1 204 No Content\r\nContent-Length: 5\r\n\r\n", False, False, 0, 0),
        (b"HTTP/1.1 100 Continue\r\n\r\n", False, False, 0, 0),
        (b"HTTP/1.1 200 OK\r\n\r\n", False, False, 3, 0),
        (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", False, False, 2, 0),
        (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\n", False, False, 3, 0),
    ]
    for payload, headq, connq, bk, bl in cases:
        h = c.parse_response(payload, 100, headq, connq)
        assert c.status(h) == STATUS_COMPLETE, payload
        assert (c.scalar(h, "body_kind"), c.scalar(h, "body_len")) == (bk, bl), payload
        c.lib.anhttp1_result_free(h)
    h = c.parse_response(b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n")
    assert c.status(h) == STATUS_ERROR and c.err(h) == 11
    c.lib.anhttp1_result_free(h)
    h = c.parse_response(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n")
    assert c.status(h) == STATUS_COMPLETE and c.scalar(h, "body_len") == 5
    c.lib.anhttp1_result_free(h)
    h = c.parse_response(b"HTTP/1.1 20")
    assert c.status(h) == STATUS_PARTIAL
    c.lib.anhttp1_result_free(h)
    print("capi_smoke: response framing/head/connect ok")


def test_chunked(c):
    body = b"5\r\nhello\r\n6\r\n world\r\n0\r\nX-T: 1\r\n\r\n"
    rc, out, n, rest = c.chunked_decode(body)
    assert rc == OK and out[:n] == b"hello world" and rest == 0
    # exact cap / trailing NUL / too small / size query
    rc, out, n, rest = c.chunked_decode(body, cap=11)
    assert rc == OK and n == 11 and out == b"hello world"
    rc, out, n, rest = c.chunked_decode(body, cap=10)
    assert rc == BUFFER_TOO_SMALL and n == 11 and rest == 0
    rc, out, n, rest = c.chunked_decode(body, mode="size")
    assert rc == BUFFER_TOO_SMALL and n == 11 and rest == 0
    rc, _, n, _ = c.chunked_decode(body, cap=4, mode="bad_null")
    assert rc == INVALID_ARGUMENT
    rc, _, n, _ = c.chunked_decode(body, mode="null_outlen")
    assert rc == INVALID_ARGUMENT
    rc, out, n, rest = c.chunked_decode(body, mode="null_rest")
    assert rc == OK and out == b"hello world" and rest is None
    rc, out, n, rest = c.chunked_decode(body + b"NEXT")
    assert rc == OK and out == b"hello world" and rest == 4
    rc, out, n, rest = c.chunked_decode(b"0\r\n\r\n")
    assert rc == OK and n == 0 and rest == 0
    rc, out, n, rest = c.chunked_decode(b"0\r\n\r\nTAIL", mode="size")
    assert rc == OK and n == 0 and rest == 4
    np = ctypes.c_size_t(0)
    rp = ctypes.c_size_t(0)
    rc = c.lib.anhttp1_chunked_decode(None, 0, None, 0,
                                      ctypes.byref(np), ctypes.byref(rp))
    assert rc == MORE and np.value == 0 and rp.value == 0
    assert c.lib.anhttp1_chunked_decode(None, 1, None, 0,
                                        ctypes.byref(np), ctypes.byref(rp)) == INVALID_ARGUMENT
    rc, out, n, rest = c.chunked_decode(b"5\r\nhel")
    assert rc == MORE and out == b"hel" and rest == 0
    rc, out, n, rest = c.chunked_decode(b"5\r\nhel", mode="size")
    assert rc == BUFFER_TOO_SMALL and n == 3 and rest == 0
    rc, out, n, rest = c.chunked_decode(b"5\nhello\r\n0\r\n\r\n")
    assert rc == CHUNKED and n == 0 and rest == 0
    # raw NUL appended when cap >= len+1
    buf = ctypes.create_string_buffer(b"\xAA" * 16)
    nl = ctypes.c_size_t(0)
    restp = ctypes.c_size_t(0)
    rc = c.lib.anhttp1_chunked_decode(
        ctypes.c_char_p(body), len(body), ctypes.cast(buf, u8p), 16,
        ctypes.byref(nl), ctypes.byref(restp))
    assert rc == OK and nl.value == 11 and buf.raw[:12] == b"hello world\x00"

    # Incremental decoder: every 1-byte split and deterministic random splits.
    def feed_split(keep, splits, data, expect_rest=0):
        dec = c.lib.anhttp1_chunked_new(keep)
        assert dec > 0
        acc = b""
        pos = 0
        final_rc = None
        rest_seen = 0
        for cut in splits:
            piece = data[pos:cut]
            pos = cut
            rc, out, n, rest = c.chunked_feed(dec, piece)
            assert rc in (OK, MORE), rc
            acc += out[:n]
            if rc == OK:
                final_rc = OK
                rest_seen = rest
                break
        if final_rc is None and pos < len(data):
            rc, out, n, rest = c.chunked_feed(dec, data[pos:])
            assert rc in (OK, MORE), rc
            acc += out[:n]
            if rc == OK:
                final_rc = OK
                rest_seen = rest
        assert final_rc == OK, (splits, final_rc)
        assert acc == b"hello world", (splits, acc)
        assert rest_seen == expect_rest, (splits, rest_seen, expect_rest)
        c.lib.anhttp1_chunked_free(dec)

    splits = list(range(1, len(body)))
    feed_split(False, splits, body)
    feed_split(False, list(range(1, len(body))), body + b"NEXT", 4)
    rng = random.Random(12345)
    for _ in range(40):
        cuts = sorted(rng.sample(range(1, len(body)), rng.randint(1, 8)))
        feed_split(False, cuts, body)
        cuts2 = sorted(rng.sample(range(1, len(body)), rng.randint(1, 8)))
        feed_split(False, cuts2, body + b"NEXT", 4)

    # keep_trailers stops before the trailer section; rest is trailer + tail.
    kt = b"5\r\nhello\r\n0\r\nX-T: 1\r\n\r\nNEXT"
    dec = c.lib.anhttp1_chunked_new(True)
    assert dec > 0
    rc, out, n, rest = c.chunked_feed(dec, kt)
    assert rc == OK and out[:n] == b"hello" and rest == 14, (rc, n, rest)
    c.lib.anhttp1_chunked_free(dec)
    dec = c.lib.anhttp1_chunked_new(False)
    rc, out, n, rest = c.chunked_feed(dec, kt)
    assert rc == OK and out[:n] == b"hello" and rest == 4
    c.lib.anhttp1_chunked_free(dec)

    # Size query / too-small cap must not advance state.
    dec = c.lib.anhttp1_chunked_new(False)
    piece = b"5\r\nhello\r\n0\r\n\r\n"
    rc, _, need, _ = c.chunked_feed(dec, piece, mode="size")
    assert rc == BUFFER_TOO_SMALL and need == 5
    rc, _, need2, _ = c.chunked_feed(dec, piece, cap=4)
    assert rc == BUFFER_TOO_SMALL and need2 == 5
    rc, out, n, rest = c.chunked_feed(dec, piece, cap=8)
    assert rc == OK and out[:n] == b"hello" and rest == 0
    c.lib.anhttp1_chunked_free(dec)

    # Split body with size query on the final feed.
    dec = c.lib.anhttp1_chunked_new(False)
    rc, out, n, rest = c.chunked_feed(dec, b"5\r\nhe")
    assert rc == MORE and out[:n] == b"he"
    rc, out, n, rest = c.chunked_feed(dec, b"llo\r\n0\r\n\r\n", mode="size")
    assert rc == BUFFER_TOO_SMALL and n == 3
    rc, out, n, rest = c.chunked_feed(dec, b"llo\r\n0\r\n\r\n")
    assert rc == OK and out[:n] == b"llo"
    c.lib.anhttp1_chunked_free(dec)

    # Invalid input reports CHUNKED and leaves output empty.
    dec = c.lib.anhttp1_chunked_new(False)
    rc, out, n, rest = c.chunked_feed(dec, b"ZZ\r\n")
    assert rc == CHUNKED and n == 0 and rest == 0
    c.lib.anhttp1_chunked_free(dec)
    c.lib.anhttp1_chunked_free(0)
    c.lib.anhttp1_chunked_free(-2)
    assert c.lib.anhttp1_chunked_new(False) > 0
    # free the returned handle
    hdec = c.lib.anhttp1_chunked_new(False)
    c.lib.anhttp1_chunked_free(hdec)
    print("capi_smoke: chunked one-shot/incremental/trailers/state ok")


def test_random_splits(c):
    rng = random.Random(20261221)
    names = ("verilith_rs_request", "pico_headers", "post_cl_ok", "resp_cl",
             "resp_connect_2xx")
    for name, tag, payload, exp in REQUESTS:
        if name not in names and exp[0] != "C":
            continue
        if name not in names:
            continue
        whole = parse_for_tag(c, tag, payload)
        assert c.status(whole) == STATUS_COMPLETE, name
        cuts = sorted(rng.sample(range(1, len(payload)), min(5, len(payload) - 1)))
        acc = b""
        pos = 0
        h = 0
        for cut in cuts + [len(payload)]:
            acc += payload[pos:cut]
            pos = cut
            if h:
                c.lib.anhttp1_result_free(h)
            h = parse_for_tag(c, tag, acc)
            if pos < len(payload) and len(acc) < payload.index(b"\r\n\r\n") + 4:
                assert c.status(h) == STATUS_PARTIAL, (name, pos)
        assert c.status(h) == c.status(whole) == STATUS_COMPLETE
        for f in ("head_len", "body_kind", "body_len", "header_count",
                  "method_len", "target_len", "reason_len", "http_status",
                  "minor_version"):
            assert c.scalar(h, f) == c.scalar(whole, f), (name, f)
        for i in range(c.scalar(whole, "header_count")):
            assert c.get_span("header_name", h, i) == c.get_span("header_name", whole, i)
            assert c.get_span("header_value", h, i) == c.get_span("header_value", whole, i)
        assert c.get_span("method", h) == c.get_span("method", whole)
        assert c.get_span("target", h) == c.get_span("target", whole)
        assert c.get_span("reason", h) == c.get_span("reason", whole)
        c.lib.anhttp1_result_free(h)
        c.lib.anhttp1_result_free(whole)
    print("capi_smoke: random prefix/split invariance ok")



def test_parser_context(c):
    p = c.lib.anhttp1_parser_new()
    assert p > 0

    # Every request/response vector through the reusable context, compared
    # against the one-shot result on the same bytes.
    nvec = 0
    for name, tag, payload, exp in REQUESTS:
        rc = c.parser_parse_for_tag(p, tag, payload)
        assert rc == OK, (name, rc)
        h = parse_for_tag(c, tag, payload)
        assert c.pstatus(p) == c.status(h), (name, c.pstatus(p), c.status(h))
        assert c.perr(p) == c.err(h), name
        for f in ("method_off", "method_len", "target_off", "target_len",
                  "reason_off", "reason_len", "minor_version", "http_status",
                  "head_len", "body_off", "body_kind", "body_len",
                  "header_count"):
            assert c.pscalar(p, f) == c.scalar(h, f), (name, f)
        if c.status(h) == STATUS_COMPLETE:
            assert c.pget_span("method", p) == c.get_span("method", h), name
            assert c.pget_span("target", p) == c.get_span("target", h), name
            assert c.pget_span("reason", p) == c.get_span("reason", h), name
            for i in range(c.scalar(h, "header_count")):
                assert (c.pget_span("header_name", p, i) ==
                        c.get_span("header_name", h, i)), (name, i)
                assert (c.pget_span("header_value", p, i) ==
                        c.get_span("header_value", h, i)), (name, i)
        c.lib.anhttp1_result_free(h)
        nvec += 1
    assert nvec == 94, nvec
    print("capi_smoke: parser context vectors match one-shot (%d)" % nvec)

    # Buffer contract and header index errors on the parser accessors.
    req = b"GET /hello HTTP/1.1\r\nHost: example.com\r\nX-Test:  a b \t \r\nX-Empty:\r\n\r\nBODY"
    assert c.parser_parse_request(p, req) == OK
    assert c.pstatus(p) == STATUS_COMPLETE and c.perr(p) == 0
    assert c.pscalar(p, "method_len") == 3
    assert c.pscalar(p, "target_len") == 6
    assert c.pscalar(p, "header_count") == 3
    assert c.pscalar(p, "head_len") == 69
    assert c.pscalar(p, "body_off") == 69
    assert c.pget_span("method", p) == b"GET"
    assert c.pget_span("target", p) == b"/hello"
    assert c.pget_span("reason", p) == b""
    assert c.pget_span("header_name", p, 0) == b"Host"
    assert c.pget_span("header_value", p, 0) == b"example.com"
    assert c.pget_span("header_name", p, 1) == b"X-Test"
    assert c.pget_span("header_value", p, 1) == b"a b"
    assert c.pget_span("header_name", p, 2) == b"X-Empty"
    assert c.pget_span("header_value", p, 2) == b""
    fn = c.lib.anhttp1_parser_header_value
    rc, _, need = c.pcopy_span(fn, p, 0, "size", 1)
    assert rc == BUFFER_TOO_SMALL and need == 3
    rc, data, n = c.pcopy_span(fn, p, 3, "normal", 1)
    assert rc == OK and n == 3 and data == b"a b"
    rc, data, n = c.pcopy_span(fn, p, 2, "normal", 1)
    assert rc == BUFFER_TOO_SMALL and n == 3
    rc, _, _ = c.pcopy_span(fn, p, 4, "bad_null", 1)
    assert rc == INVALID_ARGUMENT
    rc, _, _ = c.pcopy_span(fn, p, 0, "null_outlen", 1)
    assert rc == INVALID_ARGUMENT
    rc, _, need = c.pcopy_span(fn, p, 0, "size", 3)
    assert rc == NO_HEADER and need == 0
    rc, _, need = c.pcopy_span(fn, p, 8, "normal", 3)
    assert rc == NO_HEADER and need == 0
    buf = ctypes.create_string_buffer(b"\xAA" * 8)
    nl = ctypes.c_size_t(0)
    rc = fn(p, 1, ctypes.cast(buf, u8p), 8, ctypes.byref(nl))
    assert rc == OK and nl.value == 3 and buf.raw[:4] == b"a b\x00"
    buf = ctypes.create_string_buffer(b"\xAA" * 8)
    rc = fn(p, 1, ctypes.cast(buf, u8p), 3, ctypes.byref(nl))
    assert rc == OK and nl.value == 3 and buf.raw[:4] == b"a b\xAA"

    # Input is copied: mutating the caller buffer does not affect accessors.
    mutable = ctypes.create_string_buffer(req, len(req))
    rc = c.lib.anhttp1_parser_parse_request(
        p, ctypes.cast(mutable, u8p), len(req), 100)
    assert rc == OK
    mutable.value = b"X" * len(req)
    assert c.pget_span("method", p) == b"GET"
    assert c.pget_span("header_value", p, 1) == b"a b"

    # Reuse the same context for a shorter message: stale fields/headers are
    # replaced, not left from the previous parse.
    r1 = b"POST /one HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nX-A: 1\r\nX-B: 2\r\n\r\nhello"
    r2 = b"GET / HTTP/1.1\r\nHost: b\r\n\r\n"
    assert c.parser_parse_request(p, r1) == OK
    assert c.pscalar(p, "header_count") == 4 and c.pscalar(p, "body_len") == 5
    assert c.pget_span("target", p) == b"/one"
    assert c.parser_parse_request(p, r2) == OK
    assert c.pstatus(p) == STATUS_COMPLETE
    assert c.pscalar(p, "header_count") == 1
    assert c.pscalar(p, "body_kind") == 0 and c.pscalar(p, "body_len") == 0
    assert c.pget_span("target", p) == b"/"
    assert c.pget_span("method", p) == b"GET"
    assert c.pget_span("header_name", p, 0) == b"Host"
    rc, _, need = c.pcopy_span(fn, p, 8, "normal", 1)
    assert rc == NO_HEADER and need == 0
    # Alternating request/response on one context.
    resp = b"HTTP/1.1 404 Not Found\r\nContent-Length: 3\r\n\r\nabc"
    assert c.parser_parse_response(p, resp) == OK
    assert c.pstatus(p) == STATUS_COMPLETE
    assert c.pscalar(p, "http_status") == 404
    assert c.pscalar(p, "minor_version") == 1
    assert c.pget_span("reason", p) == b"Not Found"
    assert c.pget_span("header_name", p, 0) == b"Content-Length"
    assert c.pscalar(p, "body_kind") == 1 and c.pscalar(p, "body_len") == 3

    # HEAD / CONNECT framing flags.
    assert c.parser_parse_response(p, resp, 100, True, False) == OK
    assert c.pscalar(p, "body_kind") == 0 and c.pscalar(p, "body_len") == 0
    assert c.parser_parse_response(p, resp, 100, False, True) == OK
    assert c.pscalar(p, "body_kind") == 1

    # max_headers boundary and error results overwrite previous COMPLETE.
    base = b"GET / HTTP/1.1\r\nHost: a\r\nX: y\r\n\r\n"
    assert c.parser_parse_request(p, base, 2) == OK
    assert c.pstatus(p) == STATUS_COMPLETE and c.pscalar(p, "header_count") == 2
    assert c.parser_parse_request(p, base, 1) == OK
    assert c.pstatus(p) == STATUS_ERROR and c.perr(p) == 8
    assert c.pscalar(p, "head_len") == 0 and c.pscalar(p, "header_count") == 0
    assert c.pscalar(p, "body_off") == 0
    rc, _, need = c.pcopy_span(fn, p, 8, "normal", 0)
    assert rc == NO_HEADER and need == 0
    assert c.parser_parse_request(p, base, 0) == OK
    assert c.pstatus(p) == STATUS_ERROR and c.perr(p) == 8
    # Partial head.
    assert c.parser_parse_request(p, b"GET / HTTP/1.1\r\n") == OK
    assert c.pstatus(p) == STATUS_PARTIAL and c.perr(p) == 0
    assert c.pscalar(p, "head_len") == 0 and c.pscalar(p, "header_count") == 0
    assert c.parser_parse_request(p, b"") == OK
    assert c.pstatus(p) == STATUS_PARTIAL

    # Reset clears the stored result and keeps the context usable.
    assert c.parser_parse_request(p, base) == OK
    assert c.pstatus(p) == STATUS_COMPLETE
    c.lib.anhttp1_parser_reset(p)
    assert c.pstatus(p) == STATUS_PARTIAL and c.perr(p) == 0
    assert c.pscalar(p, "head_len") == 0 and c.pscalar(p, "header_count") == 0
    assert c.pscalar(p, "method_len") == 0 and c.pscalar(p, "body_off") == 0
    rc, _, need = c.pcopy_span(fn, p, 8, "normal", 0)
    assert rc == NO_HEADER and need == 0
    assert c.parser_parse_request(p, req) == OK
    assert c.pstatus(p) == STATUS_COMPLETE and c.pget_span("method", p) == b"GET"
    # Reset/free on invalid handles are no-ops.
    c.lib.anhttp1_parser_reset(0)
    c.lib.anhttp1_parser_reset(-5)
    c.lib.anhttp1_parser_free(0)
    c.lib.anhttp1_parser_free(-5)

    # Invalid argument results and clearing on negative return.
    assert c.lib.anhttp1_parser_parse_request(p, None, 0, 100) == OK
    assert c.pstatus(p) == STATUS_PARTIAL
    assert c.parser_parse_request(p, base) == OK
    assert c.pstatus(p) == STATUS_COMPLETE
    assert c.lib.anhttp1_parser_parse_request(p, None, 5, 100) == INVALID_ARGUMENT
    assert c.pstatus(p) == STATUS_PARTIAL and c.pscalar(p, "head_len") == 0
    assert c.lib.anhttp1_parser_parse_request(p, None, 0, 100) == OK
    assert c.pstatus(p) == STATUS_PARTIAL
    dummy = ctypes.c_char_p(b"x")
    assert c.lib.anhttp1_parser_parse_request(
        p, ctypes.cast(dummy, u8p), (1 << 48) + 1, 100) == INVALID_ARGUMENT
    assert c.lib.anhttp1_parser_parse_request(0, ctypes.cast(dummy, u8p), 1, 100) == INVALID_ARGUMENT
    assert c.lib.anhttp1_parser_parse_request(-1, ctypes.cast(dummy, u8p), 1, 100) == INVALID_ARGUMENT
    assert c.lib.anhttp1_parser_parse_response(0, ctypes.cast(dummy, u8p), 1, 100, False, False) == INVALID_ARGUMENT

    # Invalid handle sentinels for scalar/copy accessors.
    assert c.pstatus(0) == -1 and c.perr(0) == -1
    assert c.pstatus(-9) == -1 and c.perr(-9) == -1
    assert c.pscalar(0, "head_len") == 0 and c.pscalar(-9, "header_count") == 0
    assert c.pscalar(0, "body_off") == 0
    rc, _, n = c.pcopy_span(c.lib.anhttp1_parser_method, 0, 8, "normal")
    assert rc == INVALID_ARGUMENT and n == 0
    rc, _, n = c.pcopy_span(c.lib.anhttp1_parser_header_name, 0, 8, "normal", 0)
    assert rc == INVALID_ARGUMENT and n == 0

    # Multi-message pipeline on one context with varying lengths and a
    # partial prefix followed by completion.
    msgs = [REQUESTS[0][2], base, req, r1, resp]
    for msg in msgs:
        if msg.startswith(b"HTTP/"):
            assert c.parser_parse_response(p, msg) == OK
        else:
            assert c.parser_parse_request(p, msg) == OK
        assert c.pstatus(p) == STATUS_COMPLETE
    sh = c.parser_parse_request(p, base[:10])
    assert sh == OK and c.pstatus(p) == STATUS_PARTIAL
    assert c.parser_parse_request(p, base) == OK and c.pstatus(p) == STATUS_COMPLETE

    # Head-prefix copy path: a head longer than 512 bytes must be copied in
    # full when the initial prefix is only PARTIAL; trailing body bytes past a
    # complete short head are never needed for any result field or header.
    long_head = b"GET /long HTTP/1.1\r\nHost: long.example\r\n"
    long_head += b"".join(b"X-Long-%03d: %s\r\n" % (i, b"v" * 20) for i in range(40))
    long_head += b"\r\n"
    assert len(long_head) > 512
    long_full = long_head + b"BODY" * 100
    for variant in (long_full, long_head + b"B" * 5000):
        # The second variant has len > 4096 and head > 512, exercising the
        # partial-prefix then append-rest path.
        assert c.parser_parse_request(p, variant) == OK
        hlong = c.parse_request(variant)
        assert c.pstatus(p) == c.status(hlong) == STATUS_COMPLETE
        assert c.pscalar(p, "head_len") == len(long_head) == c.scalar(hlong, "head_len")
        assert c.pscalar(p, "header_count") == 41 == c.scalar(hlong, "header_count")
        assert c.pget_span("target", p) == b"/long"
        for i in range(41):
            assert c.pget_span("header_name", p, i) == c.get_span("header_name", hlong, i)
            assert c.pget_span("header_value", p, i) == c.get_span("header_value", hlong, i)
        c.lib.anhttp1_result_free(hlong)
    # Invalid field line past the 512-byte prefix (and total len > 4096)
    # triggers the full copy and reports the same error as the one-shot path.
    bad_long = b"GET / HTTP/1.1\r\nHost: a\r\n"
    bad_long += b"".join(b"X-Fill-%03d: %s\r\n" % (i, b"y" * 20) for i in range(30))
    bad_long += b"X-Bad : v\r\n\r\n" + b"Z" * 5000
    assert c.parser_parse_request(p, bad_long) == OK
    hbad = c.parse_request(bad_long)
    assert c.pstatus(p) == c.status(hbad) == STATUS_ERROR
    assert c.perr(p) == c.err(hbad) == 6
    assert c.pscalar(p, "head_len") == 0 and c.pscalar(p, "header_count") == 0
    c.lib.anhttp1_result_free(hbad)
    # Error inside the 512-byte prefix with a large total input: the context
    # appends the rest and re-parses, matching the one-shot verdict.
    early_bad = b"GET / HTTP/1.1\r\nHost : a\r\n\r\n" + b"Q" * 5000
    assert c.parser_parse_request(p, early_bad) == OK
    hearly = c.parse_request(early_bad)
    assert c.pstatus(p) == c.status(hearly) == STATUS_ERROR
    assert c.perr(p) == c.err(hearly) == 6
    c.lib.anhttp1_result_free(hearly)
    # Complete short head followed by arbitrary trailing bytes: parser is
    # head-only and reports the same result as the one-shot full copy.
    tail_weird = b"GET /tail HTTP/1.1\r\nHost: t\r\nContent-Length: 3\r\n\r\n\x00\xffBAD"
    assert len(tail_weird) < 512
    assert c.parser_parse_request(p, tail_weird) == OK
    htail = c.parse_request(tail_weird)
    assert c.pstatus(p) == c.status(htail) == STATUS_COMPLETE
    assert c.pscalar(p, "head_len") == c.scalar(htail, "head_len")
    assert c.pscalar(p, "body_kind") == 1 and c.pscalar(p, "body_len") == 3
    assert c.pget_span("header_value", p, 0) == b"t"
    assert c.pget_span("header_name", p, 1) == b"Content-Length"
    c.lib.anhttp1_result_free(htail)

    # Steady-state reuse must not grow RSS (no per-parse allocations).
    def rss_kb():
        with open("/proc/self/status", "r", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
        return 0
    rss0 = rss_kb()
    for _ in range(50000):
        assert c.parser_parse_request(p, base) == OK
    rss1 = rss_kb()
    assert c.pstatus(p) == STATUS_COMPLETE and c.pscalar(p, "header_count") == 2
    assert rss1 - rss0 < 2048, (rss0, rss1)

    c.lib.anhttp1_parser_free(p)
    print("capi_smoke: parser context lifetime/reset/invalid handles/windows ok")

def main():
    c = Capi(LIB)
    test_vectors(c)
    test_basic_and_buffers(c)
    test_partial_errors_and_headers(c)
    test_responses(c)
    test_chunked(c)
    test_random_splits(c)
    test_parser_context(c)
    print("capi_smoke: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
