"""Multishot text iteration. Coverage program: docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_text_fold_passes_typed_arguments_and_keeps_post_resume_writes(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(index: int64, letter: char, state: string, count: int32) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    let current = text
    for i, letter in current:
        let answer = perform Ask.ask(i, letter, `{current}!`, total + 1)
        total := total + answer
        current := `{current}/{answer}`
    print(current)
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(index, letter, state, count):
            print(`{index}:{letter}:{state}:{count}`)
            if index == 0:
                let first: int32 = resume 1
                let second: int32 = resume 100
                return first + second
            return resume 2

fn main():
    print(run(''))
    print(run('😀a'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    # Each continuation traverses the original string with a private alias.
    expected = "\n0\n0:😀:😀a!:1\n1:a:😀a/1!:2\n😀a/1/2\n1:a:😀a/100!:101\n😀a/100/2\n105\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


@pytest.mark.e2e
def test_text_fold_evaluates_index_argument_once_per_request(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(index: int64) -> int32:
        ...

fn observe(index: int64) -> int64:
    print(index)
    return index

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 1
    for i, letter in text:
        total := total + perform Ask.ask(observe(i))
        print(letter)
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(index):
            if index == 0:
                let first: int32 = resume 1
                let second: int32 = resume 3
                return first + second
            return resume 2

fn main():
    print(run('éZ'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\né\n1\nZ\né\n1\nZ\n10\n", "")


@pytest.mark.e2e
def test_text_fold_repeated_requests_copy_the_frame(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(letter: char, state: string, total: int32) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    let current = text
    for letter in current:
        total := total + perform Ask.ask(letter, current, total)
        current := `{current}/{total}`
        total := total + perform Ask.ask(letter, current, total)
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(letter, state, total):
            print(`{letter}:{state}:{total}`)
            if total == 0:
                let first: int32 = resume 1
                let second: int32 = resume 10
                return first + second
            return resume 2

fn main():
    print(run('😀Z'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    expected = "😀:😀Z:0\n😀:😀Z/1:1\nZ:😀Z/1:3\nZ:😀Z/1/5:5\n😀:😀Z/10:10\nZ:😀Z/10:12\nZ:😀Z/10/14:14\n23\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")
