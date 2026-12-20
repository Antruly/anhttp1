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
start of each parse and filled with four `u32` values per header
`[name_off, name_len, value_off, value_len]`.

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

## Compliance

The functional baseline is **verilith-http 0.1.0 strict mode**; the
cross-check baseline is **llhttp 9.5.0 strict mode**.

- `tests/vectors.py` — 117 hand-written required vectors.
- `tests/logic_test.anl` — AnLang unit assertions (API, framing, chunked,
  SHA-256).
- `tests/diff_test.py` — 7117 records vs verilith-http; 287 classified
  authority-aligned differences, 0 unexpected.
- `tests/split_test.py` — 1233 header stream split cases, 2206 `last_len`
  cases, and 7110 chunked split cases.
- `tests/llhttp_diff.py` + `tests/llhttp/llhttp_oracle.c` — 6700 records vs
  llhttp 9.5.0: 5854 exact matches, **846 whitelisted differences**, 0
  unexpected.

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
Values are median / min ns/request over 5 × 15 alternating rounds (75 samples per tool/message), `taskset -c 0`; compile flags are listed in [docs/BENCHMARKS.md](docs/BENCHMARKS.md). The machine was noisy in the final run (medians shifted while ratios stayed consistent); see `docs/BENCHMARKS.md`.

| Message | Bytes | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | Step 1 | Step 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 63.3 / 29.2 | 74.9 / 32.6 | 104.2 / 45.6 | 27.3 / 11.9 | 112.2 / 49.2 | 1356.3 | 2.75x | 3.82x | pass | pass |
| browser_req | 1245 | 1244.6 / 557.3 | 769.4 / 343.4 | 699.8 / 315.7 | 440.3 / 196.0 | 1646.1 / 758.8 | 2827.9 | 1.75x | 1.59x | pass | fail |
| big_100_headers | 7572 | 6660.4 / 2914.2 | 4259.2 / 1906.4 | 3930.9 / 1756.9 | 2634.4 / 1186.4 | 10828.0 / 4880.8 | 2874.3 | 1.62x | 1.49x | pass | fail |
| post_cl | 1205 | 252.6 / 111.9 | 230.2 / 99.6 | 228.3 / 103.6 | 139.5 / 68.7 | 713.7 / 318.6 | 8640.8 | 1.65x | 1.64x | pass | fail |
| chunked_req | 4404 | 249.7 / 110.0 | 242.4 / 107.7 | 244.0 / 112.9 | 131.8 / 61.1 | 689.2 / 312.0 | 33414.3 | 1.84x | 1.85x | pass | fail |
| response_reason | 440 | 506.9 / 227.2 | 466.0 / 210.1 | 423.4 / 190.3 | 261.4 / 117.3 | 1185.0 / 551.3 | 1683.4 | 1.78x | 1.62x | pass | fail |
| chunked_decode_4k | 4229 | 590.6 / 264.6 | 600.0 / 267.2 | 1411.0 / 638.9 | 282.4 / 102.5 | 309.7 / 126.3 | 14975.3 | 2.12x | 5.00x | pass | pass |
<!-- BENCH_TABLE_END -->

## Documentation

- [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md) — llhttp oracle, whitelist
  categories and RFC citations.
- [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) — benchmark protocol, raw results,
  instruction-level analysis and known primitive gaps.
- [`CONTRIBUTING.md`](CONTRIBUTING.md), [`GOVERNANCE.md`](GOVERNANCE.md),
  [`SECURITY.md`](SECURITY.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md),
  [`DISCLAIMER.md`](DISCLAIMER.md), [`AGENTS.md`](AGENTS.md),
  [`CHANGELOG.md`](CHANGELOG.md),
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Status

Pre-1.0 and under active development. Parsing, framing, chunked decoding and
the differential suites pass on Linux x86_64 with the pinned AnLang toolchain
snapshot. Step 1 passes on all seven benchmark messages; Step 2 currently
passes on `minimal_get` and `chunked_decode_4k`, with the remaining five
head-parsing gaps and missing compiler primitives documented in
`docs/BENCHMARKS.md`.

## License

[MIT](LICENSE) © 2026 zhuweiye. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): llhttp, picohttpparser and
verilith-http are used only as external development references/comparison
oracles and are not distributed in this repository.
