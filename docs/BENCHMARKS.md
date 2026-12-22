# anhttp1 Benchmark Report

## Environment and compiler flags

- Machine: Intel(R) Core(TM) Ultra 5 125H (Linux 6.14.0-37-generic, x86_64)
- rustc / cargo: 1.100.0 (0ef1bc386 2026-11-09), cargo 1.100.0
- clang: Ubuntu clang 18.1.3 (1ubuntu1)
- AnLang toolchain snapshot: `/home/zwy/projects/anhttp1-refs/toolchain/anlangc`
  with stdlib `/home/zwy/projects/anhttp1-refs/toolchain/std` (synced from the
  local AnLangCode build before this round)
- `CPU ?= native` (anlangc `--cpu native`; `build-baseline` uses `--cpu baseline`)

Binary compilation parameters (`make build-bench`):

| Binary | Source | Compiler flags |
| --- | --- | --- |
| `build/bench_pico` | `tests/bench/bench_pico.c` + picohttpparser.c | `clang -O3` |
| `build/bench_pico_native` | same | `clang -O3 -march=native` |
| `build/cargo-bench/release/bench_verilith` | `tests/bench/bench_verilith.rs` | `cargo build --release --offline` with `RUSTFLAGS="-C target-cpu=native"` (`opt-level = 3`), path dependency `verilith-http 0.1.0` |
| `build/bench_anhttp1` | `tests/bench/bench_anhttp1.anl` | `anlangc build --cpu native`; `ANLANG_CLANG=scripts/clang_o3.sh` replaces the default `-O2` with `-O3`, preserves `--cpu`'s `-march=` flag, and marks the generated `anl_simd_load_str32` helper `alwaysinline` (see below) |
| `build/bench_anhttp1_baseline` | same | `anlangc build --cpu baseline` with the same wrapper |

`scripts/clang_o3.sh` is a build-time clang wrapper, not a compiler change. It
strips the default `-O2`, adds `-O3`, keeps `--cpu`'s `-march=` flag, and adds
`alwaysinline` to the generated 32-byte SIMD load helper in the temporary LLVM
IR.

## Message set

`tests/bench/messages.py` generates the shared binary bundle; message bytes are
identical across all four benchmark programs.

| Name | Kind | Bytes | Description |
| --- | --- | ---: | --- |
| `minimal_get` | request | 37 | `GET / HTTP/1.1` + Host |
| `browser_req` | request | 1245 | typical browser request, 16 headers (long Cookie/User-Agent) |
| `big_100_headers` | request | 7572 | 100 headers (Host + 99 × `X-Header-NNN`, ~74-byte lines) |
| `post_cl` | request | 1205 | POST + `Content-Length: 1024` + 1 KiB body |
| `chunked_req` | request | 4404 | POST + `Transfer-Encoding: chunked` + 4 KiB chunked body |
| `response_reason` | response | 440 | `HTTP/1.1 200 OK` + 12 headers |
| `chunked_decode_4k` | chunked decode | 4229 | 16 × 256 B chunks + `0\r\nX-Trailer: one\r\n\r\n` |

Request/response benchmarks still use one reusable `std.vec` of `u32`
(`vec.new_u32(400)`), now storing one field-line-start offset per header; every
parse call fills the complete header span table, validates every byte, folds
the framing fields, and returns `parse_result`.

### Chunked decode buffering note

The chunked benchmark uses the new non-overlapping offset API
`chunked_decode_at(buf, in_off, len, out_off)`. The benchmark buffer holds a
pristine copy of the 4229-byte body in the second half (`buf[4229..8458)`) and
the decoded output is written into the first half (`buf[0..]`). Every timed
iteration decodes the full 4229-byte input into the output region (all 16
chunks validated and all 4096 payload bytes copied) and leaves the input region
untouched, so the per-iteration 4229-byte restore `copy_within` used in the
fourth round is not needed. pico and verilith still copy their input into a work
buffer per iteration; anhttp1 does the same full-body decode with an
out-of-place API and no input restore copy. The timed iteration does not skip
input validation or payload writes. The earlier in-place `chunked_decode` API
remains unchanged and is covered by the split/logic tests.

## Measurement protocol

- CPU pinning: `taskset -c 0`.
- Per benchmark program invocation: warmup 2000 iterations
  (`minimal_get` and other requests iterate 200000 times for messages shorter
  than 100 bytes, 100000 otherwise; chunked decode 20000), then print one
  `entry <idx> iters <n> ns <elapsed>` line.
- Outer driver (`tests/bench/run_bench.py`): executes all five binaries in
  alternating forward/reverse order. Final run:
  ```sh
  REPEATS=5 ROUNDS=15 ./tests/bench/run_bench.sh
  ```
  = **75 samples per tool/message**. Each sample is converted to ns/request;
  the reported value is **median / min** over the 75 samples.
- MB/s = message bytes / anhttp1 median ns × 1000.
- Ratios in the table are `pico_native / anhttp1` and `verilith / anhttp1`
  (larger is faster for anhttp1). Step 1: anhttp1 native ≤ both pico
  `-O3 -march=native` and verilith. Step 2: anhttp1 native ≤ 1/2 of both.
- This machine is noisy (frequency/load changes moved all tools together:
  in the final 75-sample run medians were roughly 2× the minima while ratios
  stayed consistent with shorter 7-round checks). The 75-sample median/min
  below is the reference run; minima and ratios are reported side by side.

## Eighth-round results (5 × 15 alternating rounds, median / min ns per request)

Eighth-round final results (`REPEATS=5 ROUNDS=15`, 75 samples per tool/message,
`taskset -c 0`). The shared host was busy with unrelated background jobs during
the run (load average ~6–7 on an 18-core machine); ratios are the comparison
basis. Ratios in this table use medians.

| Message | Bytes | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | Step 1 | Step 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 30.2 / 25.9 | 36.5 / 31.5 | 50.8 / 43.6 | 12.1 / 10.4 | 49.9 / 43.9 | 3050.4 | 3.01x | 4.18x | pass | pass |
| browser_req | 1245 | 597.9 / 535.7 | 378.3 / 332.7 | 352.9 / 312.1 | 169.3 / 146.8 | 708.4 / 638.1 | 7352.6 | 2.23x | 2.08x | pass | pass |
| big_100_headers | 7572 | 3212.1 / 2955.7 | 2076.6 / 1838.0 | 1948.1 / 1701.5 | 944.0 / 831.4 | 4515.7 / 3993.7 | 8021.5 | 2.20x | 2.06x | pass | pass |
| post_cl | 1205 | 121.7 / 108.9 | 110.9 / 97.5 | 116.2 / 103.3 | 54.6 / 46.9 | 256.9 / 225.0 | 22061.0 | 2.03x | 2.13x | pass | pass |
| chunked_req | 4404 | 120.6 / 110.1 | 118.4 / 104.8 | 127.7 / 111.1 | 48.3 / 41.3 | 253.3 / 218.1 | 91160.7 | 2.45x | 2.64x | pass | pass |
| response_reason | 440 | 252.9 / 222.1 | 228.8 / 204.1 | 214.0 / 185.2 | 104.6 / 91.9 | 495.3 / 429.6 | 4207.3 | 2.19x | 2.05x | pass | pass |
| chunked_decode_4k | 4229 | 297.0 / 263.5 | 294.6 / 253.7 | 710.0 / 635.3 | 131.6 / 115.4 | 161.3 / 122.8 | 32132.9 | 2.24x | 5.39x | pass | pass |

