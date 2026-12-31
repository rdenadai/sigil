"""Order of operations around text-loop suspensions. See docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_arguments_before_the_request_are_evaluated_once(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(letter: char) -> int32:
        ...

fn mark(value: int32) -> int32:
    print(value)
    return value

fn combine(a: int32, b: int32, c: int32) -> int32:
    return a + b + c

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    for letter in text:
        total := total + combine(mark(10), perform Ask.ask(letter), mark(20))
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(letter):
            print(letter)
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second

fn main():
    print(run('é'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "10\né\n20\n20\n63\n", "")


@pytest.mark.e2e
def test_each_resumed_expression_keeps_earlier_answers(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(n: int32) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    for letter in text:
        print(letter)
        let answer = (perform Ask.ask(0)) * 10 + (perform Ask.ask(1))
        total := total + answer
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(n):
            print(n)
            if n == 0:
                let first: int32 = resume 1
                let second: int32 = resume 2
                return first + second
            return resume 3

fn main():
    print(run('😀'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "😀\n0\n1\n1\n36\n", "")


@pytest.mark.e2e
def test_nested_operation_arguments_suspend_inside_out(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(n: int32) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    for letter in text:
        print(letter)
        total := perform Ask.ask(10 + perform Ask.ask(total))
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(n):
            print(n)
            if n == 0:
                let first: int32 = resume 1
                let second: int32 = resume 2
                return first + second
            return resume n

fn main():
    print(run('a'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "a\n0\n11\n12\n23\n", "")
