# anhttp1 Benchmark Report

## Environment and compiler flags

- Machine: Intel(R) Core(TM) Ultra 5 125H (Linux 6.14.0-37-generic, x86_64)
- rustc / cargo: 1.100.0 (0ef1bc386 2026-11-09), cargo 1.100.0
- clang: Ubuntu clang 18.1.3 (1ubuntu1)
- AnLang toolchain snapshot: `/home/zwy/projects/anhttp1-refs/toolchain/anlangc`
  with stdlib `/home/zwy/projects/anhttp1-refs/toolchain/std` (this snapshot
  includes unchecked SIMD loads, byte-wise vector shifts, `shuffle_u8` nibble
  helpers, and the compact mutable `bytes.*` buffer primitives)
- `CPU ?= native` (anlangc `--cpu native`; `build-baseline` uses `--cpu baseline`)

Binary compilation parameters (`make build-bench`):

| Binary | Source | Compiler flags |
| --- | --- | --- |
| `build/bench_pico` | `tests/bench/bench_pico.c` + picohttpparser.c | `clang -O3` |
| `build/bench_pico_native` | same | `clang -O3 -march=native` |
| `build/cargo-bench/release/bench_verilith` | `tests/bench/bench_verilith.rs` | `cargo build --release --offline` with `RUSTFLAGS="-C target-cpu=native"` (`opt-level = 3`), path dependency `verilith-http 0.1.0` |
| `build/bench_anhttp1` | `tests/bench/bench_anhttp1.anl` | `anlangc build --cpu native`; `ANLANG_CLANG=scripts/clang_o3.sh` replaces the default `-O2` with `-O3`, preserves `--cpu`'s `-march=`, and marks the generated `anl_simd_load_str32` helper `alwaysinline` (see below) |
| `build/bench_anhttp1_baseline` | same | `anlangc build --cpu baseline` with the same wrapper |

`scripts/clang_o3.sh` is a build-time clang wrapper, not a compiler change. It
strips the default `-O2`, adds `-O3`, keeps `--cpu`'s `-march=` flag, and adds
`alwaysinline` to the generated 32-byte SIMD load helper in the temporary LLVM
IR. (The helper's slow-path `alloca` otherwise prevents LLVM from inlining it
at hot call sites.) The wrapper locates the IR file via the `-x ir` argument so
existing output paths do not confuse its patching step.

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

The benchmark body copy behavior is kept equivalent to the other tools: for
chunked decoding, pico does `memcpy(work, buf, len)` and verilith does
`work.copy_from_slice(buf)` per iteration. anhttp1's chunked API now takes a
compact `bytes` buffer instead of `std.vec` of `u32`. The benchmark allocates a
`bytes` buffer with a pristine copy in the second half and a work copy in the
first half (both prepared once before timing), restores the work half each
iteration with one `bytes.copy_within` of 4229 bytes (a memmove/memcpy-class
copy of the same length), resets the decoder state with the same three
`vec.set_u32` writes, and calls `chunked_decode(buf, len)`. Thus the timed loop
still performs one full 4229-byte byte copy per iteration; only the storage
representation changed from the old `vec` of 32-bit elements to bytes.

## Measurement protocol

- CPU pinning: `taskset -c 0`.
- Per benchmark program invocation: warmup 2000 iterations
  (`minimal_get` and other requests iterate 200000 times for messages shorter
  than 100 bytes, 100000 otherwise; chunked decode 20000), then print one
  `entry <idx> iters <n> ns <elapsed>` line.
- Outer driver (`tests/bench/run_bench.py`): executes all five binaries in
  alternating forward/reverse order. `ROUNDS=15` rounds per pass;
  `REPEATS=3` passes (3 × 15 = **45 samples per tool/message**). Each sample is
  converted to ns/request; the reported value is the **median / min** over the
  45 samples. The final run used:
  ```sh
  REPEATS=3 ROUNDS=15 ./tests/bench/run_bench.sh
  ```
