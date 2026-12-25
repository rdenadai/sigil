"""One process with a `std.system.shared` buffer: views, atomics, bounds, names, lifetime and errors, under ASan.

Coverage program: docs/examples/04-expert/21e-shared-memory.sl.
"""

from __future__ import annotations

import os
import re
import signal
import stat
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan, run_asan_binary, run_program
from tests.e2e.shared.programs import SHM, name, program

__all__ = ["name"]
pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_views_read_what_was_written_at_any_offset(tmp_path: Path) -> None:
    source = program(
        "let b = try shared.allocate(64)",
        "print(shared.read_bytes(b, 0, 64) == shared.read_bytes(try shared.allocate(64), 0, 64))",
        "for shift in 0..9:",
        "    let at = int64(shift)",
        "    let big = -9000000000000000000 + at",
        "    let real = float64(shift) + 0.5",
        "    shared.set_i32(b, at, -2147483647 + shift)",
        "    shared.set_i64(b, at + 4, big)",
        "    shared.set_f64(b, at + 12, real)",
        "    shared.set_u8(b, at + 20, byte(200 + shift))",
        "    assert shared.get_i32(b, at) == -2147483647 + shift",
        "    assert shared.get_i64(b, at + 4) == big",
        "    assert shared.get_f64(b, at + 12) == real",
        "    assert shared.get_u8(b, at + 20) == byte(200 + shift)",
        # Little-endian bytes, and the last byte of the buffer.
        "shared.set_i32(b, 60, 67305985)",
        "print(shared.read_bytes(b, 60, 4))",
        "print(shared.get_u8(b, 63))",
        "print(shared.size(b))",
    )
    run_asan(tmp_path, source, "true\n[1, 2, 3, 4]\n4\n64\n")


def test_bytes_copy_whole_at_every_alignment(tmp_path: Path) -> None:
    source = program(
        "let b = try shared.allocate(80)",
        "let data: list[byte] = []",
        "for i in 0..40:",
        "    data.append(byte(i + 1))",
        "for shift in 0..9:",
        "    for count in 0..41:",
        "        let part: list[byte] = []",
        "        for i in 0..count:",
        "            part.append(data.get(i))",
        "        shared.set_u8(b, int64(shift + count), byte(255))",
        "        shared.write_bytes(b, int64(shift), part)",
        "        assert shared.read_bytes(b, int64(shift), int64(count)) == part",
        "        assert shared.get_u8(b, int64(shift + count)) == byte(255)",
        # Nothing at the very end is still in range.
        "shared.write_bytes(b, 80, [])",
        "print(shared.read_bytes(b, 80, 0))",
    )
    run_asan(tmp_path, source, "[]\n")


