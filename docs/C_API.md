# anhttp1 C ABI

anhttp1 ships a C ABI shared library (`build/libanhttp1.so`) for C, C++,
Python and other runtimes that need strict RFC 9112 request/response head
parsing and chunked decoding without embedding the AnLang toolchain. The
implementation lives in [`src/capi.anl`](../src/capi.anl)
(`(module anhttp1.capi)`) and exports plain C symbols with the `anhttp1_`
prefix. Public declarations are in [`include/anhttp1.h`](../include/anhttp1.h).

Scope: Linux ELF x86-64 (System V ABI), 64-bit `size_t` / `uint64_t`. The
parser semantics are the same as `parse_request` / `parse_response` and
`chunked_decode` in the AnLang API; this layer adds opaque handles, input
ownership and caller-buffer copying.

## Build and link

```sh
make lib          # builds build/libanhttp1.so with anlangc build --shared
make capi-smoke   # runs the ctypes test (tests/capi_smoke.py)
make capi-test    # capi-smoke + C11 smoke test (tests/capi_c_smoke.c)
make bench-capi   # optional C ABI microbenchmark vs llhttp
```

With a custom toolchain:

```sh
make lib ANLANGC=/path/to/anlangc ANLANG_STD=/path/to/std
make capi-test CC=clang
```

`make lib` runs `anlangc build --cpu $(CPU) --shared src/capi.anl -o
build/libanhttp1.so`. `CPU` defaults to `native` (matching `make build`); pass
`make lib CPU=baseline` for a portable baseline compile. `ldd
build/libanhttp1.so` depends only on `libc.so.6` (the AnLang runtime is linked
statically). Link from C:

```sh
cc -std=c11 -Iinclude app.c -Lbuild -lanhttp1 -Wl,-rpath,'$ORIGIN' -o app
```

From Python use `ctypes.CDLL("build/libanhttp1.so")`; from C++ include
`anhttp1.h` (it has `extern "C"` guards). All 56 exported symbols have the
`anhttp1_` prefix:

```text
anhttp1_parse_request, anhttp1_parse_response
anhttp1_result_free
anhttp1_result_status, anhttp1_result_err
anhttp1_result_method_off/len, target_off/len, reason_off/len
anhttp1_result_minor_version, http_status, head_len, body_off
anhttp1_result_body_kind, body_len, header_count
anhttp1_result_method, target, reason
anhttp1_result_header_name, header_value
anhttp1_error_name
anhttp1_parser_new, anhttp1_parser_free, anhttp1_parser_reset
anhttp1_parser_parse_request, anhttp1_parser_parse_response
anhttp1_parser_info, anhttp1_parser_parse_request_info
anhttp1_parser_parse_response_info
anhttp1_parser_status, anhttp1_parser_err
anhttp1_parser_method_off/len, target_off/len, reason_off/len
anhttp1_parser_minor_version, http_status, head_len, body_off
anhttp1_parser_body_kind, body_len, header_count
anhttp1_parser_method, target, reason
anhttp1_parser_header_name, header_value
anhttp1_chunked_decode, anhttp1_chunked_new, anhttp1_chunked_feed
anhttp1_chunked_free
```

## Handles, ownership and lifetimes

`anhttp1_result` and `anhttp1_chunked_decoder` are opaque `int64_t` handles
holding native AnLang handles (64-bit pointers; never truncate them to 32
bits). They are single-threaded objects and must not be used concurrently from
multiple threads.

- `anhttp1_parse_request()` / `anhttp1_parse_response()` copy the input bytes
  into a private `bytes` buffer, allocate a private header span table and
  result carrier, and return a result handle `> 0`. They return `0` only for
  invalid arguments (`data == NULL` with `len > 0`, `len > 1 << 48`) or
  allocation failure.
- A parse rejection is a normal result handle: `anhttp1_result_status(h) ==
  ANHTTP1_STATUS_ERROR` and `anhttp1_result_err(h)` is one of the
  `ANHTTP1_PARSE_ERR_*` codes. This lets a streaming caller distinguish
  partial (`status == 0`), complete (`status == 1`) and error (`status == 2`)
  without a NULL return.
- `anhttp1_result_free(result)` releases the input copy, the header span
  table and the carrier. `result <= 0` is a no-op. Using a handle after free
  or freeing it twice is undefined behavior.
- Input buffers passed to parse/chunked calls are never retained after the
  call returns; the caller may immediately reuse or free them. All string and
  header outputs are copied into caller-provided buffers; the library never
  returns pointers into AnLang-owned storage except for opaque handles.
- `anhttp1_chunked_new()` returns a decoder handle (`> 0`) or `0` on
  allocation failure. Release it with `anhttp1_chunked_free(decoder)`;
  `decoder <= 0` is a no-op.
- Arbitrary positive integer handles are not validated; passing a non-handle
  or a freed handle is undefined behavior.