- MB/s = message bytes / anhttp1 median ns × 1000.
- Ratios in the table are `pico_native / anhttp1` and `verilith / anhttp1`
  (larger is faster for anhttp1). Step 1: anhttp1 native ≤ both pico
  `-O3 -march=native` and verilith. Step 2: anhttp1 native ≤ 1/2 of both.

## Final results (3 × 15 alternating rounds, median / min ns per request)

| Message | Bytes | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | Step 1 | Step 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 31.4 / 25.4 | 36.6 / 28.1 | 51.2 / 38.0 | 26.7 / 19.9 | 70.5 / 52.1 | 1385.0 | 1.37x | 1.92x | pass | fail |
| browser_req | 1245 | 605.1 / 489.2 | 387.8 / 289.3 | 352.8 / 267.1 | 279.2 / 209.2 | 919.2 / 686.0 | 4458.5 | 1.39x | 1.26x | pass | fail |
| big_100_headers | 7572 | 3321.5 / 2464.1 | 2135.0 / 1607.8 | 1939.9 / 1481.8 | 1510.0 / 1131.2 | 5540.9 / 4078.2 | 5014.7 | 1.41x | 1.28x | pass | fail |
| post_cl | 1205 | 125.2 / 95.4 | 111.1 / 83.6 | 117.2 / 87.3 | 91.2 / 69.2 | 330.2 / 245.6 | 13211.6 | 1.22x | 1.29x | pass | fail |
| chunked_req | 4404 | 123.2 / 92.9 | 116.8 / 91.2 | 127.5 / 95.8 | 83.7 / 62.7 | 330.5 / 241.6 | 52591.9 | 1.40x | 1.52x | pass | fail |
| response_reason | 440 | 254.9 / 193.5 | 235.8 / 176.1 | 215.6 / 164.3 | 178.5 / 134.3 | 662.0 / 502.1 | 2464.4 | 1.32x | 1.21x | pass | fail |
| chunked_decode_4k | 4229 | 297.9 / 229.5 | 298.0 / 223.1 | 719.3 / 541.4 | 284.7 / 212.8 | 280.5 / 207.6 | 14854.3 | 1.05x | 2.53x | pass | fail |

Summary:

- **Step 1** (≤ pico `-O3 -march=native` and ≤ verilith): **7/7 pass**.
  The six head-parsing messages remain faster than both references;
  `chunked_decode_4k` now passes as well (1.05x pico native, 2.53x verilith).
- **Step 2** (≤ 1/2 of both): **0/7 pass**. Head parsing is 1.22–1.41x pico
  native and 1.21–1.92x verilith; `chunked_decode_4k` is 1.05x pico native and
  2.53x verilith. The remaining gaps are documented below with instruction
  counts and primitive limits.
- Noise is substantial on this machine (per-run medians moved by ~10–20%);
  the 45-sample median/min above is the reference run. pico `-O3` (without
  `-march=native`) is noticeably slower than the native build on SIMD-header
  inputs, which is why both pico columns are reported.

## Fourth-round changes measured here

1. **Header hot path** (`src/scan.anl`, `src/parse.anl`):
   - tchar field names are classified with a two-level nibble table using
     `simd.shr_u8` + two `simd.shuffle_u8` lookups (the `pshufb` zero-lane
     behavior handles bytes ≥ 0x80 without masking); the first non-tchar byte
     is checked with one bit test instead of a separate colon mask and
     `ctz`/compare.
   - 32-byte header blocks use `simd.load_str32_unchecked` where bounds are
     proven; continuation scans are unrolled two blocks at a time and compute
     both stop masks before branching; the final partial window reuses the
     last 32 bytes with a shifted mask.
   - leading SP and trailing-space checks reuse the SP mask; CRLF/OWS checks
     share a compact finish helper; the loop uses early returns instead of a
     `done` flag.
   - framing folds and `vec.append_u32_4` span stores stay in the same pass.
