"""Exercise the in-process LLVM backend with source that needs several compiler stages."""

import os
from pathlib import Path
import subprocess

import pytest

from src import main as compiler
from src.analyzer import SemanticAnalyzer
from src.cli.toolchain import LinkOptions
from src.lexer import Lexer
from src.parser import Parser


@pytest.fixture
def native_codegen(monkeypatch: pytest.MonkeyPatch) -> Path:
    binary = os.environ.get("SIGIL_NATIVE_CODEGEN")
    if binary is None:
        pytest.skip("requires a Sigil compiler executable built with --llvm-library")

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("object emission used the Python compiler")

    monkeypatch.setattr(Lexer, "tokenize", forbidden)
    monkeypatch.setattr(Parser, "parse", forbidden)
    monkeypatch.setattr(SemanticAnalyzer, "analyze", forbidden)
    return Path(binary).absolute()


@pytest.mark.e2e
def test_native_codegen_builds_and_runs_control_flow(native_codegen: Path, tmp_path: Path) -> None:
    program = """fn choose(value: int32) -> int32:
    if value < 0:
        return 0 - value
    else if value == 0:
        return 1
    else:
        return value
fn main() -> int32:
    let count = 0
    let total = 0
    loop count < 8:
        count := count + 1
        if count == 2:
            continue
        if count == 6:
            break
        total := total + choose(count)
    print(total)
    return total
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output],
        input=program,
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")
    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (13, "13\n", "")


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("fn main() -> int32:\n    return false\n", "Cannot return bool"),
        ("fn main():\n    print('a')\n", "Native codegen has no lowering for StringLiteral"),
    ],
)
def test_native_codegen_rejects_invalid_or_unimplemented_programs(
    native_codegen: Path, tmp_path: Path, source: str, message: str
) -> None:
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=15
    )
    assert build.returncode == 2
    assert message in build.stdout
    assert not output.exists()
