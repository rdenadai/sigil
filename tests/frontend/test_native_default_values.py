"""A declaration without a value holds the zero of its type in both compilers."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run

SOURCE = """fn main():
    let a: int32
    let b: byte
    let c: bool
    let d: float64
    let e: string
    let f: complex
    let g: char
    print(a)
    print(int32(b))
    print(c)
    print(d)
    print(e)
    print(f)
    print(int32(g))
"""


@pytest.mark.e2e
def test_local_declarations_without_value(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(SOURCE)

    result = build_and_run(native_codegen, tmp_path)

    assert (result.returncode, result.stdout) == (0, "0\n0\nfalse\n0\n\n0+0i\n0\n"), result.stderr
