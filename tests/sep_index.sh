#!/usr/bin/env bash
# Exercise the compiled catalog tool in isolation, including invalid proposals.
set -euo pipefail
cd "$(dirname "$0")/.."
tool=tools/build/sep_index
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
dir=$work/proposals
mkdir "$dir"
readme=$dir/README.md
printf '%s\n' '# Keep' '<!-- BEGIN SEP INDEX -->' '<!-- END SEP INDEX -->' 'Keep footer' > "$readme"

# Starting with the real template catches new fields omitted from either side.
proposal() {
    local id=$1 status=$2 approval=$3 dependencies=$4
    sed -e "s/^sep: 000$/sep: $id/" -e 's/YYYY-MM-DD/2026-01-01/' \
        -e "s/^approved:$/approved:$approval/" -e "s/^depends-on:.*/depends-on: $dependencies/" \
        -e "s/proposed$/${status}/" -e "s/Status:\*\* proposed/Status:** $status/" \
        docs/proposals/TEMPLATE.md > "$dir/$id-test.md"
}

reject() {
    local message=$1
    shift
    cp "$readme" "$work/before"
    if "$tool" "$@" "$dir" >"$work/output" 2>&1; then
        echo "Expected error containing $message" >&2
        exit 1
    fi
    grep -Fq "$message" "$work/output" || { cat "$work/output" >&2; exit 1; }
    cmp "$readme" "$work/before"
}

proposal 003 in-progress 2026-01-02 '[001]'
proposal 001 deferred '' '[]'
reject 'stale SEP index' --check
"$tool" "$dir"
"$tool" --check "$dir"
grep -Fxq '# Keep' "$readme"
grep -Fxq 'Keep footer' "$readme"
grep -Fq '| in-progress | 1 |' "$readme"
grep -Fq '| deferred | 1 |' "$readme"
grep -Fq '| SEP-003 | [001](001-test.md)' "$readme"
cp "$readme" "$work/expected"
"$tool" "$dir"
cmp "$readme" "$work/expected"

cp "$dir/001-test.md" "$dir/001-copy.md"
reject 'duplicate SEP ID'
rm "$dir/001-copy.md"
proposal 001 proposed '' '[003]'
reject 'dependency cycle'
proposal 001 proposed '' '[004]'
reject 'unknown SEP-004'
proposal 001 proposed '' '[001]'
reject 'self reference'
proposal 001 accepted '' '[]'
reject 'requires approved date'
proposal 001 accepted 2026-02-30 '[]'
reject 'invalid or out-of-order'
proposal 001 proposed '' '[]'
sed -i 's/^categories:.*/categories: [unknown]/' "$dir/001-test.md"
reject 'invalid categories'
proposal 001 proposed '' '[]'
sed -i 's/^> \*\*Status:\*\* proposed/> **Status:** accepted/' "$dir/001-test.md"
reject 'expected > **Status:** proposed'
proposal 001 proposed '' '[]'
echo '<!-- END SEP INDEX -->' >> "$readme"
reject 'expected one pair'
