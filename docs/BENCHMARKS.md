# anhttp1 Benchmark Report

## Environment and compiler flags

- Machine: Intel(R) Core(TM) Ultra 5 125H (Linux 6.14.0-37-generic, x86_64)
- rustc / cargo: 1.100.0 (0ef1bc386 2026-11-09), cargo 1.100.0
- clang: Ubuntu clang 18.1.3 (1ubuntu1)
- AnLang toolchain snapshot: `/home/zwy/projects/anhttp1-refs/toolchain/anlangc`
  with stdlib `/home/zwy/projects/anhttp1-refs/toolchain/std`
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

The benchmark body copy behavior is kept identical to the verilith benchmark:
for chunked decoding, pico does `memcpy(work, buf, len)` and verilith does
`work.copy_from_slice(buf)` per iteration; anhttp1 does
`vec.clear_u32` + `vec.append_str_u32` (because its API exposes a `std.vec` of
`u32` byte elements) followed by `chunked_decode`. This copy cost is included in
all three parsers' times, as in the original verilith benchmark.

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
| minimal_get | 37 | 18.1 / 16.7 | 20.4 / 20.1 | 28.9 / 27.9 | 15.6 / 15.2 | 16.9 / 16.4 | 2372.8 | 1.31x | 1.85x | pass | fail |
| browser_req | 1245 | 342.4 / 338.4 | 214.9 / 213.7 | 198.3 / 195.7 | 150.9 / 150.1 | 180.2 / 178.9 | 8248.0 | 1.42x | 1.31x | pass | fail |
| big_100_headers | 7572 | 1863.5 / 1833.8 | 1191.4 / 1164.0 | 1106.0 / 1094.9 | 804.0 / 791.4 | 1119.7 / 1105.8 | 9418.5 | 1.48x | 1.38x | pass | fail |
| post_cl | 1205 | 69.7 / 67.9 | 62.5 / 61.3 | 66.6 / 64.7 | 49.5 / 48.8 | 60.7 / 60.3 | 24321.1 | 1.26x | 1.35x | pass | fail |
| chunked_req | 4404 | 68.7 / 67.2 | 67.3 / 65.8 | 72.3 / 70.8 | 46.9 / 45.9 | 58.2 / 57.6 | 93889.8 | 1.43x | 1.54x | pass | fail |
| response_reason | 440 | 145.2 / 141.4 | 131.2 / 128.0 | 121.2 / 119.1 | 94.5 / 93.2 | 118.7 / 117.7 | 4656.5 | 1.39x | 1.28x | pass | fail |
| chunked_decode_4k | 4229 | 169.3 / 165.9 | 169.0 / 164.3 | 403.8 / 394.9 | 389.7 / 382.1 | 453.1 / 441.1 | 10851.8 | 0.43x | 1.04x | fail | fail |

Summary:

- **Step 1** (≤ pico `-O3 -march=native` and ≤ verilith): **6/7 pass**.
  All six head-parsing messages pass; `chunked_decode_4k` beats verilith
  (1.04x) but is 0.43x of pico native (389.7 ns vs 169.0 ns).
- **Step 2** (≤ 1/2 of both): **0/7 pass**. Head parsing is 1.26–1.48x pico
  native and 1.28–1.85x verilith; the remaining gap is documented below with
  instruction counts and harness-representation limits.
- Noise is substantial on this machine (per-run medians moved by ~10–15%);
  the 45-sample median/min above is the reference run. pico `-O3` (without
  `-march=native`) is noticeably slower than the native build on SIMD-header
  inputs, which is why both pico columns are reported.

## Instruction-level analysis (callgrind)

Callgrind instruction counts are stable and explain the timings. The header
counts are for a small-iteration harness (`_cg_bench`-style warmup + 200
iterations) built with the same compiler flags; the chunked count includes the
benchmark's reset copy and `chunked_decode` in the same 100-iteration loop.

| Message | Parse function (incl.) instructions / iteration | `parse_headers_block` instructions / parse | Notes |
| --- | ---: | ---: | --- |
| minimal_get | 377 (`parse_request`) | 206 | one header, tail-window path + function/result overhead |
| browser_req | 2,487 (`parse_request`) | 2,193 | ~137 instr/header; long Cookie/UA lines need continuation scans |
| big_100_headers | 13,845 (`parse_request`) | 13,674 | ~137 instr/header; 3 × 32 B loads per 76 B line |
| post_cl | 1,015 (`parse_request`) | 844 | ~6 headers + Content-Length parsing |
| chunked_req | 951 (`parse_request`) | 781 | TE name/value fast path (`chunked` SWAR compare) |
| response_reason | 1,765 (`parse_response`) | 1,590 | ~133 instr/header + status/reason parse |
| chunked_decode_4k | 7,975 incl. memmove (5,759 main exclusive + 2,001 libc memmove) | — | 4,229 B input → 16.9 KiB u32 buffer; ~2.1k instr appending input, ~16 × `copy_within_u32` + memmove |

Before this round's changes, the same callgrind setup measured `browser_req`
2,782, `big_100_headers` 17,376, `post_cl` 1,271, `chunked_req` 1,504+271
(`parse_te_list`), `response_reason` 2,224 header instructions per parse, and
`chunked_decode_4k` 11,210 instructions per iteration. The current counts are
down ~21–48% for head parsing and ~29% for chunked decoding.

