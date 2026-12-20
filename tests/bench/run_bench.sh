#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 tests/bench/messages.py tests/bench/messages.bin
exec python3 tests/bench/run_bench.py
