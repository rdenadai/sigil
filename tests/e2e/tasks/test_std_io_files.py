"""The functions of std.files.io for whole files, run natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21c-async-files.sl.
"""

from __future__ import annotations

import os
import socket
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = """import std.formats.encoding as encoding
import std.files.io as io
import std.chrono.time as time
from std.files.io import IoError

async fn read(path: string) -> None:
    match await io.read_bytes(path):
        Ok(data) => print(`{int32(len(data))} bytes`)
        Err(error) => print(`{error.reason}: {error.message}`)
        _ => print('never')

async fn write(path: string, data: list[byte]) -> None:
    match await io.write_bytes(path, data):
        Err(error) => print(`{error.reason}: {error.message}`)
        _ => print('ok')

async fn main() -> Result[None, IoError]:
"""


def nothing(box: Path) -> None:
    pass


def run(
    tmp_path: Path, body: str, *, setup: Callable[[Path], None] = nothing, check: Callable[[Path], None] = nothing
) -> str:
    """Run `body` in both builds, each inside a new folder of its own."""
    lines = "".join(f"    {line}\n" if line else "\n" for line in body.splitlines())
    outputs = set()
    for index, binary in enumerate(binaries(tmp_path, f"{HEADER}{lines}    return Ok(None)\n")):
        box = tmp_path / f"box{index}"
        box.mkdir()
        setup(box)
        if index == 0:
            result = subprocess.run([str(binary)], cwd=box, capture_output=True, text=True, timeout=30)
        else:
            result = run_asan_binary(binary, cwd=box)
        assert result.returncode == 0, result.stderr
        check(box)
        outputs.add(result.stdout)
    [output] = outputs
    return output


def test_bytes_round_trip(tmp_path: Path) -> None:
    data = bytes(range(256)) * 1025

    def setup(box: Path) -> None:
        (box / "in").write_bytes(data)
        (box / "empty").touch()
        (box / "old").write_bytes(data + b"more")
        (box / "link").symlink_to("in")

    def check(box: Path) -> None:
        for name in ("new", "old"):
            assert (box / name).read_bytes() == data
        assert (box / "nothing").read_bytes() == b""
        assert (box / "in").read_bytes() == b"ol\xc3\xa1"

    out = run(
        tmp_path,
        "let data = try await io.read_bytes('in')\nawait write('new', data)\nawait write('old', data)\n"
        "await read('empty')\nawait write('nothing', [])\nawait write('link', encoding.utf8('olá'))\nawait read('in')",
        setup=setup,
        check=check,
    )
    assert out == "ok\nok\n0 bytes\nok\nok\n4 bytes\n"


def test_only_regular_files_are_accepted(tmp_path: Path) -> None:
    sockets: list[socket.socket] = []

    def setup(box: Path) -> None:
        (box / "dir").mkdir()
        os.mkfifo(box / "pipe")
        (box / "link").symlink_to("pipe")
        (box / "file").touch()
        server = socket.socket(socket.AF_UNIX)
        folder = os.open(box, os.O_RDONLY)
        # A socket address has a short length limit.
        server.bind(f"/proc/self/fd/{folder}/socket" if Path("/proc/self/fd").exists() else str(box / "socket"))
        os.close(folder)
        sockets.append(server)

    names = ["none", "file/x", "dir", "pipe", "link", "socket", "/dev/null", "", "a\\u{0}b"]
    out = run(
        tmp_path,
        "".join(f"await read('{name}')\n" for name in names)
        + "".join(f"await write('{name}', [byte(1)])\n" for name in ["none/x", *names[1:]]),
        setup=setup,
    )
    for server in sockets:
        server.close()
    lines = out.splitlines()
    refused = ["NotFound", "NotDirectory", "IsDirectory", *["InvalidArgument"] * 6]
    assert [line.split(":")[0] for line in lines] == refused * 2
    assert lines[0] == "NotFound: read_bytes 'none': No such file or directory"
    assert lines[11] == "IsDirectory: write_bytes 'dir': Is a directory"


