"""Check Result handlers with local catches in the standalone frontend and backend."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check
from tests.frontend.native_linker import invoke


@pytest.mark.e2e
@pytest.mark.parametrize("optimize", [False, True])
def test_native_handler_resumes_from_a_local_catch(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, optimize: bool
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """effect Ask:
    fn ask(x: int32) -> int32:
        ...

fn result(input: int32) -> Result[int32, string] & {Ask}:
    try:
        let n = perform Ask.ask(input)
        return n > 1 ? Err(`big {n}`) : Ok(n)
    finally:
        print(`closed {input}`)

fn low(x: int32) -> Result[int32, string]:
    return x == 1 ? Err(`no {x}`) : Ok(x + 1)

fn main() -> None:
    let first: Result[int32, string] = handle result(1):
        effect Ask.ask(x):
            try:
                return resume (try low(x))
            catch error:
                let message: string = error
                print(message)
                return resume 5
    print(first)
    let second: Result[int32, string] = handle result(2):
        effect Ask.ask(x):
            try:
                return resume (try low(x))
            catch error:
                let message: string = error
                print(message)
                return resume 5
    print(second)
""",
        encoding="utf-8",
    )
    options = ["--optimize"] if optimize else []
    result = invoke(standalone_linker, source, "run", *options, str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "no 1\nclosed 1\nErr(big 5)\nclosed 2\nErr(big 3)\n",
        "",
    )


@pytest.mark.parametrize(
    ("code", "line", "column", "message"),
    [
        (
            """fn main() -> None:
    try:
        print('ordinary work')
    catch error:
        print(error)
""",
            2,
            5,
            "catch requires the enclosing function to return Result",
        ),
        (
            """effect Ask:
    fn ask(x: int32) -> int32:
        ...

fn result(input: int32) -> int32 & {Ask}:
    return perform Ask.ask(input)

fn low(x: int32) -> Result[int32, string]:
    return Err(`no {x}`)

fn wrapper() -> Result[int32, string]:
    let value = handle result(1):
        effect Ask.ask(x):
            try:
                return resume (try low(x))
            catch error:
                print(error)
                return resume 5
    return Ok(value)

fn main():
    print(wrapper())
""",
            15,
            32,
            "try expression requires enclosing function to return Result",
        ),
    ],
)
def test_native_catch_does_not_use_a_result_from_another_scope(
    native_check_binary: Path, tmp_path: Path, code: str, line: int, column: int, message: str
) -> None:
    (tmp_path / "main.sl").write_text(code, encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert (diagnostics[0]["code"], diagnostics[0]["line"], diagnostics[0]["column"], diagnostics[0]["message"]) == (
        "E0300",
        line,
        column,
        message,
    )