The one-shot `anhttp1_parse_request` / `anhttp1_parse_response` path copies
the entire input and allocates a header span vector and a result carrier on
every call; `anhttp1_result_free` releases them. It remains available for
compatibility and callers that need independently owned results.

The reusable `anhttp1_parser` context avoids the per-call allocations: it
owns one private input byte buffer and one header span table. Each parse copies
the bytes needed for the head into that buffer and overwrites the stored result
in place. Because the parser is head-only, inputs larger than 4 KiB start with
a 512-byte prefix copy; if that prefix already contains a complete validated
head, trailing body bytes are not copied. If the head is not complete (or the
prefix yields an error), the remaining bytes are appended and the parse is
repeated on the full input. Every result offset/header span refers to the
original input layout, and every byte they address is held in the context's
private copy. The caller's buffer is never retained and can be reused or freed
immediately after the call returns.

The AnLang toolchain snapshot has no raw-string borrow/view primitive, so a
source-buffer zero-copy C ABI cannot be built safely; the reusable context's
head copy is the zero-allocation-per-parse replacement. Steady-state parses
perform no heap allocations (verified by a 50,000-iteration RSS check in
`tests/capi_smoke.py`); the context starts with a 4 KiB input buffer and a
128-entry header span table and grows them once if a larger message needs it.
A context costs roughly 5 KiB plus any growth.

## Reusable parser context

```c
typedef int64_t anhttp1_parser;

anhttp1_parser anhttp1_parser_new(void);
void anhttp1_parser_free(anhttp1_parser parser);
void anhttp1_parser_reset(anhttp1_parser parser);

int64_t anhttp1_parser_parse_request(anhttp1_parser parser,
                                     const uint8_t *data, size_t len,
                                     uint64_t max_headers);
int64_t anhttp1_parser_parse_response(anhttp1_parser parser,
                                      const uint8_t *data, size_t len,
                                      uint64_t max_headers,
                                      bool head_request, bool connect_request);

typedef struct anhttp1_result_info {
    int64_t status;
    int64_t err;
    uint64_t method_off;
    uint64_t method_len;
    uint64_t target_off;
    uint64_t target_len;
    uint64_t reason_off;
    uint64_t reason_len;
    uint64_t minor_version;
    uint64_t http_status;
    uint64_t head_len;
    uint64_t body_kind;
    uint64_t body_len;
    uint64_t header_count;
    uint64_t body_off;
} anhttp1_result_info;

int64_t anhttp1_parser_info(anhttp1_parser parser, anhttp1_result_info *out);
int64_t anhttp1_parser_parse_request_info(anhttp1_parser parser,
                                          const uint8_t *data, size_t len,
                                          uint64_t max_headers,
                                          anhttp1_result_info *out);
int64_t anhttp1_parser_parse_response_info(anhttp1_parser parser,
                                           const uint8_t *data, size_t len,
                                           uint64_t max_headers,
                                           bool head_request, bool connect_request,
                                           anhttp1_result_info *out);
```

`anhttp1_parser_new()` returns a parser handle (`> 0`) or `0` on allocation
failure. `anhttp1_parser_free()` releases the context and its private buffers
(`parser <= 0` is a no-op). `anhttp1_parser_reset()` discards the stored result
(status becomes PARTIAL and all fields become 0) while keeping the allocated
input buffer and header table, so the next parse allocates nothing.

`anhttp1_parser_parse_request()` / `_parse_response()` return `ANHTTP1_OK`
(0) whenever the head parse completed — the stored result may still be
`ANHTTP1_STATUS_PARTIAL` or `ANHTTP1_STATUS_ERROR`; inspect the accessors.
They return `ANHTTP1_ERR_INVALID_ARGUMENT` (-1) for a non-positive parser
handle, `data == NULL` with `len > 0`, `len > 1 << 48`, or a corrupted
context magic, and `ANHTTP1_ERR_NO_MEMORY` (-2) if the private input buffer
cannot grow. On a negative return the stored result is cleared. `data == NULL`
with `len == 0` is valid and yields PARTIAL.

The stored result and its offsets/header spans remain valid until the next
parse, `anhttp1_parser_reset()` or `anhttp1_parser_free()` on that context.
Because the parser copies the head bytes, the caller's input buffer may be
mutated or freed immediately after the call; offsets remain relative to
offset 0 of the buffer passed to parse.

`anhttp1_parser_info()` copies the scalar result fields into `*out` in one
call; `anhttp1_parser_parse_request_info()` / `_parse_response_info()` combine
the parse and snapshot copy. They return the same codes as the parse functions
and leave `*out` untouched on a negative return. `out` must be non-NULL. The
result-info struct is layout-compatible with the fields listed below and
contains the same values as the individual scalar accessors (including derived
`body_off`).