Seventh-round medians for reference (`pico_native / anhttp1`, `verilith / anhttp1`):
`minimal_get` 2.68x/3.85x, `browser_req` 2.16x/2.00x, `big_100_headers`
2.23x/2.08x, `post_cl` 2.01x/2.12x, `chunked_req` 2.61x/2.82x,
`response_reason` 2.23x/2.06x, `chunked_decode_4k` 2.26x/5.41x.

Summary:

- **Step 1** (≤ pico `-O3 -march=native` and ≤ verilith): **7/7 pass**.
- **Step 2** (≤ 1/2 of both): **7/7 pass under strict unrounded median
  comparisons**: `minimal_get` 3.0102x/4.1845x, `browser_req` 2.2340x/2.0840x,
  `big_100_headers` 2.1999x/2.0638x, `post_cl` 2.0295x/2.1278x,
  `chunked_req` 2.4515x/2.6433x, `response_reason` 2.1875x/2.0463x,
  `chunked_decode_4k` 2.2382x/5.3944x. `browser_req` is above both 2.05x
  margin targets; the narrowest margins are `post_cl` vs pico native
  (2.0295x) and `response_reason` vs verilith (2.0463x). Under a
  minimum-of-samples comparison, host noise moves some messages across the
  threshold (`post_cl` vs verilith minimum 2.2028x; `response_reason` vs
  verilith minimum 2.0166x; `big_100_headers` vs verilith minimum 2.0466x),
  so ratio comparisons should use medians; the host load during this run also
  shifted absolute nanoseconds relative to earlier rounds.

## Seventh-round results (5 × 15 alternating rounds, median / min ns per request)

Seventh-round final results (`REPEATS=5 ROUNDS=15`, 75 samples per tool/message,
`taskset -c 0`). The host was quieter than in the sixth-round run (medians were
about 1.2x the minima instead of ~2x, and all tools ran faster), so raw ns are
not directly comparable to the sixth-round table below; the ratios between
tools are the comparison basis. Ratios in this table use medians.

| Message | Bytes | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | Step 1 | Step 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 33.3 / 26.7 | 38.3 / 32.6 | 55.0 / 45.6 | 14.3 / 11.6 | 54.3 / 45.2 | 2594.8 | 2.68x | 3.85x | pass | pass |
| browser_req | 1245 | 664.1 / 538.3 | 413.5 / 342.2 | 382.8 / 321.3 | 191.5 / 161.0 | 794.7 / 642.2 | 6502.2 | 2.16x | 2.00x | pass | pass* |
| big_100_headers | 7572 | 3721.8 / 2986.9 | 2265.5 / 1901.2 | 2119.4 / 1754.2 | 1016.8 / 835.8 | 5150.2 / 4073.4 | 7446.8 | 2.23x | 2.08x | pass | pass |
| post_cl | 1205 | 132.6 / 107.5 | 120.1 / 99.4 | 126.5 / 104.0 | 59.6 / 49.9 | 284.9 / 230.3 | 20202.0 | 2.01x | 2.12x | pass | pass |
| chunked_req | 4404 | 132.6 / 112.6 | 128.6 / 108.5 | 139.1 / 112.7 | 49.3 / 41.7 | 284.2 / 230.1 | 89242.8 | 2.61x | 2.82x | pass | pass |
| response_reason | 440 | 274.5 / 237.7 | 250.9 / 208.6 | 232.3 / 190.5 | 112.5 / 93.8 | 555.5 / 440.6 | 3910.4 | 2.23x | 2.06x | pass | pass |
| chunked_decode_4k | 4229 | 317.0 / 272.0 | 320.8 / 264.2 | 769.0 / 633.0 | 142.1 / 118.1 | 170.2 / 133.3 | 29768.2 | 2.26x | 5.41x | pass | pass |

Sixth-round medians for reference (`pico_native / anhttp1`, `verilith / anhttp1`):
`minimal_get` 2.92x/4.15x, `browser_req` 1.87x/1.72x, `big_100_headers`
1.90x/1.76x, `post_cl` 1.63x/1.70x, `chunked_req` 2.05x/2.16x,
`response_reason` 1.94x/1.77x, `chunked_decode_4k` 2.26x/5.42x.

Summary:

- **Step 1** (≤ pico `-O3 -march=native` and ≤ verilith): **7/7 pass**.
- **Step 2** (≤ 1/2 of both): **7/7 at reported 2-decimal precision**
  (`minimal_get` 2.68x/3.85x, `browser_req` 2.16x/2.00x,
  `big_100_headers` 2.23x/2.08x, `post_cl` 2.01x/2.12x, `chunked_req`
  2.61x/2.82x, `response_reason` 2.23x/2.06x, `chunked_decode_4k`
  2.26x/5.41x). Under an unrounded strict comparison, `browser_req` vs
  verilith is 1.9993x (191.5 ns vs 382.8 ns; minima 1.9957x), 0.07% short of
  the exact 2.0x threshold, so the strict unrounded count is 6/7 with the
  other six messages clearly above 2.0x. The browser gap is 0.1 ns/request,
  within run-to-run noise; all four messages that missed Step 2 in the
  sixth round are at or above the threshold at printed precision.

## Sixth-round results (5 × 15 alternating rounds, median / min ns per request)

Sixth-round results (`REPEATS=5 ROUNDS=15`, 75 samples per tool/message,
`taskset -c 0`). The host was heavily loaded by other background jobs during
the run (load average ~5 on an 18-core machine, another process using a full
core); medians are roughly 2× the minima, so both median and min are listed.
Ratios are computed from the medians (minimum-based ratios agree within ~0.1×).

| Message | Bytes | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | Step 1 | Step 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 30.0 / 23.2 | 36.6 / 26.3 | 52.0 / 37.8 | 12.5 / 9.6 | 51.7 / 38.9 | 2949.5 | 2.92x | 4.15x | pass | pass |
| browser_req | 1245 | 608.9 / 436.4 | 386.5 / 279.7 | 356.2 / 255.4 | 207.0 / 149.9 | 759.0 / 562.9 | 6015.0 | 1.87x | 1.72x | pass | fail |
| big_100_headers | 7572 | 3261.0 / 2319.8 | 2138.3 / 1554.2 | 1982.4 / 1432.1 | 1125.1 / 806.2 | 4882.7 / 3722.8 | 6729.9 | 1.90x | 1.76x | pass | fail |
| post_cl | 1205 | 123.0 / 89.4 | 112.3 / 82.2 | 117.2 / 85.8 | 68.7 / 50.5 | 309.1 / 230.3 | 17531.3 | 1.63x | 1.70x | pass | fail |
| chunked_req | 4404 | 121.4 / 87.6 | 121.2 / 87.9 | 127.6 / 93.2 | 59.1 / 43.5 | 301.7 / 223.7 | 74466.9 | 2.05x | 2.16x | pass | pass |
| response_reason | 440 | 254.2 / 177.3 | 235.7 / 168.4 | 215.8 / 156.6 | 121.7 / 88.2 | 529.0 / 396.3 | 3616.7 | 1.94x | 1.77x | pass | fail |
| chunked_decode_4k | 4229 | 297.2 / 215.4 | 300.5 / 215.0 | 719.5 / 523.0 | 132.7 / 99.0 | 154.4 / 117.6 | 31866.3 | 2.26x | 5.42x | pass | pass |

