#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
make -s build build-diff
ANHTTP1_BIN=build/anhttp1 VERILITH_DIFF_BIN=build/cargo-diff/release/verilith-diff \
  python3 tests/split_test.py
