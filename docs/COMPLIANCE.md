# Compliance and llhttp differential testing

anhttp1 implements strict RFC 9112 HTTP/1.1 message-head parsing and chunked
decoding. Its functional baseline is **verilith-http 0.1.0 strict mode**, and
it is continuously cross-checked against **llhttp 9.5.0** (strict mode, no
`LENIENT_*` flags) where llhttp and the RFCs differ.

This document records:

1. how the llhttp oracle is built and run;
2. the current differential results;
3. every documented whitelist category in `tests/compliance.py`, with the
   observed count, llhttp behaviour, anhttp1/RFC behaviour, rationale, and the
   relevant RFC 9110 / RFC 9112 clauses.

The whitelist itself is the machine-readable source of truth in
[`tests/compliance.py`](../tests/compliance.py); this document is the human
explanation. A difference that is not classified by one of these categories
fails `tests/llhttp_diff.py`.

## Building and running the llhttp oracle

The llhttp oracle is a small C program,
[`tests/llhttp/llhttp_oracle.c`](../tests/llhttp/llhttp_oracle.c), that consumes
the same record stream as `build/anhttp1` (a `u8` tag, a `u32le` payload length,
and payload bytes) and emits one verdict line per record. It uses llhttp's
strict/default settings and its own SHA-256 implementation for decoded chunked
bodies.

The Makefile keeps llhttp outside this repository; only the oracle source is
checked in.

```sh
# LLHTTP_DIR must contain include/llhttp.h and src/{llhttp.c,api.c,http.c}
# Default: /home/zwy/projects/anhttp1-refs/llhttp/gen
make llhttp-oracle LLHTTP_DIR=/path/to/llhttp
make llhttp-diff   LLHTTP_DIR=/path/to/llhttp
```

If `LLHTTP_DIR` does not contain the llhttp sources, `make llhttp-oracle`
prints a skip message and `make llhttp-diff` / `./tests/run_tests.sh` skip the
llhttp job. The default path in this workspace points at a local generated
llhttp 9.5.0 tree; CI may clone `https://github.com/nodejs/llhttp` (for example
at tag `v9.5.0`) and pass `LLHTTP_DIR` to the same targets.

The oracle is compiled as:

```sh
clang -O2 -I$LLHTTP_DIR/include tests/llhttp/llhttp_oracle.c \
  $LLHTTP_DIR/src/llhttp.c $LLHTTP_DIR/src/api.c $LLHTTP_DIR/src/http.c \
  -o build/llhttp_oracle
```

`make llhttp-diff` (or `tests/llhttp_diff.py` directly) compares the explicit
vectors in `tests/vectors.py`, the deterministic fixed/mutated corpus in
`tests/corpus.py`, and optionally upstream `*.http` vectors when reachable.
An unexpected difference fails the test; every accepted difference is counted
per whitelist category and printed by `tests/run_tests.sh`.

### Latest local run

Command: `make check build llhttp-oracle && python3 tests/llhttp_diff.py`

- Records compared: **6700**
- Exact matches: **5854**
- Documented whitelisted differences: **846**
- Unexpected differences: **0**
- Upstream `*.http` vector fetch: skipped (llhttp's current main tree does not
  ship a `test/` directory containing `*.http` vectors)

The verilith differential (`tests/diff_test.py`) additionally reports 7117
records with 287 authority-aligned differences (209 `authority_aligned`,
78 `method_unknown`), all classified by the same authority rules in
`tests/compliance.py`.

## Whitelist categories

Counts below are from the latest local llhttp differential run (6700 records).
The sum of all categories is 846.

