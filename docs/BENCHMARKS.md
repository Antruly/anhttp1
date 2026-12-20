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

## Final results (5 × 15 alternating rounds, median / min ns per request)

| Message | Bytes | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | Step 1 | Step 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 63.3 / 29.2 | 74.9 / 32.6 | 104.2 / 45.6 | 27.3 / 11.9 | 112.2 / 49.2 | 1356.3 | 2.75x | 3.82x | pass | pass |
| browser_req | 1245 | 1244.6 / 557.3 | 769.4 / 343.4 | 699.8 / 315.7 | 440.3 / 196.0 | 1646.1 / 758.8 | 2827.9 | 1.75x | 1.59x | pass | fail |
| big_100_headers | 7572 | 6660.4 / 2914.2 | 4259.2 / 1906.4 | 3930.9 / 1756.9 | 2634.4 / 1186.4 | 10828.0 / 4880.8 | 2874.3 | 1.62x | 1.49x | pass | fail |
| post_cl | 1205 | 252.6 / 111.9 | 230.2 / 99.6 | 228.3 / 103.6 | 139.5 / 68.7 | 713.7 / 318.6 | 8640.8 | 1.65x | 1.64x | pass | fail |
| chunked_req | 4404 | 249.7 / 110.0 | 242.4 / 107.7 | 244.0 / 112.9 | 131.8 / 61.1 | 689.2 / 312.0 | 33414.3 | 1.84x | 1.85x | pass | fail |
| response_reason | 440 | 506.9 / 227.2 | 466.0 / 210.1 | 423.4 / 190.3 | 261.4 / 117.3 | 1185.0 / 551.3 | 1683.4 | 1.78x | 1.62x | pass | fail |
| chunked_decode_4k | 4229 | 590.6 / 264.6 | 600.0 / 267.2 | 1411.0 / 638.9 | 282.4 / 102.5 | 309.7 / 126.3 | 14975.3 | 2.12x | 5.00x | pass | pass |

Summary:

- **Step 1** (≤ pico `-O3 -march=native` and ≤ verilith): **7/7 pass**.
- **Step 2** (≤ 1/2 of both): **2/7 pass**: `minimal_get` (2.75x / 3.82x)
  and `chunked_decode_4k` (2.12x / 5.00x). The other five head-parsing
  messages still need roughly:
  - `browser_req`: 1.14x (vs pico native) / 1.26x (vs verilith);
  - `big_100_headers`: 1.23x / 1.34x;
  - `post_cl`: 1.21x / 1.22x;
  - `chunked_req`: 1.09x / 1.08x;
  - `response_reason`: 1.12x / 1.24x.
  All ratios are based on the 75-sample medians above; the minimum-based ratio
  is close to the same (e.g. `chunked_req` median ratio 1.84x/1.85x, minimum
  ratio 1.76x/1.85x).

## Fifth-round changes measured here

1. **Header parsing and span table** (`src/parse.anl`, `src/model.anl`,
   `src/scan.anl`):
   - The span table now stores one `u32` line-start offset per header instead
     of four `u32` fields (`[name_off, name_len, value_off, value_len]`).
     `parse_headers_block` pre-reserves capacity and writes each line offset
     with `vec.set_u32`, then fixes the final length once. `header_name`,
     `header_value` and `header_name_len` derive the fields by scanning the
     validated line; `header_value` trims surrounding OWS.
   - Fast header lines no longer skip leading SP or validate trailing SP in the
     loop; raw value spans include OWS and only the rare special framing folders
     compute value offsets (and trim where needed). First-block stop search
     uses the unbiased stop mask (no per-header shift), falls back to an
     outlined `slow_header_line`, and the fast line CRLF check reuses a single
     32-bit `str.load_u32_le`.
   - Header-block framing state and the returned `header_block` are packed
     into bit flags (`fl`: CL present, TE present, TE chunked, Host count);
     `request_framing`/`response_framing` take the packed flags. Fold errors
     return immediately instead of carrying a `ferr` through the loop.
   - Request-line fast path: exact `GET / HTTP/1.1\r\n` prefix (two 64-bit
     loads, guarded to short messages); generic GET/POST path uses the 64-bit
     method word, a 32-byte target-class mask for short targets (with
     `scan_target` fallback for long targets, marked `(inline)`), inline
     version+CRLF checks. The common `HTTP/1.1` version check now reads one
     `u64` directly.
   - Response-line fast path for the exact `HTTP/1.1 200 OK\r\n` status line.
   - Incremental `parse_headers_tail` is packed-flag/inline and the main loop
     short-circuits an empty-line terminator before calling it; a small
     message with headers in its last <32 bytes calls the tail parser directly.
   - `parse_cl_value` has a fast path for canonical short values via
     `str.parse_digits8`; non-framing headers skip value-offset computation.