2. **Chunked decoder** (`src/chunked.anl`): replaced the `std.vec` of `u32`
   byte elements with the compact `bytes` buffer. The one-shot fast path uses
   a 16-byte SIMD load (`simd.load_str16_unchecked`) for the size line and CR
   search, validates digit-only chunk sizes with a vector range mask, extracts
   up to 3-digit values directly from the XMM register (`simd.extract`), copies
   payloads with `bytes.copy_within` (with an inline 256-byte fast path), and
   validates trailer lines with a 16-byte SIMD mask fast path. The general
   22-state strict state machine is unchanged semantically and uses
   `bytes.get_u8`/`bytes.copy_within` for incremental/split inputs.
3. **Benchmark harness**: chunked buffer uses `bytes` as above; see the copy
   note in the message-set section.

## Instruction-level analysis (callgrind)

Callgrind instruction counts are stable and explain the timings. Head counts
are per parse (100 timed iterations × 10 warmup = 110 parses, divided by 110);
the chunked count includes the per-iteration 4229-byte restore copy and
`chunked_decode` in the same 100-iteration loop (no warmup in the chunked
benchmark entry).

| Message | Parse function (incl.) instructions / parse | `parse_headers_block` instructions / parse | Notes |
| --- | ---: | ---: | --- |
| minimal_get | 369 (`parse_request`) | 198 | one tail-window header, result/framing overhead |
| browser_req | 2,266 (`parse_request`) | 1,972 | ~123 instr/header; long Cookie/UA continuation scans |
| big_100_headers | 12,546 (`parse_request`) | 12,376 | ~124 instr/header; 3 × 32 B loads per ~76 B line |
| post_cl | 936 (`parse_request`) | 765 | 6 headers + Content-Length parsing |
| chunked_req | 857 (`parse_request`) | 687 | TE name/value fast path |
| response_reason | 1,654 (`parse_response`) | 1,479 | ~123 instr/header + status/reason parse |
| chunked_decode_4k | 1,840 main + 430 libc memmove = 2,270 / iteration | — | restore copy 4229 B (libc memmove) + 16 chunk headers/payload copies; 256 B payload copies inline |

For comparison, the previous round measured `browser_req` 2,487, `big_100_headers`
13,845, `post_cl` 1,015, `chunked_req` 951, `response_reason` 1,765 and
`chunked_decode_4k` 7,975 instructions (with u32 buffer copies). The fourth-round
head changes reduce head instruction counts by ~6–10%; `big_100_headers` is
~124 instructions/header (down from ~137). The chunked decoder drops the u32
expansion/payload compaction cost, leaving a compact-byte copy and SIMD header
parse path.

### Head parsing breakdown (big_100_headers)

Per ~76-byte header line (~124 instructions/header):

- first 32-byte block load + nibble-table tchar classification (7 vector ops +
  movemask/bit test) + colon bit test;
- SP mask leading/trailing handling, control/DEL stop mask on the first block;
- two continuation 32-byte stop-mask loads (unrolled pair with a single branch);
- value-end checks (scalar CRLF load/compare, trailing-space fallback), span
  append (`vec.append_u32_4` ~15 instructions), and framing fold (~9
  instructions for common 12-byte names);
- loop/tail dispatch overhead.

The fast path falls back to `parse_one_header` for partial lines, tabs,
multi-space/trailing OWS, unusual tchars, or malformed input, so unusual shapes
remain fully strict at the cost of scalar parsing.

### Why Step 2 is not reached

1. **Header fixed per-line costs.** Even with 32-byte masks and the nibble
   table, `big_100_headers` spends ~124 instructions/header: ~15 for the
   `vec.append_u32_4` span write, ~9 for framing folding, ~10 loop/dispatch,
   ~20 for the two continuation blocks, and ~25 for first-block classification
   and CRLF/OWS checks. Reaching 2x pico on 100-header lines needs roughly
   ~95–100 instructions/header while keeping the same strict checks and result
   layout; the span vector layout and `std.vec` capacity checks are fixed by
   the public API and no unchecked span-store primitive exists.
2. **Small-message fixed costs.** `minimal_get` executes 369 instructions per
   parse (198 in `parse_headers_block`), dominated by the tail-window
   header parse, table loads, result struct packing, framing checks, and
   `vec.append_u32_4`; reaching the Step 2 target would require roughly half
   that fixed overhead, which is not available without a cheaper result/span
   representation and unchecked byte access.
