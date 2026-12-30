"""Text iteration with locals across requests. See docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_text_fold_preserves_prior_answers_and_managed_locals(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(text: string) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    for letter in text:
        let first = perform Ask.ask(`{letter}`)
        let message = `{letter}:{first}`
        let second = perform Ask.ask(message)
        message := `{message}/{second}`
        let third = perform Ask.ask(message)
        print(message)
        total := total + first + second + third
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(value):
            print(value)
            if value == 'é:1':
                let a: int32 = resume 2
                let b: int32 = resume 3
                return a + b
            return resume 1

fn main():
    print(run('é'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "é\né:1\né:1/2\né:1/2\né:1/3\né:1/3\n9\n", "")


@pytest.mark.e2e
def test_text_fold_exits_skip_requests_and_run_the_suffix_once(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Read:
    fn read(message: string) -> int32:
        ...

fn fold(text: string) -> int32 & {Read}:
    let sum: int32 = 0
    let current = text
    for i, ch in current:
        let message = `{i}:{ch}`
        if i == 0:
            continue
        let first = perform Read.read(message)
        sum := sum + first
        current := `{current}/{first}`
        if i == 1:
            continue
        let second = perform Read.read(`{message}!`)
        sum := sum + second
        if i == 2:
            break
    print(current)
    return sum

fn compute(text: string) -> int32:
    return handle fold(text):
        effect Read.read(message):
            print(message)
            return resume 2

fn main():
    print(compute('😀éab'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1:é\n2:a\n2:a!\n😀éab/2/2\n6\n", "")
