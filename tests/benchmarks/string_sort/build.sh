#!/usr/bin/env bash
set -eu
bench=$(dirname "$0")
out=$1
mkdir -p "$out"
cc -O2 -c "$bench/probe.c" -o "$out/probe.o"
cc -O2 -DCOUNTS -c "$bench/probe.c" -o "$out/counts.o"
build() {
    local name=$1
    shift
    python -m src.main "$bench/strings.sl" --optimize --build-dir "$out/$name" "$@"
}
build timed --link-arg="$out/probe.o"
build counts --link-arg="$out/counts.o" --link-arg=-Wl,--wrap={sigil_string_compare,sigil_string_equals,sigil_string_retain,malloc,calloc,realloc,aligned_alloc}
build profile --link-arg="$out/probe.o" --link-arg=-pg
