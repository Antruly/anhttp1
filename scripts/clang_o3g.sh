#!/usr/bin/env bash
# Wrapper passed to anlangc via ANLANG_CLANG to compile generated IR with
# -O3 -march=native -g (anlangc defaults to -O2).
args=()
for a in "$@"; do
  case "$a" in
    -O0|-O2|-O3|-Os|-Oz|-march=*|-mtune=*) ;;
    *) args+=("$a") ;;
  esac
done
exec clang "${args[@]}" -O3 -march=native -g
