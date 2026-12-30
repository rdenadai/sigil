"""A `for` over a text reads its ASCII bytes in the program, and asks the runtime for the other characters.

docs/examples/01-basics/05c-string-order.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("optimize", [False, True])
def test_every_character_of_a_text_is_read_in_order(tmp_path: Path, optimize: bool) -> None:
    source = """fn show(text: string):
    for index, letter in text:
        print(`{index}{letter}`)

fn main():
    show('')
    show(`{''}`)
    show('a\\0b')
    show(`x{1}é€😀z`)
    for letter in 'ü!':
        print(letter)
    let text = `own{1}é`
    for letter in text:
        text := `other{2}`
        if letter == c'w':
            continue
        if letter == c'1':
            break
        print(letter)
    print(text)
    let count = 0
    for letter in 'abcdefg€'.repeat(500):
        count += 1
    print(count)
"""
    expected = "0a\n1\0\n2b\n0x\n11\n2é\n3€\n4😀\n5z\nü\n!\no\nn\nother2\n4000\n"
    run_with_asan(tmp_path, source, expected, optimize=optimize)


@pytest.mark.parametrize("optimize", [False, True])
def test_an_effectful_loop_keeps_its_text_and_position_for_each_resume(tmp_path: Path, optimize: bool) -> None:
    source = """effect Ask:
    fn ask(letter: char) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    let current = text
    for letter in current:
        current := `changed{1}`
        total := total + perform Ask.ask(letter)
    print(current)
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(letter):
            print(letter)
            if letter == c'é':
                let first: int32 = resume 1
                let second: int32 = resume 100
                return first + second
            return resume 1

fn main():
    print(run(''))
    print(run(`aé{1}`))
"""
    expected = "\n0\na\né\n1\nchanged1\n1\nchanged1\n105\n"
    run_with_asan(tmp_path, source, expected, optimize=optimize)


@pytest.mark.parametrize("optimize", [False, True])
def test_a_generator_and_a_task_suspend_inside_the_loop(tmp_path: Path, optimize: bool) -> None:
    source = """fn letters(number: int32) -> Iterator[string]:
    let text = `g{number}é`
    for index, letter in text:
        text := `changed{index}`
        yield `{index}{letter}`

async fn step() -> None:
    return

async fn walk(text: string) -> None:
    for letter in text:
        await step()
        print(letter)

async fn main() -> Result[None, PipelineError]:
    for item in letters(4):
        print(item)
    await walk(`t{2}é`)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "0g\n14\n2é\nt\n2\né\n", optimize=optimize)