Scalar and copy accessors for the context mirror the result accessors:

```c
int64_t anhttp1_parser_status(anhttp1_parser parser);
int64_t anhttp1_parser_err(anhttp1_parser parser);
uint64_t anhttp1_parser_method_off(anhttp1_parser parser);
/* ... method_len, target_off/len, reason_off/len, minor_version,
 * http_status, head_len, body_off, body_kind, body_len, header_count ... */
int64_t anhttp1_parser_method(anhttp1_parser parser, uint8_t *out,
                              size_t cap, size_t *out_len);
int64_t anhttp1_parser_target(anhttp1_parser parser, uint8_t *out,
                              size_t cap, size_t *out_len);
int64_t anhttp1_parser_reason(anhttp1_parser parser, uint8_t *out,
                              size_t cap, size_t *out_len);
int64_t anhttp1_parser_header_name(anhttp1_parser parser, size_t idx,
                                   uint8_t *out, size_t cap, size_t *out_len);
int64_t anhttp1_parser_header_value(anhttp1_parser parser, size_t idx,
                                    uint8_t *out, size_t cap, size_t *out_len);
```

Invalid handles (`<= 0`) return `-1` for signed status/err and `0` for
unsigned accessors; copy accessors return `ANHTTP1_ERR_INVALID_ARGUMENT` (or
`ANHTTP1_ERR_NO_HEADER` when `idx >= header_count`, including after reset or a
PARTIAL/ERROR result). Copy accessors follow the same two-phase caller-buffer
contract as the one-shot copy accessors below (size query, `BUFFER_TOO_SMALL`,
optional trailing NUL, header OWS trimming, wire order).

Threading: a parser context is a single-threaded object like the result and
decoder handles. Do not share one context across threads; the AnLang runtime's
allocation state still requires external synchronization or per-thread runtime
isolation as described under “Threading and runtime isolation.”

## Status, error and framing constants

`ANHTTP1_STATUS_*` matches `parse_result.status`:

| Value | Constant | Meaning |
| ---: | --- | --- |
| 0 | `ANHTTP1_STATUS_PARTIAL` | head incomplete; all fields/offsets are 0 |
| 1 | `ANHTTP1_STATUS_COMPLETE` | head parsed; fields and header spans are valid |
| 2 | `ANHTTP1_STATUS_ERROR` | parse rejected; `err` is set, fields/offsets are 0 |

`ANHTTP1_PARSE_ERR_*` matches `parse_result.err` (0–14):

| Code | Constant | Meaning |
| ---: | --- | --- |
| 0 | `ANHTTP1_PARSE_ERR_NONE` | no error |
| 1 | `ANHTTP1_PARSE_ERR_METHOD` | invalid method |
| 2 | `ANHTTP1_PARSE_ERR_TARGET` | invalid request target |
| 3 | `ANHTTP1_PARSE_ERR_VERSION` | invalid HTTP version |
| 4 | `ANHTTP1_PARSE_ERR_STATUS` | invalid status line |
| 5 | `ANHTTP1_PARSE_ERR_NEWLINE` | bare LF/CR or line not ended by CRLF |
| 6 | `ANHTTP1_PARSE_ERR_HEADER_NAME` | invalid field name / whitespace before colon / obs-fold |
| 7 | `ANHTTP1_PARSE_ERR_HEADER_VALUE` | invalid field value byte |
| 8 | `ANHTTP1_PARSE_ERR_TOO_MANY_HEADERS` | header count exceeds `max_headers` |
| 9 | `ANHTTP1_PARSE_ERR_CONTENT_LENGTH` | invalid or conflicting Content-Length |
| 10 | `ANHTTP1_PARSE_ERR_TRANSFER_ENCODING` | invalid Transfer-Encoding |
| 11 | `ANHTTP1_PARSE_ERR_CONTENT_LENGTH_AND_TRANSFER_ENCODING` | CL and TE both present |
| 12 | `ANHTTP1_PARSE_ERR_TRANSFER_ENCODING_HTTP10` | TE in HTTP/1.0 |
| 13 | `ANHTTP1_PARSE_ERR_HOST` | missing or repeated Host |
| 14 | `ANHTTP1_PARSE_ERR_CHUNKED` | malformed chunked body (decoder result) |

`ANHTTP1_BODY_*` matches `parse_result.body_kind`:

| Value | Constant | Meaning |
| ---: | --- | --- |
| 0 | `ANHTTP1_BODY_EMPTY` | no message body (also HEAD / 1xx / 204 / 304 / CONNECT 2xx) |
| 1 | `ANHTTP1_BODY_LENGTH` | body length is `body_len` (Content-Length) |
| 2 | `ANHTTP1_BODY_CHUNKED` | chunked body (`body_len` is 0; decode separately) |
| 3 | `ANHTTP1_BODY_CLOSE` | close-delimited body (read until EOF) |

