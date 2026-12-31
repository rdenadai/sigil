#!/usr/bin/env bash
# Package an installed Linux x86-64 compiler and its C runtime.
set -euo pipefail

if [[ $# -ne 5 && $# -ne 7 ]]; then
    printf '%s\n' 'usage: bundle.sh REPO_ROOT INSTALL_DIR SOURCE_REVISION SOURCE_DATE_EPOCH NEW_ARCHIVE [SEED_REVISION SEED_SHA256]' >&2
    exit 2
fi

if [[ $# -eq 7 && ( ! $6 =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ || ! ${7,,} =~ ^[0-9a-f]{64}$ ) ]]; then
    printf '%s\n' 'Supply the seed commit ID and archive SHA-256 together.' >&2
    exit 2
fi

repo=$(realpath -e -- "$1")
installed=$(realpath -e -- "$2")
revision=$3
epoch=$4
destination=$(realpath -m -- "$5")
if [[ ! "$revision" =~ ^([[:xdigit:]]{40}|[[:xdigit:]]{64})$ || ! "$epoch" =~ ^[0-9]+$ ]]; then
    printf '%s\n' 'Supply the source commit ID and its Unix timestamp.' >&2
    exit 2
fi
if [[ ! -x "$installed/sigil" || ! -f "$installed/sigil.runtime.a" || ! -f "$repo/LICENSE" ]]; then
    printf '%s\n' 'The install must contain sigil and sigil.runtime.a, and the repository must contain LICENSE.' >&2
    exit 2
fi
if [[ -e "$5" || -L "$5" ]]; then
    printf '%s\n' 'The output archive already exists.' >&2
    exit 2
fi

export LC_ALL=C
header=$(readelf -h -- "$installed/sigil")
dynamic=$(readelf -d -- "$installed/sigil")
if [[ "$header" != *ELF64* || "$header" != *X86-64* || "$dynamic" == *'(RPATH)'* || "$dynamic" == *'(RUNPATH)'* ]]; then
    printf '%s\n' 'Use a Linux x86-64 compiler built with rebuild.sh --portable.' >&2
    exit 2
fi

if [[ ! "$dynamic" =~ \[(libLLVM(-2[01]\.so|\.so\.2[01])(\.[0-9]+)*)\] ]]; then
    printf '%s\n' 'The compiler must link to the LLVM 20 or 21 shared library.' >&2
    exit 2
fi
llvm_soname=${BASH_REMATCH[1]}

parent=$(dirname -- "$destination")
workspace=$(mktemp -d -- "$parent/.sigil-bundle.XXXXXXXX")
trap 'rm -rf -- "$workspace"' EXIT
contents="$workspace/sigil-linux-x86_64"
mkdir -m 755 -- "$contents"
install -m 755 -- "$installed/sigil" "$contents/sigil"
install -m 755 -- "$repo/src/compiler/bootstrap/sigilc" "$contents/sigilc"
install -m 644 -- "$installed/sigil.runtime.a" "$contents/sigil.runtime.a"
install -m 644 -- "$repo/LICENSE" "$contents/LICENSE"
components=(sigil sigil.runtime.a LICENSE BUILD-INFO sigilc)
if [[ -f "$installed/sigil.runtime.asan.a" ]]; then
    install -m 644 -- "$installed/sigil.runtime.asan.a" "$contents/sigil.runtime.asan.a"
    components+=(sigil.runtime.asan.a)
fi
(
    cd -- "$contents"
    umask 022
    printf 'source_revision=%s\nsource_date_epoch=%s\ntarget=linux-x86_64\n' "$revision" "$epoch" > BUILD-INFO
    printf 'llvm_soname=%s\n' "$llvm_soname" >> BUILD-INFO
    if [[ $# -eq 7 ]]; then
        printf 'seed_revision=%s\nseed_sha256=%s\n' "$6" "${7,,}" >> BUILD-INFO
    fi
    sha256sum -- "${components[@]}" > SHA256SUMS
)

tar --format=ustar --sort=name --mtime="@$epoch" --owner=0 --group=0 --numeric-owner \
    -C "$workspace" -cf - sigil-linux-x86_64 | gzip -n > "$workspace/archive"
ln -T -- "$workspace/archive" "$destination"
printf 'Packaged %s\n' "$destination"
