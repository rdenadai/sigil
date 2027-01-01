#!/usr/bin/env bash
# This is part of the Python comparison suite. The installed compiler never imports the test runner.
set -euo pipefail
if [[ $# -lt 4 || ! $3 =~ ^[1-9][0-9]*$ ]]; then
    echo 'usage: compare-suite.sh INSTALLED_SIGIL NEW_REPORT_DIR WORKERS PYTEST_TARGET...' >&2
    exit 2
fi
compiler=$(realpath -e -- "$1")
install=$(dirname -- "$compiler")
report=$(realpath -m -- "$2")
workers=$3
shift 3
repo=$(git rev-parse --show-toplevel)
tools="$repo/tests/benchmarks/native"
python=$(type -P python)
[[ -x "$compiler" && "$compiler" == "$install/sigil" && -s "$compiler.runtime.asan.a" ]]
(cd "$install"; sha256sum --check --strict SHA256SUMS)
IFS= read -r source < "$install/BUILD-INFO"
revision=${source#source_revision=}
[[ "$source" == source_revision=* && "$revision" =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]]
git -C "$repo" cat-file -e "$revision^{commit}"
mkdir -- "$report"
cp -- "$install/BUILD-INFO" "$install/SHA256SUMS" "$report/"
git -C "$repo" rev-parse HEAD > "$report/harness-revision"
printf '%s\n' "$workers" > "$report/workers"
printf '%s\n' "$@" > "$report/targets"
unset SIGIL_TOOLCHAIN SIGIL_NATIVE_FRONTEND SIGIL_NATIVE_CODEGEN SIGIL_STANDALONE_E2E SIGIL_STANDALONE_EXAMPLES
unset SIGIL_STANDALONE_PACKAGES SIGIL_RUNTIME_ARCHIVE SIGIL_SANITIZED_RUNTIME_ARCHIVE SIGIL_ASAN_CACHE
unset PYTEST_ADDOPTS PYTEST_CURRENT_TEST
export PYTHONHASHSEED=0
# Keep the tracer identical even if the compiler revision predates the measurement script.
cp -- "$tools/trace_compiler.py" "$report/"
export PYTHONPATH="$report"
failure=0
for role in reference native; do
    tree="$report/$role"
    mkdir -- "$tree"
    git -C "$repo" archive "$revision" | tar -xf - -C "$tree"
    if [[ "$role" == native ]]; then
        export SIGIL_STANDALONE_E2E="$compiler" SIGIL_STANDALONE_PACKAGES="$compiler"
        export SIGIL_SANITIZED_RUNTIME_ARCHIVE="$compiler.runtime.asan.a"
    fi
    cd -- "$tree"
    # Keep both outcomes even when pytest reports a regression on one side.
    status=0
    /usr/bin/time -o "$report/$role.time" -f 'wall_s=%e user_s=%U system_s=%S peak_kib=%M exit=%x' \
        "$python" -m pytest -p trace_compiler -q --tb=short -n "$workers" \
        --junitxml="$report/$role.xml" "$@" > "$report/$role.log" 2>&1 || status=$?
    cat "$report/$role.time"
    if (( status != 0 )); then
        failure=1
    fi
done
"$python" "$report/trace_compiler.py" "$report"
exit "$failure"
