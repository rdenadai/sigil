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


def test_standalone_format_diff_reports_changes_without_writing(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "sample.sl"
    before = "let x=1\rlet y=2"
    source.write_bytes(before.encode())
    result = invoke(native_codegen, tmp_path, "--diff", "sample.sl")
    assert (result.returncode, result.stderr) == (1, b"")
    assert result.stdout == (
        b"--- sample.sl\n+++ sample.sl\n@@ -1,2 +1,2 @@\n"
        b"-let x=1\n-let y=2\n\\ No newline at end of file\n+let x = 1\n+let y = 2\n"
    )
    assert source.read_bytes() == before.encode()
    invalid = invoke(native_codegen, tmp_path, "--diff", "--check", "sample.sl")
    assert invalid.returncode == 2


def test_standalone_format_diff_keeps_source_locations_after_context_gaps(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "sample.sl"
    unchanged = "".join(f"let item{index} = {index}\n" for index in range(9))
    source.write_text(f"let first=0\n{unchanged}let last=10\n")
    result = invoke(native_codegen, tmp_path, "--diff", "sample.sl")
    assert (result.returncode, result.stderr) == (1, b"")
    assert result.stdout.decode().splitlines() == [
        "--- sample.sl",
        "+++ sample.sl",
        "@@ -1,4 +1,4 @@",
        "-let first=0",
        "+let first = 0",
        " let item0 = 0",
        " let item1 = 1",
        " let item2 = 2",
        "@@ -8,4 +8,4 @@",
        " let item6 = 6",
        " let item7 = 7",
        " let item8 = 8",
        "-let last=10",
        "+let last = 10",
    ]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--stdin", "main.sl"), "--stdin takes no paths"),
        (("--format=json", "main.sl"), "--format=json needs --stdin"),
    ],
)
def test_format_option_errors_do_not_consume_input(
    native_codegen: Path, tmp_path: Path, args: tuple[str, str], message: str
) -> None:
    result = invoke(native_codegen, tmp_path, *args, data=b"\xff")
    assert (result.returncode, result.stdout, result.stderr) == (2, b"", f"Error: {message}.\n".encode())


def test_format_stdin_invalid_encoding(native_codegen: Path, tmp_path: Path) -> None:
    invalid = b"let s = '\xff'\n"
    text = invoke(native_codegen, tmp_path, "--stdin", data=invalid)
    assert (text.returncode, text.stdout) == (1, b"")
    assert text.stderr.startswith(b"Error: standard input is not valid UTF-8")
    result = invoke(native_codegen, tmp_path, "--stdin", "--format=json", data=invalid)
    assert (result.returncode, result.stderr) == (1, b"")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["stage"], error["file"], error["severity"]) == ("lexer", "<stdin>", "error")
    assert error["message"] in text.stderr.decode()


def test_format_file_errors_keep_paths_and_continue(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "sub")
    broken = tmp_path / "sub/broken.sl"
    broken.write_text("fn main(:\n")
    good = tmp_path / "good.sl"
    good.write_text("let n=3\n")
    result = invoke(native_codegen, tmp_path, "link", "missing.sl", "sub/broken.sl", "good.sl")
    assert (result.returncode, result.stdout) == (1, b"")
    assert result.stderr.startswith(
        b"Error: refusing to follow symlink 'link'.\nError: File 'missing.sl' not found.\nsub/broken.sl: not formatted\n"
    )
    assert b"--> sub/broken.sl:1:9" in result.stderr
    assert broken.read_text() == "fn main(:\n"
    assert good.read_text() == "let n = 3\n"
