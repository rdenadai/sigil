#!/usr/bin/env bash
# Run from the repository root. No base means all documentation checks.
set -euo pipefail
guide=false
catalog=false
diagnostics=false
async_example=false

if [[ -n ${1:-} ]]; then
    base=$(git merge-base "$1" HEAD)
    paths=$(mktemp)
    trap 'rm -f -- "$paths"' EXIT
    # Check both sides of renames and include local work before the first commit.
    git diff --no-renames --name-only -z "$base" -- > "$paths"
    git ls-files --others --exclude-standard -z >> "$paths"
    while IFS= read -r -d '' path; do
        case "$path" in
            .forgejo/ci/check-docs.sh|.forgejo/workflows/sep-index.yml)
                catalog=true
                diagnostics=true
                async_example=true ;;
            src/compiler/bootstrap/fetch-release.sh|src/compiler/bootstrap/release.txt) catalog=true ;;
            docs/proposals/034-structured-diagnostics.md) catalog=true; diagnostics=true ;;
            docs/proposals/*|tools/sep_index.sl|tests/sep_index.sh|tests/test_guide_status.py) catalog=true ;;
            docs/lang/04-expert/02-async.md) async_example=true ;;
            README.md|docs/*.md) guide=true ;;
        esac
    done < "$paths"
else
    catalog=true
    diagnostics=true
    async_example=true
fi

if "$catalog"; then
    bin/sigilc tools/sep_index.sl
    tools/build/sep_index --check
    bash tests/sep_index.sh
elif ! "$guide" && ! "$async_example"; then
    exit 0
fi

tests=(tests/test_guide_status.py)
if "$diagnostics"; then
    tests+=(tests/cli/test_diagnostic_codes.py::test_sep_table_matches_code_list)
fi
if "$async_example"; then
    tests+=(tests/e2e/net/test_transfers.py::test_the_example_of_the_user_guide_runs)
fi
uv run pytest -q "${tests[@]}"