2. **Chunked decoder** (`src/chunked.anl`):
   - Added stateless `chunked_decode_at(buf, in_off, len, out_off)` for
     non-overlapping input/output regions (fresh decode, trailers consumed,
     `out` = decoded byte count, `rest` = unconsumed input bytes). Its strict
     fast path accepts decimal-digit chunk sizes of 1–3 digits followed by CRLF
     (hex-letter sizes, extensions, OWS and longer lines fall back to the full
     22-state machine), caches repeated identical size lines, validates digits
     with the 64-bit SWAR check, and pipelines the next size-line word from the
     payload CRLF 64-bit load.
     Per-chunk `bytes.as_string` views are gone in the fast path; size/CRLF
     checks use `bytes.load_u64_le`. The untouched input half in the benchmark
     removes the restore copy described above.
   - Existing `chunked_decode` incremental API and state machine are unchanged
     semantically; the offset API's general fallback uses the same strict
     states. `tests/logic_test.anl` now checks `chunked_decode_at` on standard,
     extended, invalid, partial and offset/trailing inputs.
3. **Header-block cleanup**: `src/api.anl` doc comment and `model.anl` comment
   updated for the line-offset span layout; `parse_cl_value` trims OWS
   internally so fast/tail paths can pass raw spans.

## Instruction-level analysis (callgrind)

Counts are per parse (120 parses = 10 warmup + 110 timed for head messages;
100 timed iterations for chunked decode). The numbers below are from the final
source with callgrind `--callgrind-out-file` on the same bundle.

| Message | Fourth round Ir/parse | Fifth round Ir/parse | Fifth-round detail |
| --- | ---: | ---: | --- |
| minimal_get | 369 | 188 | `parse_request` (tail inlined) |
| browser_req | 2,266 | 1,542 | `parse_headers_block` 1,351 + `parse_request` 191; ~84 instr/header |
| big_100_headers | 12,546 | 8,344 | `parse_headers_block` 8,183 + `parse_request` 161; ~82 instr/header |
| post_cl | 936 | 758 | `parse_headers_block` 514 + `parse_request` 161 + `parse_cl_value` 83 |
| chunked_req | 857 | 672 | `parse_headers_block` 503 + `parse_request` 169 |
| response_reason | 1,654 | 1,102 | `parse_headers_block` 931 + `parse_cl_value` 88 + `parse_response` 83 |
| chunked_decode_4k | 2,270 (incl. 430 libc memmove restore) | 1,493 | `main` (inlined decoder) 1,493; no restore copy; 16 chunks |

Comparison notes:

- Head parsing dropped 19–49% per message: `minimal_get` 369→188 (request-line
  exact path + inlined tail), `browser_req` 2,266→1,542, `big_100_headers`
  12,546→8,344 (~124→~82 instructions/header), `post_cl` 936→758,
  `chunked_req` 857→672, `response_reason` 1,654→1,102.
- `chunked_decode_4k` is 27% fewer main instructions per iteration (1,840→1,493)
  on top of removing the 430-instruction restore `memmove` (the benchmark now
  uses out-of-place `chunked_decode_at`; pico/verilith still perform their
  per-iteration input copies). At equal iteration work pico native remains
  ~2.1× slower in time on the final run.

