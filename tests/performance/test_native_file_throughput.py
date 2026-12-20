"""Measure whole-file reads and writes separately from the cost of compiling.

Coverage program: docs/examples/02-intermediate/22-files.sl.
"""

import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]

HEADER = "import std.fs as fs\nimport std.io as io\nfrom std.io import IoError\n\nfn main() -> Result[None, IoError]:\n"


@pytest.mark.parametrize(
    ("body", "line", "count", "output"),
    [
        ("    try fs.write_bytes('copy', try fs.read_bytes('file'))\n", b"0123456789abcdef", 2**22, ""),
        ("    try fs.write_text('copy', try fs.read_text('file'))\n", b"0123456789abcd\xc3\xa9", 2**22, ""),
        ("    print(len(try fs.read_lines('file')))\n", b"a line of the file\n", 10**6, "1000000\n"),
        (
            "    let source = try fs.open('file')\n    let copy = try fs.create('copy')\n    loop:\n"
            "        let line = try source.read_line()\n        if line is string:\n"
            "            try copy.write_line(line)\n        else:\n            break\n    try copy.close()\n",
            b"a line of the file\n",
            10**6,
            "",
        ),
        (
            "    let out = io.buffer()\n    for i in 0..1000000:\n        try out.write('a line of the file\\n')\n"
            "    print(out.size())\n",
            b"",
            0,
            "19000000\n",
        ),
    ],
    ids=["64 MiB of bytes", "64 MiB of text", "a million lines", "a million lines one by one", "a million buffered"],
)
def test_a_large_file_costs_little_per_byte(tmp_path: Path, body: str, line: bytes, count: int, output: str) -> None:
    source = tmp_path / "files.sl"
    source.write_text(HEADER + body + "    return Ok(None)\n")
    compilation = compile_program(source, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr
    content = line * count
    (tmp_path / "file").write_bytes(content)

    started = time.perf_counter()
    result = subprocess.run(
        [str(tmp_path / "build/files")], cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60
    )
    elapsed = time.perf_counter() - started

    assert (result.returncode, result.stdout) == (0, output), result.stderr
    if not output:
        assert (tmp_path / "copy").read_bytes() == content
    # The bound only catches a cost per byte or per line that grows out of hand.
    assert elapsed < 5.0, f"the program took {elapsed:.2f}s"
    print(f"{len(content) >> 20} MiB: {elapsed:.2f}s")


def test_a_large_tree_is_walked_and_searched_quickly(tmp_path: Path) -> None:
    for number in range(200):
        folder = tmp_path / f"tree/{number % 10}/{number}"
        folder.mkdir(parents=True)
        for name in range(100):
            (folder / f"file{name}.txt").touch()
    body = "    print((try fs.walk('tree')).len())\n    print((try fs.glob('tree/**/*7.txt')).len())\n"
    source = tmp_path / "files.sl"
    source.write_text(HEADER + body + "    return Ok(None)\n")
    compilation = compile_program(source, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr
    started = time.perf_counter()
    result = subprocess.run(
        [str(tmp_path / "build/files")], cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60
    )
    elapsed = time.perf_counter() - started
    print(f"20000 files: {elapsed:.2f}s")
    assert (result.returncode, result.stdout) == (0, "20210\n2000\n"), result.stderr
    assert elapsed < 10