def test_atomics_return_the_previous_value_and_wrap(tmp_path: Path) -> None:
    source = program(
        "let b = try shared.allocate(16)",
        "shared.atomic_store_i32(b, 4, 2147483647)",
        "print(shared.atomic_add_i32(b, 4, 1))",
        "print(shared.atomic_load_i32(b, 4))",
        "print(shared.get_i32(b, 0))",
        "shared.atomic_store_i64(b, 8, 9223372036854775807)",
        "print(shared.atomic_add_i64(b, 8, 1))",
        "print(shared.atomic_load_i64(b, 8))",
        "print(shared.compare_exchange_i32(b, 0, expected=1, desired=5))",
        "print(shared.compare_exchange_i32(b, 0, 0, 5))",
        "print(shared.atomic_load_i32(b, 0))",
        "print(shared.compare_exchange_i64(b, 8, 0, 7) == shared.atomic_load_i64(b, 8))",
        "print(shared.atomic_add_i32(b, 0, -6))",
        "print(shared.atomic_load_i32(b, 0))",
    )
    expected = "2147483647\n-2147483648\n0\n9223372036854775807\n-9223372036854775808\n0\n0\n5\ntrue\n5\n-1\n"
    run_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("shared.get_i32(b, 12)", "offset 12 out of range for a 4-byte access in a 8-byte buffer"),
        ("shared.get_i64(b, 1)", "offset 1 out of range for a 8-byte access in a 8-byte buffer"),
        ("shared.get_u8(b, 8)", "offset 8 out of range for a 1-byte access in a 8-byte buffer"),
        ("shared.get_u8(b, -1)", "offset -1 out of range for a 1-byte access in a 8-byte buffer"),
        (
            "shared.get_f64(b, 9223372036854775807)",
            "offset 9223372036854775807 out of range for a 8-byte access in a 8-byte buffer",
        ),
        (
            "shared.read_bytes(b, 1, 9223372036854775807)",
            "offset 1 out of range for a 9223372036854775807-byte access in a 8-byte buffer",
        ),
        ("shared.read_bytes(b, 0, -1)", "count -1 is negative"),
        (
            "shared.write_bytes(b, 7, [byte(1), byte(2)])",
            "offset 7 out of range for a 2-byte access in a 8-byte buffer",
        ),
        ("shared.set_i32(b, 5, 1)", "offset 5 out of range for a 4-byte access in a 8-byte buffer"),
        ("shared.atomic_load_i32(b, 2)", "offset 2 is not aligned for a 4-byte atomic"),
        ("shared.atomic_add_i32(b, 6, 1)", "offset 6 out of range for a 4-byte access in a 8-byte buffer"),
        ("shared.atomic_store_i64(c, 4, 1)", "offset 4 is not aligned for a 8-byte atomic"),
        ("shared.compare_exchange_i64(c, 4, 0, 1)", "offset 4 is not aligned for a 8-byte atomic"),
    ],
)
def test_an_access_outside_the_buffer_ends_the_program(tmp_path: Path, call: str, message: str) -> None:
    gives_value = not re.match(r"shared\.(set|write|atomic_store)_", call)
    source = program(
        "let b = try shared.allocate(8)",
        "let c = try shared.allocate(16)",
        "print('before')",
        f"let got = {call}" if gives_value else call,
        "print('after')",
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "before\n"), result.stderr
    assert result.stderr == f"Runtime error: shared buffer: {message}\n"


def test_errors_have_their_documented_codes(tmp_path: Path, name: str) -> None:
    source = program(
        f"let name = '{name}'",
        "print(word(shared.open(name)))",
        "print(word(shared.unlink(name)))",
        "print(word(shared.create(name, 0)))",
        "print(word(shared.create(name, -5)))",
        "print(word(shared.allocate(0)))",
        # More than any machine has: the failed create leaves no name behind.
        "print(word(shared.create(name, 1152921504606846976)))",
        "print(word(shared.create(name, 9223372036854775807)))",
        "print(word(shared.allocate(9223372036854775807)))",
        "print(word(shared.open(name)))",
        "let first = try shared.create(name, 8)",
        "print(word(shared.create(name, 8)))",
        "for bad in ['', '.', '..', 'a/b', '/a', 'a b', 'á', 'a\\u{0}b', '1234567890123456789012345678901']:",
        "    print(`{word(shared.create(bad, 8))} {word(shared.open(bad))} {word(shared.unlink(bad))}`)",
        "print(word(shared.unlink(name)))",
    )
    invalid = "InvalidArgument"
    # ENOSPC for a name, and ENOMEM without one.
    full = ["Other { errno: 28 }", "Other { errno: 28 }", "Other { errno: 12 }"]
    expected = ["NotFound", "NotFound", *[invalid] * 3, *full, "NotFound", "AlreadyExists"]
    expected += [" ".join([invalid] * 3)] * 9 + ["ok"]
    run_asan(tmp_path, source, "\n".join(expected) + "\n")