Return codes for copy/accessor/chunked functions:

| Value | Constant | Meaning |
| ---: | --- | --- |
| 0 | `ANHTTP1_OK` | success (chunked: complete) |
| 1 | `ANHTTP1_MORE` | chunked input incomplete |
| -1 | `ANHTTP1_ERR_INVALID_ARGUMENT` | bad handle or argument |
| -2 | `ANHTTP1_ERR_NO_MEMORY` | allocation failure |
| -3 | `ANHTTP1_ERR_BUFFER_TOO_SMALL` | `cap` too small; `*out_len` has required size |
| -4 | `ANHTTP1_ERR_CHUNKED` | invalid chunked body |
| -5 | `ANHTTP1_ERR_NO_HEADER` | header index out of range |

## Parsing entry points

```c
int64_t anhttp1_parse_request(const uint8_t *data, size_t len,
                              uint64_t max_headers);
int64_t anhttp1_parse_response(const uint8_t *data, size_t len,
                               uint64_t max_headers, bool head_request,
                               bool connect_request);
```

Both parse a complete buffer from offset 0. `max_headers` is explicit and is
passed directly to `parse_request_with` / `parse_response_with`; 0 is valid
(any field line then yields error 8). For `anhttp1_parse_response`,
`head_request` selects HEAD response framing (no message body) and
`connect_request` selects the CONNECT 2xx tunnel rule (no message body).

### What "complete" and "partial" mean

The existing parser is a **message-head parser**. Its `status` describes the
head (request/status line, all field lines and the terminating empty line),
not the whole HTTP message:

- If the head is incomplete, the result is PARTIAL (status 0, err 0, all
  offsets/lengths/header_count 0).
- Once the head is complete, the result is COMPLETE even if:
  - no body bytes are present;
  - only part of a Content-Length body is present;
  - a chunked body is absent, incomplete or malformed.
- `head_len` is the absolute byte offset just past the head's terminating
  `CRLF CRLF` (including any leading empty CRLF lines skipped by the request
  parser).
- `body_off` is derived from `head_len`: it equals `head_len` when status is
  COMPLETE and is 0 for PARTIAL/ERROR. There is no separate consumed/total
  field in `parse_result`; the C ABI does not invent one.
- `body_kind` / `body_len` report framing only. For `ANHTTP1_BODY_LENGTH`,
  `body_len` is the declared Content-Length value (0 allowed); the parser
  does not check that `len - head_len >= body_len`. For
  `ANHTTP1_BODY_CHUNKED`, `body_len` is 0 and the chunked body is not
  validated or decoded by the parse functions. For `ANHTTP1_BODY_CLOSE`,
  `body_len` is 0.
- On COMPLETE, `method_off/len` (requests), `target_off/len` (requests),
  `reason_off/len` (responses), `header_count` and the header span table are
  valid. Offsets are relative to the copied input buffer (offset 0 is `data`).
- On ERROR/PARTIAL, all scalar fields except `status`/`err` are 0 and header
  accessors return `ANHTTP1_ERR_NO_HEADER`.

## Result accessors and buffer semantics

Scalar accessors return the stored field. `anhttp1_result_status()` and
`anhttp1_result_err()` return `-1` for an invalid handle (`<= 0`); other
unsigned accessors return 0. `anhttp1_result_body_off()` returns `head_len`
for COMPLETE results and 0 otherwise.

Copy accessors:

```c
int64_t anhttp1_result_method(int64_t result, uint8_t *out, size_t cap,
                              size_t *out_len);
int64_t anhttp1_result_target(int64_t result, uint8_t *out, size_t cap,
                              size_t *out_len);
int64_t anhttp1_result_reason(int64_t result, uint8_t *out, size_t cap,
                              size_t *out_len);
int64_t anhttp1_result_header_name(int64_t result, size_t idx,
                                   uint8_t *out, size_t cap, size_t *out_len);
int64_t anhttp1_result_header_value(int64_t result, size_t idx,
                                    uint8_t *out, size_t cap, size_t *out_len);
int64_t anhttp1_error_name(int64_t code, uint8_t *out, size_t cap,
                           size_t *out_len);
```

Header name/value bytes are derived from the validated field line exactly as
`model.header_name` / `model.header_value` do: name is the bytes before the
colon, value has surrounding OWS (SP/HTAB) trimmed. Headers are returned in
wire order; duplicate ordinary headers are preserved. Parse error strings come
from `model.error_message` (`"invalid method"`, `"missing or repeated Host"`,
`"unknown error"`, etc.).

All copy accessors and error name use the same two-phase caller-buffer
contract as the anjson C ABI:

1. `out_len` must be non-NULL; it receives the byte length excluding any NUL.
2. `out == NULL && cap == 0` is a size query. If the value is non-empty,
   returns `ANHTTP1_ERR_BUFFER_TOO_SMALL` with `*out_len = required`; if the
   value is empty, returns `ANHTTP1_OK` with `*out_len = 0`.
3. `out == NULL && cap > 0` returns `ANHTTP1_ERR_INVALID_ARGUMENT`.
4. `cap < len` returns `ANHTTP1_ERR_BUFFER_TOO_SMALL`, sets `*out_len = len`
   and leaves `out` untouched.
5. `cap >= len` writes `len` bytes. If `cap >= len + 1`, a trailing NUL is
   also written at `out[len]`. NUL is never included in `*out_len`.
6. Bytes may contain embedded NUL (though strict header validation rejects
   NUL in field values); always use `*out_len`.
7. For `anhttp1_result_header_name` / `_header_value`, an index
   `>= header_count` returns `ANHTTP1_ERR_NO_HEADER` with `*out_len = 0`.

## Chunked decoding

### One-shot

```c
int64_t anhttp1_chunked_decode(const uint8_t *data, size_t len,
                               uint8_t *out, size_t cap,
                               size_t *out_len, size_t *rest_out);
```

Decodes `data[0..len)` with fresh `chunked_new()` semantics (trailers are
validated and consumed). It copies the input internally and uses the existing
`chunked_decode` state machine.

- Returns `ANHTTP1_OK` when a complete chunked body was decoded;
  `ANHTTP1_MORE` when input ends inside the body; `ANHTTP1_ERR_CHUNKED` for
  malformed chunked input (output length 0, rest 0).
- On `OK`/`MORE`, `*out_len` is the decoded byte count (for `MORE`, a prefix of
  complete chunks) and `*rest_out` (when non-NULL) is the number of unconsumed
  trailing input bytes at `data + len - *rest_out` (0 for `MORE`).
- Output buffer semantics match the copy accessors above (size query,
  `BUFFER_TOO_SMALL`, optional trailing NUL when `cap >= out_len + 1`).
  For a size query with a non-empty result, the return is
  `ANHTTP1_ERR_BUFFER_TOO_SMALL` with `*out_len`/`*rest_out` set; if the
  result is empty, the return is `OK`/`MORE` with `*out_len = 0`.
- A split chunked body should use the incremental decoder, not repeated
  one-shot calls: the one-shot API decodes complete chunks already present in
  the prefix and discards partial chunk state.

### Incremental

```c
int64_t anhttp1_chunked_new(bool keep_trailers);
int64_t anhttp1_chunked_feed(int64_t decoder, const uint8_t *data, size_t len,
                             uint8_t *out, size_t cap,
                             size_t *out_len, size_t *rest_out);
void anhttp1_chunked_free(int64_t decoder);
```

`keep_trailers == false` matches `chunked_new()` (validates and consumes
trailers, finishes after the final empty line). `keep_trailers == true`
matches `chunked_keeping_trailers()` (stops after the terminating 0-size
chunk and leaves the trailer section in the unconsumed rest).

`anhttp1_chunked_feed` feeds one caller chunk and returns `ANHTTP1_OK` when
the body is complete, `ANHTTP1_MORE` when more input is needed, or a negative
error. Decoded bytes from this feed are copied to `out`; `*out_len` is their
length; `*rest_out` is the unconsumed trailing byte count for this feed when
the body completes. The decoder is split-invariant: feeding arbitrary split
boundaries produces the same decoded bytes and final rest count as one-shot
decoding.

State and buffer rules:

- `out == NULL && cap == 0` is a size query that **does not consume the
  input or advance decoder state**. It returns `ANHTTP1_ERR_BUFFER_TOO_SMALL`
  with the required `*out_len` (0 is allowed) so the caller can retry with a
  sufficient buffer.
- `cap < out_len` also returns `ANHTTP1_ERR_BUFFER_TOO_SMALL` without
  consuming the input; the decoder state is restored, and the same feed can
  be retried with a larger buffer.
- On `ANHTTP1_ERR_CHUNKED`, the decoder state is left unchanged, `*out_len`
  is 0 and `*rest_out` is 0; the caller should treat the connection as
  invalid.
- After completion, feeding more bytes returns `ANHTTP1_OK` with 0 decoded
  bytes and `*rest_out = len` (all fed bytes are treated as rest); callers
  should stop after the first `ANHTTP1_OK`.
- The optional trailing NUL rule applies when `cap >= out_len + 1`.

## Streaming integration notes

The current AnLang parser exposes only a head parse and a separate chunked
decoder, so a C++ adapter replacing llhttp cannot treat a COMPLETE parse
result as a complete HTTP message. A libuvcpp-style adapter should keep one
`anhttp1_parser` context per connection, call
`anhttp1_parser_parse_request_info` / `_parse_response_info` on the
accumulated head buffer to read scalar fields in one call, and iterate headers
with `anhttp1_parser_header_name` / `_header_value`; the context is reset or
reused implicitly by the next parse and freed with the connection. Important
points:

