#!/usr/bin/env bash
# Build the complete Linux runtime archive with the system C toolchain.
set -euo pipefail

if [[ $# -ne 2 && ( $# -ne 3 || "${3:-}" != --sanitize=address ) ]]; then
    printf '%s\n' 'usage: build-runtime.sh REPO_ROOT NEW_RUNTIME_ARCHIVE [--sanitize=address]' >&2
    exit 2
fi
repo=$(realpath -e -- "$1")
parent=$(realpath -e -- "$(dirname -- "$2")")
archive="$parent/$(basename -- "$2")"
if [[ -e "$archive" || -L "$archive" ]]; then
    printf 'Runtime archive already exists: %s\n' "$archive" >&2
    exit 2
fi

c_driver=${CC:-cc}
archiver=${AR:-ar}
package_config=${PKG_CONFIG:-pkg-config}
if ! command -v "$c_driver" >/dev/null || ! command -v "$archiver" >/dev/null; then
    printf '%s\n' 'Building the Sigil runtime requires a C compiler and an archiver.' >&2
    exit 1
fi
if ! raw_flags=$("$package_config" --cflags libuv 'openssl >= 3' sqlite3 zlib); then
    printf '%s\n' 'Install the development headers for libuv, OpenSSL 3, SQLite and zlib.' >&2
    exit 1
fi
flags=()
if [[ -n "$raw_flags" ]]; then
    words=$(printf '%s\n' "$raw_flags" | xargs -r -n 1 printf '%s\n')
    mapfile -t flags <<< "$words"
fi
if [[ -n "${SIGIL_RUNTIME_CFLAGS:-}" ]]; then
    # A build for another target needs the headers of that target. The name is
    # the one of the project, so a shell that exports CFLAGS for its own builds
    # does not change the runtime of Sigil.
    read -ra extra_flags <<< "$SIGIL_RUNTIME_CFLAGS"
    flags+=("${extra_flags[@]}")
fi
flags+=(-pthread -O2 -fno-strict-aliasing -fwrapv -fPIC -ffunction-sections -fdata-sections)
source_root="$repo/src/runtime"
if [[ "${3:-}" == --sanitize=address ]]; then
    # GCC writes the source paths into sanitizer diagnostics.
    cd -- "$repo"
    source_root=src/runtime
    flags+=(-fsanitize=address,undefined,float-cast-overflow -fno-sanitize-recover=all -fno-omit-frame-pointer
        -include src/runtime/sanitizer_options.h)
fi

work=$(mktemp -d -- "$parent/.sigil-runtime.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
objects=()
workers=()
jobs=${SIGIL_RUNTIME_JOBS:-4}
if [[ ! "$jobs" =~ ^([1-9]|[1-5][0-9]|6[0-4])$ ]]; then
    printf '%s\n' 'SIGIL_RUNTIME_JOBS must be a whole number from 1 to 64.' >&2
    exit 2
fi

join_workers() {
    local worker
    local failed=0
    for worker in "${workers[@]}"; do
        if ! wait "$worker"; then
            failed=1
        fi
    done
    workers=()
    return "$failed"
}

while IFS= read -r relative; do
    if [[ -z "$relative" || "$relative" == \#* ]]; then
        continue
    fi
    printf -v number '%03d' "${#objects[@]}"
    source="$source_root/$relative"
    object="$work/$number-${relative##*/}.o"
    objects+=("$object")
    "$c_driver" "${flags[@]}" -c "$source" -o "$object" &
    workers+=("$!")
    if (( ${#workers[@]} >= jobs )); then
        join_workers
    fi
done < "$repo/src/compiler/bootstrap/runtime_sources.txt"
join_workers

"$archiver" rcsD "$work/runtime.a" "${objects[@]}"
ln -T -- "$work/runtime.a" "$archive"
printf 'Built runtime archive %s\n' "$archive"
