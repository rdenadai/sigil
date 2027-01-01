#!/usr/bin/env bash
# Rebuild a Linux x86-64 compiler from an existing native compiler and runtime.
set -euo pipefail
if [[ $# -ne 5 && ( $# -ne 6 || "${6:-}" != --portable ) ]]; then
    printf '%s\n' 'usage: rebuild.sh REPO_ROOT SEED_COMPILER RUNTIME_ARCHIVE LLVM_LIBRARY NEW_OUTPUT_DIR [--portable]' >&2
    exit 2
fi
repo=$(realpath -e -- "$1")
seed=$(realpath -e -- "$2")
runtime=$(realpath -e -- "$3")
llvm=$(realpath -e -- "$4")
if [[ ! -x "$seed" || ! -f "$runtime" || ! -f "$llvm" ]]; then
    printf '%s\n' 'A native seed compiler, C runtime archive and LLVM library are required.' >&2
    exit 2
fi
mkdir -- "$5"
output=$(realpath -e -- "$5")
workspace=$(mktemp -d -- "$output/.bootstrap.XXXXXXXX")
trap 'rm -rf -- "$workspace"' EXIT
export SIGIL_RUNTIME_ARCHIVE="$runtime"
# The compiler reports this commit with --version. An exported source tree has no .git, so its caller names it.
if [[ -z ${SIGIL_SOURCE_REVISION:-} ]]; then
    SIGIL_SOURCE_REVISION=unknown
    if [[ -e "$repo/.git" ]]; then
        SIGIL_SOURCE_REVISION=$(git -C "$repo" rev-parse HEAD)
        changes=$(git -C "$repo" status --porcelain -- src pyproject.toml)
        if [[ -n "$changes" ]]; then
            SIGIL_SOURCE_REVISION+=-dirty
        fi
    fi
fi
export SIGIL_SOURCE_REVISION
llvm_directory=$(dirname -- "$llvm")
llvm_link=("--link-arg=$llvm" --link-arg=-Xlinker --link-arg=-rpath
    --link-arg=-Xlinker "--link-arg=$llvm_directory")
if [[ "${6:-}" == --portable ]]; then
    llvm_name=$(basename -- "$llvm")
    llvm_link=("--link-search=$llvm_directory" "--link-arg=-l:$llvm_name")
    export LD_LIBRARY_PATH="$llvm_directory${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
"$seed" build --optimize --build-dir "$workspace/tools" "$repo/src/compiler/bootstrap/prepare_sources.sl"
"$workspace/tools/prepare_sources" "$repo" "$workspace/snapshot"

# The package cache of the compiler calls OpenSSL itself, so no symbol of the runtime asks for it.
llvm_link+=(--link-arg=-lcrypto)

source_file="$workspace/snapshot/frontend.sl"
build_compiler() {
    local compiler=$1
    local directory=$2
    "$compiler" build --optimize --build-dir "$directory" \
        "${llvm_link[@]}" "$source_file"
}

build_compiler "$seed" "$workspace/stage1"
stage_one="$workspace/stage1/frontend"
build_compiler "$stage_one" "$workspace/stage2"
stage_two="$workspace/stage2/frontend"
# Both compilers see the same source paths, options and empty executable search path.
(
    cd "$workspace/snapshot"
    PATH='' "$stage_one" compile-object frontend.sl "$workspace/stage1.o"
    PATH='' "$stage_two" compile-object frontend.sl "$workspace/stage2.o"
)
cmp -- "$workspace/stage1.o" "$workspace/stage2.o"
cp -- "$runtime" "$output/sigil.runtime.a"
mv -- "$stage_two" "$output/sigil"
printf 'Reproduced compiler object and installed %s\n' "$output/sigil"
