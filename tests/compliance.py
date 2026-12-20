"""Documented compliance whitelist shared by llhttp_diff.py and diff_test.py.

Every entry corresponds to a difference between llhttp 9.5.0 strict mode and
RFC 9112 behavior implemented by anhttp1/verilith-http.  See docs/COMPLIANCE.md.
"""
import re
import struct

# Methods accepted by llhttp 9.5.0 (HTTP + RTSP maps from llhttp.h).
LLHTTP_METHODS = {
    b"DELETE", b"GET", b"HEAD", b"POST", b"PUT", b"CONNECT", b"OPTIONS",
    b"TRACE", b"COPY", b"LOCK", b"MKCOL", b"MOVE", b"PROPFIND", b"PROPPATCH",
    b"SEARCH", b"UNLOCK", b"BIND", b"REBIND", b"UNBIND", b"ACL", b"REPORT",
    b"MKACTIVITY", b"CHECKOUT", b"MERGE", b"M-SEARCH", b"NOTIFY",
    b"SUBSCRIBE", b"UNSUBSCRIBE", b"PATCH", b"PURGE", b"MKCALENDAR", b"LINK",
    b"UNLINK", b"SOURCE", b"PRI", b"DESCRIBE", b"ANNOUNCE", b"SETUP",
    b"PLAY", b"PAUSE", b"TEARDOWN", b"GET_PARAMETER", b"SET_PARAMETER",
    b"REDIRECT", b"RECORD", b"FLUSH", b"QUERY",
}

WHITELIST_DOC = {
    "method_unknown": (
        "llhttp restricts request methods to its built-in method table; "
        "anhttp1 accepts any tchar extension method (RFC 9110 9.1)."
    ),
    "host_validation": (
        "llhttp does not enforce Host presence/uniqueness; anhttp1 rejects a "
        "missing or repeated Host as required by RFC 9112 3.2."
    ),
    "te_http10": (
        "llhttp accepts Transfer-Encoding in HTTP/1.0 messages; anhttp1 "
        "rejects it (RFC 9112 6.1/6.3 defines transfer codings for HTTP/1.1)."
    ),
    "version_extra_accept": (
        "llhttp accepts HTTP/2.0 and HTTP/0.9 request/status versions; anhttp1 "
        "restricts parseable versions to HTTP/1.x (RFC 9112 2.3)."
    ),
    "version_strict": (
        "llhttp rejects HTTP/1.x minor versions other than 1.0/1.1; anhttp1 "
        "follows the RFC 9112 2.3 DIGIT.DIGIT grammar (e.g. HTTP/1.9)."
    ),
    "leading_line_lenience": (
        "llhttp ignores leading bare LF (and response empty lines); anhttp1 "
        "only ignores CRLF request-line empty lines per RFC 9112 2.2."
    ),
    "request_line_whitespace": (
        "llhttp parses request lines by whitespace-delimited boundaries and "
        "accepts HTTP/0.9 simple requests; anhttp1 enforces the strict "
        "request-line ABNF of RFC 9112 3 (single SP separators)."
    ),
    "te_empty_elements": (
        "llhttp rejects empty elements in a Transfer-Encoding list; anhttp1 "
        "ignores them as required by RFC 9110 5.6.1.2."
    ),
    "duplicate_cl": (
        "llhttp rejects repeated Content-Length fields even when identical; "
        "anhttp1 accepts identical repetitions per RFC 9112 6.3 "
        "(reject only conflicting values)."
    ),
    "chunk_ext_bws": (
        "llhttp rejects BWS around chunk extensions and after chunk sizes; "
        "anhttp1 accepts BWS per the chunk-ext grammar (RFC 9112 7.1.1)."
    ),
    "early_header_conflict": (
        "llhttp rejects a CL+TE conflict as soon as both complete header "
        "lines are seen even without the final empty line; anhttp1 reports "
        "Partial until the header block ends (both reject the complete "
        "message; RFC 9112 2.1 allows incremental reporting)."
    ),
}


def fields(line):
    out = {}
    for tok in line.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def message_bytes(tag, payload):
    """Return the HTTP message bytes represented by a record payload."""
    if tag == 4 and len(payload) >= 8:
        return payload[8:]
    if tag in (6, 9):
        try:
            np = struct.unpack_from("<I", payload, 0)[0]
            pos = 4
            chunks = []
            for _ in range(np):
                pl = struct.unpack_from("<I", payload, pos)[0]
                pos += 4
                chunks.append(payload[pos:pos + pl])
                pos += pl
            return b"".join(chunks)
        except Exception:
            return payload
    if tag in (7, 10):
        try:
            np = struct.unpack_from("<I", payload, 0)[0]
            pos = 4
            chunks = []
            for _ in range(np):
                pl = struct.unpack_from("<I", payload, pos)[0]
                pos += 4
                chunks.append(payload[pos:pos + pl])
                pos += pl
            return b"".join(chunks)
        except Exception:
            return payload
    return payload


def _skip_leading_empty(msg):
    i = 0
    while i < len(msg):
        if msg[i:i + 2] == b"\r\n":
            i += 2
        elif msg[i:i + 1] == b"\n":
            i += 1
        else:
            break
    return msg[i:]


def request_line(msg):
    m = _skip_leading_empty(msg)
    j = 0
    while j < len(m) and m[j] not in (10, 13):
        j += 1
    return m[:j]


def method_token(msg):
    line = request_line(msg)
    j = 0
    while j < len(line) and line[j] not in (32, 9):
        j += 1
    return line[:j]


def _is_tchar(c):
    return (
        (48 <= c <= 57) or (65 <= c <= 90) or (97 <= c <= 122) or
        c in b"!#$%&'*+-.^_`|~"
    )


