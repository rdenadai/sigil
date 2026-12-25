"""Two or more programs that use one named `std.system.shared` buffer at the same time.

Coverage program: docs/examples/04-expert/21e-shared-memory.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary
from tests.e2e.shared.programs import SHM, name, program

__all__ = ["name"]
pytestmark = [pytest.mark.e2e, E2E_SKIP]

PARENT = (
    "import std.formats.encoding as encoding\nimport std.system.env as env\nimport std.system.process as process\n\n"
    # The parent gets the path of the child program as its argument.
    "async fn child(role: string) -> string:\n"
    "    let ended = await process.run(env.args().get(0), [role])\n"
    "    return match ended:\n"
    "        Ok(ran) => `{encoding.from_utf8_lossy(ran.stdout).trim()}{encoding.from_utf8_lossy(ran.stderr).trim()}`\n"
    "        Err(error) => `{error.reason}`\n"
    "        _ => '?'\n\n"
)
CHILD = "import std.system.env as env\nimport std.system.process as process\n\n"


def run_together(tmp_path: Path, name: str, parent: str, child: str, expected: str) -> None:
    """Run the parent, which starts the child program, in a plain build and with both under ASan."""
    folder = tmp_path / "child"
    folder.mkdir()
    for ours, theirs in zip(binaries(tmp_path, parent), binaries(folder, child), strict=True):
        result = run_asan_binary(ours, str(theirs))
        assert (result.returncode, result.stdout) == (0, expected), result.stderr
        assert not (SHM / name).exists()


def test_atomic_adds_of_several_processes_are_not_lost(tmp_path: Path, name: str) -> None:
    parent = program(
        f"let b = try shared.create('{name}', 16)",
        "let children = [spawn(child('a')), spawn(child('b')), spawn(child('c'))]",
        "for one in children:",
        "    print(await one)",
        f"try shared.unlink('{name}')",
        "print(shared.atomic_load_i64(b, 0))",
        "print(shared.atomic_load_i32(b, 8))",
        prelude=PARENT,
        is_async=True,
    )
    child = program(
        f"let b = try shared.open('{name}')",
        # Start together, so the loops overlap.
        "let ready = shared.atomic_add_i32(b, 12, 1)",
        "loop shared.atomic_load_i32(b, 12) < 3:",
        "    continue",
        "for i in 0..100000:",
        "    let one = shared.atomic_add_i64(b, 0, 1)",
        "    let two = shared.atomic_add_i32(b, 8, -1)",
        "print('done')",
        prelude=CHILD,
    )
    run_together(tmp_path, name, parent, child, "done\ndone\ndone\n300000\n-300000\n")


def test_a_lock_of_atomics_orders_the_plain_views(tmp_path: Path, name: str) -> None:
    # The counters are plain: only the order that the lock at offset 0 gives makes the sums exact.
    parent = program(
        f"let b = try shared.create('{name}', 64)",
        "let children = [spawn(child('a')), spawn(child('b'))]",
        "for one in children:",
        "    print(await one)",
        f"try shared.unlink('{name}')",
        "print(shared.get_i64(b, 8))",
        "print(shared.get_i32(b, 17))",
        prelude=PARENT,
        is_async=True,
    )
    child = program(
        f"let b = try shared.open('{name}')",
        "let ready = shared.atomic_add_i32(b, 4, 1)",
        "loop shared.atomic_load_i32(b, 4) < 2:",
        "    continue",
        "for i in 0..20000:",
        "    loop shared.compare_exchange_i32(b, 0, 0, 1) != 0:",
        "        continue",
        "    shared.set_i64(b, 8, shared.get_i64(b, 8) + 1)",
        "    shared.set_i32(b, 17, shared.get_i32(b, 17) + 1)",
        "    shared.atomic_store_i32(b, 0, 0)",
        "print('done')",
        prelude=CHILD,
    )
    run_together(tmp_path, name, parent, child, "done\ndone\n40000\n40000\n")


def test_only_one_process_creates_a_name(tmp_path: Path, name: str) -> None:
    parent = program(
        "let children = [spawn(child('a')), spawn(child('b')), spawn(child('c')), spawn(child('d'))]",
        "let made = 0",
        "for one in children:",
        "    made += (await one) == 'ok' ? 1 : 0",
        f"try shared.unlink('{name}')",
        "print(made)",
        prelude=PARENT,
        is_async=True,
    )
    child = program(f"print(word(shared.create('{name}', 8)))", prelude=CHILD)
    run_together(tmp_path, name, parent, child, "1\n")


def test_a_mapping_outlives_the_name_and_a_child_that_dies(tmp_path: Path, name: str) -> None:
    parent = program(
        f"let b = try shared.create('{name}', 8)",
        "for role in ['trap', 'exit', 'error']:",
        "    print(await child(role))",
        f"try shared.unlink('{name}')",
        "print(await child('late'))",
        "print(shared.get_i64(b, 0))",
        prelude=PARENT,
        is_async=True,
    )
    # However a child ends, what it wrote stays, and the memory of the others too.
    child = program(
        f"let b = try shared.open('{name}')",
        "let role = env.args().get(0)",
        "let one = shared.atomic_add_i64(b, 0, 1)",
        "if role == 'trap':",
        "    let bad = shared.get_u8(b, 8)",
        "if role == 'exit':",
        "    process.exit(3)",
        "let other = try shared.open('')",
        prelude=CHILD,
    )
    rule = "a name has 1 to 30 characters from A-Z, a-z, 0-9, '_', '.' and '-'"
    run_together(
        tmp_path,
        name,
        parent,
        child,
        "Runtime error: shared buffer: offset 8 out of range for a 1-byte access in a 8-byte buffer\n"
        "\n"
        f"shared error [InvalidArgument]: open '': {rule}\n"
        f"shared error [NotFound]: open '{name}': No such file or directory\n"
        "3\n",
    )