3. **Chunked decode copy floor.** `chunked_decode_4k` is now 2,270
   instructions/iteration (1,840 main + 430 libc memmove), compared with pico's
   ~3,272 total instructions at equal timing: pico's `phr_decode_chunked` alone
   is ~2,335 instructions plus ~917 libc copy instructions. The anhttp1 loop
   still spends:
   - ~430 libc instructions for the single 4229-byte work-buffer restore
     `memmove` (required to match pico/verilith's per-iteration input copy);
   - ~16 × inline 256-byte payload copies (each ~16 vector moves plus ~10
     bounds checks in the `bytes.copy_within` wrapper);
   - per-chunk `bytes.as_string` view acquisition (the view is invalidated by
     the required in-place `copy_within`, so it cannot be kept across
     iterations under the documented `bytes` contract), SIMD size-line parse,
     CRLF validation, and loop control;
   - decoder state read/write/reset (`vec` handle checks).
   Step 2 would need the entire loop (including the work-buffer copy) below
   ~1,636 instruction-equivalents; the copy and per-chunk `bytes` API checks
   alone leave too little headroom. Achieving 2x pico would require either a
   faster string↔bytes copy primitive (libc-grade copy for `bytes.append_str`
   or an unchecked byte view) or an API change that avoids the per-iteration
   full-buffer restore copy, which would change the measured workload and is
   intentionally not done.

## Missing / useful compiler primitives (not modified here)

1. **Unchecked scalar byte access and faster string↔bytes bulk copy**:
   `str.byte_at`/`str.load_*_le` emit bounds checks in hot loops (the chunk
   CRLF check and header scalar checks still pay them), and
   `bytes.append_str`/`anl_bytes_copy` lowers to a 16-byte copy loop
   (~1,578 instructions for 4,229 bytes vs ~430 for glibc memcpy/memmove).
   An unchecked `str.byte_at`/load or a memcpy-backed bulk append would remove
   a large fixed cost from any chunked API path that copies strings.
2. **Bulk mutable byte view / unchecked `bytes.copy_within`**: `bytes` exposes
   a handle and 15 bounds/alias checks per `copy_within` call; a byte-slice
   view with unchecked copy/memmove or a direct pointer/offset bulk store would
   allow a compact chunk copy loop without per-chunk checks and make 2x
   feasible for `chunked_decode_4k`. `bytes.as_string` also clamps start/length
   on every call; because `copy_within` invalidates views, the fast loop must
   re-acquire a view per chunk.
3. **Cheaper result/span representation or bulk span store**: the public
   `std.vec u32` span table costs ~15 instructions/header for
   `vec.append_u32_4`; a 4-word unchecked store or a 16-byte span append would
   remove ~10 instructions/header.
4. **Vector classification / byte extraction**: the nibble-table tchar mask
   still costs a `shr_u8` (two x86 ops) + two `pshufb` + and + zero compare +
   movemask per header block; a `pcmpestri`/range-compare wrapper, or a
   `pshufb`-based single-lookup classification with direct invalid-lane masks,
   would cut several vector ops. Constant-index `simd.extract` is useful
   (`vpextrb`), while variable-index extraction remains avoided.
5. **No-inline/cold attributes and register-pressure control**: the large
   inlined fast path plus fallback adds stack spills around the
   `bytes.copy_within` call in the chunked loop and duplicated cold checks in
   the header loop; explicit cold outlining would reduce live-range pressure.

## Reproduce

```sh
make check build
./tests/run_tests.sh                 # includes llhttp diff when oracle exists
make build-bench
REPEATS=3 ROUNDS=15 ./tests/bench/run_bench.sh
```

The benchmark driver prints JSON (median/min/max/samples per tool and message)
followed by the Markdown table above; compilation flags are printed with the
results. `ROUNDS=31 ./tests/bench/run_bench.sh` can be used for lower-noise
single-machine runs at the cost of runtime.
