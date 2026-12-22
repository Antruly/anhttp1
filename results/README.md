# Streaming benchmark raw results

Generated from `tests/bench/bench_stream.py` (same protocol and message bundle
as `docs/BENCHMARKS.md`), pinned with `taskset -c 0`; host load averages are
recorded in each JSON file.

- `stream_bench_3x15.txt/json/csv`: `REPEATS=3 ROUNDS=15`, 45 samples per
  tool/message, llhttp 9.5.0 vs anhttp1 streaming C ABI.
- `stream_bench_ir.txt/json/csv`: `IR=1 REPEATS=1 ROUNDS=1` Callgrind Ir
  per message plus the single-sample timing table (batch event_buffer tool).
- `stream_direct_3x15.txt/json/csv`: `AN_TOOL=anhttp1_stream_direct REPEATS=3
  ROUNDS=15`, 45 samples per tool/message, llhttp 9.5.0 vs the direct/borrowed
  streaming C ABI.
- `stream_direct_ir.txt/json/csv`: `AN_TOOL=anhttp1_stream_direct IR=1
  REPEATS=1 ROUNDS=1` Callgrind Ir per message for the direct streaming C ABI
  plus the single-sample timing table.

The default event buffer now holds 512 events, so the one-message measured
`big_100_headers` run no longer allocates or zero-fills a grown event buffer
during the measured parse; wall-clock values remain steady-state after warmup.