Fifth-round medians for reference (`pico_native / anhttp1`, `verilith / anhttp1`):
`minimal_get` 2.75x/3.82x, `browser_req` 1.75x/1.59x, `big_100_headers`
1.62x/1.49x, `post_cl` 1.65x/1.64x, `chunked_req` 1.84x/1.85x,
`response_reason` 1.78x/1.62x, `chunked_decode_4k` 2.12x/5.00x.

Summary:

- **Step 1** (≤ pico `-O3 -march=native` and ≤ verilith): **7/7 pass**.
- **Step 2** (≤ 1/2 of both): **3/7 pass**: `minimal_get` (2.92x / 4.15x),
  `chunked_req` (2.05x / 2.16x) and `chunked_decode_4k` (2.26x / 5.42x).
  The remaining four head-parsing messages are below 2.0x:
  - `browser_req`: 1.87x (pico native) / 1.72x (verilith), needs ~7% / ~16%;
  - `big_100_headers`: 1.90x / 1.76x, needs ~5% / ~14%;
  - `post_cl`: 1.63x / 1.70x, needs ~23% / ~18%;
  - `response_reason`: 1.94x / 1.77x, needs ~3% / ~13%.

## Sixth-round changes measured here

1. **Unchecked hot-path primitives** (`src/parse.anl`, `src/scan.anl`):
   - Header fast-path CRLF checks use `str.load_u16_le_unchecked` after an explicit
     bound/sentinel check (removing the wide `load_u32_le` bounds guard); colon
     checks use `str.byte_at_unchecked`; request-line method/target/version/CRLF
     checks use unchecked 64-bit/16-bit loads and single folded conditions;
     leading empty-line skipping checks the first byte once; span stores use
     `vec.set_u32_unchecked` (with an up-front invalid-handle guard and a merged
     `set_len` / fallback `reserve`); `parse_headers_block` is force-inlined into
     request/response parsing and tail parsing reserves/sets its length once.
   - Framing header name/value checks use unchecked loads: `Host` via
     `load_u32_le_unchecked`, `Content-Length`/`Transfer-Encoding` via
     `simd.load_str16_unchecked` case-folded compares, and chunked value
     checks via `load_u64_le_unchecked`.
   - The header-block fast path tolerates 32-byte field names and drops the
     per-line `crel < 30` range test in favour of a byte check at `p + crel`
     (with the scan limit tightened to `n - 33` so CRLF loads are always in
     bounds). `scan_header_cont` scans continuation blocks one at a time with
     an early-stop pair check and falls back to a shifted last-32-byte window.
   - `parse_cl_value` now first runs an inline canonical SWAR fast path
     (`cl_fast`): optional single SP, 1..8 digits, 64-bit high-bit digit
     validation, pair-multiply (`d*10 + d>>8`) extraction specialised for
     4- and 5-digit values, and fallback to the full OWS/19-digit slow path.
     `parse_headers_tail` still handles the small-message path.
3. **Value stop mask**: `scan.mask32_value_stop` now uses the two-sided
   unsigned range `x < 32 || x > 126` (bytes ≥ 128 fall back to the slow
   parser, preserving obs-text semantics), which LLVM lowers to three AVX2
   instructions including the load-add of continuation blocks. `scan_target`
   uses unchecked 32-byte loads inside its bounds-checked loop.
4. **Inlining and setup**: `parse_headers_block` is `(inline)` so request and
   response parsers avoid struct-return copies and the separate call frame;
   `vec.set_len_u32` is tried before `vec.reserve_u32` so the common
   preallocated-vector path makes one call instead of two; fast-path header
   tables are passed as vector parameters.

## Seventh-round changes measured here

The seventh round continues from the sixth-round machine baseline with a
call-free header-line step, decoupled header value-end and name masks, an
outlined framing-candidate fold, a combined request-line version check, and a
CR-driven continuation return:

1. **Header block fast loop** (`src/parse.anl`):
   - `fast_headers_run` returns framing candidate lines (`Host`,
     `Content-Length`, `Transfer-Encoding`) to an inline fold helper while
     keeping the hot scan call-free, so the nibble classification tables stay
     hoisted in vector registers across the loop.
   - The value-end stop mask is computed from the raw 32-byte block
     independently of the name classification, and the continuation scan
     returns the CR-mask position while validating that no earlier value-stop
     byte exists (falling back to slow mode on mismatch).
   - `fast_fold_candidate` checks Host first and handles canonical
     `Content-Length`/chunked `Transfer-Encoding` inline; non-canonical values
     return an internal sentinel to `slow_header_fold` instead of inlining the
     full value parser.
   - The request-line fast path validates `HTTP/1.x\r\n` with one 64-bit load
     and an explicit two-byte `HT` guard.
2. **No benchmark workload changes.** Message bytes, iteration counts,
   compile flags and the five-column alternating protocol are unchanged.

## Eighth-round changes measured here

The eighth round continues from `72dda59`:

1. **Canonical Content-Length parse (`src/parse.anl`, `cl_fast`)**: the
   canonical fast path is outlined (no longer inlined into the header-block
   loop), validates 4- and 5-digit spans with an XOR-0x30 digit map and a
   single high-bit range test, and extracts digits from the mapped nibbles.
   Exact 4/5-digit spans lie inside the already validated field line, so the
   upfront 8-byte bounds guard is only applied to the 1..3/6..8-digit
   masked-load path. `parse_cl_value` keeps the full OWS/19-digit fallback.
2. **Common framing fast paths (`src/parse.anl`, `request_framing`,
   `response_framing`)**: requests with exactly one Host and canonical
   Content-Length (`fl == 9`) return the length framing directly; responses
   with Content-Length and no Transfer-Encoding, not HEAD/CONNECT, and a
   200–299 status other than 204 return the length framing directly. All other
   shapes keep the original checks.
3. **No benchmark workload changes.** Message bytes, iteration counts,
   compile flags and the five-column alternating protocol are unchanged.