| # | Category | Count | Short reason |
| ---: | --- | ---: | --- |
| 1 | `method_unknown` | 455 | llhttp rejects extension methods outside its built-in table; anhttp1 accepts any tchar method |
| 2 | `host_validation` | 147 | llhttp does not enforce Host presence/uniqueness; anhttp1 does |
| 3 | `request_line_whitespace` | 89 | llhttp parses request lines by whitespace runs and HTTP/0.9; anhttp1 requires the strict ABNF |
| 4 | `te_http10` | 89 | llhttp accepts Transfer-Encoding in HTTP/1.0; anhttp1 rejects it |
| 5 | `leading_line_lenience` | 31 | llhttp accepts/discards leading bare LF and response empty lines; anhttp1 only skips CRLF empty lines |
| 6 | `version_strict` | 21 | llhttp accepts only HTTP/1.0 and 1.1; anhttp1 follows the DIGIT.DIGIT grammar (e.g. HTTP/1.9) |
| 7 | `version_extra_accept` | 7 | llhttp accepts HTTP/2.0 and HTTP/0.9 versions; anhttp1 restricts parseable versions to HTTP/1.x |
| 8 | `chunk_ext_bws` | 3 | llhttp rejects BWS around chunk extensions/after chunk sizes; anhttp1 accepts BWS per the grammar |
| 9 | `early_header_conflict` | 2 | llhttp reports CL+TE on seeing both lines; anhttp1 reports Partial until the header block ends |
| 10 | `duplicate_cl` | 1 | llhttp rejects identical repeated Content-Length fields; anhttp1 accepts identical repetitions |
| 11 | `te_empty_elements` | 1 | llhttp rejects empty Transfer-Encoding list elements; anhttp1 ignores them |

Numeric counts can drift when the test vectors or corpus change; update this
table whenever `tests/llhttp_diff.py` output changes.

### 1. `method_unknown` (455)

- **llhttp:** Parses request methods against its built-in HTTP/RTSP/SIP method
  table in `llhttp.h`; unknown method tokens produce an invalid-method error.
- **anhttp1 / RFC:** Any non-empty `tchar` token followed by one SP is a valid
  method. RFC 9110 §9.1 permits extension methods, and method is defined as a
  `token` (§5.6.2).
- **Why whitelisted:** anhttp1 implements the RFC grammar rather than a fixed
  table. For methods llhttp knows (GET, POST, ...) the parsers agree; for
  extension methods the RFC-compliant parser accepts.

### 2. `host_validation` (147)

- **llhttp:** Does not require a Host header for HTTP/1.1 requests and does
  not reject repeated Host fields by itself.
- **anhttp1 / RFC:** HTTP/1.1 requests must contain exactly one Host field;
  HTTP/1.0 requests may contain at most one. Missing or repeated Host is
  rejected as `err_host`.
- **RFC:** RFC 9112 §3.2 (Host field), RFC 9110 §7.2 (Host).
- **Why whitelisted:** The stricter, RFC-required validation is part of
  anhttp1's contract (shared with verilith strict mode).

### 3. `request_line_whitespace` (89)

- **llhttp:** Splits the request line on whitespace boundaries, accepting
  multiple spaces/tabs between components and HTTP/0.9 simple requests
  (method + target only).
- **anhttp1 / RFC:** Enforces exactly one SP between method, request-target
  and `HTTP/1.<digit>` and rejects HTTP/0.9; invalid whitespace returns
  `err_method` / `err_target` / `err_version`.
- **RFC:** RFC 9112 §3 (request-line ABNF:
  `method SP request-target SP HTTP-version CRLF`), §2.3 (HTTP-version),
  §2.2 (CRLF line endings).
- **Why whitelisted:** Request smuggling hardening requires the strict
  single-SP grammar; accepting multiple spaces or HTTP/0.9 is a known llhttp
  leniency.

### 4. `te_http10` (89)

- **llhttp:** Accepts `Transfer-Encoding` in HTTP/1.0 messages.
- **anhttp1 / RFC:** Rejects any `Transfer-Encoding` in an HTTP/1.0 request
  or response as `err_transfer_encoding_http10`.
- **RFC:** RFC 9112 §6.1 (Transfer-Encoding applies to HTTP/1.1 messages),
  §6.3 (message body length); HTTP/1.0 does not define chunked transfer
  coding.
- **Why whitelisted:** Rejecting TE in HTTP/1.0 avoids ambiguity about body
  framing in legacy messages.

### 5. `leading_line_lenience` (31)

- **llhttp:** Ignores leading bare LF (and empty lines before responses).
- **anhttp1 / RFC:** Skips leading empty lines only when terminated by strict
  CRLF; a bare LF or bare CR before the start line is rejected as
  `err_newline`.
- **RFC:** RFC 9112 §2.2 (messages use CRLF; a recipient may ignore at least
  one empty line before the request-line, but bare LF is not a valid line
  terminator).
