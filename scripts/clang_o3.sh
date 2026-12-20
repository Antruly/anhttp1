#!/usr/bin/env bash
# Wrapper passed to anlangc via ANLANG_CLANG: compile generated IR with -O3,
# preserve the -march= flag selected by anlangc --cpu, and mark the 32-byte
# SIMD load helper alwaysinline (its slow-path alloca otherwise prevents LF
# inlining at every hot parser call site).
args=()
irfile=""
for a in "$@"; do
  case "$a" in
    -O0|-O2|-O3|-Os|-Oz) ;;
    *)
      args+=("$a")
      if [ -f "$a" ] && [[ "$a" != *.c ]] && [[ "$a" != *.o ]]; then
        irfile="$a"
      fi
      ;;
  esac
done
if [ -n "$irfile" ]; then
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
