# anhttp1 C ABI

anhttp1 ships a C ABI shared library (`build/libanhttp1.so`) for C, C++,
Python and other runtimes that need a full streaming HTTP/1 message parser,
strict RFC 9112 head parsing and chunked decoding without embedding the
AnLang toolchain. The implementation lives in [`src/capi.anl`](../src/capi.anl)
(`(module anhttp1.capi)`) and exports plain C symbols with the `anhttp1_`
prefix. Public declarations are in [`include/anhttp1.h`](../include/anhttp1.h).

Scope: Linux ELF x86-64 (System V ABI), 64-bit `size_t` / `uint64_t`. The
legacy head-only API keeps the `parse_request` / `parse_response` /
`chunked_decode` semantics; the streaming parser (`anhttp1_stream_*`, backed by
`src/http1.anl` / `src/hparse.anl`) implements the complete HTTP/1 message
state machine with all eleven llhttp 9.5.0 `LENIENT_*` flags, poll events,
pause/resume/finish, body/chunk/trailer decoding, Upgrade/CONNECT/WebSocket
semantics and configurable limits.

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
`anhttp1.h` (it has `extern "C"` guards). All 108 exported symbols have the
`anhttp1_` prefix. The legacy head-only family (56 symbols) is:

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

The remaining 52 symbols are the streaming `anhttp1_stream_*` family, listed
with semantics in “Full streaming parser” below.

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

## Full streaming parser

`anhttp1_stream_*` parses complete HTTP/1 messages (requests and responses)
across arbitrary feed boundaries. It handles request/status lines, HTTP/1.0
and HTTP/1.1, all llhttp method ids plus optional extension methods, header
validation, Content-Length/Transfer-Encoding conflict and duplicate rules,
chunked size lines, extensions, chunk data, trailers, keep-alive and
pipelined messages, EOF-delimited bodies (completed by `finish`), Upgrade
(101 / request Upgrade) and CONNECT 2xx/authority tunnels, WebSocket upgrade
bytes, and all eleven llhttp lenient flags. It is implemented in
`src/http1.anl` and mirrored to llhttp 9.5.0 at event level
(`tests/stream_diff.py`).

```c
typedef int64_t anhttp1_stream;

anhttp1_stream anhttp1_stream_new(uint64_t type); /* 0 both, 1 request, 2 response */
void anhttp1_stream_free(anhttp1_stream parser);
void anhttp1_stream_reset(anhttp1_stream parser);

void anhttp1_stream_set_lenient_mask(anhttp1_stream parser, uint64_t mask);
uint64_t anhttp1_stream_get_lenient_mask(anhttp1_stream parser);
/* Per-flag boolean setters: headers, chunked_length, keep_alive,
 * transfer_encoding, version, data_after_close, optional_lf_after_cr,
 * optional_crlf_after_chunk, optional_cr_before_lf,
 * spaces_after_chunk_size, header_value_relaxed. */
void anhttp1_stream_set_limits(anhttp1_stream parser, uint64_t max_headers,
                               uint64_t max_header_bytes,
                               uint64_t max_line_bytes,
                               uint64_t max_body_bytes); /* 0 = unlimited */
void anhttp1_stream_set_skip_body(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_connect_request(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_allow_extension_methods(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_method(anhttp1_stream parser, uint64_t method);

int64_t anhttp1_stream_feed(anhttp1_stream parser, const uint8_t *data,
                            size_t len, size_t *consumed);
int64_t anhttp1_stream_finish(anhttp1_stream parser);
void anhttp1_stream_pause(anhttp1_stream parser);
void anhttp1_stream_resume(anhttp1_stream parser);
void anhttp1_stream_resume_after_upgrade(anhttp1_stream parser);
```

