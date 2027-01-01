"""The search for unreachable objects runs in a copy of the test, which cannot act outside of its own memory.

Coverage program: docs/examples/02-intermediate/11e-weak-references.sl.
"""

from __future__ import annotations

import os
import re
import resource
import subprocess
from pathlib import Path

import pytest

from src import test_runner
from src.build_files import BuildFiles
from src.properties import PropertySettings
from src.runtime_sources import TEST_OBJECT_SOURCES
from tests.e2e.native_harness import NATIVE_ONLY, E2E_SKIP, ROOT, compile_program, require_libuv

pytestmark = [pytest.mark.e2e, E2E_SKIP]

RUNTIME = ROOT / "src" / "runtime"
# What these release is memory of the process alone, or goes on to other releases.
ONLY_MEMORY = """archive_packer array class closure digest_state effect_frame_defer effect_frame_park enum gzip_stream iterator
junction list map matrix message pipeline_error port protocol range set string tuple weak_cell""".split()

FILES = """import std.files.fs as fs
import std.files.io as io
import std.system.shared as shared
import std.data.sqlite as sqlite

const DIR = 'FOLDER'

class Held:
    pub files: list[io.File] = []
    pub databases: list[sqlite.Database] = []
    pub open_work: list[sqlite.Transaction] = []
    pub memory: list[shared.SharedBuffer] = []

let held = Held()
let cases: int64 = 0

fn start() -> Result[None, Error]:
    held.files.append(try fs.create(`{DIR}/log.txt`))
    let db = try sqlite.open(`{DIR}/app.db`, wal=true)
    let _ = try db.execute('CREATE TABLE seen (n INTEGER)')
    held.databases.append(db)
    held.open_work.append(try db.begin())
    held.memory.append(try shared.create('NAME', 8))
    return Ok(None)

fn use_all() -> Result[None, Error]:
    try held.files.get(0).write(`case {cases}\\n`)
    let _ = try held.open_work.get(0).execute('INSERT INTO seen VALUES (?)', [cases])
    shared.set_i64(held.memory.get(0), 0, cases)
    # Another handle finds the memory by its name, so nothing removed it.
    let again = try shared.open('NAME')
    assert shared.get_i64(again, 0) == cases
    return Ok(None)

fn finish() -> Result[None, Error]:
    try held.open_work.get(0).commit()
    let rows = try held.databases.get(0).query('SELECT count(*) AS n FROM seen')
    assert rows.get(0).get('n') matches 8
    try held.files.get(0).close()
    try shared.unlink('NAME')
    return Ok(None)

test 'handles in a module variable stay open'(value: int32):
    if cases == 0:
        assert start() matches Ok(_)
    cases += 1
    assert use_all() matches Ok(_)
    if cases == 8:
        assert finish() matches Ok(_)
"""

STREAMS = """import std.network.net as net
import std.system.process as process

class Held:
    pub children: list[process.Child] = []
    pub pipes: list[process.Pipe] = []
    pub streams: list[net.TcpStream] = []

let held = Held()

fn keep_pipe(found: Option[process.Pipe]) -> None:
    match found:
        pipe: process.Pipe => held.pipes.append(pipe)
        None => print('no pipe')

async fn start() -> Result[None, Error]:
    let pipe = process.Stdio.Pipe
    let child = try await process.start('cat', stdin=pipe, stdout=pipe, kill_on_drop=true)
    held.children.append(child)
    keep_pipe(process.stdin(child))
    keep_pipe(process.stdout(child))
    let server = try await net.listen('127.0.0.1', 0)
    held.streams.append(try await net.connect('127.0.0.1', net.port(server)))
    held.streams.append(try await net.accept(server))
    return Ok(None)

async fn use_all() -> Result[None, Error]:
    try await net.write(held.streams.get(0), [byte(65)])
    assert (try await net.read_exact(held.streams.get(1), 1)) == [byte(65)]
    try await process.write(held.pipes.get(0), [byte(66)])
    assert (try await process.read(held.pipes.get(1), 1)) == [byte(66)]
    return Ok(None)

test 'a child and sockets in a module variable'(value: int32):
    # The end of the test case closes what waits for the system, but the module variable still holds it.
    held.pipes.clear()
    held.streams.clear()
    assert (await start()) matches Ok(_)
    assert (await use_all()) matches Ok(_)
"""


def run_tests(tmp_path: Path, source: str, *options: str) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "held_test.sl"
    program.write_text(source)
    return compile_program(program, tmp_path / "build", "--test", *options)


@NATIVE_ONLY
def test_files_databases_and_shared_memory_stay_as_they_are(tmp_path: Path) -> None:
    source = FILES.replace("FOLDER", str(tmp_path)).replace("NAME", f"sigil-search-{os.getpid()}")
    result = run_tests(tmp_path, source, "--cases", "8")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "note:" not in result.stdout
    assert (tmp_path / "log.txt").read_text() == "".join(f"case {case}\n" for case in range(1, 9))


@NATIVE_ONLY
def test_child_processes_and_sockets_work_in_each_case(tmp_path: Path) -> None:
    require_libuv()
    result = run_tests(tmp_path, STREAMS, "--cases", "4")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "note:" not in result.stdout


CYCLE = """class Node:
    pub next: Option[Node] = None

test 'leaves one':
    let a = Node()
    a.next := a
"""


def test_a_search_that_cannot_run_says_so(tmp_path: Path) -> None:
    assert run_tests(tmp_path, CYCLE).returncode == 1
    # The copy needs three more files than the test.
    ended = subprocess.run(
        [tmp_path / "build" / "held_test.test", "0"],
        capture_output=True,
        text=True,
        timeout=60,
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (4, 4)),
    )
    note = "note: the search for objects that nothing can reach gave up: it failed\n"
    assert (ended.returncode, ended.stderr) == (0, note)
    assert test_runner.GAVE_UP.search(ended.stderr)


def test_the_runner_shows_the_note_of_a_test_that_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    program = tmp_path / "program"
    note = "note: the search for objects that nothing can reach gave up: it took more than 5 seconds"
    program.write_text(f"#!/bin/sh\necho '{note}' >&2\necho other >&2\n")
    program.chmod(0o755)
    source = tmp_path / "x_test.sl"
    binary = test_runner.TestBinary(source, program, ["slow"], "x_test.sl", frozenset(), BuildFiles(tmp_path))
    status = test_runner._run_selected(
        [binary],
        [],
        test_runner.sys.stdout,
        name_filter=None,
        capture=True,
        fail_fast=False,
        properties=PropertySettings(1),
    )
    assert status == 0
    assert capsys.readouterr().out == (
        f"running 1 test from {source}\ntest slow ... ok\n{note}\n\n1 passed, 0 failed\n"
    )


def test_each_release_that_reaches_outside_of_the_process_is_left_out() -> None:
    """A new kind of handle needs the check of sigil_release_tracer, or a place in the list above."""
    unchecked = set()
    for path in RUNTIME.rglob("*.c"):
        if str(path.relative_to(RUNTIME)) in TEST_OBJECT_SOURCES:
            continue
        for name, body in re.findall(r"^void sigil_(\w+)_release\([^)]*\) \{\n(.*?)^\}", path.read_text(), re.M | re.S):
            if not body.startswith("    if (sigil_release_tracer != NULL) return;\n"):
                unchecked.add(name)
    # Both ends of a channel share one function, which has the check.
    assert "sigil_release_tracer" in (RUNTIME / "workers" / "channel.c").read_text()
    assert unchecked - {"sender", "receiver"} == set(ONLY_MEMORY)
