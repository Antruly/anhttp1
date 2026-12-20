"""Benchmark message set shared by bench_pico.c, bench_verilith.rs, bench_anhttp1.anl.

Bundle format (little endian):
  u32 count
  for each entry:
    u8 kind           (0 request, 1 response, 2 chunked body)
    u32 payload_len
    payload bytes
The order is fixed and matches BENCH_NAMES below.
"""
import struct

MINIMAL_GET = b"GET / HTTP/1.1\r\nHost: example.com\r\n\r\n"

BROWSER_REQ = (
    b"GET /search?q=formal+verification+http+parser&source=hp&ei=AbCdEfGhIjKlMnOp&iflsig=AL9hbdgAAAAAZ HTTP/1.1\r\n"
    b"Host: www.example.com\r\n"
    b"Connection: keep-alive\r\n"
    b"sec-ch-ua: \"Chromium\";v=\"130\", \"Google Chrome\";v=\"130\", \"Not?A_Brand\";v=\"99\"\r\n"
    b"sec-ch-ua-mobile: ?0\r\n"
    b"sec-ch-ua-platform: \"macOS\"\r\n"
    b"Upgrade-Insecure-Requests: 1\r\n"
    b"User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36\r\n"
    b"Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7\r\n"
    b"Sec-Fetch-Site: same-origin\r\n"
    b"Sec-Fetch-Mode: navigate\r\n"
    b"Sec-Fetch-User: ?1\r\n"
    b"Sec-Fetch-Dest: document\r\n"
    b"Referer: https://www.example.com/\r\n"
    b"Accept-Encoding: gzip, deflate, br, zstd\r\n"
    b"Accept-Language: en-US,en;q=0.9,fr;q=0.8\r\n"
    b"Cookie: AEC=AVYB7cqVxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; NID=518=Zxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; SID=g.a000xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; __Secure-1PSID=g.a000yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy; 1P_JAR=2026-10-26-03\r\n"
    b"\r\n"
)

def _big_request(n=99):
    out = [b"GET /big?x=1 HTTP/1.1\r\nHost: big.example.com\r\n"]
    for i in range(n):
        out.append(b"X-Header-%03d: value-%03d-%s\r\n" % (i, i, b"abcdefghij" * 5))
    out.append(b"\r\n")
    return b"".join(out)

BIG_REQ = _big_request(99)

POST_CL_BODY = bytes((i * 7 + 3) & 0xFF for i in range(1024))
POST_CL = (
    b"POST /upload HTTP/1.1\r\nHost: upload.example.com\r\n"
    b"User-Agent: anhttp1-bench/1.0\r\nContent-Type: application/octet-stream\r\n"
    b"Content-Length: " + str(len(POST_CL_BODY)).encode() + b"\r\n"
    b"Accept: */*\r\nConnection: keep-alive\r\n\r\n" + POST_CL_BODY
)

def _chunked_body(total=4096, chunk=256):
    out = []
    left = total
    i = 0
    while left > 0:
        n = min(chunk, left)
        data = bytes((i * 13 + j * 5) & 0xFF for j in range(n))
        out.append(b"%x\r\n" % n + data + b"\r\n")
        left -= n
        i += 1
    out.append(b"0\r\nX-Trailer: one\r\n\r\n")
    return b"".join(out)

CHUNKED_BODY = _chunked_body()
CHUNKED_REQ = (
    b"POST /chunked HTTP/1.1\r\nHost: chunked.example.com\r\n"
    b"Transfer-Encoding: chunked\r\nUser-Agent: anhttp1-bench/1.0\r\n"
    b"Content-Type: text/plain\r\nAccept: */*\r\nConnection: keep-alive\r\n\r\n" + CHUNKED_BODY
)

RESPONSE = (
    b"HTTP/1.1 200 OK\r\n"
    b"Date: Mon, 26 Oct 2026 03:38:48 GMT\r\n"
    b"Content-Type: text/html; charset=utf-8\r\n"
    b"Content-Length: 34567\r\n"
    b"Connection: keep-alive\r\n"
    b"Cache-Control: private, max-age=0\r\n"
    b"Expires: -1\r\n"
    b"Server: nginx/1.27.2\r\n"
    b"Strict-Transport-Security: max-age=31536000; includeSubDomains\r\n"
    b"X-Content-Type-Options: nosniff\r\n"
    b"X-Frame-Options: SAMEORIGIN\r\n"
    b"Vary: Accept-Encoding\r\n"
    b"Set-Cookie: session=abcdef0123456789; Path=/; Secure; HttpOnly; SameSite=Lax\r\n"
    b"\r\n"
)

MESSAGES = [
    ("minimal_get", 0, MINIMAL_GET),
    ("browser_req", 0, BROWSER_REQ),
    ("big_100_headers", 0, BIG_REQ),
    ("post_cl", 0, POST_CL),
    ("chunked_req", 0, CHUNKED_REQ),
    ("response_reason", 1, RESPONSE),
]

CHUNKED_DECODE = ("chunked_decode_4k", 2, CHUNKED_BODY)

BENCH_NAMES = [m[0] for m in MESSAGES]
CHUNKED_NAME = CHUNKED_DECODE[0]

def write_bundle(path, include_chunked=True):
    items = list(MESSAGES)
    if include_chunked:
        items.append(CHUNKED_DECODE)
    data = bytearray(struct.pack("<I", len(items)))
    for _, kind, payload in items:
        data += struct.pack("<BI", kind, len(payload))
        data += payload
    with open(path, "wb") as f:
        f.write(data)

if __name__ == "__main__":
    import sys
    write_bundle(sys.argv[1] if len(sys.argv) > 1 else "messages.bin")
