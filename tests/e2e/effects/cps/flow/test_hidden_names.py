"""Variables of a block that hide variables of the function around it, across suspensions."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a frame keeps the variables of the function between suspensions.

LOOPS = """effect Ask:
    fn next(a: string) -> string:
        ...
fn work() -> string & {Ask}:
    let v: string = `o{1}`
    for c in ['a', 'b']:
        print(v)
        let v: string = c
        perform Ask.next(v)
    let k: int32 = 0
    loop k < 2:
        k += 1
        let v: int32 = k
        perform Ask.next(`{v}`)
        if v == 2:
            break
    for i in 0..2:
        let v: list[string] = [perform Ask.next(`{i}`)]
        if v.len() == 5:
            continue
    try:
        let q: string = perform Ask.next('q')
        for c in 'xy':
            let v: string = `{c}{q}`
            print(v)
            perform Ask.next(v)
    finally:
        print(v)
    return v
fn main() -> None:
    let r: string = handle work():
        effect Ask.next(a) => resume a
    print(r)
"""

FINALLY = """effect Ask:
    fn next(a: string) -> string:
        ...
fn work(p: string) -> string & {Ask}:
    let v: string = `o{1}`
    try:
        perform Ask.next('1')
        if p == 'a':
            let v: string = `in{p}`
            try:
                perform Ask.next(v)
            finally:
                print(`f1 {v}`)
            perform Ask.next(v)
        for i in 0..1:
            let v: int32 = i
            perform Ask.next(`{v}`)
    finally:
        let k: string = v
        print(`f2 {k} {v}`)
    return v
fn main() -> None:
    let r: string = handle work('a'):
        effect Ask.next(a) => resume a
    print(r)
    let q: string = handle work('a'):
        effect Ask.next(a):
            if a == 'ina':
                return abort a
            return resume a
    print(q)
"""

BRANCHES = """effect Ask:
    fn next(a: string) -> string:
        ...
fn parse(x: string) -> Result[string, string]:
    return x == 'z' ? Err('bad') : Ok(`{x}!`)
fn work(p: string) -> string & {Ask}:
    let v: string = `o{1}`
    let e: string = 'e'
    if p != 'q':
        match parse(p):
            Ok(v) => print(perform Ask.next(v))
            Err(e) => print(perform Ask.next(e))
    print(`{v}{e}`)
    try:
        let w: string = perform Ask.next('w')
        match parse(p):
            Ok(v) => print(perform Ask.next(v))
            Err(w) => print(perform Ask.next(w))
    finally:
        print(`f {v}`)
    print(w)
    for i in 0..2:
        if i == 0:
            let e: int32 = i
            perform Ask.next(`{e}`)
        else:
            match parse(p):
                Ok(v) => print(perform Ask.next(v))
                Err(e) => print(perform Ask.next(e))
    if p == 'a':
        v := `{v}+`
        perform Ask.next('b')
        v := `{v}+`
        let v: string = 'in'
        perform Ask.next(v)
    return `{v}{e}`
fn main() -> None:
    for p in ['a', 'z']:
        let r: string = handle work(p):
            effect Ask.next(a) => resume a
        print(r)
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(LOOPS, "o1\no1\nxq\nyq\no1\no1\no1\no1\no1\n", id="loops"),
        pytest.param(
            FINALLY,
            "f1 ina\nf2 o1 o1\nf2 o1 o1\nf2 o1 o1\nf1 ina\nf2 o1 o1\nf2 o1 o1\no1\nf1 ina\nf2 o1 o1\nf2 o1 o1\nina\n",
            id="finally",
        ),
        pytest.param(
            BRANCHES,
            "a!\no1e\na!\nf o1\nw\na!\nf o1\nf o1\no1++e\nbad\no1e\nbad\nf o1\nw\nbad\nf o1\nf o1\no1e\n",
            id="branches",
        ),
    ],
)
def test_hidden_variables_keep_their_value(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)
