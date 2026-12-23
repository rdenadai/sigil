"""A loop in a function with effects keeps the value that it starts with."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_list_loop_keeps_its_list_when_the_body_assigns_the_variable(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect E:
    fn go(s: string) -> int32:
        ...
    fn hi(s: string) -> int32:
        ...
fn inner() -> int32 & {E}:
    return perform E.go('x')
fn over_list(t: list[string]) -> string & {E}:
    let acc = ''
    for s in t:
        t := [`z{1}`]
        let n = perform E.go(s)
        acc := `{acc}{s}{n}`
    return `{acc} {t.len()}`
fn grown(t: list[string]) -> string & {E}:
    let acc = ''
    for s in t:
        if t.len() < 4:
            t.append('more')
        let n = perform E.go(s)
        acc := `{acc}{s}{n}`
    return acc
fn indexed(t: list[string]) -> string & {E}:
    let acc = ''
    for i, s in t:
        let n = perform E.go(s)
        t := []
        acc := `{acc}{i}{s}{n}`
        if i == 1:
            break
    return acc
fn unpacked(t: list[string]) -> string & {E}:
    let acc = ''
    for s in t:
        let n = perform E.go(s)
        (t, acc) := ([`y{1}`], `{acc}{s}{n}`)
    return acc
fn by_clause(t: list[string]) -> string & {E}:
    let acc = ''
    for s in t:
        let n = handle inner():
            effect E.go(q):
                t := ['c']
                return resume 3
            effect E.hi(q) => resume 2
        let m = perform E.go(s)
        acc := `{acc}{s}{n}{m}`
    return acc
fn show(f: Callable[list[string], string] & {E}) -> None:
    let r = handle f([`a{1}`, 'b']):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(r)
fn main() -> None:
    show(over_list)
    show(grown)
    show(indexed)
    show(unpacked)
    show(by_clause)
""",
        "a11b1 1\na11b1more1more1\n0a111b1\na11b1\na131b31\n",
    )


def test_every_loop_keeps_what_it_starts_with(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect E:
    fn go(s: string) -> int32:
        ...
    fn hi(s: string) -> int32:
        ...
fn over_string(t: string) -> string & {E}:
    let acc = ''
    for s in t:
        t := `z{1}`
        let n = perform E.go('q')
        acc := `{acc}{s}{n}`
    return acc
fn over_set(t: set[string]) -> int32 & {E}:
    let acc = 0
    for s in t:
        t := {'z'}
        let n = perform E.go(s)
        acc := acc + n
    return acc
fn over_array(t: array[string, 2]) -> string & {E}:
    let acc = ''
    for s in t:
        t := !['y', 'z']
        let n = perform E.go(s)
        acc := `{acc}{s}{n}`
    return acc
fn over_range(k: int32, r: range[int32]) -> string & {E}:
    let acc = ''
    for i in 1..k:
        k := 100
        let n = perform E.go('r')
        acc := `{acc}{i}{n}`
    for i in r:
        r := 0..100
        let n = perform E.go('r')
        acc := `{acc}{i}{n}`
    return acc
fn nested(t: list[list[string]]) -> string & {E}:
    let acc = ''
    for row in t:
        for s in row:
            row := ['q']
            t := []
            let n = perform E.go(s)
            acc := `{acc}{s}{n}`
    return acc
fn inner() -> int32 & {E}:
    return perform E.go('x')
fn in_clause(t: list[string], u: string) -> string & {E}:
    let acc = ''
    let r = handle inner():
        effect E.go(q):
            for s in t:
                t := [`z{1}`]
                let n = perform E.hi(s)
                acc := `{acc}{s}{n}`
            for c in u:
                u := ''
                let n = perform E.hi('s')
                acc := `{acc}{c}{n}`
            return resume 1
        effect E.hi(q) => resume 2
    return acc
fn in_numbers(k: int32, w: set[int32], v: array[int32, 2]) -> string & {E}:
    let acc = ''
    let r = handle inner():
        effect E.go(q):
            for i in 0..k:
                k := 50
                let n = perform E.hi('s')
                acc := `{acc}{i}{n}`
            for i in w:
                w := {7}
                let n = perform E.hi('s')
                acc := `{acc}{i}{n}`
            for i in v:
                v := ![8, 9]
                let n = perform E.hi('s')
                acc := `{acc}{i}{n}`
            return resume 1
        effect E.hi(q) => resume 2
    return acc
fn main() -> None:
    let a = handle over_string(`ab{1}`):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(a)
    let b = handle over_set({`a{1}`, 'b'}):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(b)
    let c = handle over_array(![`a{1}`, 'b']):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(c)
    let d = handle over_range(3, 5..7):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(d)
    let e = handle nested([[`a{1}`, 'b'], ['c']]):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(e)
    let g = handle in_clause([`a{1}`, 'b'], 'xy'):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(g)
    let h = handle in_numbers(2, {4, 5}, ![6, 7]):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    print(h)
""",
        "a1b111\n2\na11b1\n11215161\na11b1c1\na11b1x1y1\n011141516171\n",
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """effect E:
    fn go(s: int32) -> int32:
        ...
fn count(n: int32) -> Iterator[int32]:
    let i = 0
    loop i < n:
        yield i
        i++
fn body(n: int32) -> Result[string, PipelineError] & {E}:
    let acc = ''
    let it = count(n)
    for s in it:
        it := count(9)
        let n = perform E.go(s)
        acc := `{acc}{s}{n}`
    return Ok(acc)
fn main() -> None:
    let r: Result[string, PipelineError] = handle body(3):
        effect E.go(s) => resume 1
    match r:
        Ok(x) => print(x)
        Err(e) => print('e')
""",
            "011121\n",
            id="function",
        ),
        pytest.param(
            """effect E:
    fn go(s: int32) -> int32:
        ...
    fn hi(s: int32) -> int32:
        ...
fn count(n: int32) -> Iterator[int32]:
    let i = 0
    loop i < n:
        yield i
        i++
fn inner() -> Result[int32, PipelineError] & {E}:
    return Ok(perform E.go(1))
fn body(n: int32) -> Result[int32, PipelineError] & {E}:
    let it = count(n)
    let r: Result[int32, PipelineError] = handle inner():
        effect E.go(q):
            let acc = 0
            for s in it:
                it := count(9)
                let n = perform E.hi(s)
                acc := acc + n + s
            return resume acc
        effect E.hi(q) => resume 1
    return r
fn main() -> None:
    let r: Result[int32, PipelineError] = handle body(3):
        effect E.go(s) => resume 1
        effect E.hi(s) => resume 1
    match r:
        Ok(x) => print(x)
        Err(e) => print('e')
""",
            "6\n",
            id="clause",
        ),
    ],
)
def test_an_iterator_loop_keeps_its_iterator(tmp_path: Path, source: str, expected: str) -> None:
    # docs/examples/04-expert/21b-generators.sl
    run_with_asan(tmp_path, source, expected)