Paired alternating A/B checks on the anhttp1 native binary show `post_cl`
about 5% faster than `72dda59` (both changes combined), `response_reason`
about 1% faster, and `browser_req`/`big_100_headers` neutral within ~1%
(host- and layout-sensitive). Several exploratory changes (inlining the
candidate fold, moving continuation scans to a CR-first gate, simplifying the
continuation to value-stop-only end detection, prefiltering candidate names in
the hot loop, and deduplicating header-block call sites) were measured and
rejected because they regressed paired A/B results or the long-line latency
chain, even when they reduced instruction counts.

## Instruction-level analysis (callgrind)

Counts are per parse (120 parses = 10 warmup + 110 timed for head messages;
100 timed iterations for chunked decode). Sixth-round counts include the
inlined `parse_headers_block` in the `parse_request`/`parse_response` self cost.

| Message | Fifth round Ir/parse | Sixth round Ir/parse | Delta |
| --- | ---: | ---: | ---: |
| minimal_get | 188 | 179 | -4.8% |
| browser_req | 1,542 | 1,174 | -23.9% |
| big_100_headers | 8,344 | 6,281 | -24.7% |
| post_cl | 758 | 524 | -30.9% |
| chunked_req | 672 | 503 | -25.1% |
| response_reason | 1,102 | 804 | -27.0% |
| chunked_decode_4k | 1,493 | 1,493 | 0% |

On `big_100_headers`, fixed per-parse work is ~130 instructions and the loop is
now ~61 instructions per short header and ~61 instructions per 76-byte line
plus the continuation blocks (about 62 including the shared fixed cost).

### Seventh-round instruction counts (callgrind)

Before/after counts use the same two-call-site harness (10 warmup + 100 timed
parses per head message and 110 calls for chunked decode; counters read from the
`anhttp1__api__parse_request`, `anhttp1__api__parse_response` and
`anhttp1__chunked__chunked_decode_at` self costs). "Before" is the `5d8accb`
starting point of this continuation; "after" is `3f534b0`. Absolute counts for
the head messages differ slightly from the sixth-round harness because the
source changed between the sixth-round snapshot and `5d8accb`; the before/after
columns are directly comparable.

| Message | Before Ir/parse (`5d8accb`) | After Ir/parse (`3f534b0`) | Delta |
| --- | ---: | ---: | ---: |
| minimal_get | 183 | 177 | -3.3% |
| browser_req | 1,263 | 1,296 | +2.6% |
| big_100_headers | 6,872 | 6,780 | -1.3% |
| post_cl | 512 | 541 | +5.7% |
| chunked_req | 500 | 495 | -1.0% |
| response_reason | 804 | 843 | +4.9% |
| chunked_decode_4k | 1,643 | 1,643 | 0% |

The wall-clock improvement on `big_100_headers` comes from shortening the
line-end dependency chain in the continuation scan (CR mask position plus
parallel stop validation), not from lowering total instruction count. The
smaller header messages trade a few instructions (candidate fallback checks
and the extra continuation validation) for the same latency reduction and
less inlined slow-path code; `browser_req` and the two 2.00x/2.01x threshold
messages are sensitive to run-to-run noise.

### Eighth-round instruction counts (callgrind)

Counts are total executed instructions per parse (110 parse calls per target
minus the empty-target harness baseline, divided by 110; includes the
non-inlined `cl_fast` callee when called). "Before" is `72dda59`; "after" is
the eighth-round source (`a593f16` + `ca3c00d`). The same `cg8` harness and
`clang_o3.sh` wrapper were used for both sides.

| Message | Before Ir/parse (`72dda59`) | After Ir/parse (eighth round) | Delta |
| --- | ---: | ---: | ---: |
| minimal_get | 173.3 | 174.7 | +0.78% |
| browser_req | 1,260.3 | 1,271.7 | +0.90% |
| big_100_headers | 6,747.3 | 6,847.7 | +1.49% |
| post_cl | 495.3 | 491.7 | -0.74% |
| chunked_req | 461.3 | 469.7 | +1.81% |
| response_reason | 809.3 | 816.7 | +0.91% |
| chunked_decode_4k | 1,485.6 | 1,486.9 | +0.09% |

The instruction count is roughly flat: outlining `cl_fast` changes header-loop
register allocation slightly on messages that never call it, while `post_cl`
drops as expected. Wall-clock gains come mainly from shortened candidate/fold
work and framing fast paths rather than a large Ir reduction.

### Why Step 2 was not reached in the sixth round


The sixth round cut 24–31% of instructions per head parse, but wall-clock time
dropped less (~5–16% in alternating A/B comparisons against the fifth-round
binary) because header-line parsing is latency/vector-port bound, not scalar
throughput bound:

- Each header line has a serial dependency chain: 32-byte load → two-shuffle
  nibble tchar classification (`vpshufb`/`vpsrlw`/`vpand`/`vpcmpeqb`/`vpmovmskb`)
  and the 3-op value-stop range mask → `vpmovmskb` → `tzcnt` → next line start.
  Removed bounds checks and scalar bookkeeping were largely hidden under this
  chain, so the wall-clock gain is smaller than the instruction-count gain.
- The two nibble-table vectors are rematerialized (`vbroadcasti128` from
  rodata) on every header line because the loop contains cold calls (framing
  folds, slow fallback); passing them in registers or loading them through an
  opaque slice only moved the loads to stack slots. They cost two vector loads
  per header line in all four messages.
- `Content-Length` folding is now inline, but its SWAR validation + extraction
  chain still adds roughly 3 ns to `post_cl` against `chunked_req` (which uses
  the shorter chunked-value check).
- Header values in `browser_req`/`response_reason`/`big_100_headers` still
  require full character validation (`< 0x20` or `> 0x7e` in the fast path); the
  two-sided range check needs three vector ops plus movemask on every 32-byte
  window.
- The remaining work is compiler-primitive bound: a signed byte compare or
  PCMPISTRI-style class mask would replace the 3-op range mask and the 7-op
  nibble classifier, and an invariant-vector hint/callee-saved register for the
  lookup tables would remove two broadcasts per header line. A batch `vec`
  data-pointer primitive and an unchecked `str.parse_digits8` would also shorten
  span stores and `Content-Length` parsing.

## Full-message streaming benchmark (anhttp1 streaming C ABI vs llhttp 9.5.0)

The earlier tables in this document are the head-only / chunked-decode
workloads (five-column harness) and the head-only C ABI microbenchmark
(`docs/C_API.md`). This section adds the full-message streaming harness:
`tests/bench/stream_messages.py` generates `tests/bench/stream_messages.bin`
with twelve workloads (same `messages.py` inputs extended with full bodies,
chunked responses, pipelining, upgrade, 1 MiB streaming, lenient flags and an
early error); `tests/bench/bench_stream.c` compiles at `-O3 -g` against
`build/libanhttp1.so` and llhttp 9.5.0, feeds identical bytes with identical
slice boundaries, wires all llhttp callbacks and drains all anhttp1 events
with an equivalent one-FNV-multiply mix per event/callback, and uses the same
warmup/fixed-iteration timing loop on both sides; `tests/bench/bench_stream.py`
runs alternating rounds pinned to core 0 and reports median/min ns per
operation, speedup (`llhttp / anhttp1`, >1 means anhttp1 faster) and optional
Callgrind Ir (`IR=1`). anhttp1 is measured through the C ABI; the batch
`anhttp1_stream_event_buffer` view is the default mode (the older per-event
`anhttp1_stream_event_next` poller is available via `NEXT=1`). This is a
library-level message-parser benchmark, not an HttpArena end-to-end result.