- **Accumulation:** append socket bytes to a caller buffer and call
  `anhttp1_parser_parse_request`/`_parse_response` on a per-connection
  `anhttp1_parser` context (or the one-shot API for single messages). Re-parse
  while `status == ANHTTP1_STATUS_PARTIAL`. On `ERROR`, report `err` and
  close/reject. Because the parser copies the needed head bytes into private
  storage, the C++ buffer can be reused immediately after the call returns;
  result offsets refer to offset 0 of the buffer passed to parse and remain
  comparable to the original buffer's offsets. The reusable context performs
  no per-parse allocation in steady state; use `anhttp1_parser_info` or
  `anhttp1_parser_parse_*_info` when all scalar fields are needed in one call,
  and `anhttp1_parser_reset()` between messages when discarding the result
  before reusing the context.
- **Head-only completion:** once the head is complete, `status == COMPLETE`
  and `err == 0` even if the body is still arriving. Use `head_len` as the
  head end and `body_off` as the body start (`body_off == head_len`).
- **Callbacks mapping:** after COMPLETE, copy method/target/reason and iterate
  `0..header_count-1` with `anhttp1_result_header_name` / `_value`. For a
  libuvcpp-style adapter these map to `on_method`, `on_url`, `on_status`,
  `on_header_field`/`on_header_value` and `on_headers_complete`. Method header
  parsing and framing validation happen before the caller sees the result, so
  llhttp's incremental per-byte callbacks are coarse-grained here.
- **Content-Length body:** `body_kind == ANHTTP1_BODY_LENGTH`; the message
  head is followed by `body_len` bytes. The parse API does not buffer or
  validate those bytes and reports no total consumed length. The adapter must
  wait for `head_len + body_len` bytes (or forward body bytes as they arrive
  after `head_len`) and only signal message completion when that many body
  bytes have been observed.
- **Chunked body:** `body_kind == ANHTTP1_BODY_CHUNKED`; `parse_request`
  neither validates nor decodes the chunked body. Pass `buffer[head_len..)`
  to `anhttp1_chunked_feed` (or `anhttp1_chunked_decode` once the whole body
  is buffered). The decoded bytes have the same content as llhttp's
  `on_body` for chunk payloads; trailers are validated/consumed (or left in
  rest with `keep_trailers == true`). On completion, trailing bytes after the
  chunked body are reported via `rest_out` and the next message starts at
  `input_len - rest_out` from that feed. `parse_result` does not report a
  total consumed/chunked-body end offset; the adapter derives it from the
  decoder's rest count.
- **Close-delimited body:** `body_kind == ANHTTP1_BODY_CLOSE`; the remainder
  of the connection after `head_len` is body until EOF. The parser does not
  mark EOF completion, and the adapter must emulate llhttp's
  `on_message_complete` on EOF / connection close.
- **Responses:** 1xx/204/304 and HEAD/CONNECT rules are reflected in
  `body_kind` (`EMPTY`) and `head_len`. Interim 1xx responses return COMPLETE
  with `head_len`; an adapter that expects the final response must consume
  `head_len` and parse the next response head. There is no pipelined
  multi-message result.
- **Strictness differences:** parser verdicts target verilith-http 0.1.0
  strict mode and the RFCs; documented llhttp 9.5.0 differences (unknown
  methods, Host enforcement, TE in HTTP/1.0, leading-line leniency, version
  digits, duplicate CL, empty TE elements, chunk extension BWS) are listed in
  [`docs/COMPLIANCE.md`](COMPLIANCE.md). An adapter accepting llhttp-lenient
  traffic must account for these differences.
- **No incremental parse state:** unlike llhttp's parser object, anhttp1
  reparses the accumulated head buffer on each call. `parse_request_with`'s
  `last_len` resume hint is not exposed in this C ABI; for large slow headers
  this is O(head bytes) per feed. The reusable context removes the per-call
  allocation and result-carrier cost, but still reparses the accumulated head;
  the C ABI does provide incremental chunked decoder state.
- **Zero-copy / borrow API:** the toolchain snapshot exposes no raw-string
  borrow primitive, so the C ABI does not return pointers into caller memory.
  The reusable context copies the head bytes into its own buffer and returns
  results until the next parse/reset/free; the one-shot API owns a full input
  copy until `anhttp1_result_free`.

## Threading and runtime isolation

