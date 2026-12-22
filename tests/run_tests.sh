#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./build/logic_test
python3 tests/vectors_test.py
python3 tests/diff_test.py
python3 tests/split_test.py
if [ -x build/llhttp_oracle ]; then
  python3 tests/llhttp_diff.py
else
  echo "llhttp_diff: skipped (oracle unavailable)"
fi
if [ -x build/llhttp_stream_oracle ] && [ -x build/stream_trace ]; then
  python3 tests/stream_diff.py
  python3 tests/stream_api.py
  python3 tests/direct_diff.py
  python3 tests/direct_api.py
else
  echo "stream_diff: skipped (stream probes unavailable)"
fi
