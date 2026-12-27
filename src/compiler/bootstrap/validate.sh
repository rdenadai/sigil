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
unset SIGIL_RUNTIME_ARCHIVE PYTHONHOME PYTHONPATH VIRTUAL_ENV

bash "$bootstrap/install-bundle.sh" "$seed_archive" "$3" "$4" "$output/seed"
bash "$bootstrap/build-runtime.sh" "$repo" "$output/runtime.a"
bash "$bootstrap/rebuild.sh" "$repo" "$output/seed/sigil" "$output/runtime.a" "$llvm" "$output/compiler" --portable

release="$output/sigil-linux-x86_64.tar.gz"
bash "$bootstrap/bundle.sh" "$repo" "$output/compiler" "$revision" "$epoch" "$release"
bash "$bootstrap/bundle.sh" "$repo" "$output/compiler" "$revision" "$epoch" "$output/repeated.tar.gz"
cmp -- "$release" "$output/repeated.tar.gz"
digest=$(sha256sum < "$release")
bash "$bootstrap/install-bundle.sh" "$release" "${digest%% *}" "$revision" "$output/installed"

cd -- "$repo"
compiler="$output/installed/sigil"
runner_source=tests/frontend/standalone/runner.sl
"$compiler" build --build-dir "$output/tools" "$runner_source"
"$output/tools/runner" "$compiler" "$repo/tests/frontend/standalone/cases" "$output/smoke"
"$compiler" build --build-dir "$output/tools" tests/frontend/standalone/diagnostic_cases.sl
mkdir -- "$output/diagnostics"
"$output/tools/diagnostic_cases" "$compiler" tests/frontend/standalone/cases/gadt-diagnostics.json "$output/diagnostics"
"$compiler" test --seed 466 --cases 25 --build-dir "$output/tests" tests/properties
"$compiler" build --build-dir "$output/tools" tests/benchmarks/native/compare.sl
"$output/tools/compare" validate "$compiler" "$output/benchmarks"
package=docs/examples/02-intermediate/21-packages
workspace=docs/examples/02-intermediate/21b-workspace
"$compiler" fetch --locked "$package"
"$compiler" fetch --locked "$workspace"
bash tests/frontend/standalone/packages.sh "$compiler" "$output/package-cli"
"$compiler" build --build-dir "$output/tools" tests/e2e/run_examples.sl
"$output/tools/run_examples" "$compiler" "$output/package-examples" 21-packages
"$output/tools/run_examples" "$compiler" "$output/workspace-examples" 21b-workspace
diagnostics=$("$output/installed/sigilc" --check --format=json "$repo/tests/frontend/standalone/cases/greeting.sl")
[[ "$diagnostics" == *'"diagnostics":[]}' ]]
printf '%s  %s\n' "${digest%% *}" "$release"
