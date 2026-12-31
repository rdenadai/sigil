#!/usr/bin/env bash
# Check the installed driver and solver integration outside a Sigil project.
set -euo pipefail

compiler=$1
# The diagnostics JSON is indented as the reference prints it; the patterns below are on one line.
compact() { sed -E 's/^ +//; s/": /":/' | tr -d '\n'; }

mkdir -- "$2"
cd -- "$2"
printf '%s\n' 'pure fn safe(x: int32) -> int32:' '    return x + 0' > safe.sl
printf '%s\n' 'pure fn next(x: int32) -> int32:' '    return x + 1' > overflow.sl

# The solver is optional for ordinary compilation. A requested proof must
# fail explicitly in text mode, and return structured errors in JSON mode.
mkdir no-solver
PATH="$PWD/no-solver" "$compiler" check safe.sl
status=0
PATH="$PWD/no-solver" "$compiler" check --verify safe.sl >missing.txt 2>&1 || status=$?
[[ $status == 1 && $(<missing.txt) == *'error[E0429]'* ]]
missing=$(PATH="$PWD/no-solver" "$compiler" check --format=json --verify safe.sl | compact)
[[ $missing == *'"stage":"verify","severity":"error","code":"E0429"'* ]]

if command -v z3 >/dev/null; then
    summary=$("$compiler" check --verify safe.sl 2>&1)
    [[ $summary == 'verified 1 function(s), 0 not proven, 0 not verified' ]]
    report=$("$compiler" check --verify --format=json overflow.sl | compact)
    [[ $report == *'"stage":"verify","severity":"warning","code":"E0425"'* ]]
    [[ $report == *'"note":"counterexample: x = 2147483647"'* ]]
    printf '%s\n' 'verification: proved safe arithmetic and found the int32 overflow witness'
else
    printf '%s\n' 'verification: no z3 on PATH, skipped the proof and counterexample checks'
fi
