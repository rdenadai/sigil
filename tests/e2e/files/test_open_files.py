"""Native behaviour of open files, memory buffers, and the standard streams.

Coverage program: docs/examples/02-intermediate/22b-open-files.sl.
"""

from __future__ import annotations

import os
import pty
import signal
import subprocess
import sys
import threading
import tty
from pathlib import Path

import pytest

from tests.e2e.files.programs import HEADER, run
from tests.e2e.native_harness import E2E_SKIP, binaries, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

TWO_LINES = "one\ntwo\n"
# `say` prints the code of an error; `print_lines` ends with a pipeline error.
FUNCTIONS = """fn say[T](result: Result[T, IoError]) -> None:
    match result:
        Err(error) => print(`{error.reason}: {error.message}`)
        _ => print('ok')

fn print_lines(source: Iterator[string]) -> Result[None, PipelineError]:
    for line in source:
        print(`[{line}]`)
    return Ok(None)

"""


def two_lines(box: Path) -> None:
    (box / "file").write_text(TWO_LINES)


def test_each_way_to_open(tmp_path: Path) -> None:
    def check(box: Path) -> None:
        contents = {path.name: path.read_text() for path in box.iterdir()}
        assert contents == {"file": "ONE\ntwo\nthree\n", "made": "x", "new": "n", "log": "ab"}

    out, _ = run(
        tmp_path,
        "for text in ['a long first text', 'x']:\n"
        "    let made = try fs.create(`{box}/made`)\n"
        "    try made.write(text)\n"
        "for text in ['a', 'b']:\n"
        "    let log = try fs.append(`{box}/log`)\n"
        "    print(try log.position())\n"
        "    try log.write(text)\n"
        "let new = try fs.create_new(`{box}/new`)\n"
        "try new.write('n')\n"
        "say(fs.create_new(`{box}/new`))\n"
        "let edit = try fs.edit(`{box}/file`)\n"
        "try edit.write('ONE')\n"
        "try edit.seek(try edit.size())\n"
        "try edit.write_line('three')\n"
        "try edit.flush()\n"
        "let file = try fs.open(`{box}/file`)\n"
        "print(try file.read_text())",
        setup=two_lines,
        check=check,
        functions=FUNCTIONS,
    )
    assert out == "0\n1\nAlreadyExists: create_new 'BOX/new': File exists\nONE\ntwo\nthree\n\n"


def test_reading_in_pieces(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let file = try fs.open(`{box}/file`)\n"
        "print((try file.read(2)) ?? [])\n"
        "print((try file.read(0)) ?? [byte(9)])\n"
        "print((try file.read_line()) ?? 'none')\n"
        "print(try file.position())\n"
        "print((try file.read(100)) ?? [])\n"
        "print((try file.read(1)) is None)\n"
        "print((try file.read_line()) is None)\n"
        "print(len(try file.read_text()))\n"
        "try file.seek(4)\n"
        "print(len(try file.read_bytes()))\n"
        "say(file.read(-1))",
        setup=two_lines,
        functions=FUNCTIONS,
    )
    assert out == (
        "[111, 110]\n[]\ne\n4\n[116, 119, 111, 10]\ntrue\ntrue\n0\n4\n"
        "InvalidArgument: read 'BOX/file': the count must not be negative\n"
    )


