#!/usr/bin/env bash
# Install a Linux x86-64 bundle after verifying a separately trusted digest.
set -euo pipefail

if [[ $# -ne 4 ]]; then
    printf '%s\n' 'usage: install-bundle.sh ARCHIVE EXPECTED_SHA256 SOURCE_REVISION NEW_INSTALL_DIR' >&2
    exit 2
fi

archive=$(realpath -e -- "$1")
digest=${2,,}
revision=$3
destination=$(realpath -m -- "$4")
if [[ ! "$digest" =~ ^[0-9a-f]{64}$ || ! "$revision" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]]; then
    printf '%s\n' 'Supply the pinned archive SHA-256 and source commit ID.' >&2
    exit 2
fi
if [[ -e "$4" || -L "$4" ]]; then
    printf '%s\n' 'The install directory already exists.' >&2
    exit 2
fi

parent=$(dirname -- "$destination")
workspace=$(mktemp -d -- "$parent/.sigil-install.XXXXXXXX")
trap 'rm -rf -- "$workspace"' EXIT
# Use one immutable snapshot for verification and extraction.
cp -- "$archive" "$workspace/archive"
actual=$(sha256sum < "$workspace/archive")
if [[ "${actual%% *}" != "$digest" ]]; then
    printf '%s\n' 'The bundle digest does not match the pinned SHA-256.' >&2
    exit 2
fi

prefix=sigil-linux-x86_64
contents="$workspace/contents"
mkdir -m 755 -- "$contents"
# Stream only the expected members into private files. The archive cannot set
# installed modes or choose output paths.
components=(sigil sigil.runtime.a LICENSE BUILD-INFO)
entries=$(tar -tzf "$workspace/archive")
if [[ $'\n'"${entries}"$'\n' == *$'\n'"${prefix}/sigilc"$'\n'* ]]; then
    components+=(sigilc)
fi
if [[ $'\n'"${entries}"$'\n' == *$'\n'"${prefix}/sigil.runtime.asan.a"$'\n'* ]]; then
    components+=(sigil.runtime.asan.a)
fi
for file in "${components[@]}" SHA256SUMS; do
    tar -xOzf "$workspace/archive" -- "$prefix/$file" > "$contents/$file"
done
(
    cd -- "$contents"
    sha256sum -- "${components[@]}" | cmp - SHA256SUMS
    mapfile -t metadata < BUILD-INFO
    if [[ "${metadata[0]:-}" != "source_revision=$revision" ]]; then
        printf '%s\n' 'The bundle source revision does not match the pinned commit ID.' >&2
        exit 2
    fi
    # The original seed contains only the first three fields.
    if [[ ${metadata[2]:-} != target=linux-x86_64 ]]; then
        printf '%s\n' 'Expected a Linux x86-64 bundle.' >&2
        exit 2
    fi
    export LC_ALL=C
    header=$(readelf -h -- sigil)
    dynamic=$(readelf -d -- sigil)
    if [[ "$header" != *ELF64* || "$header" != *X86-64* ||
          ! "$dynamic" =~ \[(libLLVM(-2[01]\.so|\.so\.2[01])(\.[0-9]+)*)\] ]]; then
        printf '%s\n' 'Expected an x86-64 compiler linked to LLVM 20 or 21.' >&2
        exit 2
    fi
    if [[ ${#metadata[@]} -gt 3 && ${metadata[3]} != "llvm_soname=${BASH_REMATCH[1]}" ]]; then
        printf '%s\n' 'LLVM dependency differs from the bundle metadata.' >&2
        exit 2
    fi
    if [[ ${#metadata[@]} -gt 4 && ( ${#metadata[@]} -ne 6 ||
          ! ${metadata[4]} =~ ^seed_revision=([0-9a-f]{40}|[0-9a-f]{64})$ ||
          ! ${metadata[5]} =~ ^seed_sha256=[0-9a-f]{64}$ ) ]]; then
        printf '%s\n' 'Invalid seed provenance in BUILD-INFO.' >&2
        exit 2
    fi
    chmod 755 -- sigil
    if [[ -f sigilc ]]; then
        chmod 755 -- sigilc
    fi
    chmod 644 -- sigil.runtime.a LICENSE BUILD-INFO SHA256SUMS
    if [[ -f sigil.runtime.asan.a ]]; then
        chmod 644 -- sigil.runtime.asan.a
    fi
)

mv -nT -- "$contents" "$destination"
if [[ -d "$contents" ]]; then
    printf '%s\n' 'The install directory already exists.' >&2
    exit 2
fi
printf 'Installed %s\n' "$destination/sigil"
