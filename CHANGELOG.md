# Changelog

All notable changes to anhttp1 are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
semantic versioning; while pre-1.0, releases increment the minor version.
Entries are generated from conventional commit subjects.

## [Unreleased]

### Added
- Full streaming HTTP/1 message parser C ABI (`anhttp1_stream_*` in
  `include/anhttp1.h` / `src/capi.anl`, state machine in `src/http1.anl` with
  `src/hdefs.anl` / `src/hparse.anl`): foo requests/responses with bodies,
  chunked data/extensions/trailers, pipelining, EOF bodies, Upgrade/CONNECT/
  WebSocket, limits, pause/resume/finish/reset and all eleven llhttp 9.5.0
  `LENIENT_*` flags. Events are polled via `anhttp1_stream_event_next` or the
  borrowed batch view `anhttp1_stream_event_buffer`; method/URL/header spans
  are borrowed from parser storage and body/upgrade spans borrow the feed
  buffer. The strict path reuses the SIMD head parser and emits direct event
  spans; the scalar llhttp-compatible path handles lenient flags, limits and
  llhttp corner cases. The C ABI now exports 108 `anhttp1_` symbols,
  including the direct/borrowed entries `anhttp1_stream_new_direct`,
  `_feed_direct` and `_finish_direct` (llhttp-parity event stream returned in
  one call; start-line/header/trailer spans may borrow the feed input).
- Streaming differential and API tests: `make stream-oracle` builds
  `build/llhttp_stream_oracle` and `build/stream_trace`; `tests/stream_diff.py`
  compares event traces against llhttp 9.5.0 (7105 whole-feed exact, 39 flag
  matrix exact, 700 mask sample exact, 528 split normalized exact + 13
  `split_error_span` whitelisted, 0 unexpected); `tests/stream_api.py` now has
  180 C ABI checks (batch `event_buffer` vs per-event poll equivalence across
  strict/lenient/chunked/upgrade/pipelined/error and 4 KiB body slices, plus
  mixed-case Host, a 300-byte header head and a 140-header event-buffer growth
  case); `tests/direct_diff.py` repeats the 7105/39/700/528 differential
  corpora on the direct ABI (0 unexpected); `tests/direct_api.py` has 725
  direct-vs-legacy parity and lifetime checks (including long zero-padded and
  overflowing chunk sizes, tail chunk lines and Content-Length edge cases) and
  `tests/capi_c_smoke.c` 89 checks; `tests/logic_test.anl` adds direct AnLang
  streaming module feed/event assertions. Added `make bench-stream`
  / `tests/bench/bench_stream.c` + `bench_stream.py` over twelve full-message
  workloads with an optional `NEXT=1` event_next comparison.

- C ABI reusable parser context (`anhttp1_parser_new`/`_free`/`_reset`,
  `anhttp1_parser_parse_request`/`_parse_response`, scalar/caller-buffer
  accessors, and `anhttp1_parser_info`/`_parse_*_info` result-info snapshot
  helpers) with a private reusable input buffer and header span table. The
  context copies the bytes needed for the head (all bytes addressed by the
  result) and does not retain the caller buffer; steady-state parses do not
  allocate. The C ABI now exports 56 `anhttp1_` symbols; `make lib` honors
  `CPU` (default `native`). The C ABI microbenchmark adds reusable-context,
  result-info and direct AnLang parse columns with min/median and Callgrind Ir;
  `anhttp1_parser` is ≥2.65× faster than llhttp (no-copy) and ≥2.67× faster
  than llhttp+copy on all benchmark messages (result-info API ≥2.81×/≥2.83×),
  and direct AnLang parsing is ≥5.80× faster than llhttp (see
  `docs/C_API.md`).
