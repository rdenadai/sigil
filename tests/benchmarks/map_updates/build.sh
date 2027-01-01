#!/usr/bin/env bash
# Run from the repository root. Only the private probe includes maps.c.
set -eu
out=${1:?output directory}
mkdir -p "$out"
common=(-Isrc/runtime -ffunction-sections -fdata-sections -Wl,--gc-sections
        -fno-strict-aliasing -fwrapv tests/benchmarks/map_updates/probe.c
        src/runtime/{ownership,hash,lists,strings}.c)
cc -O2 "${common[@]}" -o "$out/probe"
cc -O2 "${common[@]}" -DCOUNTS -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc -o "$out/counts"
cc -O1 -g -no-pie "${common[@]}" -fsanitize=address,undefined -fno-sanitize-recover=all -o "$out/checked"