`feed` returns a stream status: `0` OK, `1` PAUSED, `2` PAUSED_UPGRADE,
`3` PAUSED_H2_UPGRADE, `4` ERROR (negative returns are invalid arguments or
allocation failure); `*consumed` receives the bytes consumed from this feed
(when non-NULL). `finish` signals EOF: it completes close/EOF-delimited bodies
with `body_end` + `message_complete` and a `finish` event, returns `0`, or
returns `14` (`ANHTTP1_ERRNO_INVALID_EOF_STATE`) when the message is
incomplete/partial; after an existing error it appends a `finish` event and
returns `0`. `pause`/`resume` set/clear a user pause (the next feed returns
`PAUSED` and emits a `paused` event; resume emits `resumed` on the next feed).
Upgrade pauses leave unconsumed input bytes available to the caller via
`*consumed` and the `upgrade` event span; call `resume_after_upgrade` to parse
subsequent HTTP/1 messages on the same context.

Limits: `max_headers` (field count), `max_header_bytes` (head size),
`max_line_bytes` (header/line), `max_body_bytes` (decoded/forwarded body);
exceeding any limit produces ERROR with errno `100`–`103`
(`ANHTTP1_ERRNO_LIMIT_HEADER_BYTES`, `_LIMIT_HEADERS`, `_LIMIT_LINE`,
`_LIMIT_BODY`). `skip_body` consumes and suppresses body events (matching
llhttp `on_headers_complete` return 1), `connect_request` selects CONNECT
response framing, `allow_extension_methods` allows tchar method tokens beyond
the built-in llhttp table, and `set_method` supplies the request method (for
example HEAD) when parsing a response context.

### Lenient flags

All eleven llhttp 9.5.0 `LENIENT_*` bits are implemented and have individual
and combined differential tests (`tests/stream_diff.py` `FLAG_MATRIX`):

| Constant | Value | Effect |
| --- | ---: | --- |
| `ANHTTP1_LENIENT_HEADERS` | `0x1` | accepts obs-fold, space before colon on known headers, leading SP, lenient value bytes |
| `ANHTTP1_LENIENT_CHUNKED_LENGTH` | `0x2` | permits Content-Length + Transfer-Encoding |
| `ANHTTP1_LENIENT_KEEP_ALIVE` | `0x4` | allows messages after Connection: close / HTTP/1.0 keep-alive rules |
| `ANHTTP1_LENIENT_TRANSFER_ENCODING` | `0x8` | accepts non-chunked Transfer-Encoding |
| `ANHTTP1_LENIENT_VERSION` | `0x10` | accepts HTTP/1.x versions outside 1.0/1.1 |
| `ANHTTP1_LENIENT_DATA_AFTER_CLOSE` | `0x20` | permits bytes after a close-delimited response |
| `ANHTTP1_LENIENT_OPTIONAL_LF_AFTER_CR` | `0x40` | accepts CR without LF at line ends |
| `ANHTTP1_LENIENT_OPTIONAL_CRLF_AFTER_CHUNK` | `0x80` | accepts chunk data directly followed by next chunk size |
| `ANHTTP1_LENIENT_OPTIONAL_CR_BEFORE_LF` | `0x100` | accepts LF-only line terminators |
| `ANHTTP1_LENIENT_SPACES_AFTER_CHUNK_SIZE` | `0x200` | accepts SP/HTAB after chunk size |
| `ANHTTP1_LENIENT_HEADER_VALUE_RELAXED` | `0x400` | accepts C0 controls (except NUL) in header values |

### Events, ownership and borrowed buffers

