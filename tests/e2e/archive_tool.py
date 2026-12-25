"""A Sigil program that does with std.files.archive what its arguments say, so that many tests share one compiled binary."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.e2e.native_harness import binaries, run_asan_binary

# Each command prints what it found, or `failed`, the reason, and the message.
SOURCE = """
import std.files.archive as archive
import std.formats.encoding as encoding
import std.system.env as env

fn work(words: list[string]) -> Result[None, archive.ArchiveError]:
    let path = words.get(1)
    let password = words.get(2)
    let name = words.get(3)
    let more = words.get(4)
    let command = words.get(0)
    if command == 'create':
        let out = try archive.create(path, password, int32(more))
        let at: int64 = 5
        loop at < words.len():
            try out.add(words.get(at), name)
            at += 1
        try out.add_text('text/olá.txt', 'olá')
        try out.add_bytes('data', [])
        return out.close()
    let found = try archive.open(path, password)
    if command == 'list':
        for entry in found.entries():
            print(`{entry.kind} {entry.size} {entry.modified.since_epoch().nanoseconds() // 1000000} {entry.path}`)
    if command == 'read':
        print(try found.read_text(name))
    if command == 'limit':
        print((try found.read_bytes(name, limit=int64(more))).len())
    if command == 'extract':
        try found.extract_to(name, limit=int64(more), max_entries=100, overwrite=words.get(5) == 'overwrite')
    return Ok(None)

fn main() -> None:
    let words = env.args()
    loop words.len() < 6:
        words.append('')
    match work(words):
        Ok(_) => print('done')
        Err(error) => print(`failed {error.reason}: {error.message}`)
"""


class Tool:
    """The program as built for users, and with ASan."""

    def __init__(self, directory: Path) -> None:
        self.programs = binaries(directory, SOURCE)

    def __call__(self, *words: object, native: bool = False) -> str:
        """Run a command with ASan, or without it when time counts."""
        arguments = [str(word) for word in words]
        if native:
            ran = subprocess.run([str(self.programs[0]), *arguments], capture_output=True, text=True, timeout=120)
        else:
            ran = run_asan_binary(self.programs[-1], *arguments)
        assert ran.returncode == 0, ran.stderr
        return ran.stdout.rstrip("\n")

    def create(self, path: Path, *added: Path, password: str = "", name: str = "", level: int = 6) -> str:
        return self("create", path, password, name, level, *added)

    def extract(self, path: Path, folder: Path, password: str = "", limit: int = 10**10, how: str = "") -> str:
        return self("extract", path, password, folder, limit, how)

    def read(self, path: Path, name: str, password: str = "") -> str:
        return self("read", path, password, name)

    def entries(self, path: Path, password: str = "") -> list[list[str]]:
        lines = self("list", path, password).splitlines()
        assert lines[-1] == "done", lines
        return [line.split(" ", 3) for line in lines[:-1]]
