#!/usr/bin/env bash
# Create a fresh directory containing only the executables used after stage 0.
set -euo pipefail
directory=${1:?expected a new directory for the native toolchain}
mkdir -- "$directory"
for tool in ar as bash basename cat cc chmod cmp cp dirname git grep gzip install kill ld ln mkdir mktemp mv \
    openssl pkg-config printf readelf realpath rm sed sh sha256sum sleep tar tr wc xargs z3; do
    # Some examples spawn executables whose names also have shell builtins.
    executable=$(type -P "$tool") || { printf 'Missing native tool: %s\n' "$tool" >&2; exit 1; }
    ln -s -- "$(realpath -e -- "$executable")" "$directory/$tool"
done