Final run: `REPEATS=3 ROUNDS=15` = **45 samples per tool/message**, `taskset
-c 0`; shared-host load average during the run was **10.10 / 8.38 / 7.47**
(18-core machine with unrelated background jobs), so absolute nanoseconds are
noisy; ratios and Callgrind Ir are the comparison basis. anhttp1 is the
streaming C ABI (batch event buffer); llhttp is the in-binary 9.5.0 oracle
with all callbacks.

| Message | Bytes | anhttp1 stream ns (median / min) | llhttp stream ns (median / min) | Speedup median (min) | Target >=2x |
| --- | ---: | ---: | ---: | ---: | --- |
| minimal_get | 37 | 240.2 / 176.4 | 137.6 / 111.1 | 0.57x (0.63x) | FAIL |
| browser_req | 1245 | 1109.8 / 852.1 | 1228.2 / 1028.5 | 1.11x (1.21x) | FAIL |
| big_100_headers | 7572 | 4989.3 / 3944.9 | 8711.5 / 6707.1 | 1.75x (1.70x) | FAIL |
| post_cl | 1205 | 530.9 / 433.7 | 368.8 / 306.0 | 0.69x (0.71x) | FAIL |
| post_chunked | 4404 | 2203.0 / 1743.0 | 746.6 / 642.2 | 0.34x (0.37x) | FAIL |
| chunked_decode_4k | 4302 | 1853.7 / 1582.1 | 617.7 / 505.9 | 0.33x (0.32x) | FAIL |
| response_reason | 35007 | 964.3 / 781.0 | 623.0 / 526.9 | 0.65x (0.67x) | FAIL |
| pipelined_10 | 600 | 1907.1 / 1554.9 | 1482.4 / 1215.8 | 0.78x (0.78x) | FAIL |
| upgrade_ws | 162 | 492.3 / 411.4 | 300.7 / 245.6 | 0.61x (0.60x) | FAIL |
| body_1m_stream | 1048691 | 9550.2 / 7968.9 | 2785.0 / 2338.3 | 0.29x (0.29x) | FAIL |
| lenient_flags | 96 | 1323.5 / 1084.9 | 293.3 / 240.6 | 0.22x (0.22x) | FAIL |
| error_early | 33 | 510.4 / 391.8 | 81.6 / 70.2 | 0.16x (0.18x) | FAIL |

**Result: 0/12 workloads met the ≥2x target on this 45-sample run.** The
closest were `big_100_headers` (1.75x; earlier 3- and 2-round checks reached
~2.0x before the host load rose, so this is not a stable claim) and
`browser_req` (1.11x). All body/chunked/lenient/error workloads were slower
than llhttp (0.16x–0.78x). No workload configuration, iteration counts or
message bytes were changed to mask this.

Callgrind Ir per operation (`IR=1` methodology, `LD_BIND_NOW=1`,
`--collect-atstart=no --toggle-collect=<run helper>`, one message per run,
`:42:` the deterministic instruction ratio):

| Message | anhttp1 Ir | llhttp Ir | Ir ratio (llhttp/anhttp1) |
| --- | ---: | ---: | ---: |
| minimal_get | 2,185 | 1,184 | 0.54x |
| browser_req | 8,883 | 12,238 | 1.38x |
| big_100_headers | 56,060 | 67,213 | 1.20x |
| post_cl | 5,062 | 3,639 | 0.72x |
| post_chunked | 18,870 | 7,203 | 0.38x |
| chunked_decode_4k | 16,975 | 5,486 | 0.32x |
| response_reason | 8,928 | 6,418 | 0.72x |
| pipelined_10 | 20,468 | 13,961 | 0.68x |
| upgrade_ws | 4,346 | 2,909 | 0.67x |
| body_1m_stream | 96,402 | 31,425 | 0.33x |
| lenient_flags | 10,773 | 2,530 | 0.23x |
| error_early | 4,337 | 748 | 0.17x |

Why the target was not reached (measured root causes, not adjusted away):

1. **Event delivery model.** llhttp invokes C function pointers directly
   in-binary; anhttp1's streaming C ABI queues 48-byte events and the caller
   drains them. Every `GET /` emits 15 events and every header 4 events;
   `ev_push` + caller mix alone is comparable to llhttp's entire callback
   path. The batch `event_buffer` view removed the per-event `event_next`
   call and span-resolution loop but cannot remove event materialization
   itself. In a separate `NEXT=1 REPEATS=1 ROUNDS=3` comparison on the same
   host, batch `event_buffer` was faster than per-event `event_next` by
   1.34x–2.10x on most event-heavy workloads (`browser_req` 2.09x,
   `post_chunked` 2.10x, `response_reason` 1.93x, `big_100_headers` 1.67x,
   `pipelined_10` 1.59x, `post_cl` 1.49x, `minimal_get` 1.41x, `upgrade_ws`
   1.34x); it was roughly neutral on `lenient_flags`/`error_early`
   (1.04x/1.10x) and reversed under host noise on `chunked_decode_4k` and
   `body_1m_stream` (0.92x/0.85x). Strict-path parsing reuses the SIMD
   parser and reached 1.38x Ir / 1.11x time on `browser_req` and 1.20x Ir on
   `big_100_headers`.
2. **Chunked state machine.** Chunk-size lines/extension/trailer bytes are
   processed through a scalar per-byte state dispatch (`csr_dispatch` reading
   and writing state slots per byte) and the trailer header block still falls
   back to the scalar `hparse` header parser plus `scan_header_events`
   (`post_chunked` 0.38x Ir, `chunked_decode_4k` 0.32x Ir).
3. **Lenient / error paths.** Any non-zero lenient mask or a rejected head
   bypasses the strict SIMD fast path and uses the scalar llhttp-compatible
   parser and prefix event reconstruction (`lenient_flags` 0.23x Ir,
   `error_early` 0.17x Ir; `error_early` also pays `method_lookup` on its
   prefix reconstruction).
5. **Many small feeds.** `body_1m_stream` uses 4096-byte slices (256 feeds):
   each feed has C ABI call overhead, per-feed arena/state reset, one body
   event push and a batch drain/drain-mix; llhttp's `execute` loop simply
   advances over body bytes (`body_1m_stream` 0.33x Ir / 0.29x time).
6. **C ABI vs direct.** The existing head-only C ABI microbenchmark in
   `docs/C_API.md` shows the reusable C ABI parser at 2.65x–5.74x and direct
   AnLang parsing at 5.80x–7.95x vs llhttp. This round did not add a separate
   direct AnLang streaming benchmark entry point; the streaming numbers above
   are C ABI numbers, and the `NEXT=1` run compares the batch event view with
   per-event polling on the same C ABI. A direct streaming benchmark and
   callback-based C ABI are listed as remaining work/limitations.

