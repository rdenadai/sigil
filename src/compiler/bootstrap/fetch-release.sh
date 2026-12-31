#!/usr/bin/env bash
# Download the release pinned in release.txt, verify it and install it in build/installed.
set -euo pipefail

if [[ $# -ne 0 ]]; then
    printf '%s\n' 'usage: fetch-release.sh' >&2
    exit 2
fi
bootstrap=$(dirname -- "$(realpath -e -- "${BASH_SOURCE[0]}")")
root=$(realpath -e -- "$bootstrap/../../..")
metadata="$bootstrap/release.txt"

field() { sed -n "s/^$1=//p" "$metadata"; }
version=$(field version)
url=$(field url)
revision=$(field revision)
digest_field=sha256
case ${SIGIL_RELEASE_LLVM:-21} in
21) ;;
20)
    url=${url%.tar.gz}-llvm20.tar.gz
    digest_field=sha256_llvm20
    ;;
*)
    printf '%s\n' 'SIGIL_RELEASE_LLVM is 21 or 20.' >&2
    exit 2
    ;;
esac
digest=$(field "$digest_field")
for name in version url "$digest_field" revision; do
    if [[ -z $(field "$name") ]]; then
        printf '%s has no %s. Fill it from the published release.\n' "$metadata" "$name" >&2
        exit 2
    fi
done
if [[ "$(uname -s)-$(uname -m)" != Linux-x86_64 ]]; then
    printf '%s\n' 'Releases are built for Linux x86-64 only.' >&2
    exit 2
fi
destination="$root/build/installed"
if [[ -e "$destination" || -L "$destination" ]]; then
    printf '%s already exists. Move it away to install %s.\n' "$destination" "$version" >&2
    exit 2
fi

mkdir -p -- "$root/build"
workspace=$(mktemp -d -- "$root/build/.sigil-fetch.XXXXXXXX")
trap 'rm -rf -- "$workspace"' EXIT
curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 --output "$workspace/archive" -- "$url"
bash "$bootstrap/install-bundle.sh" "$workspace/archive" "$digest" "$revision" "$destination"