def test_read_exact_gives_every_byte_or_an_error(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let file = try fs.open(`{box}/file`)\n"
        "print(try file.read_exact(3))\n"
        "print(try file.read_exact(0))\n"
        # The count reserves nothing.
        "say(file.read_exact(9223372036854775807))\n"
        "try file.seek(7)\n"
        "say(file.read_exact(2))\n"
        "say(file.read_exact(1))\n"
        "say(file.read_exact(0))\n"
        "say(file.read_exact(-1))\n"
        "print((try (try fs.open('/dev/zero')).read_exact(200000)).len())\n"
        "say((try fs.append(`{box}/file`)).read_exact(0))\n"
        "try file.close()\n"
        "say(file.read_exact(0))\n"
        "let memory = io.buffer('abcd')\n"
        "print(try memory.read_exact(3))\n"
        "say(memory.read_exact(4))",
        setup=two_lines,
        functions=FUNCTIONS,
    )
    assert out == (
        "[111, 110, 101]\n[]\n"
        "InvalidData: read_exact 'BOX/file': expected 9223372036854775807 bytes but the data ends after 5\n"
        "InvalidData: read_exact 'BOX/file': expected 2 bytes but the data ends after 1\n"
        "InvalidData: read_exact 'BOX/file': expected 1 byte but the data ends after 0\nok\n"
        "InvalidArgument: read_exact 'BOX/file': the count must not be negative\n200000\n"
        "InvalidArgument: read_exact 'BOX/file': not open for reading\n"
        "Closed: read_exact 'BOX/file': the file is closed\n"
        "[97, 98, 99]\nInvalidData: read_exact: expected 4 bytes but the data ends after 1\n"
    )


def test_a_file_that_grows_is_read_on(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let log = try fs.create(`{box}/log`)\n"
        "let reader = try fs.open(`{box}/log`)\n"
        "print((try reader.read_line()) is None)\n"
        "try log.write_line('late')\n"
        "try log.flush()\n"
        "print((try reader.read_line()) ?? 'none')",
    )
    assert out == "true\nlate\n"


def test_reads_and_writes_mix_in_an_edited_file(tmp_path: Path) -> None:
    def check(box: Path) -> None:
        assert (box / "file").read_bytes() == b"one\nTWO!\0\0\0end"

    out, _ = run(
        tmp_path,
        "let file = try fs.edit(`{box}/file`)\n"
        "print((try file.read_line()) ?? '')\n"
        "try file.write('TWO!')\n"
        "print((try file.read_line()) is None)\n"
        "print(try file.size())\n"
        "try file.seek(11)\n"
        "try file.write('end and more')\n"
        "try file.truncate(14)\n"
        "print(try file.position())\n"
        "print(try file.size())\n"
        "try file.sync()",
        setup=two_lines,
        check=check,
    )
    assert out == "one\ntrue\n8\n23\n14\n"


def test_closed_files_and_wrong_directions_are_errors(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let reader = try fs.open(`{box}/file`)\n"
        "say(reader.write('x'))\n"
        "say(reader.truncate(1))\n"
        "say(reader.seek(-1))\n"
        "say(reader.flush())\n"
        "let alias = reader\n"
        "say(reader.close())\n"
        "say(alias.close())\n"
        "say(alias.read_line())\n"
        "say(alias.read_text())\n"
        "say(alias.size())\n"
        "say(alias.position())\n"
        "say(alias.seek(0))\n"
        "say(alias.flush())\n"
        "say(alias.sync())\n"
        "let writer = try fs.create(`{box}/w`)\n"
        "say(writer.read(1))\n"
        "say(writer.read_bytes())\n"
        "say(fs.open(box))\n"
        "say(fs.open(`{box}/none`))\n"
        "say(fs.edit(`{box}/none`))\n"
        "say(fs.create(`{box}/none/x`))",
        setup=two_lines,
        functions=FUNCTIONS,
    )
    lines = out.splitlines()
    assert [line.split(":")[0] for line in lines] == (
        ["InvalidArgument"] * 3
        + ["ok"] * 3
        + ["Closed"] * 7
        + ["InvalidArgument"] * 2
        + ["IsDirectory", "NotFound", "NotFound", "NotFound"]
    )
    assert lines[0] == "InvalidArgument: write 'BOX/file': not open for writing"
    assert lines[6] == "Closed: read_line 'BOX/file': the file is closed"
    assert lines[13] == "InvalidArgument: read 'BOX/w': not open for reading"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /dev/full")
def test_a_failed_write_is_reported_by_flush_and_close(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let file = try fs.create('/dev/full')\n"
        "say(file.write('buffered'))\n"
        "say(file.flush())\n"
        "say(file.close())\n"
        "say(file.close())\n"
        "let silent = try fs.create('/dev/full')\n"
        "say(silent.write('buffered'))\n"
        "say(silent.close())\n"
        "let dropped = try fs.create('/dev/full')\n"
        "say(dropped.write('lost'))",
        functions=FUNCTIONS,
    )
    codes = [line.split(":")[0] for line in out.splitlines()]
    assert codes == ["ok", "NoSpace", "NoSpace", "NoSpace", "ok", "NoSpace", "ok"]