`anhttp1_event` has `type`, `flags`, `method`, `data`, `len`, `aux`, `aux2`.
Event types are `ANHTTP1_EVT_MESSAGE_BEGIN` (1) through
`ANHTTP1_EVT_STATUS_COMPLETE` (33): method/url/status/protocol/version and
their `_complete` events, header field/value and their `_complete` events,
`HEADERS_COMPLETE`, `BODY`, `BODY_END`, `CHUNK_HEADER`, `CHUNK_COMPLETE`,
chunk extension name/value and their `_complete` events, trailer field/value,
`MESSAGE_COMPLETE`, `UPGRADE`, `FINISH`, `ERROR`, `PAUSED`, `RESUMED`,
`RESET`. `HEADERS_COMPLETE` carries `flags`, `method`, `aux` = Content-Length
and `aux2` = status/upgrade/version; `ERROR` carries phase in `flags`, errno in
`aux` and absolute/feed positions; body and upgrade spans point at the fed
input bytes; header/method/URL/status/trailer spans point into the parser's
internal arena (or the stable feed copy) — all are borrowed and valid until
the next `feed`, `reset` or `free`.

Events are drained either one at a time:
`int64_t anhttp1_stream_event_next(parser, anhttp1_event *out)` (returns `1`
written, `0` empty, `-1` invalid), or in a zero-copy batch:
`int64_t anhttp1_stream_event_buffer(parser, const anhttp1_event **out_events,
size_t *out_count)` resolves queued unread spans in place, advances the event
cursor and returns a borrowed pointer to the unread event array; it returns
`ANHTTP1_OK` or `-1` for invalid arguments. `*out_count` may be 0 (including
after all events were read). The array and its data pointers remain valid
until the next feed/reset/free. `anhttp1_stream_event_count` /
`_event_cursor` expose queue positions; `reset` clears events and parse state
while preserving type/configuration/limits/lenient mask.

### Direct / borrowed streaming entry points

For callers that consume the whole event stream immediately after a feed, the
direct API returns the call's events in one step (no separate
`event_buffer` poll) and can borrow start-line/header/trailer spans from the
caller's feed buffer:

```c
anhttp1_stream anhttp1_stream_new_direct(uint64_t type);
int64_t anhttp1_stream_feed_direct(anhttp1_stream parser,
                                   const uint8_t *data, size_t len,
                                   size_t *consumed,
                                   const anhttp1_event **out_events,
                                   size_t *out_count);
int64_t anhttp1_stream_finish_direct(anhttp1_stream parser,
                                     const anhttp1_event **out_events,
                                     size_t *out_count);
```

The direct parser is created with `_new_direct` and driven with
`_feed_direct` / `_finish_direct`; parsers from `_new` keep the legacy
`_feed` / `_finish` and event-polling interface (`_feed_direct` returns `-1`
for a non-direct parser). `_feed_direct`
returns the same stream status values (0..4) and `-1` for invalid
arguments/handles; `*consumed` receives the feed consumption when non-NULL;
`*out_events`/`*out_count` receive the borrowed event array and count for
that feed (0 is valid). `_finish_direct` returns the finish status (0 or 14)
or `-1` and returns any finish events. The event stream is the llhttp 9.5.0
parity stream with synthetic bookkeeping events omitted (the return value,
errno and scalar accessors report pause/upgrade/finish/error state), same as
the documented event semantics above.

Event data pointers for start-line tokens, header fields/values and trailer
tokens may point into the `data` buffer passed to `_feed_direct` (body and
chunk spans already do); they remain valid until the next `_feed_direct`,
`_finish_direct`, `reset` or `free` on the same parser while that input
buffer is alive and unchanged. Spans split across feeds or produced by the
general state machine may point into the parser arena with the same lifetime.
The returned event array is borrowed and remains valid under the same rule.
Coverage: `tests/direct_diff.py` (the 7105/39/700/528 differential corpora
against llhttp, 0 unexpected) and `tests/direct_api.py` (725 parity,
borrowed-span, invalid-argument, reset and event-buffer-growth checks).