- **Why whitelisted:** Strict CRLF handling is required for smuggling
  resistance; llhttp's bare-LF tolerance is an explicit leniency.

### 6. `version_strict` (21)

- **llhttp:** Rejects HTTP/1.x minor versions other than 1.0 and 1.1.
- **anhttp1 / RFC:** Follows the RFC 9112 §2.3 grammar
  `HTTP-version = HTTP-name "/" DIGIT "." DIGIT`, so HTTP/1.9 parses as
  HTTP/1.x with minor version 9.
- **RFC:** RFC 9112 §2.3.
- **Why whitelisted:** The RFC grammar is `DIGIT.DIGIT`, and strict mode
  across both parsers still rejects non-HTTP/1.x versions and malformed
  versions such as HTTP/1.x with multiple digits.

### 7. `version_extra_accept` (7)

- **llhttp:** Accepts HTTP/2.0 (and HTTP/0.9 simple-request forms) in
  places where an HTTP/1 parser would reject them.
- **anhttp1 / RFC:** Restricts parseable versions to `HTTP/1.<digit>`; other
  versions fail as `err_version` (or status-line error).
- **RFC:** RFC 9112 §2.3 defines the HTTP/1.1 message version grammar as
  `HTTP/1.x`; HTTP/2 uses a different framing layer (RFC 9113).
- **Why whitelisted:** anhttp1 is an HTTP/1.1 library and does not attempt to
  parse other protocol versions.

### 8. `chunk_ext_bws` (3)

- **llhttp:** Rejects bad whitespace (BWS) such as spaces before `;` in a
  chunk extension, around `=` in a chunk extension parameter, or trailing
  whitespace after a chunk size.
- **anhttp1 / RFC:** Accepts BWS allowed by the chunk-size/chunk-ext grammar
  (OWS around list/extension separators), while still rejecting bare LF,
  malformed tokens/quoted strings and overflow.
- **RFC:** RFC 9112 §7.1.1 (chunk-size and chunk-ext grammar), RFC 9110
  §5.6.1 (BWS is permitted around many list separators), RFC 9112 §7.1
  (chunked transfer coding).
- **Why whitelisted:** The RFC chunkext grammar permits BWS around extension
  parameters; llhttp chooses a stricter subset.

### 9. `early_header_conflict` (2)

- **llhttp:** Reports the CL+TE conflict as soon as both complete header
  lines have been seen, even before the final empty line.
- **anhttp1 / RFC:** Returns `Partial` until the header block is complete,
  then rejects the complete message with
  `err_content_length_and_transfer_encoding`.
- **RFC:** RFC 9112 §2.1 permits incremental parsing and reporting Partial
  while more bytes are required; §6.3 (Content-Length) and §6.1
  (Transfer-Encoding) both forbid the combination in a complete message.
- **Why whitelisted:** Both reject the complete message; only the point at
  which the error is reported differs for an incomplete input stream.

### 10. `duplicate_cl` (1)

- **llhttp:** Rejects repeated `Content-Length` fields even when their values
  are identical.
- **anhttp1 / RFC:** Accepts repeated `Content-Length` fields only when every
  value is a valid non-negative decimal and all values are equal; conflicting
  values are rejected as `err_content_length`.
- **RFC:** RFC 9112 §6.3 (a message with multiple Content-Length values is
  valid only if all values are the same; conflicting values must be
  rejected), RFC 9110 §8.6.
- **Why whitelisted:** Identical duplicate values are explicitly permitted by
  RFC 9112; rejecting conflicts still protects framing.

### 11. `te_empty_elements` (1)

- **llhttp:** Rejects an empty element in a comma-separated
  `Transfer-Encoding` list (for example `gzip, , chunked`).
- **anhttp1 / RFC:** Ignores empty list elements (and surrounding OWS), then
  requires that any `chunked` coding is last and appears once.
- **RFC:** RFC 9110 §5.6.1.2 (recipients must parse and ignore a reasonable
  number of empty list elements), RFC 9112 §6.1 (Transfer-Encoding list).
- **Why whitelisted:** The RFC explicitly asks recipients to ignore empty
  list elements; this does not change framing because `chunked` must still be
  the final coding.

## Streaming parser differential (llhttp 9.5.0 event level)

