#!/usr/bin/env bash
# Test the installed compiler against the fixtures from its source revision.
set -euo pipefail

repo=$1
output=$2

cd -- "$repo"
compiler="$output/installed/sigil"
runner_source=tests/frontend/standalone/runner.sl
"$compiler" build --build-dir "$output/tools" "$runner_source"
"$output/tools/runner" "$compiler" "$repo/tests/frontend/standalone/cases" "$output/smoke"
"$compiler" build --build-dir "$output/tools" tests/frontend/standalone/diagnostic_cases.sl
mkdir -- "$output/diagnostics"
"$output/tools/diagnostic_cases" "$compiler" tests/frontend/standalone/cases/gadt-diagnostics.json "$output/diagnostics"
"$compiler" test --seed 466 --cases 25 --build-dir "$output/tests" tests/properties
"$compiler" test --sanitize=address --seed 466 --cases 10 --filter 'split then join' \
    --build-dir "$output/sanitized-tests" tests/properties/text_test.sl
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
