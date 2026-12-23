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
    work('good')
    work('bad')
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
