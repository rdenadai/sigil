#!/usr/bin/env bash
# Run the installed CLI against isolated package repositories.
set -euo pipefail

compiler=$1
scratch=$2
mkdir -- "$scratch"
cd -- "$scratch"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export XDG_CONFIG_HOME="$scratch/config"

"$compiler" new app
"$compiler" new library

cd app
printf "\n[dependencies]\n" >> sigil.toml
cp -- sigil.toml "$scratch/original.toml"
"$compiler" add library --path ../library
"$compiler" fetch --locked
tree=$("$compiler" tree)
[[ "$tree" == *$'\n  library 0.1.0 ('* ]]
"$compiler" update --target . library
cp -- sigil.toml "$scratch/manifest.toml"
cp -- sigil.lock "$scratch/lock.toml"
status=0
"$compiler" add missing --path ../missing 2>"$scratch/add-error" || status=$?
[[ "$status" == 1 && $(<"$scratch/add-error") == *"path dependency 'missing' not found"* ]]
cmp -- sigil.toml "$scratch/manifest.toml"
cmp -- sigil.lock "$scratch/lock.toml"

"$compiler" fmt --check main.sl
diagnostics=$("$compiler" lint --format=json main.sl)
[[ "$diagnostics" =~ \"diagnostics\":[[:space:]]*\[\] ]]
[[ $("$compiler" run --build-dir "$scratch/build" main.sl) == 'hello, world' ]]
"$compiler" remove library
cmp -- sigil.toml "$scratch/original.toml"
"$compiler" fetch --locked

cd -- "$scratch"
git_fixture() {
    git -c user.name=fixture -c user.email=fixture@example.test -C "$1" "${@:2}"
}
git_fixture library init --quiet
printf '%s\n' 'module library.words' 'export const answer = 42' > library/words.sl
printf '%s\n' "test 'library release':" '    assert true' > library/library_test.sl
git_fixture library add --all
git_fixture library commit --quiet -m 'Library fixture'
git_fixture library tag v0.1.0
(
    cd app
    "$compiler" add library --git "file://$scratch/library" --tag v0.1.0
    PATH= "$compiler" fetch --locked
    "$compiler" remove library
)
mkdir index
git_fixture index init --quiet
git_fixture index config user.name fixture
git_fixture index config user.email fixture@example.test
git_fixture index commit --quiet --allow-empty -m 'Index fixture'
"$compiler" publish library --index "$scratch/index" --git https://example.test/library.git --test
test -f index/library.toml
[[ $(git_fixture index log -1 --format=%s) == 'publish library 0.1.0' ]]
"$compiler" publish library --index "$scratch/index" --yank 0.1.0
[[ $(<index/library.toml) == *'yanked = true' ]]
"$compiler" publish library --index "$scratch/index" --unyank 0.1.0
[[ $(<index/library.toml) != *'yanked = true'* ]]
[[ -z $(git_fixture index status --porcelain) && -z $(git_fixture library status --porcelain) ]]

# Use a local repository URL for dependency resolution in the local index.
record=$(<index/library.toml)
published=https://example.test/library.git
fixture="file://$scratch/library"
printf '%s\n' "${record/"$published"/"$fixture"}" > index/library.toml
git_fixture index add library.toml
git_fixture index commit --quiet -m 'Use the local library fixture'
(
    cd app
    printf '\n[registries]\nfixture = "%s"\n' "file://$scratch/index" >> sigil.toml
    "$compiler" add library --registry fixture --version 0.1.0
    mv -- "$scratch/index" "$scratch/index-offline"
    mv -- "$scratch/library" "$scratch/library-offline"
    "$compiler" fetch --locked
    mv -- "$scratch/index-offline" "$scratch/index"
    mv -- "$scratch/library-offline" "$scratch/library"
    printf '%s\n' 'from library.words import answer' 'fn main() -> None:' '    print(answer)' > main.sl
    [[ $("$compiler" run --build-dir "$scratch/registry-build" main.sl) == 42 ]]
)