Like the anjson C ABI, handles are independent single-threaded objects, but
the underlying AnLang runtime uses process-global allocation state without a
lock. Concurrent calls from multiple threads must be synchronized externally
with a mutex, or each thread must run an isolated runtime (for example load
the shared library into a fresh namespace with
`dlmopen(LM_ID_NEWLM, "libanhttp1.so", RTLD_NOW | RTLD_LOCAL)`, or use
separate copies of the `.so` with separate namespaces). The C ABI itself has
no mutable global state beyond the AnLang runtime; it does not guard the
runtime for you. Do not share a result or decoder handle across threads.
Runtime isolation via `dlmopen` is not exercised by the test suite; verify it
in the target process.

## Microbenchmark (not an HttpArena result)

`make bench-capi` builds `tests/bench/bench_capi.c` and
`tests/bench/bench_capi_direct.anl` and runs `tests/bench/bench_capi.py` over
the request/response entries of the shared `tests/bench/messages.bin`
(`minimal_get`, `browser_req`, `big_100_headers`, `post_cl`, `chunked_req`,
`response_reason`). The message bytes, llhttp callbacks/settings, iteration
counts and timing loop are unchanged from the earlier C ABI run; only new
anhttp1 API modes and the direct parse harness were added.

Measured operations (same message bytes, pinned to core 0):

- `anhttp1` (old): one-shot `anhttp1_parse_request`/`_response` + scalar
  accessors + free. Includes per-call input copy, header span vector and
  result carrier allocation/free.
- `anhttp1_parser` (new, accessor style): reusable `anhttp1_parser` created
  once outside the timed loop; each iteration copies the head bytes into its
  reusable buffer, parses and reads scalar fields through the parser
  accessors (no free per iteration).
- `anhttp1_parser_info` (new, result-info style): same reusable context but
  one `anhttp1_parser_parse_*_info` call fills `anhttp1_result_info` (no
  per-field accessor calls).
- `anhttp1_direct`: direct AnLang `parse_request`/`parse_response` over a
  reusable header `std.vec` and string view (no C ABI copy or result handle),
  measured by `tests/bench/bench_capi_direct.anl` with the same bundle,
  iteration counts and process-level timing as `bench_capi.c`.
- `llhttp`: `llhttp_init` + `llhttp_execute` with callbacks, stopped in
  `on_headers_complete` (`HPE_PAUSED`) so both sides parse the head only.
- `llhttp_copy`: a `memcpy` into a work buffer followed by the same llhttp
  parse, so the llhttp side also pays an input copy.

Build flags: the harness and llhttp sources are built by `make bench-capi`
with the Makefile default `cc -O3 -g` (gcc 13.3.0 on the recorded host;
`CC=clang` selects clang); `build/libanhttp1.so` is built by `make lib` with
`CPU ?= native` (`anlangc build --cpu native --shared`);
`build/bench_capi_direct` is built by `anlangc build --cpu native`. Ir is
Callgrind Ir collected with `LD_BIND_NOW=1 --collect-atstart=no
--toggle-collect=<measured helper/run_parse>` for `--iters 1 --warmup 0` after
priming the context/capacity outside the measured helper.

Final run: `PASSES=3 ROUNDS=9`, 27 samples per tool/message, `taskset -c 0`
(shared host; absolute nanoseconds vary, ratios and Ir are the stable
comparison). The median / min are ns per operation; ratios are
`llhttp / anhttp1` (larger is faster for anhttp1). `llhttp+copy` is the
llhttp column that also pays an input copy.

| message | bytes | anhttp1 old ns | anhttp1_parser ns | anhttp1_parser_info ns | anhttp1_direct ns | llhttp ns | llhttp+copy ns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| minimal_get | 37 | 127.8 / 109.3 | 41.3 / 34.5 | 39.0 / 33.5 | 15.3 / 13.1 | 109.4 / 96.0 | 110.3 / 94.4 |
| browser_req | 1245 | 321.8 / 270.0 | 232.4 / 206.0 | 235.0 / 206.9 | 171.9 / 149.3 | 1139.1 / 982.6 | 1166.8 / 1019.5 |
| big_100_headers | 7572 | 1249.5 / 1109.4 | 1390.5 / 1203.8 | 1384.1 / 1214.7 | 998.4 / 882.6 | 7939.1 / 6880.9 | 8012.3 / 7111.7 |
| post_cl | 1205 | 198.4 / 173.5 | 101.0 / 89.2 | 97.2 / 85.7 | 55.7 / 48.2 | 331.8 / 297.1 | 348.9 / 298.0 |
| chunked_req | 4404 | 245.4 / 207.2 | 102.1 / 90.6 | 100.2 / 83.7 | 54.3 / 46.3 | 317.2 / 277.5 | 378.2 / 325.3 |
| response_reason | 440 | 218.9 / 194.8 | 147.7 / 127.1 | 146.2 / 125.2 | 103.7 / 88.8 | 601.5 / 517.5 | 598.8 / 519.9 |

Speedups computed from medians:

| message | old vs llhttp | old vs llhttp+copy | new(acc) vs llhttp | new(acc) vs llhttp+copy | new(info) vs llhttp | new(info) vs llhttp+copy | direct vs llhttp | direct vs llhttp+copy |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| minimal_get | 0.86x | 0.86x | 2.65x | 2.67x | 2.81x | 2.83x | 7.15x | 7.20x |
| browser_req | 3.54x | 3.63x | 4.90x | 5.02x | 4.85x | 4.97x | 6.63x | 6.79x |
| big_100_headers | 6.35x | 6.41x | 5.71x | 5.76x | 5.74x | 5.79x | 7.95x | 8.03x |
| post_cl | 1.67x | 1.76x | 3.29x | 3.46x | 3.41x | 3.59x | 5.96x | 6.27x |
| chunked_req | 1.29x | 1.54x | 3.11x | 3.70x | 3.16x | 3.77x | 5.85x | 6.97x |
| response_reason | 2.75x | 2.74x | 4.07x | 4.06x | 4.11x | 4.10x | 5.80x | 5.77x |

Callgrind Ir per operation (one toggle-collected parse per run, `LD_BIND_NOW=1`):

| message | anhttp1 old Ir | anhttp1_parser Ir | anhttp1_parser_info Ir | anhttp1_direct Ir | llhttp Ir | llhttp+copy Ir | new(info) Ir ratio vs llhttp | direct Ir ratio vs llhttp |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| minimal_get | 1436 | 452 | 442 | 215 | 902 | 922 | 2.04x | 4.20x |
| browser_req | 2979 | 1883 | 1867 | 1280 | 11521 | 11678 | 6.17x | 9.00x |
| big_100_headers | 9039 | 11741 | 12328 | 6607 | 64060 | 64817 | 5.20x | 9.70x |
| post_cl | 2163 | 997 | 974 | 536 | 3156 | 3313 | 3.24x | 5.89x |
| chunked_req | 2478 | 858 | 842 | 520 | 3118 | 3575 | 3.70x | 6.00x |
| response_reason | 2154 | 1206 | 1163 | 822 | 5740 | 5825 | 4.94x | 6.98x |

Summary of the hard target (new C ABI and direct parse layer vs llhttp with
and without copy, median ratios): **PASS on all 6 messages** — new accessor
style 2.65x–5.71x, new result-info style 2.81x–5.74x, direct AnLang parse
5.80x–7.95x against no-copy llhttp (and 5.77x–8.03x against llhttp+copy).
Ir ratios also pass: new(info) 2.04x–6.17x, direct 4.20x–9.70x. The old
one-shot API is still allocation/ownership-bound and is slower than llhttp on
`minimal_get` (0.86x), `post_cl` (1.67x) and `chunked_req` (1.29x); it is kept
for compatibility and consumers needing independently owned result handles
should use the reusable context (or one-shot only for occasional parses).

These numbers are C-to-library microbenchmarks with a fresh call per
operation; they are not HttpArena end-to-end throughput or latency results.
The head-only pause means llhttp does not parse `post_cl` or `chunked_req`
bodies here (matching anhttp1's head-only parse entry points); the reusable
context likewise copies only the head prefix once complete, while the old
one-shot path copies the full input. Callgrind Ir includes the C ABI head
copy, result stores and accessor/free work as applicable. The numbers above are
for the default `--cpu native` library; `CPU=baseline` builds scalarize the
SIMD header classifier and are not claimed to meet the ≥2× target.

## Limitations and not verified

- Only Linux ELF x86-64 is built by `anlangc build --shared`; Windows/macOS
  support depends on the toolchain.
- Inputs are copied; the C ABI does not expose zero-copy spans into caller
  memory (the toolchain has no raw-string borrow primitive). One-shot results
  own a full input copy until `anhttp1_result_free`; the reusable context owns
  the copied head bytes until the next parse, reset or free.
- The parse API is head-only and exposes no streaming head parser state,
  total-consumed field, or body buffer API. Chunked decoding is streamable
  through the decoder handle; Content-Length/close bodies are left to the
  adapter.
- Parse functions return 0 for invalid arguments/allocation failure only;
  parse errors return a result handle with `status == ERROR`.
- Arbitrary/reused handles are not validated; calling with a corrupted or
  freed handle is undefined behavior (non-positive handles return the sentinel
  errors described above). `data`/`out` pointers must be valid for the lengths
  passed.
- The one-shot API remains allocation-bound for small messages and does not
  meet the ≥2× llhttp target by itself; the reusable parser context is the
  optimized C ABI path. The portable `CPU=baseline` library build is not
  covered by the native benchmark numbers.
- Multi-threaded runtime isolation (`dlmopen`/separate `.so` namespaces) is
  documented but not covered by the test suite. The ctypes and C smoke tests
  run single-threaded.
- Microbenchmark numbers are from one shared host run; no HttpArena or
  libuvcpp integration benchmark was performed in this change.