@pytest.mark.parametrize(
    ("stop", "status", "text"),
    [
        ("print([1].get(five()))", 1, "text"),
        ("assert five() == 6", -signal.SIGABRT, ""),
        ("print(1 // (five() - 5))", -signal.SIGILL, ""),
    ],
    ids=["index", "assertion", "arithmetic"],
)
def test_what_a_program_that_stops_does_with_unwritten_text(tmp_path: Path, stop: str, status: int, text: str) -> None:
    folder = tmp_path / "box"
    folder.mkdir()
    source = f"""import std.files.fs as fs
from std.files.io import IoError

fn five() -> int32:
    return 5

fn main() -> Result[None, IoError]:
    let file = try fs.create('{folder}/file')
    try file.write('text')
    try:
        {stop}
    finally:
        print('never')
    return Ok(None)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (status, ""), result.stderr
    assert (folder / "file").read_text() == text


def test_files_are_flushed_and_closed_with_their_last_copy(tmp_path: Path) -> None:
    """More files than a process may open, kept in lists, closures, class fields, and Options."""

    def check(box: Path) -> None:
        assert (box / "kept").read_text() == "closure\nfield\nlist\n"

    out, _ = run(
        tmp_path,
        "for i in 0..3000:\n"
        "    let file = try fs.open(`{box}/file`)\n"
        "    let files = [file, file]\n"
        "    let maybe: Option[File] = file\n"
        "    for copy in files:\n"
        "        if i % 1000 == 0:\n"
        "            print((try copy.read_line()) ?? 'none')\n"
        "let kept = try fs.create(`{box}/kept`)\n"
        "let write = lambda text: string -> Result[None, IoError] => kept.write_line(text)\n"
        "try write('closure')\n"
        "let keeper = Keeper(kept)\n"
        "try keeper.file.write_line('field')\n"
        "for file in [kept]:\n"
        "    try file.write_line('list')",
        setup=two_lines,
        check=check,
        functions="class Keeper:\n    pub file: File\n\n    fn new(file: File) -> Keeper:\n"
        "        self.file = file\n        return self\n\n",
    )
    assert out == "one\ntwo\n" * 3


def test_text_must_be_utf8_line_by_line(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let file = try fs.open(`{box}/bad`)\n"
        "say(file.read_line())\n"
        "say(file.read_line())\n"
        "print((try file.read_line()) ?? 'none')\n"
        "try file.seek(0)\n"
        "say(file.read_text())",
        setup=lambda box: (box / "bad").write_bytes(b"ok\nn\xff\nafter\r\n") and None,
        functions=FUNCTIONS,
    )
    assert out == (
        "ok\nInvalidData: read_line 'BOX/bad': not valid UTF-8 at byte 1\nafter\n"
        "InvalidData: read_text 'BOX/bad': not valid UTF-8 at byte 4\n"
    )


def test_lines_are_a_lazy_iterator(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let _ = print_lines((try fs.open(`{box}/file`)).lines())\n"
        "let file = try fs.open(`{box}/file`)\n"
        "let _ = print_lines(file.lines() |> filter(lambda line: string -> bool => line != 'one'))\n"
        "try file.seek(0)\n"
        "let _ = print_lines(file.lines() |> take(1))\n"
        "print((try file.read_line()) ?? 'none')",
        setup=two_lines,
        functions=FUNCTIONS,
    )
    assert out == "[one]\n[two]\n[two]\n[one]\ntwo\n"


@pytest.mark.parametrize(
    ("close", "printed", "error"),
    [
        ("", "[ok]\n", "invalid_data]: a line is not valid UTF-8"),
        ("    let _ = file.close()\n", "", "closed]: the file is closed"),
    ],
    ids=["bad text", "closed"],
)
def test_an_iterator_reports_the_failure_of_its_file(tmp_path: Path, close: str, printed: str, error: str) -> None:
    out, err = run(
        tmp_path,
        "let source = match fs.open(`{box}/bad`):\n    Ok(file) => started(file)\n"
        "    _ => io.buffer('unopened').lines()\n"
        "return print_lines(source)",
        setup=lambda box: (box / "bad").write_bytes(b"ok\n\xff\n") and None,
        functions=FUNCTIONS + f"fn started(file: File) -> Iterator[string]:\n{close}    return file.lines()\n\n",
        returns="Result[None, PipelineError]",
        status=1,
    )
    assert (out, err) == (printed, f"pipeline error [{error}\n")


def test_a_buffer_is_a_file_in_memory(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let out = io.buffer()\n"
        "print(len(try out.text()))\n"
        "print((try out.read_line()) is None)\n"
        "try out.write('é')\n"
        "try out.write_line(' one')\n"
        "try out.write_bytes([byte(50), byte(10)])\n"
        "print(out.size())\n"
        "print((try out.read_line()) ?? 'none')\n"
        "print((try out.read(1)) ?? [])\n"
        "try out.write('three')\n"
        "print(try out.read_text())\n"
        "print((try out.read(5)) is None)\n"
        "print(try out.text())\n"
        "print(len(out.bytes()))\n"
        "out.clear()\n"
        "print(out.size())\n"
        "try out.write_bytes([byte(255)])\n"
        "say(out.text())\n"
        "say(out.read(-1))\n"
        "let filled = io.buffer('x\\r\\ny')\n"
        "let alias = filled\n"
        "let _ = print_lines(alias.lines())\n"
        "try filled.flush()\n"
        "print(filled.size())",
        functions=FUNCTIONS,
    )
    assert out == (
        "0\ntrue\n9\né one\n[50]\n\nthree\ntrue\né one\n2\nthree\n14\n0\n"
        "InvalidData: text: not valid UTF-8 at byte 0\n"
        "InvalidArgument: read: the count must not be negative\n"
        "[x]\n[y]\n4\n"
    )


def test_readers_and_writers_take_files_and_buffers(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let memory = io.buffer()\n"
        "let file = try fs.create(`{box}/copy`)\n"
        "let outputs: list[Writer] = [memory, file, io.stdout()]\n"
        "for output in outputs:\n"
        "    print(try copy(io.buffer('a\\nb'), output))\n"
        "print(try memory.text())\n"
        "print(try copy(try fs.open(`{box}/copy`), io.stdout()))",
        functions="fn copy(source: Reader, output: Writer) -> Result[int32, IoError]:\n"
        "    let count = 0\n    loop:\n        let line = try source.read_line()\n"
        "        if line is string:\n            try output.write(`<{line}>`)\n            count += 1\n"
        "        else:\n            break\n"
        "    try output.flush()\n    return Ok(count)\n\n",
    )
    assert out == "2\n2\n<a><b>2\n<a><b>\n<<a><b>>1\n"


def test_standard_streams_share_their_buffers(tmp_path: Path) -> None:
    out, err = run(
        tmp_path,
        "print('printed')\n"
        "let out = io.stdout()\n"
        "try out.write('written\\n')\n"
        "print('again')\n"
        "try out.close()\n"
        "say(out.write('x'))\n"
        "print('still open')\n"
        "try io.stderr().write('problem')\n"
        "print(input())\n"
        "let source = io.stdin()\n"
        "print((try source.read_line()) ?? 'none')\n"
        "print(input())\n"
        "print(try source.read_text())\n"
        "print((try source.read_line()) is None)\n"
        "say(source.write('x'))",
        functions=FUNCTIONS,
        input_data="1\n2\n3\n4\n5",
    )
    assert out == (
        "printed\nwritten\nagain\nClosed: write '<stdout>': the file is closed\nstill open\n"
        "1\n2\n3\n4\n5\ntrue\nInvalidArgument: write '<stdin>': not open for writing\n"
    )
    assert err == "problem"


def test_standard_input_tells_an_empty_line_from_the_end(tmp_path: Path) -> None:
    # input() gives '' for both; io.stdin().read_line() gives Ok('') and Ok(None), every time after the end.
    out, _ = run(
        tmp_path,
        "let source = io.stdin()\n"
        "for _ in range(3):\n"
        "    print(`[{input()}]`)\n"
        "    print(`<{(try source.read_line()) ?? 'none'}>`)",
        input_data="first\n\r\nlast",
    )
    assert out == "[first]\n<>\n[last]\n<none>\n[]\n<none>\n"


def test_a_pipe_has_no_position_or_size(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let source = io.stdin()\nsay(source.seek(0))\nsay(source.position())\nsay(source.size())\n"
        "print(try source.read_text())",
        functions=FUNCTIONS,
        input_data="data",
    )
    assert [line.split(":")[0] for line in out.splitlines()] == ["InvalidArgument"] * 3 + ["data"]


def test_an_open_file_is_flushed_when_the_program_returns_early(tmp_path: Path) -> None:
    def check(box: Path) -> None:
        assert (box / "log").read_text() == "before"

    _, err = run(
        tmp_path,
        "let log = try fs.create(`{box}/log`)\ntry log.write('before')\ntry fs.remove(`{box}/none`)",
        check=check,
        status=1,
    )
    assert err.startswith("io error [NotFound]: remove 'BOX/none'")


def test_opened_descriptors_are_not_inherited(tmp_path: Path) -> None:
    if not Path("/proc/self/fdinfo").is_dir():
        pytest.skip("needs /proc")
    # The program opens the file as its first descriptor after the standard three.
    out, _ = run(
        tmp_path,
        # Only the flags: the inode number also shown there differs between the two builds.
        "let file = try fs.open(`{box}/file`)\n"
        "for line in (try fs.read_text('/proc/self/fdinfo/3')).split('\\n'):\n"
        "    if line.starts_with('flags:'):\n"
        "        print(line)",
        setup=two_lines,
    )
    assert int(out.split()[1], 8) & os.O_CLOEXEC


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="requires /dev/full")
def test_close_reports_a_write_that_failed_before_a_read(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let file = try fs.edit('/dev/full')\nsay(file.write('abc'))\nsay(file.read(1))\nsay(file.close())",
        functions=FUNCTIONS,
    )
    full = "NoSpace: {} '/dev/full': No space left on device"
    assert out.splitlines() == ["ok", full.format("read"), full.format("close")]


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="requires /dev/full")
def test_a_dropped_standard_stream_keeps_its_buffer_and_its_errors(tmp_path: Path) -> None:
    source = (
        f"{HEADER}fn main() -> Result[None, IoError]:\n    try io.stdout().write('x')\n    return io.stdout().flush()\n"
    )
    for binary in binaries(tmp_path, source):
        with open("/dev/full", "w") as full:
            result = subprocess.run([str(binary)], stdout=full, stderr=subprocess.PIPE, text=True, timeout=30)
        assert result.returncode == 1
        assert result.stderr == "io error [NoSpace]: flush '<stdout>': No space left on device\n"


def test_a_terminal_is_written_and_read_in_turn(tmp_path: Path) -> None:
    ends: list[int] = []

    def setup(box: Path) -> None:
        ends[:] = pty.openpty()
        tty.setraw(ends[1])
        (box / "tty").symlink_to(os.ttyname(ends[1]))
        os.write(ends[0], b"ana\nbia\n")

    def check(box: Path) -> None:
        assert os.read(ends[0], 100) == b"name? next? "
        for end in ends:
            os.close(end)

    out, _ = run(
        tmp_path,
        "let file = try fs.edit(`{box}/tty`)\n"
        "for question in ['name? ', 'next? ']:\n    try file.write(question)\n    try file.flush()\n"
        "    print((try file.read_line()) ?? 'none')",
        setup=setup,
        check=check,
    )
    assert out == "ana\nbia\n"


def test_a_failure_inside_a_line_is_not_a_line(tmp_path: Path) -> None:
    source = (
        f"{HEADER}{FUNCTIONS}fn main() -> None:\n    let input = io.stdin()\n"
        "    say(input.read_line())\n    say(input.read_line())\n"
    )
    for binary in binaries(tmp_path, source):
        master, slave = pty.openpty()
        tty.setraw(slave)
        with subprocess.Popen([str(binary)], stdin=slave, stdout=subprocess.PIPE, text=True) as process:
            os.close(slave)
            os.write(master, b"full\nabc")
            assert process.stdout is not None
            threading.Timer(0.5, os.close, [master]).start()
            out, _ = process.communicate(timeout=30)
        assert out == "ok\nOther { errno: 5 }: read_line '<stdin>': Input/output error\n"


def test_a_failure_inside_a_line_gives_input_nothing(tmp_path: Path) -> None:
    source = "fn main() -> None:\n    print(`[{input()}]`)\n    print(`[{input()}]`)\n"
    for binary in binaries(tmp_path, source):
        master, slave = pty.openpty()
        tty.setraw(slave)
        with subprocess.Popen([str(binary)], stdin=slave, stdout=subprocess.PIPE, text=True) as process:
            os.close(slave)
            os.write(master, b"full\nabc")
            threading.Timer(0.5, os.close, [master]).start()
            out, _ = process.communicate(timeout=30)
        assert out == "[full]\n[]\n"


@pytest.mark.parametrize("closed", [True, False])
def test_a_failed_input_leaves_the_error_to_the_next_reader(tmp_path: Path, closed: bool) -> None:
    source = (
        f"{HEADER}{FUNCTIONS}fn main() -> Result[None, PipelineError]:\n    let source = io.stdin()\n"
        "    print(`[{input()}]`)\n    say(source.read_line())\n"
        "    print(`[{input()}]`)\n    say(source.read_text())\n"
        "    print(`[{input()}]`)\n    return print_lines(source.lines())\n"
    )
    code, reason = ("Other { errno: 9 }", "Bad file descriptor") if closed else ("IsDirectory", "Is a directory")
    for binary in binaries(tmp_path, source):
        command = ["sh", "-c", 'exec "$0" <&-' if closed else 'exec "$0" <.', str(binary)]
        result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False, timeout=30)
        assert result.returncode == 1, result.stderr
        assert result.stdout == (
            f"[]\n{code}: read_line '<stdin>': {reason}\n[]\n{code}: read_text '<stdin>': {reason}\n[]\n"
        )
        assert result.stderr.startswith("pipeline error [io_failure]"), result.stderr


def test_the_end_of_terminal_input_stays_the_end(tmp_path: Path) -> None:
    source = (
        f"{HEADER}fn main() -> None:\n    print(`[{{input()}}]`)\n    print(`[{{input()}}]`)\n"
        "    match io.stdin().read_line():\n        Ok(line) => print(line ?? 'none')\n"
        "        Err(error) => print(error.message)\n        _ => print('never')\n"
    )
    for binary in binaries(tmp_path, source):
        master, slave = pty.openpty()
        with subprocess.Popen([str(binary)], stdin=slave, stdout=subprocess.PIPE, text=True) as process:
            os.close(slave)
            # Ctrl-D ends the input, and what is typed after it is not read.
            os.write(master, b"first\n\x04more\n")
            out, _ = process.communicate(timeout=30)
        os.close(master)
        assert out == "[first]\n[]\nnone\n"


def test_a_pipe_without_a_reader_is_an_error(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        os.mkfifo(box / "pipe")
        threading.Thread(target=lambda: (box / "pipe").open("rb").close()).start()

    out, _ = run(
        tmp_path,
        "let file = try fs.create(`{box}/pipe`)\nlet failed = false\nloop not failed:\n"
        "    match file.write_line('text'):\n"
        "        Err(error) => print(`{error.reason}: {error.message}`)\n        _ => None\n"
        "    match file.flush():\n        Err(error) => failed := true\n        _ => None",
        setup=setup,
    )
    assert out in ("", "Other { errno: 32 }: write_line 'BOX/pipe': Broken pipe\n")
