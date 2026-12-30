#!/usr/bin/env bash
# Instrument only a private snapshot. Never install this compiler as a bootstrap seed.
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "usage: profile-build.sh INSTALLED_SIGIL LLVM_SHARED_LIBRARY NEW_DIRECTORY" >&2
    exit 2
fi
compiler=$(realpath -e -- "$1")
llvm=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "$0")/../../.." && pwd)
test -x "$compiler" && test -s "$compiler.runtime.a" || exit 1
mkdir -- "$out"
"$compiler" build --build-dir "$out/tools" "$repo/src/compiler/bootstrap/prepare_sources.sl"
"$out/tools/prepare_sources" "$repo" "$out/snapshot"

# The verified build has its own emission path. Only time ordinary executable builds.
for module in source_unit source_project codegen_driver native_build; do
    file="$out/snapshot/$module.sl"
    awk -v module="$module" '
        function start(name) {
            print indent "let bench_" name " = bench_clock.monotonic()"
        }
        function stop(label, name) {
            print indent "print(`" label ",{bench_" name ".elapsed().nanoseconds()}`)"
            seen[label]++
        }
        function timed(name) { start(name); print; stop(name, name) }
        BEGIN {
            print "import std.chrono.time as bench_clock"
            expected["source_unit"] = "lexer parser"
            expected["source_project"] = "analyzer"
            expected["codegen_driver"] = "hit miss ir llvm store"
            expected["native_build"] = "link"
        }
        { match($0, /^ */); indent = substr($0, 1, RLENGTH) }
        /^export async fn compile_verified_artifacts\(/ { verified = 1 }
        verified { print; next }
        /^    let lexed = scan\(lines\)$/ { timed("lexer"); next }
        /^    let parsed = Parser\(lexed.tokens\).parse\(\)$/ { timed("parser"); next }
        /^        let compiled = try analyze_source\(/ { timed("analyzer"); next }
        /^        let cached = eligible / { start("cache") }
        /^        if cached is string and restore_object\(/ { hit = 1; print; next }
        hit { stop("hit", "cache"); hit = 0 }
        /^        let ir = try emit_scalar_ir\(units,/ { stop("miss", "cache"); timed("ir"); next }
        /^        try llvm_object\(ir, object_file,/ { timed("llvm"); next }
        /^            remember_object\(cached, object_file\)$/ { timed("store"); next }
        /^        status := await link_artifact\(plan, artifact\)$/ { timed("link"); next }
        { print }
        END {
            split(expected[module], phases, " ")
            for (i in phases) {
                if (seen[phases[i]] != 1) {
                    print "Missing or ambiguous timing point in " module ": " phases[i] > "/dev/stderr"
                    exit 1
                }
            }
        }
    ' "$file" > "$file.tmp"
    mv -- "$file.tmp" "$file"
done

"$compiler" build --optimize --build-dir "$out" --link-arg="$llvm" \
    --link-arg=-Xlinker --link-arg=-rpath --link-arg=-Xlinker --link-arg="$(dirname "$llvm")" \
    "$out/snapshot/frontend.sl"
cp -- "$compiler.runtime.a" "$out/frontend.runtime.a"
