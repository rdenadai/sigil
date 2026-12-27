"""Compare the standalone formatter with the Python implementation."""

import json
import os
from pathlib import Path
import stat
import subprocess

import pytest

MESSY = "fn main() -> None:\n  let x:int32=1\n"


def invoke(compiler: Path, directory: Path, *args: str, data: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [compiler, "fmt", *args],
        cwd=directory,
        env={**os.environ, "PATH": ""},
        input=data,
        capture_output=True,
        check=False,
        timeout=15,
    )


@pytest.mark.parametrize(
    ("source", "canonical"),
    [
        ("", ""),
        ("fn main() -> None:\n  let x:int32=1\n", "fn main() -> None:\n    let x: int32 = 1\n"),
        (
            "\n\nlet x :int32=1 # inline\n\n\n\nlet y = x>0 ? 1:2\r\n",
            "let x: int32 = 1  # inline\n\n\nlet y = x > 0 ? 1 : 2\n",
        ),
        (
            "let a=m![ [1,2],[3 , -4] ]\nlet t = `π={a+b}` # note\n",
            "let a = m![[1, 2], [3, -4]]\nlet t = `π={a+b}`  # note\n",
        ),
        (
            "fn f() -> None:\n  # sigil-fmt: off\n  let x  =  1\n  # sigil-fmt: on\n  print( x )\n",
            "fn f() -> None:\n    # sigil-fmt: off\n    let x  =  1\n    # sigil-fmt: on\n    print(x)\n",
        ),
        (
            "print([\n   match a:\n      _ => match b:\n          _ => 1\n    , 2,\n         3])\n",
            "print([\n    match a:\n        _ => match b:\n            _ => 1\n    , 2,\n        3])\n",
        ),
    ],
)
def test_standalone_formats_stdin_without_python(
    native_codegen: Path, tmp_path: Path, source: str, canonical: str
) -> None:
    expected = canonical.encode()
    formatted = invoke(native_codegen, tmp_path, "--stdin", data=source.encode())
    assert (formatted.returncode, formatted.stdout, formatted.stderr) == (0, expected, b"")
    repeated = invoke(native_codegen, tmp_path, "--stdin", data=expected)
    assert (repeated.returncode, repeated.stdout, repeated.stderr) == (0, expected, b"")


def test_standalone_format_reports_json_for_invalid_stdin(native_codegen: Path, tmp_path: Path) -> None:
    result = invoke(native_codegen, tmp_path, "--stdin", "--format=json", data=b"fn main(:\n")
    assert result.returncode == 1
    assert result.stderr == b""
    document = json.loads(result.stdout)
    assert document["schema"] == "sigilc.diagnostics/1"
    assert document["file"] == "<stdin>"
    assert document["diagnostics"][0]["stage"] == "parser"


def test_standalone_format_checks_source_tree_and_ignores_symlinks(native_codegen: Path, tmp_path: Path) -> None:
    project = tmp_path / "literal[*] project"
    project.mkdir()
    (project / ".hidden").mkdir()
    source = project / "entry.sl"
    source.write_text(MESSY)
    source.chmod(0o640)
    excluded = project / ".hidden" / "excluded.sl"
    excluded.write_text(MESSY)
    link = project / "linked.sl"
    link.symlink_to(excluded)
    checked = invoke(native_codegen, project, "--check")
    assert (checked.returncode, checked.stdout, checked.stderr) == (1, b"would reformat entry.sl\n", b"")
    assert source.read_text() == MESSY
    formatted = invoke(native_codegen, tmp_path, str(project))
    assert (formatted.returncode, formatted.stdout, formatted.stderr) == (0, b"", b"")
    assert source.read_text() == "fn main() -> None:\n    let x: int32 = 1\n"
    assert stat.S_IMODE(source.stat().st_mode) == 0o640
    assert excluded.read_text() == MESSY and link.is_symlink()
    refused = invoke(native_codegen, tmp_path, str(link))
    assert refused.returncode == 1
    assert b"symlink" in refused.stderr
    assert excluded.read_text() == MESSY