- C ABI shared library (`make lib` -> `build/libanhttp1.so`;
  `include/anhttp1.h`, `src/capi.anl`) exporting 56 `anhttp1_` symbols:
  opaque `anhttp1_parse_request` / `anhttp1_parse_response` result handles with
  scalar and caller-buffer method/target/reason/header accessors (two-phase
  size query, optional NUL), parse error names, one-shot
  `anhttp1_chunked_decode`, and an incremental chunked decoder
  (`anhttp1_chunked_new`/`_feed`/`_free`) with non-consuming size queries and
  state restore on insufficient capacity. Inputs are copied into the result;
  head-only partial/complete/error semantics, body framing notes and threading
  requirements are documented in `docs/C_API.md`. Added `make lib`,
  `make capi-smoke`, `make capi-test` (117 vectors via ctypes plus C11 smoke)
  and `make bench-capi` (C ABI vs llhttp microbenchmark).
- Repository rules and documentation aligned with the AnLang repositories:
  `README.md` / `README.zh-CN.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`,
  `SECURITY.md`, `GOVERNANCE.md`, `DISCLAIMER.md`, `AGENTS.md`,
  `THIRD_PARTY_NOTICES.md`, `docs/COMPLIANCE.md`, CI and PR-title workflows.
- Five-column benchmark protocol: pico `-O3`, pico `-O3 -march=native`,
  verilith (`target-cpu=native`), anhttp1 `--cpu native`, and anhttp1
  `--cpu baseline`, with repeat aggregation for alternating-round runs.
- `chunked_decode_at(buf, in_off, len, out_off)` stateless one-shot chunked
  decoder between non-overlapping buffer regions (fresh state, consumes
  trailers, returns decoded byte count and unconsumed rest); covered by
  `tests/logic_test.anl`.

### Changed

- Direct streaming optimization round: the direct header loop reuses the
  shared `fh_line` strict line scanner, hot direct helpers are forced inline,
  Content-Length values use the unchecked digit primitives, lenient special
  header lengths use a bit test, short hex chunk sizes are parsed from one
  64-bit load with a hex table before the overflow-checked scalar fallback,
  the body_cl continuation fast path is checked before event bookkeeping, and
  plain non-chunked/non-TE/non-upgrade body flags skip the chunked/TE checks
  (unreachable `direct == 3` code removed). `tests/bench/bench_stream.py`
  now reports Callgrind Ir for the selected `AN_TOOL`. Final direct 3x15 run
  (`results/stream_direct_*`, shared-host load ~6.6/6.6/6.8): **3/12**
  workloads ≥2x (`browser_req` 2.93x, `big_100_headers` 4.05x,
  `response_reason` 2.20x; remaining nine 0.64x–1.66x); Callgrind Ir ratios
  0.72x–2.85x (browser 2.56x, big_100 2.85x, response 1.73x). Direct Ir
  improved over the pre-round direct baseline on all twelve workloads;
  fixed harness/event-mix floors and remaining gaps are documented in
  `docs/BENCHMARKS.md`.
- Full streaming optimization round: added a fused single-feed strict
  scan/event-emission path, inlined line/head helpers, a 512-event default
  event buffer, one-copy head growth up to 8 KiB, first-byte special-header
  guards, hoisted nibble tables and an out-of-line tail scanner, plus new
  batch-vs-poll API tests. Final 3x15 run (`results/`, load ~5.5): 2/12
  workloads ≥2× (`big_100_headers` 2.99x, `browser_req` 2.01x); all twelve
  wall times improved over the previous run (remaining ten 0.16x–1.35x),
  Callgrind Ir 1,838–55,463 vs llhttp 748–67,213 (browser 1.96x, big_100
  2.52x), with fixed event-queue drain floors documented in
  `docs/BENCHMARKS.md`.
