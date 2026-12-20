#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./build/logic_test
python3 tests/vectors_test.py
python3 tests/diff_test.py
python3 tests/split_test.py