The full streaming parser (`anhttp1_stream_*`) is cross-checked at callback /
event level against llhttp 9.5.0 by `tests/stream_diff.py`, which drives two
C probes over the same binary record bundle:

- `tests/llhttp/llhttp_stream_oracle.c` — llhttp 9.5.0 with every callback
  wired (`message_begin`, method/url/status/protocol/version with complete
  callbacks, header field/value with complete callbacks, headers_complete,
  body, chunk_header/complete, chunk extension name/value, message_complete,
  finish), whole-feed and split-feed modes;
- `tests/stream_trace.c` — anhttp1 streaming C ABI, draining events through
  `anhttp1_stream_event_next` and printing the same normalized token stream,
  final errno, absolute error position and finish result.

Build and run:

```sh
make stream-oracle    # build/llhttp_stream_oracle + build/stream_trace
make stream-test      # stream_diff.py + stream_api.py + direct_diff.py + direct_api.py
./tests/run_tests.sh  # also runs stream_diff/stream_api/direct_* when probes exist
```

Latest local run (deterministic seed `0x7A11` mask sample, seed `0x51F1D`
split cuts):

- whole-feed: **7105 records exact** (vectors, fixed + generated corpus,
  request/response modes, skip-body, HEAD/CONNECT, upgrade/101/h2, EOF bodies,
  trailers, chunk extensions, empty values, pipelining, lenient combinations);
- lenient-flag matrix: **39 records exact** covering all eleven
  `LENIENT_*` flags individually and combined;
- random lenient mask sample: **700 records exact** (mask bits 0..2047);
- split-feed: **528 normalized exact**, **13 whitelisted `split_error_span`**,
  **0 unexpected differences**;
- `logic_test.anl`: direct AnLang module streaming test (strict CL body and
  lenient chunked/obs-fold/LF-only path; event_count/event_get/event_buffer).
- `stream_api.py`: **180 checks PASS** (limits, pause/resume/finish, upgrade/
  CONNECT/WebSocket, reset reuse, error metadata, event_buffer ownership and
  borrowed spans, mixed-case Host, a 300-byte header head, a 140-header block
  above the 512-event default capacity, plus batch `event_buffer` vs per-event
  `event_next` event-flow equivalence over strict/lenient/chunked/upgrade/
  pipelined/error/4 KiB body slices); `capi_c_smoke.c`: **89 checks PASS**
  including the C11 streaming/event_buffer smoke.
- `direct_diff.py`: the same whole-feed/flag-matrix/mask-sample/split-feed
  corpora driven through `anhttp1_stream_new_direct` / `_feed_direct` /
  `_finish_direct`: **7105 whole-feed exact, 39 flag matrix exact, 700 mask
  sample exact, 528 split normalized exact + 13 whitelisted
  `split_error_span`, 0 unexpected differences**.
- `direct_api.py`: **725 checks PASS** (direct-vs-legacy event/errno/error_pos/
  flags/status/method parity across whole-feed and 7-byte split feeds,
  including long zero-padded and overflowing chunk sizes, tail chunk lines,
  8-digit and malformed Content-Length; borrowed input span pointers; invalid
  arguments; reset reuse; and event-array growth past 512 events).

The single streaming whitelist category is `split_error_span`: on a split
error feed, llhttp flushes an in-progress token callback depending on where
the feed boundary lands, while anhttp1 emits the same bytes as a single
normalized token. Final errno, finish result and absolute error position match
exactly; only the event tokenization/span of the trailing in-progress token
differs. Non-whitelisted differences fail `stream_diff.py`.

Strict streaming semantics additionally include llhttp's upgrade pause when a
request carrying `Connection: Upgrade` + `Upgrade` completes a body: the
parser emits `MESSAGE_COMPLETE` and returns `ANHTTP1_STREAM_PAUSED_UPGRADE`
with the absolute error position at the message end (covered by the
`cl_then_upgrade` record).

## Non-whitelisted differences

`tests/llhttp_diff.py` fails when a record differs and no category above
applies. This is deliberate: new differences require either a parser fix or a
new documented, RFC-justified whitelist entry in `tests/compliance.py` and
this document. Differences involving strict CRLF handling, header-name token
validation, obs-fold rejection, header value bytes, chunk syntax errors,
overflow, TE ordering, Host duplication and all other framing rules are
expected to match llhttp exactly.
