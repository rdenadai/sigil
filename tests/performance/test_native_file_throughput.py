"""Measure whole-file reads and writes separately from the cost of compiling.

Coverage program: docs/examples/02-intermediate/22-files.sl.
"""

import os
import pty
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.performance.processor_time import cheapest, cpu_seconds

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]

HEADER = "import std.files.fs as fs\nimport std.files.io as io\nimport std.chrono.time as time\nfrom std.files.io import IoError\n\nfn main() -> Result[None, IoError]:\n"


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

    started = cpu_seconds()
    result = subprocess.run(
        [str(tmp_path / "build/files")], cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60
    )
    elapsed = cpu_seconds() - started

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
    started = cpu_seconds()
    result = subprocess.run(
        [str(tmp_path / "build/files")], cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60
    )
    elapsed = cpu_seconds() - started
    print(f"20000 files: {elapsed:.2f}s")
    assert (result.returncode, result.stdout) == (0, "20210\n2000\n"), result.stderr
    assert elapsed < 10


def test_a_large_async_read_leaves_the_other_tasks_running(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text(
        "import std.files.io as io\nimport std.chrono.time as time\nfrom std.files.io import IoError\n\n"
        "async fn ticks() -> Result[None, IoError]:\n    loop:\n        print('tick')\n        await time.sleep(time.milliseconds(10))\n    return Ok(None)\n\n"
        "async fn main() -> Result[None, IoError]:\n    let ticker = spawn(ticks())\n    await time.sleep(time.milliseconds(30))\n"
        "    let data = try await io.read_bytes('file')\n    print(len(data))\n    cancel(ticker)\n    return Ok(None)\n"
    )
    assert compile_program(program, tmp_path / "build").returncode == 0
    (tmp_path / "file").write_bytes(b"x" * 2**28)
    # The bytes become a list without a copy on the thread that runs the Tasks.
    gap = cheapest(lambda: _longest_gap(tmp_path), 0.3)
    assert gap < 0.3, gap


def _longest_gap(tmp_path: Path) -> float:
    """Run the program, and return the longest time between two of its lines."""
    # A terminal makes the output line-buffered, so each tick arrives when it is printed.
    leader, follower = pty.openpty()
    process = subprocess.Popen([str(tmp_path / "build/program")], cwd=tmp_path, stdout=follower)
    os.close(follower)
    seen = []
    with open(leader, "rb", buffering=0) as terminal:
        pending = b""
        while True:
            try:
                chunk = terminal.read(65536)
            except OSError:  # the program closed the terminal
                break
            if not chunk:
                break
            now = time.perf_counter()
            pending += chunk
            *lines, pending = pending.split(b"\n")
            seen += [(now, line.strip()) for line in lines]
    assert process.wait(timeout=60) == 0
    assert seen[-1][1] == str(2**28).encode()
    return max(later - earlier for (earlier, _), (later, _) in zip(seen, seen[1:], strict=False))