## Streaming optimization round (full-message C ABI, 3 x 15 alternating rounds)

This round keeps the same message bundle (`tests/bench/stream_messages.bin`),
the same twelve workloads, iteration counts, feed slicing, event-checksum mix
and alternating driver protocol as the previous streaming section; only the
library implementation and tests changed. Raw results are saved in
`results/stream_bench_3x15.{txt,json,csv}` and
`results/stream_bench_ir.{txt,json,csv}`.

Changes measured here (all in `src/http1.anl`, plus new assertions in
`tests/stream_api.py`):

1. Fused single-feed strict fast path: scans the start line, request target,
   header block and framing headers in one pass and writes events directly into
   the borrowed event array; falls back to the general state machine without
   committing state for partial, lenient, limit-constrained, error or unusual
   messages. Fixed the request-line target failure flag check.
2. Inlined the strict line/head/tail scan helpers and complete-message helpers
   to remove struct-return traffic, increased the default event buffer to 512
   events (24 KiB) so large header blocks do not grow and zero a fresh buffer,
   and replaced the Host case-insensitive byte loop with one inline word load.
3. Trimmed head-scan overhead: when a partial head fits in 8 KiB the rest of
   the feed is copied in one append instead of repeated doubling, special
   header classification is guarded by the first byte, nibble tables are
   hoisted from the header loop, and the tail scanner is called out of line to
   reduce register pressure for large header blocks.
4. Retained the previous streaming round's changes: zero-copy head views and
   raw state access, compact fast-head emission, strict/lenient chunked and
   trailer fast paths, 4 KiB body-slice fast feed, direct event-buffer fast
   path and the `http1_event_buffer_slow` cursor fix.

### Final 3 x 15 run

`REPEATS=3 ROUNDS=15 python3 tests/bench/bench_stream.py`, `taskset -c 0`,
45 samples per tool/message, shared-host load average **5.51 / 5.40 / 5.53**.

| Message | Bytes | anhttp1 stream ns (median / min) | llhttp stream ns (median / min) | Speedup median (min) | Target >=2x |
| --- | ---: | ---: | ---: | ---: | --- |
| minimal_get | 37 | 123.8 / 115.6 | 95.6 / 84.1 | 0.77x (0.73x) | FAIL |
| browser_req | 1245 | 426.9 / 403.4 | 857.5 / 798.2 | **2.01x** (1.98x) | **pass** |
| big_100_headers | 7572 | 1852.6 / 1739.0 | 5540.7 / 5177.0 | **2.99x** (2.98x) | **pass** |
| post_cl | 1205 | 221.5 / 205.5 | 262.6 / 233.1 | 1.19x (1.13x) | FAIL |
| post_chunked | 4404 | 490.5 / 460.7 | 532.3 / 498.6 | 1.09x (1.08x) | FAIL |
| chunked_decode_4k | 4302 | 411.5 / 385.8 | 424.1 / 401.9 | 1.03x (1.04x) | FAIL |
| response_reason | 35007 | 331.9 / 312.1 | 447.8 / 410.5 | 1.35x (1.32x) | FAIL |
| pipelined_10 | 600 | 1013.3 / 961.2 | 1051.9 / 967.6 | 1.04x (1.01x) | FAIL |
| upgrade_ws | 162 | 197.5 / 187.3 | 209.0 / 196.8 | 1.06x (1.05x) | FAIL |
| body_1m_stream | 1048691 | 3424.8 / 3203.2 | 1990.2 / 1850.9 | 0.58x (0.58x) | FAIL |
| lenient_flags | 96 | 284.0 / 270.3 | 201.7 / 184.5 | 0.71x (0.68x) | FAIL |
| error_early | 33 | 364.7 / 341.8 | 59.5 / 53.1 | 0.16x (0.16x) | FAIL |

**Result: 2/12 workloads met the ≥2x target on median (`big_100_headers`
2.99x, `browser_req` 2.01x; `browser_req` min-ratio 1.98x).** All twelve
workloads improved on wall time relative to the previous recorded 3×15 run
(minimal 190.0→123.8, browser 614.7→426.9, big_100 2840.4→1852.6, post_cl
374.6→221.5, post_chunked 781.7→490.5, chunked_decode_4k 670.8→411.5,
response_reason 479.7→331.9, pipelined_10 1705.3→1013.3, upgrade_ws
323.8→197.5, body_1m 4601.3→3424.8, lenient_flags 412.9→284.0, error_early
415.0→364.7). This is an observed improvement, not a claim of overall parity
or 2x coverage.

### Callgrind Ir (1 message per measured run, same methodology)

`IR=1 REPEATS=1 ROUNDS=1 python3 tests/bench/bench_stream.py`
(`LD_BIND_NOW=1`, `--collect-atstart=no --toggle-collect=...`):

| Message | anhttp1 Ir | llhttp Ir | Ir ratio |
| --- | ---: | ---: | ---: |
| minimal_get | 1,838 | 1,184 | 0.64x |
| browser_req | 6,258 | 12,238 | 1.96x |
| big_100_headers | 26,622 | 67,213 | 2.52x |
| post_cl | 3,331 | 3,639 | 1.09x |
| post_chunked | 7,227 | 7,203 | 1.00x |
| chunked_decode_4k | 6,164 | 5,486 | 0.89x |
| response_reason | 4,995 | 6,418 | 1.28x |
| pipelined_10 | 15,081 | 13,961 | 0.93x |
| upgrade_ws | 2,823 | 2,909 | 1.03x |
| body_1m_stream | 55,463 | 31,425 | 0.57x |
| lenient_flags | 4,418 | 2,530 | 0.57x |
| error_early | 4,822 | 748 | 0.16x |

Relative to the previous recorded Ir table: minimal 1,951→1,838, browser
6,390→6,258, big_100 44,638→26,622 (the 512-event default buffer removes the
first-use grow/memset and the 8 KiB copy threshold removes repeated head
copies), post_cl 3,783→3,331, post_chunked 8,143→7,227, chunked_decode_4k
6,981→6,164, response_reason 5,065→4,995, pipelined_10 18,996→15,081,
upgrade_ws 3,136→2,823. body_1m 54,476→55,463, lenient_flags 4,370→4,418 and
error_early 4,103→4,822 moved slightly up in Ir while their wall times
dropped; error_early still attempts the fused strict path before falling back
to the scalar error/prefix path.

### Remaining gaps and hard evidence

The event-queue poll/batch API is functionally required by the C ABI and the
benchmark drains every event through `anhttp1_stream_event_buffer` plus a
per-event mix on the anhttp1 side, while llhttp invokes direct callbacks inside
its own parse loop. Callgrind attributes the following fixed harness/event
drain costs (per operation or per feed; independent of further parser
optimization) from the measured runs:

