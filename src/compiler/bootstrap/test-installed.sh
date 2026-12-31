#!/usr/bin/env bash
# Test the installed compiler against the fixtures from its source revision.
set -euo pipefail

repo=$1
output=$2

# The diagnostics JSON is indented as the reference prints it; the patterns below are on one line.
compact() { sed -E 's/^ +//; s/": /":/' | tr -d '\n'; }

cd -- "$repo"
compiler="$output/installed/sigil"
revision=$(sed -n 's/^source_revision=//p' "$output/installed/BUILD-INFO")
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)
for name in sigil sigilc; do
    reported=$("$output/installed/$name" --version)
    [[ "$reported" == "$name $version"$'\n'"commit: $revision"$'\n'"LLVM: 2"[01]"."* ]]
done
bash tests/frontend/standalone/verification.sh "$compiler" "$output/verification"
runner_source=tests/frontend/standalone/runner.sl
"$compiler" build --build-dir "$output/tools" "$runner_source"
"$output/tools/runner" "$compiler" "$repo/tests/frontend/standalone/cases" "$output/smoke"
"$compiler" build --build-dir "$output/tools" tests/frontend/standalone/diagnostic_cases.sl
mkdir -- "$output/diagnostics"
"$output/tools/diagnostic_cases" "$compiler" tests/frontend/standalone/cases/gadt-diagnostics.json "$output/diagnostics"
"$compiler" test --seed 466 --cases 25 --build-dir "$output/tests" tests/properties
"$compiler" test --sanitize=address --seed 466 --cases 10 --filter 'split then join' \
    --build-dir "$output/sanitized-tests" tests/properties/text_test.sl
"$compiler" test --sanitize=address --optimize --build-dir "$output/effect-tests" \
    tests/frontend/standalone/effects_test.sl
"$compiler" build --build-dir "$output/tools" tests/benchmarks/native/compare.sl
"$output/tools/compare" validate "$compiler" "$output/benchmarks"
samples="$output/benchmark-pairs.csv"
printf '%s\n' 'variant,trial,user_s,system_s,wall_s,peak_kib' \
    'old,1,0.8,0.2,2.0,100' 'new,1,0.3,0.2,2.0,125' > "$samples"
summary=$("$output/tools/compare" summary "$samples")
[[ "$summary" == $'metric,new_over_old,verdict\ncpu_s,0.5,better\nwall_s,1,noise\npeak_kib,1.25,worse' ]]
package=docs/examples/02-intermediate/21-packages
workspace=docs/examples/02-intermediate/21b-workspace
"$compiler" fetch --locked "$package"
"$compiler" fetch --locked "$workspace"
bash tests/frontend/standalone/packages.sh "$compiler" "$output/package-cli"
bash tests/frontend/standalone/exports.sh "$output/installed/sigilc" "$output/exports"
"$compiler" build --build-dir "$output/tools" tests/e2e/run_examples.sl
"$output/tools/run_examples" "$compiler" "$output/examples"
diagnostics=$("$output/installed/sigilc" --check --format=json "$repo/tests/frontend/standalone/cases/greeting.sl" | compact)
[[ "$diagnostics" == *'"diagnostics":[]}' ]]

# The checkout launchers must work from outside the source tree with only the native tools on PATH.
(
    export SIGIL_TOOLCHAIN="$output/installed"
    mkdir -- "$output/checkout"
    cd -- "$output/checkout"
    cp -- "$repo/tests/frontend/standalone/cases/scalar_arithmetic.sl" 'some file.sl'
    "$repo/bin/sigil" run 'some file.sl' > actual
    printf '42\n' | cmp - actual
    diagnostics=$("$repo/bin/sigilc" --check --format=json 'some file.sl' | compact)
    [[ "$diagnostics" == *'"diagnostics":[]}'* ]]
)
# Rehearse the default checkout layout without relying on the caller's environment.
(
    unset SIGIL_TOOLCHAIN
    checkout="$output/default checkout"
    mkdir -p "$checkout/build" "$checkout/bin" "$checkout/caller/src"
    cp "$repo/bin/sigil" "$repo/bin/sigilc" "$checkout/bin/"
    ln -s "$output/installed" "$checkout/build/installed"
    cd "$checkout/caller"
    cp "$repo/tests/frontend/standalone/cases/scalar_arithmetic.sl" 'some file.sl'
    "$checkout/bin/sigil" run 'some file.sl' > actual
    printf '42\n' | cmp - actual
    diagnostics=$("$checkout/bin/sigilc" --check --format=json 'some file.sl' | compact)
    [[ "$diagnostics" == *'"diagnostics":[]}'* ]]
)