- Streaming performance round: zero-copy head views (`bytes.as_string`), raw
  state-pointer hot paths, compact fast-head event emission (SIMD colon scan,
  header-name length prefilter, fast single-token Connection handling,
  `process_fast_head`), partial-head sentinel and 512-byte head-copy cap for
  large feeds, strict chunked/trailer fast path (`cf_validate`/`cf_try`),
  conservative lenient request-head and chunk fast paths, 4 KiB body-slice
  fast feed (`http1_feed_consumed`), split event-buffer fast/slow resolver with
  direct head-arena span resolution in `ev_push`, and a Callgrind symbol-match
  fix in `tests/bench/bench_stream.py`. Final 3x15 run (`results/`): 2/12
  workloads ≥2× (`big_100_headers` 2.70x, `browser_req` 2.02x); remaining ten
  0.21x–1.34x with event-drain/harness floors documented in
  `docs/BENCHMARKS.md`; Callgrind Ir 1,951–54,476 vs llhttp 748–67,213.
- Eighth-round optimization: outlined the canonical Content-Length fast path
  (`cl_fast`) with an XOR-0x30 digit map, exact 4/5-digit span bounds elision
  and non-inlined callee, and added direct framing fast paths for requests
  with exactly one Host plus Content-Length (`fl == 9`) and responses with
  Content-Length, no Transfer-Encoding, not HEAD/CONNECT, and a 200–299 status
  other than 204. Callgrind Ir/parse before/after (`72dda59`→`a593f16` +
  `ca3c00d`, same harness): minimal 173.3→174.7, browser 1,260.3→1,271.7,
  big_100 6,747.3→6,847.7, post_cl 495.3→491.7, chunked_req 461.3→469.7,
  response 809.3→816.7, chunked_decode unchanged 1,485.6→1,486.9; paired A/B
  checks show post_cl about 5% faster, response about 1% faster, browser and
  big_100 neutral within ~1%. The 5×15 benchmark reaches Step 1 7/7 and strict
  unrounded median Step 2 7/7 (`browser_req` 2.2340x pico native / 2.0840x
  verilith; narrowest margins `post_cl` 2.0295x vs pico native and
  `response_reason` 2.0463x vs verilith); the shared host was under unrelated
  background load; see `docs/BENCHMARKS.md`.
- Seventh-round optimization: decoupled header value-end and name
  classification masks, split the fast header step from call-heavy fallback
  helpers so lookup tables stay in vector registers, outlined framing
  candidate folding and non-canonical framing-value fallback, folded the
  request-line version check into one 64-bit load with an explicit `HTTP`
  guard, and made the continuation header scan return the CR-mask position
  while validating earlier value-stop bytes in parallel. Callgrind Ir/parse
  before/after (`5d8accb`→`3f534b0`, same harness): minimal 183→177, browser
  1,263→1,296, big_100 6,872→6,780, post_cl 512→541, chunked_req 500→495,
  response 804→843, chunked_decode unchanged 1,643. The 5×15 benchmark reaches
  Step 1 7/7 and Step 2 7/7 at reported 2-decimal precision (6/7 strict
  unrounded: browser_req vs verilith 1.9993x, 0.07% below 2.0x); see
  `docs/BENCHMARKS.md`.
- Sixth-round optimization: header/request-line scanning uses the unchecked
  `str.load_u64_le_unchecked`/`load_u16_le_unchecked`/`byte_at_unchecked` and
  `vec.set_u32_unchecked` primitives, inline 16-byte SIMD framing-name
  comparisons, a two-sided 3-op value-stop mask, folded request-line version
  checks, inlined `parse_headers_block` with a single preallocated-vector
  `set_len`/reserve path, and a canonical SWAR `cl_fast` Content-Length parser
  with pair-multiply extraction and full slow-path fallback. Callgrind
  instructions per head parse drop 24–31% (browser 1,542→1,174; big_100
  8,344→6,281; post_cl 758→524; chunked_req 672→503; response 1,102→804).
  Step 1 remains 7/7; Step 2 passes `minimal_get`, `chunked_req` and
  `chunked_decode_4k` (remaining four head messages documented in
  `docs/BENCHMARKS.md`).
