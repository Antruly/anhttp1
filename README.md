<div align="center">

# anhttp1

### A zero-copy HTTP/1.1 head parser and chunked decoder written in AnLang.

**RFC 9112 strict message-head parsing, body framing, and chunked decoding with reusable caller-owned buffers — no sockets, no I/O, no event loop.**

[![MIT license](https://img.shields.io/badge/license-MIT-f4c430?style=flat-square)](LICENSE)
[![CI](https://github.com/Antruly/anhttp1/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/Antruly/anhttp1/actions/workflows/ci.yml)
[![AnLang](https://img.shields.io/badge/AnLang-1-22d3ee?style=flat-square)](https://github.com/Antruly/AnLang)
[![Status](https://img.shields.io/badge/status-pre--1.0%20%C2%B7%20in%20development-orange?style=flat-square)](#status)

**English** · [简体中文](README.zh-CN.md)

[Overview](#overview) · [Quick start](#quick-start) · [API](#api) · [Compliance](#compliance) · [Benchmarks](#benchmarks) · [Documentation](#documentation)

</div>

> [!NOTE]
> anhttp1 is a parser library, not a server and not a transport layer. It
> consumes an immutable byte slice, writes one field-line-start span per header
> into a caller-supplied `std.vec` (`u32`), and returns a `parse_result`. Memory
> is allocated only when the caller's span vector grows.

![anhttp1](https://img.shields.io/badge/anhttp1-HTTP%2F1.1%20parser-0b7285?style=flat-square)

## Overview

anhttp1 implements the message-head grammar of RFC 9112 with a small,
dependency-free AnLang codebase:

- **Requests and responses.** Request line, status line, header fields, body
  framing (`Content-Length`, `Transfer-Encoding`, Host, HEAD/CONNECT/1xx/204/304
  rules) in one pass.
- **Strict by default.** Rejects bare LF/CR, obs-fold, whitespace before the
  colon, non-token field names, invalid field values, conflicting or malformed
  `Content-Length`, `Transfer-Encoding` in HTTP/1.0, missing or duplicate Host,
  and CL+TE conflicts.
- **llhttp-aligned compliance.** Verified against verilith-http 0.1.0 strict
  mode (7117-record differential corpus) and llhttp 9.5.0 strict mode
  (6700-record oracle corpus); every llhttp difference is a documented RFC
  whitelist category in [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md).
- **Chunked decoder.** A strict 22-state machine mirroring verilith-http's
  `CState`, operating on a compact mutable `bytes` buffer, with a fast path
  for complete standard chunked bodies (64-bit size-line recognition,
  pipelined payload-CRLF/header words, inline 256-byte copies), trailer
  parsing, 64-bit overflow rejection, and incremental split-invariance.
- **SIMD-friendly.** u8x32 AVX2-style masks for header names/values, a fused
  32-byte header-line fast path, and 64-bit scalar comparisons for framing
  header names. The SIMD paths fall back to a complete scalar parser for
  unusual shapes.
- **Zero-copy spans.** Each header field line is recorded as one line-start
  byte offset in a reusable `std.vec` of `u32`; `header_name`/`header_value`
  derive the name/value spans from the validated line (trimming OWS), and
  `str.slice` returns views into the input buffer.

## Quick start

Requirements: the AnLang toolchain (`anlangc` + standard library). The Makefile
defaults to the workspace toolchain snapshot and can be overridden:

```sh
make check                 # static check of sources
make build                 # build/anhttp1 + build/logic_test (--cpu native)
make test                  # logic, vectors, verilith diff, split, llhttp diff
make build-bench           # pico (-O3 and -O3 -march=native), verilith, anhttp1
make bench                 # 5-column alternating benchmark
make lib                   # C ABI shared library build/libanhttp1.so (--shared)
make capi-test             # C ABI ctypes + C11 smoke tests
make stream-oracle         # build llhttp streaming oracle + stream_trace
make stream-test           # streaming event diff + C ABI streaming tests
make bench-stream          # full-message streaming benchmark vs llhttp
make bench-capi            # optional C ABI microbenchmark vs llhttp
```

Toolchain overrides:

```make
ANLANGC ?= /home/zwy/projects/anhttp1-refs/toolchain/anlangc
ANLANG_STD ?= /home/zwy/projects/anhttp1-refs/toolchain/std
CC ?= clang
CPU ?= native
PICO_DIR ?= /home/zwy/projects/anhttp1-refs/picohttpparser
LLHTTP_DIR ?= /home/zwy/projects/anhttp1-refs/llhttp/gen
```

The verdict CLI (`build/anhttp1`) reads a binary record stream on stdin and is
used by the test harnesses:

```sh
printf 'GET / HTTP/1.1\r\nHost: example.com\r\n\r\n' | build/anhttp1
```

## API

Sources live in [`src/`](src): `model.anl` (types/constants/accessors),
`scan.anl` (character classes and SIMD mask helpers), `parse.anl`, `api.anl`,
`chunked.anl`, `stream.anl`, `sha256.anl` (test CLI), and `main.anl` (test CLI).

### Parsing a request or response

```anl
(import "../src/api.anl"
  (only parse_request parse_request_with parse_response parse_response_with))
(import "../src/model.anl"
  (only parse_result parse_options default_options
        status_partial status_complete status_error
        body_empty body_length body_chunked body_close
        header_count header_name header_value))

(let h (vec.new_u32 (const u64 400)))          ; reusable header span table
(let buf "POST /upload HTTP/1.1\r\nHost: example.com\r\nContent-Length: 5\r\n\r\nhello")
(let r (call parse_request buf h))

;; r.status: 0=Partial, 1=Complete, 2=Error; r.err is an ERR_* code or 0
(if (eq (get r status) (call status_complete))
  (do
    (println (str.slice buf (get r method_off) (get r method_len))) ; POST
    (println (get r head_len))                                      ; 65
    (println (get r body_kind))                                     ; 1 (BODY_LENGTH)
    (println (get r body_len))                                      ; 5
    (println (get r header_count))                                  ; 2
    (println (call header_name buf h (const u64 0)))                ; Host
    (println (call header_value buf h (const u64 0))))              ; example.com
  (do))
(drop r)
(vec.free_u32 h)
```

Function signatures:

```text
(fn parse_request        (buf string) (hdrs i64)                    (ret parse_result) (effects alloc))
(fn parse_request_with   (buf string) (hdrs i64) (opts parse_options) (ret parse_result) (effects alloc))
(fn parse_response       (buf string) (hdrs i64) (head bool) (connect bool) (ret parse_result) (effects alloc))
(fn parse_response_with  (buf string) (hdrs i64) (max_headers u64) (head bool) (connect bool)
                                                                     (ret parse_result) (effects alloc))
```

`hdrs` is a `std.vec` of `u32` created by the caller; it is cleared at the
start of each parse and filled with one field-line-start byte offset per
header. `header_name`/`header_value` derive name and trimmed value spans from
the validated line.

`parse_result` fields: `status`, `err`, `method_off`, `method_len`, `target_off`,
`target_len`, `reason_off`, `reason_len`, `minor_version`, `http_status`,
`head_len`, `body_kind`, `body_len`, `header_count`.

Error codes (`is_framing()` is true for 9–13):

| Code | Function | Meaning |
| ---: | --- | --- |
| 1 | `err_method` | method is not a non-empty token followed by one SP |
| 2 | `err_target` | invalid or empty request target |
| 3 | `err_version` | not `HTTP/1.<digit>` |
| 4 | `err_status` | invalid status line / status code / reason |
| 5 | `err_newline` | bare LF/CR or line not ended by CRLF |
| 6 | `err_header_name` | invalid field name, whitespace before colon, obs-fold |
| 7 | `err_header_value` | invalid field value byte |
| 8 | `err_too_many_headers` | header count exceeds `max_headers` |
| 9 | `err_content_length` | invalid, conflicting, or malformed Content-Length |
| 10 | `err_transfer_encoding` | invalid Transfer-Encoding / chunked ordering |
| 11 | `err_content_length_and_transfer_encoding` | CL and TE both present |
| 12 | `err_transfer_encoding_http10` | TE in an HTTP/1.0 message |
| 13 | `err_host` | missing or repeated Host |
| 14 | `err_chunked` | malformed chunked body (decoder result status 2) |

`parse_request`/`parse_response` use `max_headers = 100` and `last_len = 0`.
`parse_request_with` accepts `parse_options { last_len, max_headers }`;
non-zero `last_len` is the verilith-compatible incremental resume hint.

### Chunked decoder

```anl
(import "../src/chunked.anl"
  (only chunked_new chunked_keeping_trailers chunked_decode
        chunked_decode_at chunked_free chunked_in_data))
(import "../src/model.anl" (only chunked_result))

(let dec (call chunked_new))                 ; or (call chunked_keeping_trailers)
(let body (bytes.new (const u64 8192)))      ; compact byte buffer
(let ok (bytes.append_str body encoded))     ; or append_range / append_u8
;; decode the first len bytes in place:
(let r (call chunked_decode dec body len))
;; r.status: 0=More, 1=Done, 2=Invalid; r.out=decoded byte count;
;; decoded body bytes are at [0, out); r.rest=trailing bytes after the body when Done.
(let text (bytes.slice_to_string body (const u64 0) r.out))
(drop ok) (call chunked_free dec) (bytes.free body)
```

For a one-shot decode from an immutable input region into a separate output
region in the same buffer, use the stateless offset API:

```anl
;; state-free fresh decode from buf[in_off..in_off+len] into buf[out_off..];
;; non-overlapping regions, consumes trailers like chunked_new
(let r2 (call chunked_decode_at body in_off len out_off))
;; r2.out = decoded byte count, r2.rest = trailing input bytes when Done
```

The decoder decodes in place at the front of the compact `bytes` byte buffer
and matches verilith-http's 22-state strict state machine, including chunk
extensions, trailers, overflow checks, and split-invariance.
`chunked_keeping_trailers` stops at the trailer section start (pico
`consume_trailer=0` semantics). Use `bytes.slice_to_string`/`bytes.as_string`
(or `bytes.get_u8`) to read the decoded body; the fast path uses SIMD size-line
parsing and inline 256-byte payload copies where applicable, falling back to the
general strict state machine for extensions, partial inputs, or unusual syntax.

### Incremental / split input

Two supported approaches:

1. `parse_request_with` with `last_len` (same linear-time resume semantics as
   verilith-http's `request_resume`).
2. `src/stream.anl` (`stream_new`, `stream_feed_request`,
   `stream_feed_response`, `stream_bytes`, `stream_free`) for arbitrary chunk
   splits with the same final verdict as one-shot parsing.

### C ABI shared library

`make lib` builds `build/libanhttp1.so` with `anlangc build --cpu $(CPU)
--shared` (`CPU ?= native`; pass `CPU=baseline` for a portable build). The
wrapper in `src/capi.anl` (`(module anhttp1.capi)`) exports 108 `anhttp1_`
symbols. The full streaming parser (`anhttp1_stream_new`/`_free`/`_reset`,
`_set_lenient_mask` and per-flag setters for all eleven llhttp 9.5.0
`LENIENT_*` flags, `_set_limits`, `_set_skip_body`, `_set_connect_request`,
`_set_allow_extension_methods`, `_set_method`, `_feed`, `_finish`, `_pause`,
`_resume`, `_resume_after_upgrade`, scalar/error/name accessors and poll events
via `anhttp1_stream_event_next` or the zero-copy batch
`anhttp1_stream_event_buffer`, or the direct/borrowed
`anhttp1_stream_new_direct`/`_feed_direct`/`_finish_direct` entries) handles
full request/response messages, bodies,
chunked data/extensions/trailers, pipelining, EOF bodies, Upgrade/CONNECT/
WebSocket and limits. The legacy head-only surface is preserved: one-shot
`anhttp1_parse_request` / `anhttp1_parse_response` result handles, the reusable
`anhttp1_parser_*` context, parse error names, and one-shot/incremental
chunked decoders. Inputs are copied into owned storage or borrowed under the
documented lifetimes; outputs go to caller buffers or borrowed event spans.
See [`docs/C_API.md`](docs/C_API.md) for the full API, ownership, borrowed
event/body spans, lenient flags, integration notes, threading/runtime
isolation and the C ABI microbenchmark.

## Compliance

The functional baseline is **verilith-http 0.1.0 strict mode**; the
cross-check baseline is **llhttp 9.5.0 strict mode**.

- `tests/vectors.py` — 117 hand-written required vectors.
- `tests/logic_test.anl` — AnLang unit assertions (API, framing, chunked,
  SHA-256, direct streaming module feed/event flow).
- `tests/diff_test.py` — 7117 records vs verilith-http; 287 classified
  authority-aligned differences, 0 unexpected.
- `tests/split_test.py` — 1233 header stream split cases, 2206 `last_len`
  cases, and 7110 chunked split cases.
- `tests/llhttp_diff.py` + `tests/llhttp/llhttp_oracle.c` — 6700 records vs
  llhttp 9.5.0: 5854 exact matches, **846 whitelisted differences**, 0
  unexpected.
- `tests/stream_diff.py` + `tests/llhttp/llhttp_stream_oracle.c` — full
  streaming parser event-level diff vs llhttp 9.5.0: **7105 whole-feed
  records exact**, **39-record lenient-flag matrix exact**, **700 random-mask
  records exact**, **528 split-feed normalized exact** + 13 whitelisted
  `split_error_span`, **0 unexpected**. `tests/stream_api.py`: 180 C ABI
  checks PASS (including batch `event_buffer` vs per-event `event_next` event-flow
  equivalence across strict/lenient/chunked/upgrade/pipelined/error and 4 KiB
  body slices); `tests/direct_diff.py`: same corpora on the direct/borrowed
  ABI (7105/39/700/528, **0 unexpected**); `tests/direct_api.py`: 725 checks
  PASS; `tests/capi_c_smoke.c`: 89 checks PASS.

The 11 documented llhttp-vs-RFC whitelist categories are explained with counts
and RFC citations in [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md):

| Category | Count | llhttp vs anhttp1/RFC |
| --- | ---: | --- |
| `method_unknown` | 455 | llhttp restricts methods to its table; anhttp1 accepts any tchar method (RFC 9110 9.1) |
| `host_validation` | 147 | llhttp does not enforce Host presence/uniqueness; anhttp1 does (RFC 9112 3.2) |
| `request_line_whitespace` | 89 | llhttp accepts whitespace runs / HTTP/0.9; anhttp1 enforces strict ABNF (RFC 9112 3) |
| `te_http10` | 89 | llhttp accepts TE in HTTP/1.0; anhttp1 rejects it (RFC 9112 6.1/6.3) |
| `leading_line_lenience` | 31 | llhttp accepts leading bare LF / response empty lines; anhttp1 only skips CRLF empty lines (RFC 9112 2.2) |
| `version_strict` | 21 | llhttp accepts only 1.0/1.1; anhttp1 follows DIGIT.DIGIT (RFC 9112 2.3) |
| `version_extra_accept` | 7 | llhttp accepts HTTP/2.0 and HTTP/0.9; anhttp1 restricts to HTTP/1.x (RFC 9112 2.3) |
| `chunk_ext_bws` | 3 | llhttp rejects BWS around chunk extensions; anhttp1 accepts grammar BWS (RFC 9112 7.1.1) |
| `early_header_conflict` | 2 | llhttp reports CL+TE early; anhttp1 reports Partial until headers end (RFC 9112 2.1) |
| `duplicate_cl` | 1 | llhttp rejects identical repeated CL; anhttp1 accepts identical values (RFC 9112 6.3) |
| `te_empty_elements` | 1 | llhttp rejects empty TE list elements; anhttp1 ignores them (RFC 9110 5.6.1.2) |

## Benchmarks

See [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) for the full measurement
protocol, compile flags, callgrind instruction profiles, and limitation notes.
Summary table (median / min ns/request; `taskset -c 0`; 5 × 15 alternating
rounds = 75 samples; update this table from the same run as `docs/BENCHMARKS.md`):

<!-- BENCH_TABLE_START -->
Values are median / min ns/request over 5 × 15 alternating rounds (75 samples per tool/message), `taskset -c 0`; compile flags are listed in [docs/BENCHMARKS.md](docs/BENCHMARKS.md). This eighth-round run was on a shared host with unrelated background load (load average ~6–7); strict unrounded median Step 2 is 7/7 (`browser_req` 2.2340x pico native / 2.0840x verilith; narrowest margins `post_cl` 2.0295x vs pico native and `response_reason` 2.0463x vs verilith; see `docs/BENCHMARKS.md` for the noise note and callgrind counts).

| Message | Bytes | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | Step 1 | Step 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 30.2 / 25.9 | 36.5 / 31.5 | 50.8 / 43.6 | 12.1 / 10.4 | 49.9 / 43.9 | 3050.4 | 3.01x | 4.18x | pass | pass |
| browser_req | 1245 | 597.9 / 535.7 | 378.3 / 332.7 | 352.9 / 312.1 | 169.3 / 146.8 | 708.4 / 638.1 | 7352.6 | 2.23x | 2.08x | pass | pass |
| big_100_headers | 7572 | 3212.1 / 2955.7 | 2076.6 / 1838.0 | 1948.1 / 1701.5 | 944.0 / 831.4 | 4515.7 / 3993.7 | 8021.5 | 2.20x | 2.06x | pass | pass |
| post_cl | 1205 | 121.7 / 108.9 | 110.9 / 97.5 | 116.2 / 103.3 | 54.6 / 46.9 | 256.9 / 225.0 | 22061.0 | 2.03x | 2.13x | pass | pass |
| chunked_req | 4404 | 120.6 / 110.1 | 118.4 / 104.8 | 127.7 / 111.1 | 48.3 / 41.3 | 253.3 / 218.1 | 91160.7 | 2.45x | 2.64x | pass | pass |
| response_reason | 440 | 252.9 / 222.1 | 228.8 / 204.1 | 214.0 / 185.2 | 104.6 / 91.9 | 495.3 / 429.6 | 4207.3 | 2.19x | 2.05x | pass | pass |
| chunked_decode_4k | 4229 | 297.0 / 263.5 | 294.6 / 253.7 | 710.0 / 635.3 | 131.6 / 115.4 | 161.3 / 122.8 | 32132.9 | 2.24x | 5.39x | pass | pass |
Strict unrounded median ratios: `minimal_get` 3.0102x/4.1845x, `browser_req` 2.2340x/2.0840x, `big_100_headers` 2.1999x/2.0638x, `post_cl` 2.0295x/2.1278x, `chunked_req` 2.4515x/2.6433x, `response_reason` 2.1875x/2.0463x, `chunked_decode_4k` 2.2382x/5.3944x (pico native / verilith). Step 2 is 7/7 under strict median comparison; minima are noisier on this host.
<!-- BENCH_TABLE_END -->

### Full-message streaming benchmark

`make bench-stream` runs `tests/bench/bench_stream.py` over twelve full-message
workloads (`minimal_get`, `browser_req`, `big_100_headers`, `post_cl`,
`post_chunked`, `chunked_decode_4k`, `response_reason`, `pipelined_10`,
`upgrade_ws`, `body_1m_stream`, `lenient_flags`, `error_early`) with 3 passes ×
15 alternating rounds (45 samples per tool/message, `taskset -c 0`) against
llhttp 9.5.0. In the recorded direct/borrowed-ABI run
(`AN_TOOL=anhttp1_stream_direct`, shared-host load ~6.6/6.6/6.8) **3/12
workloads met the ≥2× target**: `browser_req` 2.93x, `big_100_headers`
4.05x, `response_reason` 2.20x; the other nine ranged 0.64x–1.66x (`post_cl`
1.66x, `pipelined_10` 1.62x, `upgrade_ws` 1.58x, `post_chunked` 1.55x,
`chunked_decode_4k` 1.40x, `lenient_flags` 1.20x, `minimal_get` 1.14x,
`error_early` 0.86x, `body_1m_stream` 0.64x), with Callgrind Ir ratios
0.72x–2.85x. The earlier batch event-buffer 3×15 run was 2/12. This round
reused the shared strict header scanner, inlined hot direct helpers, added a
64-bit/hex-table short chunk-size parser, digit-table Content-Length/status
parsing and an early `body_cl` continuation check; fixed harness/event-mix
floors exceed llhttp/2 Ir for `minimal_get`, `error_early` and
`body_1m_stream`, as documented in `docs/BENCHMARKS.md`.
The full table, Ir table, raw JSON/CSV under `results/` and measured root
causes are documented in
[`docs/BENCHMARKS.md`](docs/BENCHMARKS.md); the existing head-only benchmark
table above is unchanged.

## Documentation

- [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md) — llhttp oracle, whitelist
  categories and RFC citations.
- [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) — benchmark protocol, raw results,
  instruction-level analysis and known primitive gaps.
- [`docs/C_API.md`](docs/C_API.md) — C ABI shared library API, ownership,
  body/partial semantics, threading notes and microbenchmark.
- [`CONTRIBUTING.md`](CONTRIBUTING.md), [`GOVERNANCE.md`](GOVERNANCE.md),
  [`SECURITY.md`](SECURITY.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md),
  [`DISCLAIMER.md`](DISCLAIMER.md), [`AGENTS.md`](AGENTS.md),
  [`CHANGELOG.md`](CHANGELOG.md),
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Status

Pre-1.0 and under active development. Parsing, framing, chunked decoding and
the differential suites pass on Linux x86_64 with the pinned AnLang toolchain
snapshot. Step 1 passes on all seven benchmark messages. Step 2 passes 7/7
under strict unrounded median comparisons (`browser_req` 2.2340x pico native /
2.0840x verilith; the narrowest margins are `post_cl` 2.0295x vs pico native
and `response_reason` 2.0463x vs verilith; host noise affects absolute
nanoseconds and sample minima). Missing compiler primitives and the
measurement caveats are documented in `docs/BENCHMARKS.md`.

## License

[MIT](LICENSE) © 2026 zhuweiye. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): llhttp, picohttpparser and
verilith-http are used only as external development references/comparison
oracles and are not distributed in this repository.
