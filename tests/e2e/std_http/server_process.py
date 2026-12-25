"""A compiled server of std.network.http in its own process, and clients that write and read plain bytes."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from tests.e2e.native_harness import ASAN_OPTIONS, asan_binary, compile_program, require_asan


def build(folder: Path, source: str, *, asan: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / "program.sl"
    program.write_text(source)
    result = compile_program(program, folder / "build")
    assert result.returncode == 0, result.stderr
    if not asan:
        return folder / "build/program"
    require_asan()
    return asan_binary(folder, folder / "build/program.ll")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def connect(port: int) -> socket.socket:
    client = socket.create_connection(("127.0.0.1", port), timeout=20)
    client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return client


def read_all(client: socket.socket) -> bytes:
    """What the server sends until it ends the connection."""
    found = b""
    try:
        while piece := client.recv(65536):
            found += piece
    except ConnectionResetError:
        pass
    return found


def talk(port: int, *pieces: bytes, pause: float = 0.002) -> bytes:
    """Send the pieces one after the other, and read until the server ends the connection."""
    with connect(port) as client:
        for number, piece in enumerate(pieces):
            if number > 0:
                time.sleep(pause)
            client.sendall(piece)
        return read_all(client)


@dataclass
class Server:
    port: int
    process: subprocess.Popen[str]
    status: int | None = None
    output: str = ""
    errors: str = ""

    def memory(self) -> int:
        """What the process has in memory, in KB."""
        status = Path(f"/proc/{self.process.pid}/status").read_text()
        return int(status.split("VmRSS:")[1].split()[0])

    def stop(self, limit: float = 20) -> None:
        if self.status is None:
            self.process.send_signal(signal.SIGTERM)
            self.output, self.errors = self.process.communicate(timeout=limit)
            self.status = self.process.returncode


@contextmanager
def running(binary: Path, *arguments: str) -> Iterator[Server]:
    """Start the server with a free port as its first argument. It has to stop without an error."""
    port = free_port()
    process = subprocess.Popen(
        [str(binary), str(port), *arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
    )
    server = Server(port, process)
    try:
        for _ in range(200):
            try:
                connect(port).close()
                break
            except ConnectionRefusedError:
                assert process.poll() is None, process.communicate()
                time.sleep(0.05)
        yield server
        server.stop()
        assert server.status == 0, server.errors
        assert "AddressSanitizer" not in server.errors and "LeakSanitizer" not in server.errors, server.errors
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