def test_text_and_atomic_writes(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "bad").write_bytes(b"ok \xff")
        (box / "empty").touch()
        (box / "old").write_text("the old and longer text")
        (box / "old").chmod(0o640)
        (box / "link").symlink_to("old")
        (box / "cancelled").write_text("before")
        (box / "dir").mkdir()
        os.mkfifo(box / "pipe")

    def check(box: Path) -> None:
        assert (box / "plain").read_text() == "olá\n"
        assert (box / "old").read_text() == "new"
        assert (box / "old").stat().st_mode & 0o777 == 0o640
        assert (box / "link").is_symlink()
        assert (box / "bytes").read_bytes() == b"a\xc3\xa9"
        # A write that is cancelled too late replaces the file; no write leaves a part of it.
        assert (box / "cancelled").read_text() in ("before", "xxxxx")
        # No temporary file stays.
        names = ["bad", "bytes", "cancelled", "dir", "empty", "link", "old", "pipe", "plain"]
        assert sorted(path.name for path in box.iterdir()) == names

    out = run(
        tmp_path,
        "print(await io.write_text('plain', 'olá\\n'))\nprint(await io.read_text('plain'))\n"
        "print(await io.read_text('empty'))\nprint(await io.read_text('bad'))\nprint(await io.read_text('none'))\n"
        "print(await io.write_text(atomic=true, text='new', path='link'))\n"
        "let data = encoding.utf8('aé')\nlet writing = spawn(io.write_bytes('bytes', data, atomic=true))\n"
        "data.append(byte(1))\nprint(await writing)\n"
        "for name in ['dir', 'pipe', '', 'none/x']:\n    print(await io.write_text(name, 'x', atomic=true))\n"
        "for number in 0..20:\n    cancel(spawn(io.write_text('cancelled', 'xxxxx', atomic=true)))\n"
        "let _ = io.write_text('never', 'x', atomic=true)",
        setup=setup,
        check=check,
    )

    def refused(reason: str, message: str) -> str:
        return f"Err(IoError {{ reason: {reason}, message: {message} }})\n"

    assert out == (
        "Ok(None)\nOk(olá\n)\nOk()\n"
        + refused("InvalidData", "read_text 'bad': not valid UTF-8 at byte 3")
        + refused("NotFound", "read_text 'none': No such file or directory")
        + "Ok(None)\nOk(None)\n"
        + refused("IsDirectory", "write_text 'dir': Is a directory")
        + refused("InvalidArgument", "write_text 'pipe': Invalid argument")
        + refused("InvalidArgument", "write_text '': Invalid argument")
        + refused("NotFound", "write_text 'none/x': No such file or directory")
    )


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root ignores permissions")
def test_a_refused_file(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "file").write_text("kept")
        (box / "file").chmod(0o400)
        (box / "closed").touch(0)

    out = run(
        tmp_path,
        "await write('file', [byte(1)])\nawait read('closed')",
        setup=setup,
        check=lambda box: [None for text in [(box / "file").read_text()] if text != "kept"] and pytest.fail("changed"),
    )
    assert [line.split(":")[0] for line in out.splitlines()] == ["PermissionDenied"] * 2


def test_a_write_keeps_the_data_it_started_with(tmp_path: Path) -> None:
    def check(box: Path) -> None:
        assert (box / "spawned").read_bytes() == b"\x01"
        assert (box / "later").read_bytes() == b"\x01\x02"

    run(
        tmp_path,
        "let data = [byte(1)]\nlet cold = io.write_bytes('later', data)\n"
        "let started = spawn(io.write_bytes('spawned', data))\ndata.append(byte(2))\ntry await started\n"
        "let second = spawn(cold)\ndata.clear()\ntry await second",
        check=check,
    )