- Fifth-round optimization: header spans are stored as one field-line-start
  `u32` per header with pre-reserved `vec.set_u32` writes, raw value spans
  trimmed by `header_value`, packed framing flags, an outlined slow fallback,
  exact short `GET / HTTP/1.1` and `HTTP/1.1 200 OK` request/status fast paths,
  a 32-byte target mask fast path, inline packed tail parsing and a
  `parse_digits8` Content-Length fast path. Callgrind parse instruction counts
  drop to 188–8,344 per message (about 82 instructions/header on
  `big_100_headers`).
- Chunked fast path uses a scalar 64-bit size-line recognizer with repeated
  size-line caching, pipelined next-header words from payload CRLF loads, and
  no per-chunk `bytes.as_string` view; the benchmark uses `chunked_decode_at`
  with pristine input and output regions (full 4229-byte decode per iteration,
  no restore copy).
- Benchmark/docs updated to a 5×15-round median/min protocol; Step 1 passes
  7/7, Step 2 passes on `minimal_get` and `chunked_decode_4k`.

- Fourth-round optimization: header parsing now uses a two-level nibble-table
  tchar classifier (`simd.shr_u8` + `simd.shuffle_u8`), unchecked 32-byte loads
  where bounds are proven, paired continuation scans with combined masks, and
  mask-based leading/trailing OWS checks, cutting head instruction counts by
  roughly 6–10% (`big_100_headers` is ~124 instructions/header).
- The chunked decoder now operates on a compact mutable `bytes` buffer instead
  of a `std.vec` of `u32` byte elements. The one-shot fast path uses a 16-byte
  SIMD size-line parser, vector digit validation, inline 256-byte payload
  copies, and a 16-byte SIMD trailer-line validator; the strict 22-state
  general path and split semantics are unchanged. `chunked_decode_4k` now
  passes Step 1 against pico native and verilith.
- Benchmark chunked buffering follows the `bytes` API: the timed loop keeps a
  pristine half in the same buffer and restores a full 4229-byte work copy per
  iteration (same copy size as pico/verilith), and the documentation reports
  the fourth-round 3×15 five-column results.

### Fixed

- `anhttp1_stream_event_buffer` slow (arena-resolving) path now advances the
  event cursor after resolving queued spans, so repeated batch drains do not
  return stale events; found and covered by the new batch-vs-poll event-flow
  tests in `tests/stream_api.py`.

## [0.1.0] - 2026-12-20

Initial public release of the strict HTTP/1.1 head parser and chunked decoder.

### Added

- Request and response head parsing: request line, status line, header fields,
  body framing (`Content-Length`, `Transfer-Encoding`, Host, HEAD/CONNECT,
  1xx/204/304 rules), and strict CRLF handling.
- Error classification aligned with verilith-http 0.1.0 strict mode
  (`ERR_*` codes 1–14, `error_is_framing`, `error_message`).
- Zero-copy header span table in a caller-reusable `std.vec` of `u32`.
- Incremental input support: `parse_request_with(last_len)` and
  `src/stream.anl` arbitrary-split accumulation.
- `ChunkedDecoder` strict 22-state machine with chunk extensions, trailers,
  64-bit overflow rejection, `keeping_trailers` mode, incremental splits, and a
  fast path for complete standard chunked bodies using
  `vec.copy_within_u32` batch moves.
- u8x32 SIMD header scanning, fused 32-byte header-line fast path, SWAR/64-bit
  framing header-name checks, and scalar fallback for unusual shapes.
- Test suites: `vectors` (117 required vectors), `logic_test` (AnLang API,
  framing, chunked, SHA-256), `diff_test` vs verilith-http (7117 records),
  `split_test` (1233 / 2206 / 7110 split cases), and `llhttp_diff` vs llhttp
  9.5.0 strict mode (6700 records, 846 classified RFC whitelist differences).
- Benchmark harness comparing picohttpparser, verilith-http and anhttp1 over
  deterministic messages (`minimal_get`, `browser_req`, `big_100_headers`,
  `post_cl`, `chunked_req`, `response_reason`, `chunked_decode_4k`).