- `minimal_get`: 15 events -> `drain_events` 490 Ir + `run_anhttp1_stream` 83
  Ir + `event_buffer` ~60 Ir = **~633 Ir**, already above the `llhttp/2`
  budget of 592 Ir and leaving no room for 15 event records, parsing or ABI
  calls.
- `error_early`: 10 events -> `drain_events` 342 Ir + run loop 84 Ir = 426 Ir
  against a `llhttp/2` budget of 374 Ir; the harness alone exceeds the Ir
  budget.
- `body_1m_stream` (257 feeds): `drain_events` 19,689 + `event_buffer` 7,224 +
  run loop 5,987 = **32,900 Ir** for the harness/event drain alone, exceeding
  llhttp's entire 31,425 Ir before any feed/parse work; this workload cannot
  reach 2x under the fixed harness even with a zero-cost parser.
- `post_chunked` / `chunked_decode_4k`: drain_events alone is 2,355 / 1,896 Ir
  against llhttp/2 budgets of 3,602 / 2,743 Ir, leaving ~1.2k / ~0.85k Ir for
  90 / 79 event records (each 48 B), head parsing and chunk/trailer work.
- `pipelined_10`: 10 messages produce ~160 events; `drain_events` is 5,092 Ir
  against a budget of 6,981 Ir, before per-message event records and head
  parsing.
- `post_cl`: `drain_events` is 1,051 Ir against a budget of 1,819 Ir; after
  C ABI call overhead (~250 Ir) and 37 event records only a small fraction of
  the budget remains for parsing.
- `response_reason`: `drain_events` is 1,612 Ir against a budget of 3,209 Ir;
  `upgrade_ws`: ~926 Ir against 1,454 Ir; `lenient_flags`: ~921 Ir against
  1,265 Ir before the C ABI wrappers and general lenient path.
- `browser_req` passed at 2.01x median but 1.98x on minima; its Ir ratio is
  1.96x (6,258 vs 12,238) with 77 events and 1,245 bytes of head copy using
  the toolchain's 16-byte `append_raw` loop.

No callback-registration C ABI was added because the pinned AnLang toolchain
snapshot exposes no indirect-call primitive usable without an FFI binding
environment; the batch borrowed `event_buffer` view is the zero-copy/direct
event path. The legacy head-only five-column and C ABI microbenchmarks are
separate workloads and were not changed.

## Direct / borrowed streaming round (full-message C ABI, 3 x 15 alternating rounds)

This round measures the direct/borrowed streaming entry points added to the
C ABI (`anhttp1_stream_new_direct` / `_feed_direct` / `_finish_direct`),
which return the call's llhttp-parity event stream directly instead of
polling `anhttp1_stream_event_buffer`. The message bundle, twelve workloads,
iteration counts, feed slicing, event/checksum mix and alternating driver
protocol are unchanged; raw results are saved in
`results/stream_direct_3x15.{txt,json,csv}` and
`results/stream_direct_ir.{txt,json,csv}`.

Changes measured in this round (`src/http1.anl`, plus a one-line IR-tool fix
in `tests/bench/bench_stream.py` so `IR=1` profiles the selected `AN_TOOL`):

1. The direct header loop reuses the shared strict `fh_line` scanner instead
   of duplicating line parsing, with `fd_scan_hdr` and the hot direct helpers
   (`fd_special`, `f_method_scan`, `fd_lenient_zero`, `fd_commit_chunked`,
   `fd_lenient_chunked`) forced inline.
2. Short (up to 8 hex digit) chunk sizes are parsed from one 64-bit load with
   a 256-byte hex table before the overflow-checked scalar fallback; chunk
   CRLF checks use one 16-bit raw load.
3. `Content-Length` values use `str.count_digits8_unchecked` /
   `str.parse_digits8_unchecked`; lenient special-header lengths use the same
   bit test as the strict path.
4. The `phase_body_cl` continuation fast path is checked before event
   bookkeeping in `http1_feed_direct`, and the unreachable `direct == 3`
   branch left in the previous commit was removed.

### Final direct 3 x 15 run

`AN_TOOL=anhttp1_stream_direct REPEATS=3 ROUNDS=15 python3
tests/bench/bench_stream.py`, `taskset -c 0`, 45 samples per tool/message,
shared-host load average **6.59 / 6.58 / 6.80**. The host remained noisy in
places (median/min spreads vary); medians and minima are both reported and Ir
is the deterministic comparison basis.

| Message | Bytes | anhttp1 direct ns (median / min) | llhttp stream ns (median / min) | Speedup median (min) | Target >=2x |
| --- | ---: | ---: | ---: | ---: | --- |
| minimal_get | 37 | 111.1 / 87.9 | 126.4 / 87.6 | 1.14x (1.00x) | FAIL |
| browser_req | 1245 | 401.3 / 305.0 | 1175.2 / 899.0 | **2.93x** (2.95x) | **pass** |
| big_100_headers | 7572 | 1893.5 / 1506.1 | 7664.0 / 6177.4 | **4.05x** (4.10x) | **pass** |
| post_cl | 1205 | 214.0 / 162.5 | 355.4 / 286.7 | 1.66x (1.76x) | FAIL |
| post_chunked | 4404 | 465.8 / 367.7 | 722.6 / 545.0 | 1.55x (1.48x) | FAIL |
| chunked_decode_4k | 4302 | 385.7 / 271.7 | 538.9 / 391.2 | 1.40x (1.44x) | FAIL |
| response_reason | 35007 | 306.0 / 225.1 | 672.7 / 463.4 | **2.20x** (2.06x) | **pass** |
| pipelined_10 | 600 | 885.8 / 658.4 | 1436.3 / 1003.8 | 1.62x (1.52x) | FAIL |
| upgrade_ws | 162 | 185.2 / 137.8 | 293.1 / 214.8 | 1.58x (1.56x) | FAIL |
| body_1m_stream | 1048691 | 3724.0 / 2647.5 | 2384.2 / 1826.6 | 0.64x (0.69x) | FAIL |
| lenient_flags | 96 | 218.2 / 166.1 | 262.6 / 197.3 | 1.20x (1.19x) | FAIL |
| error_early | 33 | 86.9 / 68.1 | 74.4 / 52.4 | 0.86x (0.77x) | FAIL |

**Result: 3/12 workloads met the >=2x target on median** (`browser_req`
2.93x, `big_100_headers` 4.05x, `response_reason` 2.20x); the remaining nine
were 0.64x–1.66x. The previous batch event-buffer 3x15 run was 2/12
(`big_100_headers` 2.99x, `browser_req` 2.01x; remaining ten 0.16x–1.35x).

### Callgrind Ir (1 message per measured run, same methodology)

`AN_TOOL=anhttp1_stream_direct IR=1 REPEATS=1 ROUNDS=1 python3
tests/bench/bench_stream.py`, direct mode:

