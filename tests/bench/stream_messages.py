"""Full-message streaming benchmark message set.

Bundle format (little endian):
  u32 count
  per entry:
    u32 tag            (0 request, 1 response)
    u32 lenient_mask   (llhttp LENIENT_* bitmask)
    u32 chunk_size     (0 = one feed/execute call, otherwise slice size)
    u32 payload_len
    payload bytes

The original head-only messages.bin set is kept unchanged for the five-column
head benchmark; this bundle extends the same messages with full-message,
body, chunked, pipelined, upgrade, large-stream, lenient and early-error
workloads.
"""
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import messages as base  # noqa: E402

# response_reason: the existing response head plus its declared body length.
RESP_BODY_LEN = 34567
RESP_BODY = bytes(((i * 11 + 7) & 0xFF) for i in range(RESP_BODY_LEN))
RESPONSE_FULL = base.RESPONSE + RESP_BODY

PIPELINED_10 = b"".join(
    b"GET /p/%d HTTP/1.1\r\nHost: pipelined.example.com\r\nX-Req: %d\r\n\r\n" % (i, i)
    for i in range(10)
)

UPGRADE_WS = (
    b"GET /ws HTTP/1.1\r\nHost: ws.example.com\r\n"
    b"Connection: Upgrade\r\nUpgrade: websocket\r\n"
    b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
    b"Sec-WebSocket-Version: 13\r\n\r\n" + b"\x81\x05hello"
)

BODY_1M_LEN = 1 << 20
BODY_1M = bytes(((i * 131 + 17) & 0xFF) for i in range(BODY_1M_LEN))
BODY_1M_REQ = (
    b"POST /stream1m HTTP/1.1\r\nHost: big.example.com\r\n"
    b"Content-Type: application/octet-stream\r\n"
    b"Content-Length: " + str(BODY_1M_LEN).encode() + b"\r\n\r\n" + BODY_1M
)

LENIENT_REQ = (
    b"POST /lenient HTTP/1.1\r\nHost: a\r\n"
    b"Transfer-Encoding : chunked\r\n"
    b"X-Fold: a\r\n b\r\n\r\n"
    b"5 ;a=b\nhello\r\n0\n\n"
)
LENIENT_MASK = 0x1 | 0x40 | 0x100 | 0x200  # headers|opt_lf_after_cr|opt_cr_before_lf|spaces

ERROR_EARLY = b"GET / HTTP/1.1\r\nBad Header: x\r\n\r\n"

CHUNKED_RESP = (
    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
    b"Content-Type: text/plain\r\n\r\n" + base.CHUNKED_BODY
)

# (name, tag, lenient_mask, chunk_size, payload)
STREAM_MESSAGES = [
    ("minimal_get", 0, 0, 0, base.MINIMAL_GET),
    ("browser_req", 0, 0, 0, base.BROWSER_REQ),
    ("big_100_headers", 0, 0, 0, base.BIG_REQ),
    ("post_cl", 0, 0, 0, base.POST_CL),
    ("post_chunked", 0, 0, 0, base.CHUNKED_REQ),
    ("chunked_decode_4k", 1, 0, 0, CHUNKED_RESP),
    ("response_reason", 1, 0, 0, RESPONSE_FULL),
    ("pipelined_10", 0, 0, 0, PIPELINED_10),
    ("upgrade_ws", 0, 0, 0, UPGRADE_WS),
    ("body_1m_stream", 0, 0, 4096, BODY_1M_REQ),
    ("lenient_flags", 0, LENIENT_MASK, 0, LENIENT_REQ),
    ("error_early", 0, 0, 0, ERROR_EARLY),
]

STREAM_NAMES = [m[0] for m in STREAM_MESSAGES]


def write_bundle(path):
    data = bytearray(struct.pack("<I", len(STREAM_MESSAGES)))
    for _name, tag, mask, chunk, payload in STREAM_MESSAGES:
        data += struct.pack("<IIII", tag, mask, chunk, len(payload))
        data += payload
    with open(path, "wb") as f:
        f.write(data)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "stream_messages.bin"
    write_bundle(out)
    for name, tag, mask, chunk, payload in STREAM_MESSAGES:
        print("%-18s tag=%d mask=0x%x chunk=%d bytes=%d sha256=%s" % (
            name, tag, mask, chunk, len(payload),
            hashlib.sha256(payload).hexdigest()[:16]))