def test_a_name_outlives_the_program_and_belongs_to_its_user_only(tmp_path: Path, name: str) -> None:
    write = program(f"let b = try shared.create('{name}', 5000)", "shared.set_i64(b, 4992, 42)")
    result = run_program(tmp_path, write, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    details = (SHM / name).stat()
    assert (stat.S_IMODE(details.st_mode), details.st_size) == (0o600, 5000)
    # The memory is reserved, so no later write can find the system full.
    assert details.st_blocks * 512 >= 5000
    read = program(
        f"let b = try shared.open('{name}')",
        f"try shared.unlink('{name}')",
        "print(shared.size(b))",
        "print(shared.get_i64(b, 4992))",
        # The name is free again, and the old bytes stay with the old buffer.
        f"let next = try shared.create('{name}', 16)",
        "print(shared.get_i64(next, 0))",
        "print(shared.get_i64(b, 4992))",
    )
    checked = run_program(tmp_path, read, capture_native_output=True)
    assert (checked.returncode, checked.stdout) == (0, "5000\n42\n0\n42\n"), checked.stderr


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
def test_main_reports_a_shared_error(tmp_path: Path, name: str, is_async: bool) -> None:
    source = program(f"let b = try shared.open('{name}')", is_async=is_async)
    for binary in binaries(tmp_path, source):
        result = run_asan_binary(binary)
        assert result.returncode == 1
        assert result.stderr == f"shared error [NotFound]: open '{name}': No such file or directory\n"


def test_an_object_without_memory_is_not_a_buffer_yet(tmp_path: Path, name: str) -> None:
    (SHM / name).touch(0o600)
    run_asan(tmp_path, program(f"print(word(shared.open('{name}')))"), "NotFound\n")


def test_an_object_that_may_not_be_opened_is_refused(tmp_path: Path, name: str) -> None:
    if os.geteuid() == 0:
        pytest.skip("root may open every object")
    (SHM / name).touch(0o000)
    run_asan(tmp_path, program(f"print(word(shared.open('{name}')))"), "PermissionDenied\n")


def test_an_object_of_another_user_is_refused(tmp_path: Path, name: str) -> None:
    # Another user can take the name first and let everyone open it. No test can make a file of another
    # user, so the program gets another idea of who it is.
    (SHM / name).write_bytes(b"x" * 8)
    result = run_program(tmp_path, program(f"let b = try shared.open('{name}')"), capture_native_output=True)
    assert result.returncode == 0, result.stderr
    stranger = tmp_path / "stranger.c"
    stranger.write_text("#include <unistd.h>\nuid_t geteuid(void) { return getuid() + 1; }\n")
    library = tmp_path / "stranger.so"
    subprocess.run(["cc", "-shared", "-fPIC", stranger, "-o", library], check=True, timeout=60)
    refused = subprocess.run(
        [tmp_path / "build/program"],
        env={**os.environ, "LD_PRELOAD": str(library)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert refused.returncode == 1
    assert refused.stderr == f"shared error [PermissionDenied]: open '{name}': it belongs to another user\n"


def test_nothing_leaks_and_a_release_unmaps(tmp_path: Path, name: str) -> None:
    source = program(
        "let start = open_files()",
        f"let name = '{name}'",
        "for i in 0..50:",
        "    let made = try shared.create(name, 8)",
        "    let again = try shared.open(name)",
        "    assert word(shared.create(name, 8)) == 'AlreadyExists'",
        "    assert mapped(name) == 2",
        "    shared.set_i32(made, 0, i)",
        "    assert shared.get_i32(again, 0) == i",
        "    try shared.unlink(name)",
        "    assert word(shared.create(name, 1152921504606846976)) == 'Other { errno: 28 }'",
        "print(mapped(name))",
        "print(open_files() - start)",
        "print(word(opened_twice(name)))",
        "print(mapped(name))",
        prelude=(
            "import std.files.fs as fs\n\n"
            "fn open_files() -> int64:\n"
            "    let found = fs.list_dir('/proc/self/fd')\n"
            "    return match found:\n        Ok(names) => names.len()\n        _ => -1\n\n"
            "fn mapped(name: string) -> int64:\n"
            "    let found = fs.read_text('/proc/self/maps')\n"
            "    return match found:\n        Ok(text) => text.split(name).len() - 1\n        _ => -1\n\n"
            # An error on the way out releases what the function holds.
            "fn opened_twice(name: string) -> Result[None, SharedError]:\n"
            "    let one = try shared.create(name, 8)\n"
            "    try shared.unlink(name)\n"
            "    let two = try shared.open(name)\n"
            "    return Ok(None)\n\n"
        ),
    )
    run_asan(tmp_path, source, "0\n0\nNotFound\n0\n")


def test_a_buffer_is_an_ordinary_value(tmp_path: Path) -> None:
    source = program(
        "let b = try shared.allocate(16)",
        "let counter = Counter(b)",
        "counter.add(2)",
        "let named = Named(b)",
        "named.add(3)",
        "let slot = Slot { memory: b, at: 0 }",
        "print(bump(slot.memory, slot.at))",
        "let held: map[string, SharedBuffer] = {'one': same(b)}",
        "let found = held.get('one', b)",
        "print(shared.get_i64(found, 0))",
        "let more = lambda n: int64 -> int64 => shared.atomic_add_i64(b, 0, n)",
        "print(more(10))",
        "let load: Callable[SharedBuffer, int64, int64] = shared.atomic_load_i64",
        "print(load(b, 0))",
        "let maybe: Option[SharedBuffer] = b",
        "if maybe is SharedBuffer:",
        "    print(shared.size(maybe))",
        "let frozen = (b, 1)",
        "let (first, _) = frozen",
        "shared.set_i64(first, 8, 99)",
        "print(shared.get_i64(b, 8))",
        "print(await later(b))",
        "let task = spawn(later(b))",
        "print(await task)",
        prelude=(
            "record Slot:\n    memory: SharedBuffer\n    at: int64\n\n"
            "class Counter:\n    memory: SharedBuffer\n\n"
            "    fn new(memory: SharedBuffer) -> Counter:\n        self.memory = memory\n        return self\n\n"
            "    pub fn add(self, n: int64) -> None:\n"
            "        shared.set_i64(self.memory, 0, shared.get_i64(self.memory, 0) + n)\n\n"
            "class Named(Counter):\n    pub label: string = 'x'\n\n"
            "    fn new(memory: SharedBuffer) -> Named:\n        super(memory)\n        return self\n\n"
            "fn same[T](value: T) -> T:\n    return value\n\n"
            "fn bump(memory: SharedBuffer, at: int64) -> int64:\n    return shared.atomic_add_i64(memory, at, 1)\n\n"
            "async fn later(memory: SharedBuffer) -> int64:\n    return shared.atomic_add_i64(memory, 8, 1)\n\n"
        ),
        is_async=True,
    )
    run_asan(tmp_path, source, "5\n6\n6\n16\n16\n99\n99\n100\n")


LOST = (
    "Runtime error: shared buffer: its memory is gone: another process made it smaller, or the system has no shared "
    "memory left\n"
)


@pytest.mark.parametrize("access", ["shared.get_i64(b, 8192)", "shared.read_bytes(b, 8000, 1000).len()"])
def test_memory_that_goes_away_ends_the_program_with_a_message(tmp_path: Path, name: str, access: str) -> None:
    source = program(
        f"let gone = try shared.create('{name}-2', 8)",
        f"try shared.unlink('{name}-2')",
        f"let b = try shared.create('{name}', 16384)",
        "shared.set_i64(b, 8192, 1)",
        "print(shared.get_i64(b, 8192))",
        f"let cut = await process.run('truncate', ['-s', '4096', '/dev/shm/{name}'])",
        # The part that is left still works.
        "print(shared.get_i64(b, 4088))",
        f"print({access})",
        prelude="import std.system.process as process\n\n",
        is_async=True,
    )
    for binary in binaries(tmp_path, source):
        (SHM / name).unlink(missing_ok=True)
        result = run_asan_binary(binary)
        assert (result.returncode, result.stdout, result.stderr) == (1, "1\n0\n", LOST)


def test_another_sigbus_still_ends_the_program_by_signal(tmp_path: Path, name: str) -> None:
    source = program(
        f"let b = try shared.create('{name}', 8)",
        f"try shared.unlink('{name}')",
        "print(shared.size(b))",
        "let sent = await process.run('kill', ['-BUS', string(process.id())])",
        "print('unreachable')",
        prelude="import std.system.process as process\n\n",
        is_async=True,
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -signal.SIGBUS
    assert "shared buffer" not in result.stderr