Error metadata: `anhttp1_stream_errno` (llhttp-compatible errno 0–38 plus
limit errno 100–103), `_error_pos` (absolute stream byte offset),
`_error_pos_feed` (offset within the last feed), `_error_stage` (phase
`ANHTTP1_EVT_*`-like phase id), `_phase`, `_pause_kind`, `_error_reason`
(copy helper), `_errno_name` and `_method_name` (two-phase caller-buffer copy
with optional NUL, as for the head API). Message accessors:
`_type`, `_http_major`, `_http_minor`, `_method`, `_http_status`, `_upgrade`,
`_flags`, `_content_length`, `_should_keep_alive`, `_message_needs_eof`.
Flags use `ANHTTP1_F_*` (keep-alive, close, connection upgrade, chunked,
upgrade, content-length, skipbody, trailing, transfer-encoding).

Handles are single-threaded like the head API; the same AnLang runtime
isolation rules apply. `free`/`reset` on `<= 0` handles are no-ops; invalid
handles return sentinel errors as documented in the header.

## Streaming integration notes

The legacy head-only surface (kept for compatibility) exposes only a head
parse and a separate chunked decoder, so an adapter using it cannot treat a
COMPLETE parse result as a complete HTTP message; new full-message adapters
should use `anhttp1_stream_*` above. A libuvcpp-style adapter should keep one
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
- The legacy head API copies inputs and does not expose zero-copy spans into
  caller memory (the toolchain has no raw-string borrow primitive). One-shot
  results own a full input copy until `anhttp1_result_free`; the reusable
  parser context owns the copied head bytes until the next parse, reset or
  free. The streaming API borrows body/upgrade spans from the feed buffer and
  header/start-line/trailer spans from parser storage; caller-visible lifetimes
  are documented above and must be respected.
- The legacy one-shot/parser API is head-only and exposes no streaming head
  parser state, total-consumed field, or body buffer API. The streaming API
  covers full messages; its strict SIMD fast path applies when lenient mask is
  0, all limits are 0, extension methods are off and no partial-head events
  have been emitted. A conservative fast path also covers a subset of lenient
  request heads/chunked bodies (obs-fold, space before colon on framing
  headers, LF-only chunk lines with both optional CR/LF bits, chunk extensions
  and spaces after chunk size; other flags/limits/extension methods/rejected
  heads use the scalar llhttp-compatible path). Head spans are resolved to
  direct arena pointers at emission and the batch event view has a fast path
  when no deferred arena tags are pending. There is no C callback-registration
  API (poll/batch events only; AnLang exposes no indirect-call primitive in the
  pinned toolchain snapshot).
- Parse functions return 0 for invalid arguments/allocation failure only;
  parse errors return a result handle with `status == ERROR`.
- Arbitrary/reused handles are not validated; calling with a corrupted or
  freed handle is undefined behavior (non-positive handles return the sentinel
  errors described above). `data`/`out` pointers must be valid for the lengths
  passed.
- The legacy one-shot API remains allocation-bound for small messages and does
  not meet the ≥2× llhttp target by itself; the reusable parser context is the
  optimized head-only C ABI path. In the full-message streaming benchmark
  (`docs/BENCHMARKS.md`, raw data in `results/`) the batch event-buffer path
  recorded **2/12** workloads at ≥2x in the earlier 3×15 run
  (`big_100_headers` 2.99x, `browser_req` 2.01x); the direct/borrowed path
  recorded **3/12** in `results/stream_direct_3x15` (`browser_req` 2.93x,
  `big_100_headers` 4.05x, `response_reason` 2.20x; remaining nine
  0.64x–1.66x, shared-host load ~6.6/6.6/6.8). Callgrind Ir ratios are
  0.72x–2.85x. The
  harness's per-event FNV mix and C ABI call/accessor overhead form measured
  fixed floors above llhttp/2 for `minimal_get`, `error_early` and
  `body_1m_stream`; the other gaps are documented there. The portable
  `CPU=baseline` library build is not covered by the native benchmark
  numbers.
- Multi-threaded runtime isolation (`dlmopen`/separate `.so` namespaces) is
  documented but not covered by the test suite. The ctypes and C smoke tests
  run single-threaded.
- Microbenchmark numbers are from one shared host run; no HttpArena or
  libuvcpp integration benchmark was performed in this change.