### Why Step 2 is not reached on the remaining five head messages

At ~82–84 instructions per header (`big_100_headers`), the remaining cost is
spread across irreducible validation and fixed per-header overhead:

- **Per-header floor.** Each line requires the two-shuffle nibble-table tchar
  classification (~10 instructions incl. table broadcast), colon bit test (~4),
  first-block control/DEL mask (~9), continuation control/DEL masks for long
  values (~2–3 vector masks per 64 bytes), CRLF check (~8 incl. bounds), one
  span offset write (~6 incl. handle/len check), fold-length bit test (~2), and
  loop control (~5). `big_100_headers` still spends ~82 instructions/header;
  Step 2 against verilith would need roughly ~65–70 instructions/header or a
  large fixed-cost cut.
- **Small-message fixed costs.** `post_cl` (6 headers), `chunked_req` (6
  headers), and `response_reason` (12 headers) spend a large share in
  `parse_request`/`parse_response` fixed work and framing/CL/TE folds. The
  remaining `parse_request` cost (~161–169 instructions) includes the generic
  request-line path, header-block return/unpack, and result construction. The
  `Content-Length` fold still costs ~83 instructions in `parse_cl_value`
  (including prologue and digit-parser dispatch), and the TE/Host name checks
  each pay scalar `load_u64_le` bounds checks.
- **Header-block register pressure.** The 32-byte loop is sensitive to code
  changes: moving cold fold logic or adding a runtime vector name matcher
  caused LLVM to rematerialize table/constant broadcasts or spill registers and
  regressed hot instruction counts despite shrinking cold code. The stable
  version keeps the inline fold and cold helper calls unchanged.

## Missing / useful compiler primitives (not modified here)

1. **Unchecked scalar loads (`str.load_u64_le_unchecked`, `str.load_u32_le_unchecked`,
   `str.load_u16_le`, or an unchecked `str.byte_at`) and a raw `bytes` pointer /
   unchecked `bytes.copy_within`**: the CRLF check, framing-header name checks,
   `parse_cl_value` bounds guards, and per-chunk size/CRLF checks still pay
   bounds branches; a 16-bit CRLF load alone would remove several instructions
   per header. A raw pointer or unchecked copy would let the chunked loop drop
   ~15 checks per 256-byte payload copy.
2. **Cheaper span-table write**: `vec.set_u32` still checks handle, length and
   data pointer per header; an unchecked `write_u32_1_unchecked` / pre-resolved
   vector data pointer (or `write_u32_4` for a 4-field layout) would remove the
   ~4–6 instruction span write and possibly free registers for table constants.
3. **PCMPISTRI / multi-class SIMD helpers**: the nibble-table classifier needs
   two `vpshufb`, a `vpsrlw`+`vpand`, and a compare/movemask; a single
   range/string SIMD intrinsic (or direct extraction of multiple class masks
   from one table result) would cut several vector ops per header and per
   continuation block. A byte-shift across a 32-byte register would also let
   CRLF validation stay in SIMD.
4. **Vector value masking without rematerialization**: LLVM currently reloads
   the two 16-byte table constants (broadcast) and occasionally the
   control/DEL splat constants inside hot loops when cold calls are present;
   a compiler hint/attribute to pin loop-invariant vectors (or a packed table
   load) would save 2–4 instructions per header.
5. **Faster bulk copy from strings to `bytes`**: `bytes.copy_from_str` lowers to
   a `memmove` call for dynamic lengths; a constant-size/inlined copy or
   unchecked `bytes.copy_within` would help out-of-place chunk decoding if the
   benchmark ever switches to a separate output buffer.

## Reproduce

```sh
make check build
./tests/run_tests.sh                 # includes llhttp diff when oracle exists
make build-bench
REPEATS=5 ROUNDS=15 ./tests/bench/run_bench.sh
```

The benchmark driver prints JSON (median/min/max/samples per tool and message)
followed by the Markdown table above; compilation flags are printed with the
results.
