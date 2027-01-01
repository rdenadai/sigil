"""The fast path reads ASCII inline and the runtime handles multibyte scalars."""

from pathlib import Path
import subprocess

import pytest

from tests.frontend.native_linker import invoke


@pytest.mark.e2e
def test_native_text_iteration_branches_before_loading_a_byte(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    program = tmp_path / "scan.sl"
    program.write_text(
        """fn scan(text: string):
    for i, value in text:
        print(`{i}{value}`)

fn main():
    scan('')
    scan('A\\0\x7f\x80é😀z')
""",
        encoding="utf-8",
    )
    output = tmp_path / "out"
    build = invoke(standalone_linker, program, "build", "--keep-intermediates", f"--build-dir={output}", str(program))
    assert build.returncode == 0, build.stderr
    result = subprocess.run([output / "scan"], capture_output=True, text=True, timeout=10)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0A\n1\0\n2\x7f\n3\x80\n4é\n5😀\n6z\n", "")
    emitted = (output / "scan.ll").read_text(encoding="utf-8")
    assert any("icmp ult i8" in line and line.endswith((", -128", ", 128")) for line in emitted.splitlines())
    assert "zext i8" in emitted
    assert "call i64 @sigil_string_next_scalar" in emitted


@pytest.mark.e2e
@pytest.mark.parametrize(
    "step",
    [
        "total := total + perform Ask.ask(letter)",
        "let answer = perform Ask.ask(letter)\n        total := total + answer",
    ],
    ids=["inline", "named"],
)
def test_multishot_text_fold_keeps_the_scalar_and_total(native_codegen: Path, tmp_path: Path, step: str) -> None:
    from tests.frontend.test_native_objects import build_and_run

    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(letter: char) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    for letter in text:
        """
        + step
        + """
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(letter):
            print(letter)
            let first: int32 = resume 1
            let second: int32 = resume 100
            return first + second

fn main():
    print(run(''))
    print(run('😀a'))
""",
        encoding="utf-8",
    )
    # Each answer at the first character resumes at 'a' with its own total.
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\n😀\na\na\n404\n", "")


@pytest.mark.e2e
def test_each_resume_retains_its_own_reassigned_text(native_codegen: Path, tmp_path: Path) -> None:
    from tests.frontend.test_native_objects import build_and_run

    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(letter: char) -> int32:
        ...

fn walk(text: string) -> int32 & {Ask}:
    let total: int32 = 0
    let current = text
    for i, letter in current:
        current := `{current}/{i}{letter}`
        total := total + perform Ask.ask(letter)
    print(current)
    return total

fn run(text: string) -> int32:
    return handle walk(text):
        effect Ask.ask(letter):
            if letter == c'😀':
                let first: int32 = resume 1
                let second: int32 = resume 100
                return first + second
            return resume 1

fn main():
    print(run(''))
    print(run('😀a'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "\n0\n😀a/0😀/1a\n😀a/0😀/1a\n103\n", "")
