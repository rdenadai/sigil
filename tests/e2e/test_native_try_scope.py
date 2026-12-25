"""A local of a `try`, `catch` or `finally` block can hide a name of the enclosing scope."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_hidden_managed_locals_keep_their_values(tmp_path: Path) -> None:
    # docs/examples/03-advanced/17-result-and-try.sl
    run_with_asan(
        tmp_path,
        """class Cell:
    pub text: string

    fn new(text: string):
        self.text = text

    fn show(self, text: string) -> string:
        return `{self.text} {text}`

fn parse(text: string) -> Result[string, string]:
    if text.contains('bad'):
        return Err(`no {text}`)
    return Ok(text)

fn work(input: string) -> Result[string, string]:
    let item = `outer {input}`
    let shout = lambda text: string -> string => `{text}!`
    for index in 0..2:
        try:
            let item = Cell(try parse(`{input} {index}`))
            let shout = lambda text: string -> string => `{text}?`
            let input = [item.text]
            print(shout(item.show(text=item.text)))
            print(input)
        catch error:
            let item = [error, item]
            print(item)
        finally:
            let item = index
            let input = item + 1
            print(input)
        print(shout(item))
    return Ok(item)

fn main() -> None:
    let _ = work('good')
    let _ = work('bad')
""",
        "good 0 good 0?\n[good 0]\n1\nouter good!\ngood 1 good 1?\n[good 1]\n2\nouter good!\n"
        "[no bad 0, outer bad]\n1\nouter bad!\n[no bad 1, outer bad]\n2\nouter bad!\n",
    )


def test_hidden_locals_survive_a_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> string:
        ...

fn work() -> string & {Ask}:
    let answer = 1
    let name = `outer {answer}`
    try:
        let name = perform Ask.ask()
        let answer = `{name} inner`
        print(answer)
    finally:
        let answer = [name]
        print(answer)
    let last = perform Ask.ask()
    print(answer + 1)
    return `{name} {last}`

fn main() -> None:
    let result = handle work():
        effect Ask.ask() => resume `asked {1}`
    print(result)
""",
        "asked 1 inner\n[outer 1]\n2\n[outer 1]\nouter 1 asked 1\n",
    )


def test_a_decorated_function_can_hide_a_name(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/13-decorators.sl
    run_with_asan(
        tmp_path,
        """fn twice(wrapped: Callable[string, string]) -> Callable[string, string]:
    fn wrapper(text: string) -> string:
        return wrapped(wrapped(text))
    return wrapper

fn main() -> None:
    let show = `outer {1}`
    try:
        @twice
        fn show(text: string) -> string:
            return `<{text}>`
        print(show('a'))
    finally:
        print(show)
""",
        "<<a>>\nouter 1\n",
    )


def test_a_failure_releases_the_locals_of_the_blocks_it_leaves(tmp_path: Path) -> None:
    # docs/examples/03-advanced/17-result-and-try.sl
    run_with_asan(
        tmp_path,
        """fn fail(n: int32, t: string) -> Result[string, string]:
    return Err(`{t} {n}`)
fn maybe(n: int32) -> Result[string, string]:
    if n > 1:
        return Err(`m {n}`)
    return Ok(`ok {n}`)
fn nested(a: int32) -> Result[string, string]:
    try:
        if a == 1:
            try:
                let c = `x{a}`
                print(c)
            finally:
                print(4)
            print(try fail(3, 'k'))
    catch z:
        print(z)
    return Ok('end')
fn branches(a: int32) -> Result[string, string]:
    let outer = `outer {a}`
    if a > 0:
        let kept = `kept {a}`
        try:
            let items = [`i {a}`]
            if a == 1:
                let c = `c{a}`
                print(try fail(1, c))
            else if a == 2:
                let d = [`d{a}`]
                if d.len() > 0:
                    let e = `e{a}`
                    print(try fail(2, e))
            else:
                let f = `f{a}`
                return Err(`{f} {try fail(3, 'g')}`)
        catch z:
            let w = `caught {z}`
            print(w)
            if a == 2:
                let v = `v{a}`
                print(try fail(9, v))
        finally:
            print(kept)
        print(kept)
    return Ok(outer)
fn loops(a: int32) -> Result[string, string]:
    let i = 0
    try:
        loop i < 4:
            i++
            let c = `loop {i}`
            if i > 0:
                try:
                    let got = try maybe(i)
                    let d = `d {got}`
                    print(d)
                catch y:
                    print(y)
                if i == 3:
                    print(try fail(i, c))
            for k in 0..2:
                let q = `q{k}`
                if k == 1 and i == 5:
                    print(try fail(i, q))
    catch z:
        print(z)
    return Ok('done')
fn leaves(a: int32) -> string:
    let i = 0
    loop i < 3:
        i++
        let c = `c {i}`
        try:
            if i == 1:
                let d = `d {i}`
                continue
            if i == 2:
                let e = `e {i}`
                break
        finally:
            print(c)
    try:
        if a == 1:
            let f = `f {a}`
            return f
    finally:
        print('leave')
    return 'no'
fn show(r: Result[string, string]) -> None:
    match r:
        Ok(x) => print(x)
        Err(e) => print(`error {e}`)
fn main() -> None:
    show(nested(1))
    show(branches(1))
    show(branches(2))
    show(branches(3))
    show(loops(1))
    print(leaves(1))
""",
        "x1\n4\nk 3\nend\ncaught c1 1\nkept 1\nkept 1\nouter 1\ncaught e2 2\nkept 2\nerror v2 9\n"
        "caught g 3\nkept 3\nkept 3\nouter 3\nd ok 1\nm 2\nm 3\nloop 3 3\ndone\nc 1\nc 2\nleave\nf 1\n",
    )