def test_many_files_at_once(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        for number in range(60):
            (box / f"file{number}").write_bytes(b"x" * number)

    out = run(
        tmp_path,
        "let tasks: list[Task[Result[list[byte], IoError]]] = []\n"
        "for number in 0..60:\n    let task = io.read_bytes(`file{number}`)\n    let _ = spawn(task)\n    tasks.append(task)\n"
        "let total = 0\nfor task in tasks:\n    total += int32(len(try await task))\nprint(total)\n"
        # Two tasks wait for one result.
        "let shared = io.read_bytes('file9')\nprint(int32(len(try await shared)) + int32(len(try await shared)))",
        setup=setup,
    )
    assert out == f"{sum(range(60))}\n18\n"


def test_cancelled_and_dropped_transfers(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        with (box / "large").open("wb") as file:
            file.truncate(1 << 28)  # sparse

    out = run(
        tmp_path,
        "let large = spawn(io.read_bytes('large'))\nawait time.sleep(time.milliseconds(1))\ncancel(large)\n"
        "let _ = io.write_bytes('never', [byte(1)])\n"
        "let small = encoding.utf8('text')\nlet tasks: list[Task[Result[None, IoError]]] = []\n"
        "for number in 0..20:\n    let task = io.write_bytes(`file{number}`, small)\n    let _ = spawn(task)\n"
        "    tasks.append(task)\nfor task in tasks:\n    cancel(task)\nprint('done')",
        setup=setup,
        check=lambda box: None if not (box / "never").exists() else pytest.fail("a cold task ran"),
    )
    assert out == "done\n"


def test_a_path_that_changes_kind_never_blocks(tmp_path: Path) -> None:
    """The check is on the open file, so a pipe that takes the name in between cannot hold a worker."""
    stop = threading.Event()

    def swap(box: Path) -> None:
        while not stop.is_set():
            (box / "file").write_text("text")
            os.replace(box / "file", box / "path")
            os.mkfifo(box / "pipe")
            os.replace(box / "pipe", box / "path")

    def setup(box: Path) -> None:
        stop.clear()
        (box / "path").write_text("text")
        thread = threading.Thread(target=swap, args=(box,))
        threads.append(thread)
        thread.start()

    def check(box: Path) -> None:
        stop.set()
        threads.pop().join()

    threads: list[threading.Thread] = []
    try:
        out = run(
            tmp_path,
            "let odd = 0\nfor number in 0..2000:\n    match await io.read_bytes('path'):\n"
            "        Ok(data) => odd += int32(len(data)) == 4 ? 0 : 1\n"
            "        Err(error) => odd += error.reason == io.IoReason.InvalidArgument ? 0 : 1\n        _ => None\nprint(odd)",
            setup=setup,
            check=check,
        )
    finally:
        stop.set()
    assert out == "0\n"


@pytest.mark.skipif(
    Path("/proc/sys/vm/overcommit_memory").read_text().strip() == "1", reason="every allocation succeeds"
)
def test_a_file_larger_than_memory_is_an_error(tmp_path: Path) -> None:
    # Only the plain build: AddressSanitizer stops the program on an allocation it cannot make.
    binary = binaries(tmp_path, f"{HEADER}    await read('huge')\n    print('after')\n    return Ok(None)\n")[0]
    with (tmp_path / "huge").open("wb") as file:
        file.truncate(1 << 43)  # sparse
    result = subprocess.run([str(binary)], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (
        0,
        "Other { errno: 12 }: read_bytes 'huge': Cannot allocate memory\nafter\n",
    )


def test_a_lease_is_waited_for(tmp_path: Path) -> None:
    import fcntl
    import signal

    def setup(box: Path) -> None:
        (box / "leased").write_bytes(b"old")
        holder = os.open(box / "leased", os.O_RDONLY)
        # The kernel asks the holder to give the lease up when another process opens the file.
        signal.signal(signal.SIGIO, lambda *_: fcntl.fcntl(holder, fcntl.F_SETLEASE, fcntl.F_UNLCK))
        fcntl.fcntl(holder, fcntl.F_SETLEASE, fcntl.F_RDLCK)
        holders.append(holder)

    holders: list[int] = []
    previous = signal.getsignal(signal.SIGIO)
    try:
        out = run(tmp_path, "await write('leased', [byte(1)])", setup=setup, check=lambda box: None)
    finally:
        signal.signal(signal.SIGIO, previous)
        for holder in holders:
            os.close(holder)
    assert out == "ok\n"