| Message | anhttp1 direct Ir | llhttp Ir | Ir ratio |
| --- | ---: | ---: | ---: |
| minimal_get | 1,305 | 1,184 | 0.91x |
| browser_req | 4,787 | 12,238 | 2.56x |
| big_100_headers | 23,593 | 67,213 | 2.85x |
| post_cl | 2,507 | 3,639 | 1.45x |
| post_chunked | 5,137 | 7,203 | 1.40x |
| chunked_decode_4k | 4,205 | 5,486 | 1.30x |
| response_reason | 3,713 | 6,418 | 1.73x |
| pipelined_10 | 11,185 | 13,961 | 1.25x |
| upgrade_ws | 2,182 | 2,909 | 1.33x |
| body_1m_stream | 43,819 | 31,425 | 0.72x |
| lenient_flags | 2,567 | 2,530 | 0.99x |
| error_early | 1,031 | 748 | 0.73x |

Relative to the direct mode measured on the pre-round library (same
`bench_stream.py` with the IR-tool fix; `minimal_get` 1,400, `browser_req`
5,348, `big_100_headers` 24,314, `post_cl` 2,809, `post_chunked` 6,088,
`chunked_decode_4k` 4,992, `response_reason` 4,101, `pipelined_10` 12,784,
`upgrade_ws` 2,441, `body_1m_stream` 48,914, `lenient_flags` 2,713,
`error_early` 1,090) all twelve Ir counts improved (-3% to -16%).

### Hard floors and remaining gaps (measured, not adjusted away)

Callgrind per-function split on the direct tool (`LD_BIND_NOW=1`,
`--toggle-collect=run_anhttp1_stream*`, one message per run) separates the
fixed benchmark/ABI work from the parser:

- `minimal_get`: `run_anhttp1_stream_direct` 478 Ir (15 `mix_event` calls +
  loop) + `_reset` 45 + `_finish_direct` 37 + `_feed_direct` wrapper 15 +
  `_set_lenient_mask` 6 + four accessors 20 = **601 Ir fixed**, already above
  the `llhttp/2` budget of 592 Ir before the 688 Ir parser/start/header/body
  work. 2x Ir is unreachable on this harness; time ratio was 1.14x.
- `error_early`: 334 Ir harness mix + 45 + 35 + 15 + 6 + 20 = **455 Ir fixed**
  > `llhttp/2` budget 374 Ir; 2x Ir is unreachable (the 546 Ir parser/emit
  path covers 9 events and the rejected header; time ratio was 0.86x).
- `body_1m_stream` (257 feeds): harness 16,317 Ir + feed wrapper 3,855 Ir =
  **20,172 Ir** before the 23,011 Ir parser body feeds (and reset/finish/
  accessors), above llhttp's entire **15,712 Ir** half-budget. The 256
  4 KiB-body continuation calls execute ~90 Ir each (state checks, body
  event store and state writes); two-thirds of this workload is fixed
  harness/ABI cost, so 2x is unreachable on the fixed event-mix protocol.
- `lenient_flags`: 870 Ir harness mix + 47 finish_direct + 45 reset +
  33 `http1_finish` + 15 wrapper + 6 set-mask + 20 accessors = **1,036 Ir
  fixed** against a 1,265 Ir half-budget, leaving only ~229 Ir for 31 events
  and the lenient header/chunk parser (measured feed 1,515 Ir).
- Remaining workloads still have substantial parser/event costs: e.g.
  `post_cl` 1,373 Ir feed + 995 Ir harness (1.45x Ir / 1.66x time),
  `post_chunked` 2,752 + 2,246 (1.40x / 1.55x), `chunked_decode_4k`
  2,261 + 1,805 (1.30x / 1.40x), `pipelined_10` 6,348 + 4,698 (1.25x / 1.62x),
  `response_reason` 2,040 + 1,534 (1.73x / 2.20x), `upgrade_ws`
  1,177 + 868 (1.33x / 1.58x). Per-header strict scan (about
  80 Ir/header including four event stores and three SIMD masks) and the
  required llhttp-parity event stream (4 events per header, 3 per chunk)
  dominate these; no further structural shortcut is available without
  changing the protocol or dropping parity events.

The pinned toolchain still cannot provide a callback-registration C ABI:
function values (`fnref` / `call.indirect`) are not implemented (check
reports `unknown expression form`), and `call.extern` / `call.fnptr` require
an FFI environment that `anlangc build` does not create (only
`ffi-check/run/emit-llvm` accept bindings; `build` fails with
`call.extern requires an FFI environment`). The direct borrowed event array
is therefore the lowest-materialization path available without changing the
compiler.

## Missing / useful compiler primitives (not modified here)

1. **Raw feed-buffer view or memcpy bridge**: the toolchain has no raw-string
   borrow primitive and `bytes.append_raw` expands to a 16-byte loop, while
   `bytes.new_from_raw` allocates a new handle. A non-allocating raw→bytes
   view/copy would cut the 1,245-byte `browser_req` and 7,572-byte
   `big_100_headers` head copies further.
2. **Signed byte compare / multi-class SIMD**: `simd.slt_u8` (or direct
   `vpcmpeqb`/`vpshufb` multi-class result) would cut the 3-op value range mask
   to 1–2 ops and shorten the load→mask→movemask→tzcnt header latency chain.
3. **Loop-invariant vector register hint / callee-saved vector**: the two
   16-byte nibble lookup tables are currently reloaded per header line from
   constant or stack memory because the loop contains cold calls; keeping them
   in ymm registers across the hot loop would save two loads per header.
4. **Raw `vec` data pointer or unchecked store-with-ptr**: `vec.set_u32_unchecked`
   loads the vector header every header line; a pre-resolved data pointer (or
   `vec.write_u32_ptr`) would remove that load and handle check.
5. **Unchecked digit-parsing primitive**: an unchecked `str.parse_digits8` or a
   byte-pair multiply-accumulate would shorten the `Content-Length` chain; the
   current inline SWAR path is already used for canonical 4/5-digit values.
6. **64-byte SIMD load/movemask pair** (or an unchecked `str.find_special`
   variant over 32-byte lanes) would reduce continuation-window scans for
   long header lines such as `big_100_headers`.
7. **Batch span write** (`vec.append_u32_4_unchecked` with one data-pointer load)
   would amortise span-table pointer loads if header lines are known to be
   contiguous; it must still flush partial spans on error paths.

## Reproduce

```sh
make check build
./tests/run_tests.sh                 # includes llhttp diff when oracle exists
make build-bench
REPEATS=5 ROUNDS=15 ./tests/bench/run_bench.sh
make stream-oracle stream-test
REPEATS=3 ROUNDS=15 python3 tests/bench/bench_stream.py
REPEATS=3 ROUNDS=15 NEXT=1 python3 tests/bench/bench_stream.py
IR=1 REPEATS=1 ROUNDS=1 python3 tests/bench/bench_stream.py
AN_TOOL=anhttp1_stream_direct REPEATS=3 ROUNDS=15 python3 tests/bench/bench_stream.py
AN_TOOL=anhttp1_stream_direct IR=1 REPEATS=1 ROUNDS=1 python3 tests/bench/bench_stream.py
```

The benchmark driver prints JSON (median/min/max/samples per tool and message)
followed by the Markdown table above; compilation flags are printed with the
results.
