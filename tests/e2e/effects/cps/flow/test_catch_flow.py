"""Errors that leave a protected block beside a `perform` in functions with effects."""

from pathlib import Path
from textwrap import indent

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20b-effects-result-catch.sl: a `catch` handles the errors of a function with effects.
SOURCE = """effect Ask:
    fn next(key: string) -> string:
        ...

fn parse(text: string) -> Result[string, string]:
    return text == 'z' ? Err(`bad {text}`) : Ok(`{text}!`)

fn size(text: string) -> Result[int32, string]:
    return text == 'z' ? Err(`size {text}`) : Ok(7)

fn join(left: string, right: string) -> string:
    return `{left}{right}`

fn work(tag: string) -> Result[string, string] & {Ask}:
    let out: string = ''
BODY

fn show(result: Result[string, string]) -> None:
    match result:
        Ok(value) => print(`ok {value}`)
        Err(error) => print(`error {error}`)

fn main() -> None:
    let suffix: string = input()
    for tag in ['a', 'z']:
        let resumed: Result[string, string] = handle work(tag):
            effect Ask.next(key) => resume `{key}{suffix}`
        show(resumed)
        let aborted: Result[string, string] = handle work(tag):
            effect Ask.next(key) => abort Err(`aborted {key}`)
        show(aborted)
        let twice: Result[string, string] = handle work(tag):
            effect Ask.next(key):
                resume key
                return resume `{key}2`
        show(twice)
"""


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "try:\n    out := join(perform Ask.next('k'), try parse(tag))\ncatch error:\n    out := `caught {error}`",
            ["ok kva!", "error aborted k", "ok k2a!", "ok caught bad z", "error aborted k", "ok caught bad z"],
            id="operand-after",
        ),
        pytest.param(
            "try:\n    out := join(try parse(tag), perform Ask.next('k'))\ncatch error:\n    out := `caught {error}`",
            ["ok a!kv", "error aborted k", "ok a!k2", "ok caught bad z", "ok caught bad z", "ok caught bad z"],
            id="operand-before",
        ),
        pytest.param(
            "for item in ['b', tag]:\n    try:\n        out := `{out}{try parse(item)}{perform Ask.next('k')}`\n"
            "    catch error:\n        out := `{out}{error}{perform Ask.next('c')}`\n        continue\n    out := `{out}.`",
            [
                "ok b!kv.a!kv.",
                "error aborted k",
                "ok b!k2.a!k2.",
                "ok b!kv.bad zcv",
                "error aborted k",
                "ok b!k2.bad zc2",
            ],
            id="loop",
        ),
        pytest.param(
            "try:\n    let first: string = perform Ask.next('k')\n    try:\n        out := try parse(tag)\n"
            "    finally:\n        print(first)\n    out := `{out}{try size(tag)}`\n"
            "catch 'size z':\n    out := 'never'\ncatch error:\n    return Err(`{error} {perform Ask.next('c')}`)",
            [
                "kv\nok a!7",
                "error aborted k",
                "k\nk2\nok a!7",
                "kv\nerror bad z cv",
                "error aborted k",
                "k\nk2\nerror bad z c2",
            ],
            id="inner-finally",
        ),
        pytest.param(
            "try:\n    try:\n        perform Ask.next(try parse(tag))\n    catch 'other':\n        out := 'never'\n"
            "catch error:\n    out := `outer {error}`",
            ["ok ", "error aborted a!", "ok ", "ok outer bad z", "ok outer bad z", "ok outer bad z"],
            id="passed-on",
        ),
        pytest.param(
            "let first: string = perform Ask.next('k')\nif (try size(tag)) == 7:\n    out := join(first, try parse(tag))",
            ["ok kva!", "error aborted k", "ok k2a!", "error size z", "error aborted k", "error size z"],
            id="no-catch",
        ),
    ],
)
def test_errors_reach_the_catch_with_their_owners(tmp_path: Path, body: str, expected: list[str]) -> None:
    program = SOURCE.replace("BODY", indent(f"{body}\nreturn Ok(out)", "    "))
    run_with_asan(tmp_path, program, "\n".join(expected) + "\n", input_data="v\n")


def test_iterator_error_reaches_the_catch_and_survives_a_perform(tmp_path: Path) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: a `catch` handles the errors of a function with effects.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn next(key: string) -> string:
        ...

fn work(items: list[string]) -> Result[int32, PipelineError] & {Ask}:
    let count: int32 = 0
    try:
        for item in iter(items):
            items.append(perform Ask.next(item))
            count += 1
    catch error:
        perform Ask.next('caught')
        return count == 0 ? Ok(0) : Err(error)
    return Ok(count)

fn main() -> None:
    let key: string = input()
    let result: Result[int32, PipelineError] = handle work([key, key]):
        effect Ask.next(text):
            print(text)
            return resume `{text}!`
    match result:
        Ok(count) => print(count)
        Err(error) => print('error')
""",
        "a\ncaught\nerror\n",
        input_data="a\n",
    )


@pytest.mark.parametrize(
    ("leave", "goes_on"),
    [("return Err('mine')", False), ("break", True), ("continue", True), ("print(try fails())", False)],
)
@pytest.mark.parametrize("handler", ["abort Ok(9)", "resume 5", "again"])
def test_finally_runs_once_per_copy_when_a_catch_leaves(
    tmp_path: Path, leave: str, goes_on: bool, handler: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: each copy runs the cleanup, and so does the original frame; a last `resume`
    # makes no copy.
    copy = "5\ninner\nouter\n" + ("after\n" if goes_on else "")
    left = "inner\nouter\n"
    expected = {"abort Ok(9)": left, "resume 5": copy, "again": copy + copy + left}[handler]
    clause = " => " + handler
    if handler == "again":
        clause = ":\n            let first: Result[int32, string] = resume 5\n            return resume 5"
    run_with_asan(
        tmp_path,
        f"""effect Ask:
    fn ask() -> int32:
        ...

fn fails() -> Result[int32, string]:
    return Err('x')

fn asks() -> Result[int32, string] & {{Ask}}:
    for turn in 0..1:
        try:
            try:
                print(perform Ask.ask())
                print(try fails())
            catch error:
                {leave}
            finally:
                print('inner')
        finally:
            print('outer')
    print('after')
    return Ok(1)

fn main() -> None:
    let answer: Result[int32, string] = handle asks():
        effect Ask.ask(){clause}
""",
        expected,
    )


@pytest.mark.parametrize("value", ["error", "'text'", "1 + 2"])
def test_catch_may_end_with_a_value_that_nothing_reads(tmp_path: Path, value: str) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: a clause without a `perform` is lowered like the others.
    run_with_asan(
        tmp_path,
        f"""effect Ask:
    fn ask() -> int32:
        ...

fn fails() -> Result[int32, string]:
    return Err('x')

fn asks() -> Result[int32, string] & {{Ask}}:
    try:
        print(perform Ask.ask())
        print(try fails())
    catch error:
        {value}
    return Ok(1)

fn main() -> None:
    let answer: Result[int32, string] = handle asks():
        effect Ask.ask() => resume 5
    match answer:
        Ok(result) => print(result)
        Err(error) => print(error)
""",
        "5\n1\n",
    )