### Head parsing breakdown (big_100_headers)

Per ~76-byte header line (~137 instructions/header):

- 1 × 32-byte `simd.load_str32` for the line start + name-good mask
  (`mask32_name_good` = 10 vector ops) + colon/space masks;
- 2 × 32-byte continuation loads + stop masks (the first block at `p` finds no
  stop for a 76-byte line, so the unrolled 2-block scanner reads `p+32` and
  `p+64`);
- 14 instructions for `vec.append_u32_4` span write;
- ~10 instructions loop/completion/folding dispatch; ~6–8 instructions for
  CRLF/trailing-OWS checks.

The fast path falls back to `parse_one_header` for partial lines, tabs,
leading/trailing OWS, unusual tchar headers and malformed input, so unusual
shapes remain fully correct at the cost of scalar parsing.

### Why the remaining performance targets are not reached

1. **Header lines need per-block vector masks and per-header span writes.**
   `big_100_headers` and `browser_req` scan 76-byte lines with three 32-byte
   blocks (one for name/colon, two continuation stop scans). The available SIMD
   primitives only expose `eq/lt/gt/and/or/not/shuffle_u8/movemask`, with no
   byte shift for a shuffled high-nibble classification and no `pcmpestri`
   wrapper. The name mask is 10 vector ops, and `vec.append_u32_4` is an
   inline runtime primitive with ~14 instructions including handle/capacity
   checks. Reaching 2× pico on 100-header lines would require roughly 95–100
   instructions/header (currently ~137) while keeping the same checks;
   compiler experiments that added predicates/register pressure regressed
   instruction counts due to spills (measured variants are not kept).
2. **Small-message fixed costs.** `minimal_get` executes 377 instructions per
   parse, of which 206 are in `parse_headers_block` (tail shifted-window fast
   path + span append/fold + result struct packing). `pico`'s SSE4.2
   `pcmpestri` finds the line end in one instruction per 16 B, whereas the
   AnLang fast path computes separate u8x32 masks. The anhttp1 result is 1.31x
   pico native and 1.85x verilith (Step 1 passes, Step 2 is not reachable with
   the current 32-bit span-vector API and result layout).
3. **Chunked decode is dominated by the u32-vector benchmark floor.**
   Both pico/verilith and anhttp1 copy the input once per iteration, but
   `std.vec` stores one byte per `u32` element:
   - `append_str_u32` of 4,229 bytes expands to 16,916 bytes and costs ~2,112
     instructions per iteration (8 instructions per 16 input bytes);
   - 16 chunk payloads were compacted with 16 `vec.copy_within_u32` calls
     (each with handle/bounds checks + libc `memmove`); together with
     `memmove` this is ~2,001 + ~1,000 instructions per iteration and moves
     16.9 KiB, 4× the byte copy pico/verilith perform;
   - a standalone component microbenchmark in the same environment measured
     the append and 16-copy portions alone at ~1.6–1.8× pico's whole
     `chunked_decode_4k` time (e.g. pico 174 ns while append+copy alone was
     ~277 ns on that run), before any chunk-size/trailer parsing.
   The fast decoder path itself (hex size parsing with branchless validation,
   CRLF checks, strict trailer fast path, incremental fallback) reduced total
   decode-loop instructions by ~29%, but the remaining appended-input and
   in-place compaction cost makes Step 1 vs pico and Step 2 physically
   unreachable under the current `vec u32` API/harness. Changing the harness to
   skip the copy or using a different buffer representation was not done
   because it would change the measurement methodology.

## Missing / useful compiler primitives (not modified here)

1. **Unchecked SIMD load for proven-in-bounds offsets**:
   `simd.load_str32_unchecked(s, off)` would remove the per-call
   bounds/slow-path branch in continuation and tail windows; current hot paths
   add explicit guard branches and duplicated slow-path IR.
2. **Faster byte classification**: a `pcmpestri`/`pcmpistri` wrapper or a
   vector shift plus `pshufb` nibble-table classification would collapse the
   10-op case-folded tchar mask into a few instructions. `shuffle_u8` exists,
   but without a vector right-shift there is no direct high-nibble table
   lookup.
3. **u8 byte view / unchecked element access for `std.vec`** (or a mutable
   `bytes`/`u8` vector type): `vec.get_u32` emits handle + bounds checks per
   byte (~8 instructions), and u32 storage multiplies copies 4×. This is the
   dominant limit for `chunked_decode_4k`; `vec.as_slice_u8` or
   `vec.get_byte_unchecked` plus a bulk byte copy/memmove without per-chunk
   handle checks would allow an in-place byte decoder and SIMD CRLF scanning.
4. **No-inline/cold attributes or explicit register-pressure control** for
   large generated functions: compiler inlining heuristics for the scalar
   fallback and tail paths materially change spills in the hot header loop;
   `alwaysinline` was used only via the existing IR wrapper for the SIMD load.
5. **A cheaper bulk store primitive for span tables** (e.g. appending 16 bytes
   at once) is not needed for correctness but would trim ~5–8 instructions per
   header from `vec.append_u32_4` plus its per-call checks.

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
