#!/usr/bin/env bash
# Exercise the installed sigilc launcher and consume both kinds of C library.
set -euo pipefail
sigilc=$1
mkdir -- "$2"
cd -- "$2"
cat >answer.sl <<'SIGIL'
extern 'C' fn scale(value: int32) -> int64:
    return int64(value) * 2
SIGIL
"$sigilc" answer.sl --emit=header --emit=staticlib --emit=shared
cat >client.c <<'C'
#include "answer.h"
int main(void) {
    return scale(21) != 42 || scale(-4) != -8;
}
C
for suffix in a so; do
    cc -Wall -Werror -I build client.c "build/libanswer.$suffix" -o "client-$suffix"
    "./client-$suffix"
done

printf '\nfn main() -> None:\n    print(scale(21))\n' >>answer.sl
"$sigilc" answer.sl --run --emit=header --emit=exe --build-dir program >actual
printf '42\n' | cmp - actual
cmp -- build/answer.h program/answer.h
[[ -x program/answer ]]

status=0
"$sigilc" answer.sl --run --emit=exe --emit=invalid --build-dir invalid >out 2>err || status=$?
[[ $status == 2 && ! -s out && ! -e invalid && $(<err) == *"invalid choice: 'invalid'"* ]]
