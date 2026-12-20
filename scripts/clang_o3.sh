#!/usr/bin/env bash
# Wrapper passed to anlangc via ANLANG_CLANG: compile generated IR with -O3,
# preserve the -march= flag selected by anlangc --cpu, and mark the 32-byte
# SIMD load helper alwaysinline (its slow-path alloca otherwise prevents LF
# inlining at every hot parser call site).
args=()
irfile=""
expect_ir=0
prev_x=0
for a in "$@"; do
  case "$a" in
    -O0|-O2|-O3|-Os|-Oz) ;;
    -x)
      args+=("$a")
      prev_x=1
      ;;
    *)
      args+=("$a")
      if [ "$prev_x" = 1 ]; then
        if [ "$a" = "ir" ]; then expect_ir=1; else expect_ir=0; fi
        prev_x=0
      elif [ "$expect_ir" = 1 ]; then
        irfile="$a"
        expect_ir=0
      fi
      ;;
  esac
done
if [ -n "$irfile" ] && [ -f "$irfile" ]; then
  python3 - "$irfile" <<'PY'
import sys
p = sys.argv[1]
s = open(p, "rb").read()
old = b"@anl_simd_load_str32(ptr %data, i64 %len, i64 %off) nounwind {"
new = b"@anl_simd_load_str32(ptr %data, i64 %len, i64 %off) nounwind alwaysinline {"
if old in s:
    open(p, "wb").write(s.replace(old, new, 1))
PY
fi
exec clang "${args[@]}" -O3
