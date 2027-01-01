#!/usr/bin/env bash
# Exercise the installed compiler and rebuild its distribution without Python.
set -euo pipefail
if [[ $# -ne 6 ]]; then
    printf '%s\n' 'usage: validate.sh REPO_ROOT SEED_ARCHIVE SEED_SHA256 SEED_REVISION LLVM_LIBRARY NEW_OUTPUT_DIR' >&2
    exit 2
fi

for executable in python python3 uv pytest; do
    if command -v "$executable" >/dev/null; then
        printf 'The standalone validation needs a toolchain PATH without %s.\n' "$executable" >&2
        exit 2
    fi
done

repo=$(realpath -e -- "$1")
seed_archive=$(realpath -e -- "$2")
llvm=$(realpath -e -- "$5")
llvm_directory=$(dirname -- "$llvm")
revision=$(git -C "$repo" rev-parse HEAD)
epoch=$(git -C "$repo" show -s --format=%ct "$revision")
mkdir -- "$6"
output=$(realpath -e -- "$6")
mkdir -- "$output/source"
git -C "$repo" archive "$revision" | tar -xf - -C "$output/source"
repo="$output/source"
bootstrap="$repo/src/compiler/bootstrap"
export LD_LIBRARY_PATH="$llvm_directory${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export XDG_CACHE_HOME="$output/cache"
export SIGIL_SOURCE_REVISION="$revision"
unset SIGIL_RUNTIME_ARCHIVE SIGIL_SANITIZED_RUNTIME_ARCHIVE PYTHONHOME PYTHONPATH VIRTUAL_ENV

bash "$bootstrap/install-bundle.sh" "$seed_archive" "$3" "$4" "$output/seed"
# Exercise the seed with its own installed runtime before selecting the new one.
"$output/seed/sigil" run --build-dir="$output/seed-smoke" \
    "$repo/tests/frontend/standalone/cases/scalar_arithmetic.sl" > "$output/seed-smoke.txt"
printf '42\n' | cmp - "$output/seed-smoke.txt"
bash "$bootstrap/build-runtime.sh" "$repo" "$output/runtime.a"
bash "$bootstrap/rebuild.sh" "$repo" "$output/seed/sigil" "$output/runtime.a" "$llvm" "$output/compiler" --portable
bash "$bootstrap/build-runtime.sh" "$repo" "$output/compiler/sigil.runtime.asan.a" --sanitize=address

release="$output/sigil-linux-x86_64.tar.gz"
bash "$bootstrap/bundle.sh" "$repo" "$output/compiler" "$revision" "$epoch" "$release" "$4" "$3"
bash "$bootstrap/bundle.sh" "$repo" "$output/compiler" "$revision" "$epoch" "$output/repeated.tar.gz" "$4" "$3"
cmp -- "$release" "$output/repeated.tar.gz"
digest=$(sha256sum < "$release")
bash "$bootstrap/install-bundle.sh" "$release" "${digest%% *}" "$revision" "$output/installed"

mapfile -t info < "$output/installed/BUILD-INFO"
if [[ ${info[4]:-} != "seed_revision=$4" || ${info[5]:-} != "seed_sha256=${3,,}" ]]; then
    printf '%s\n' 'Installed release does not identify the verified bootstrap seed.' >&2
    exit 1
fi

bash "$repo/tests/frontend/standalone/rollback.sh" "$repo" "$output/seed" "$output/installed" \
    "$release" "${digest%% *}" "$revision" "$output/rollback"
bash "$bootstrap/test-installed.sh" "$repo" "$output"
printf '%s  %s\n' "${digest%% *}" "$release"
