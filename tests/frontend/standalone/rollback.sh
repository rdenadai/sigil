#!/usr/bin/env bash
# Exercise both versions with their own runtime archives and independent caches.
set -euo pipefail
repo=$1
previous=$2
current=$3
release=$4
digest=$5
revision=$6
scratch=$7
mkdir -- "$scratch"
cd -- "$scratch"
unset SIGIL_RUNTIME_ARCHIVE SIGIL_SANITIZED_RUNTIME_ARCHIVE
cp -- "$repo/tests/frontend/standalone/cases/scalar_arithmetic.sl" 'entry file.sl'

check_version() {
    local install=$1 trial=$2
    (cd "$install" && sha256sum --check --strict SHA256SUMS)
    SIGIL_TOOLCHAIN="$install" XDG_CACHE_HOME="$scratch/$trial/cache" \
        "$repo/bin/sigil" run --build-dir "$scratch/$trial" 'entry file.sl' > actual
    printf '42\n' | cmp - actual
    # Original seeds predate the sigilc launcher.
    if [[ -x "$install/sigilc" ]]; then
        local diagnostics
        diagnostics=$(SIGIL_TOOLCHAIN="$install" XDG_CACHE_HOME="$scratch/$trial/cache" \
            "$repo/bin/sigilc" --check --format=json 'entry file.sl' | sed -E 's/^ +//; s/": /":/' | tr -d '\n')
        [[ "$diagnostics" == *'"diagnostics":[]}'* ]]
    fi
}

reject_install() {
    local expected=$1 target=$2 hash=$3 commit=$4 status=0
    bash "$repo/src/compiler/bootstrap/install-bundle.sh" "$release" "$hash" "$commit" "$target" \
        >install.out 2>install.err || status=$?
    if [[ $status != 2 || $(<install.err) != *"$expected"* ]]; then
        cat install.err >&2
        printf 'Expected the installer to reject %s with %s\n' "$target" "$expected" >&2
        exit 1
    fi
}

check_version "$current" initial
cp -- "$current/SHA256SUMS" current.sums
cp -- "$previous/SHA256SUMS" previous.sums
reject_install 'already exists' "$previous" "$digest" "$revision"
reject_install 'already exists' "$current" "$digest" "$revision"
# Rotate the first hex digit while preserving each pin's syntax and length.
bad_digest=$(printf '%x%s' "$(( (16#${digest:0:1} + 1) % 16 ))" "${digest:1}")
bad_revision=$(printf '%x%s' "$(( (16#${revision:0:1} + 1) % 16 ))" "${revision:1}")
reject_install 'pinned SHA-256' "$scratch/rejected" "$bad_digest" "$revision"
[[ ! -e rejected && ! -L rejected ]]
reject_install 'pinned commit ID' "$scratch/rejected" "$digest" "$bad_revision"
[[ ! -e rejected && ! -L rejected ]]
cmp -- previous.sums "$previous/SHA256SUMS"
cmp -- current.sums "$current/SHA256SUMS"
check_version "$previous" rollback
check_version "$current" restored
printf '%s\n' 'Verified failed installations, native rollback and restoration'
