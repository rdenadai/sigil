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