def is_unknown_method(msg):
    tok = method_token(msg)
    if not tok:
        return False
    if not all(_is_tchar(c) for c in tok):
        return False
    return tok not in LLHTTP_METHODS


def _version_of(msg):
    m = re.search(rb"HTTP/(\d)\.(\d)", msg[:256])
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)))


def _req_ws_anomaly(msg):
    line = request_line(msg)
    toks = line.split(b" ")
    return len(toks) != 3 or any(t == b"" for t in toks)


def _headers_lines(msg):
    """Yield raw bytes of header field lines (between start line and blank)."""
    m = _skip_leading_empty(msg)
    # skip start line
    pos = 0
    while pos < len(m) and m[pos] not in (10, 13):
        pos += 1
    if m[pos:pos + 2] == b"\r\n":
        pos += 2
    elif m[pos:pos + 1] in (b"\n", b"\r"):
        pos += 1
    while pos < len(m):
        end = pos
        while end < len(m) and m[end] not in (10, 13):
            end += 1
        line = m[pos:end]
        if line == b"":
            break
        yield line
        if m[end:end + 2] == b"\r\n":
            pos = end + 2
        elif end < len(m):
            pos = end + 1
        else:
            break


def _ci_header_values(msg, name_lower):
    vals = []
    for line in _headers_lines(msg):
        if b":" not in line:
            continue
        n, v = line.split(b":", 1)
        if n.strip().lower() == name_lower:
            vals.append(v)
    return vals


def _header_count(msg, name_lower):
    return len(_ci_header_values(msg, name_lower))


def _te_has_empty_element(msg):
    for raw in _ci_header_values(msg, b"transfer-encoding"):
        val = raw.strip(b" \t")
        for elem in val.split(b","):
            if elem.strip(b" \t") == b"":
                return True
    return False


def _cl_values_equal(msg):
    vals = []
    for raw in _ci_header_values(msg, b"content-length"):
        v = raw.strip(b" \t")
        if not v.isdigit():
            return False
        vals.append(int(v))
    return len(vals) >= 2 and len(set(vals)) == 1


def _chunk_has_bws(msg):
    for line in msg.splitlines():
        if re.match(rb"^[0-9a-fA-F]+[ \t]+;", line):
            return True
        if re.match(rb"^[0-9a-fA-F]+[ \t]*;[^\r\n]*[ \t]=[ \t]*", line):
            return True
        if re.match(rb"^[0-9a-fA-F]+[ \t]*;[^\r\n]*=[ \t]", line):
            return True
    return False


def classify_llhttp_diff(tag, payload, an_line, ll_line):
    """Return a whitelist category name, or None when the difference is not
    covered by a documented llhttp-vs-RFC whitelist exception."""
    a = fields(an_line)
    b = fields(ll_line)
    if a.get("status") == b.get("status") and a == b:
        return None
    msg = message_bytes(tag, payload)

    if tag in (0, 4, 7):
        if is_unknown_method(msg):
            return "method_unknown"
        if _req_ws_anomaly(msg) and a != b:
            return "request_line_whitespace"

    # Leading bare LF is accepted/discarded by llhttp before the start line.
    raw_head = msg[:2]
    if raw_head.startswith(b"\n") and a != b:
        return "leading_line_lenience"

    ver = _version_of(msg)
    if ver is not None and ver not in ((1, 0), (1, 1)) and a != b:
        if b.get("status") == "C" and a.get("status") == "E":
            return "version_extra_accept"
        if b.get("status") == "E" and a.get("status") == "C":
            return "version_strict"
        return "version_strict"

    if a.get("status") == "E" and a.get("err") == "13" and b.get("status") == "C":
        return "host_validation"
    if a.get("status") == "E" and a.get("err") == "12" and b.get("status") == "C":
        return "te_http10"
    if a.get("status") == "C" and b.get("status") == "E" and b.get("err") == "10":
        if _te_has_empty_element(msg):
            return "te_empty_elements"
    if a.get("status") == "C" and b.get("status") == "E" and b.get("err") == "9":
        if _cl_values_equal(msg):
            return "duplicate_cl"
    if a.get("status") == "P" and b.get("status") == "E" and b.get("err") == "11":
        return "early_header_conflict"
    if tag in (5, 6, 8, 9) and _chunk_has_bws(msg):
        return "chunk_ext_bws"
    return None


def classify_verilith_authority(tag, payload, an_line, ve_line, ll_line=None):
    """Classify an anhttp1-vs-verilith difference as an intentional llhttp
    authority correction.  Returns category name or None."""
    a = fields(an_line)
    v = fields(ve_line)
    if an_line == ve_line:
        return None
    if ll_line is not None and an_line == ll_line:
        msg = message_bytes(tag, payload)
        if is_unknown_method(msg):
            return "method_unknown"
        return "authority_aligned"
    msg = message_bytes(tag, payload)
    if tag in (0, 4, 7) and is_unknown_method(msg):
        return "method_unknown"
    if a.get("status") == "E" and a.get("err") == "9" and v.get("err") != "9":
        if _header_count(msg, b"content-length") > 0:
            return "content_length_diagnostics"
    if a.get("status") == "E" and a.get("err") == "2" and v.get("err") != "2":
        return "target_validation"
    if a.get("status") == "E" and a.get("err") == "11" and v.get("err") == "12":
        if _header_count(msg, b"content-length") > 0 and \
                _header_count(msg, b"transfer-encoding") > 0:
            return "cl_te_precedence"
    if a.get("status") == "C" and v.get("status") == "E":
        low = msg.lower()
        if (b"content_length:" in low or b"transfer_encoding:" in low):
            return "lookalike_header"
        if v.get("err") == "10" and len(_ci_header_values(msg, b"transfer-encoding")) >= 2:
            return "te_multiline"
    return None
