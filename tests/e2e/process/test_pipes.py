"""Pipes to `std.system.process` children, `run`, and what the runtime leaves behind, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21d-child-processes.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan
from tests.e2e.process.programs import program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# The text, doubled `times` times.
DOUBLED = (
    "fn doubled(text: string, times: int32) -> list[byte]:\n"
    "    let result = text\n"
    "    for i in 0..times:\n        result := `{result}{result}`\n"
    "    return encoding.utf8(result)\n\n"
)
# Reads a pipe to its end, one read at a time.
READ_ALL = (
    "async fn drain(pipe: Pipe) -> Result[string, ProcessError]:\n"
    "    let parts: list[string] = []\n"
    "    let data = try await process.read(pipe, 3)\n"
    "    loop data is not None:\n"
    "        parts.append(text(data ?? []))\n"
    "        data := try await process.read(pipe, 3)\n"
    "    return Ok(''.join(parts))\n\n"
)


def test_pipes_carry_bytes_both_ways_and_check_their_direction(tmp_path: Path) -> None:
    source = program(
        "let child = try await process.start('cat', stdin=Stdio.Pipe, stdout=Stdio.Pipe)",
        "print(`{process.stderr(child) is None} {process.stdin(child) is None}`)",
        "let input = process.stdin(child)",
        "if input is Pipe:",
        "    print(word(await process.read(input, 1)))",
        "    try await process.write(input, encoding.utf8('hello, '))",
        "    try await process.write(input, encoding.utf8('child'))",
        "    try await process.close(input)",
        "    print(word(await process.write(input, [])))",
        "let output = process.stdout(child)",
        "if output is Pipe:",
        "    print(word(await process.write(output, [byte(1)])))",
        "    print(try await drain(output))",
        "    print(word(await process.read(output, 1)))",
        "print(shown(try await process.wait(child)))",
        prelude=READ_ALL,
    )
    run_with_asan(tmp_path, source, "true false\nInvalidArgument\nClosed\nInvalidArgument\nhello, child\nok\nexit 0\n")


def test_run_captures_large_output_on_both_streams_and_feeds_input(tmp_path: Path) -> None:
    source = program(
        "let both = 'head -c 3000000 /dev/zero; head -c 2000000 /dev/zero >&2; exit 3'",
        "let ran = try await process.run('sh', ['-c', both])",
        "print(`{ran.stdout.len()} {ran.stderr.len()} {shown(ran.status)}`)",
        "let counted = try await process.run('wc', ['-c'], input=doubled('ab', 20))",
        "print(text(counted.stdout).trim())",
        # A child that exits without reading its input is not a failure of run.
        "let ignored = try await process.run('true', input=doubled('ab', 20))",
        "print(`{shown(ignored.status)} {ignored.stdout.len()}`)",
        "let empty = try await process.run('cat', input=[])",
        "print(empty.stdout.len())",
        prelude=DOUBLED,
    )
    run_with_asan(tmp_path, source, "3000000 2000000 exit 3\n2097152\nexit 0 0\n0\n")


def test_children_and_their_pipes_leave_no_descriptor_open(tmp_path: Path) -> None:
    count = (
        "async fn descriptors() -> Result[int64, ProcessError]:\n"
        # The child waits, so that its parent has closed the ends of the pipes that belong to the child.
        "    let script = `sleep 0.3; ls /proc/{process.id()}/fd`\n"
        "    let listed = try await process.run('sh', ['-c', script])\n"
        "    return Ok(len(text(listed.stdout).split('\\n')))\n\n"
    )
    source = program(
        "let before = try await descriptors()",
        "for i in 0..20:",
        "    let child = try await process.start('cat', stdin=Stdio.Pipe, stdout=Stdio.Pipe, stderr=Stdio.Pipe)",
        "    let input = process.stdin(child)",
        "    if input is Pipe:",
        "        try await process.close(input)",
        "    let status = try await process.wait(child)",
        "for i in 0..5:",
        "    let ran = try await process.run('cat', input=[byte(1)])",
        "    let failed = await process.run('no-such-program-sigil')",
        "    let unread = try await process.start('true', stdout=Stdio.Pipe)",
        "let after = try await descriptors()",
        "print(before == after ? 'same' : `{before} became {after}`)",
        prelude=count,
    )
    run_with_asan(tmp_path, source, "same\n")


def test_no_child_is_left_a_zombie_even_when_nobody_waits(tmp_path: Path) -> None:
    source = program(
        "let pids: list[string] = []",
        "for i in 0..5:",
        "    let child = try await process.start('true')",
        "    pids.append(`{process.pid(child)}`)",
        "let waited = try await process.start('true')",
        "pids.append(`{process.pid(waited)}`)",
        "let status = try await process.wait(waited)",
        "await time.sleep(time.milliseconds(200))",
        "let script = `for p in {' '.join(pids)}; do test -e /proc/$p && echo $p; done; true`",
        "let found = try await process.run('sh', ['-c', script])",
        "print(`[{text(found.stdout)}]`)",
    )
    run_with_asan(tmp_path, source, "[]\n")
