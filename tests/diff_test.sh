#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
make -s build build-diff llhttp-oracle
ANHTTP1_BIN=build/anhttp1 VERILITH_DIFF_BIN=build/cargo-diff/release/verilith-diff \
  python3 tests/diff_test.py
