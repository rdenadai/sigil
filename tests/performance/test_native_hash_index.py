"""Keys that share the low bits of their hashes do not make a map or a set slow.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


@pytest.mark.parametrize(
    ("key", "count"),
    [
        ("i", 80000),
        ("i * 4294967296", 40000),
        ("i * 4294967296 + i % 4", 40000),
        ("float64(i)", 40000),
        ("float64(i) / 8.0", 40000),
        ("(i, 0)", 40000),
    ],
)
def test_similar_keys_do_not_make_the_index_slow(tmp_path: Path, key: str, count: int) -> None:
    kind = "float64" if "float64" in key else "tuple[int64, int64]" if "(i," in key else "int64"
    program = tmp_path / "program.sl"
    program.write_text(f"""from std.collections import PersistentMap, PersistentSet

fn main() -> None:
    let items: map[{kind}, int64] = {{}}
    let values: set[{kind}] = {{}}
    for i in range(int64({count})):
        items.set({key}, i)
        values.add({key})
    print(PersistentMap(items).to_map().len())
    print(PersistentSet(values).to_set().len())
""")
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr

    started = time.perf_counter()
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=60)
    elapsed = time.perf_counter() - started

    assert (result.returncode, result.stdout) == (0, f"{count}\n{count}\n"), result.stderr
    # Long runs of full slots take 10 s or more for most of these keys.
    assert elapsed < 5.0, f"{count} keys took {elapsed:.2f}s"
    print(f"{key}: {elapsed:.2f}s")


def test_a_removal_does_not_build_the_index_again(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text("""
fn main() -> None:
    let items: map[int64, int64] = {}
    let values: set[int64] = {}
    for i in range(int64(40000)):
        items.set(i, i)
        values.add(i)
    for i in range(int64(40000)):
        items.remove(39999 - i)
        values.remove(39999 - i)
    print(items.len() + values.len())
""")
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr

    started = time.perf_counter()
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=60)
    elapsed = time.perf_counter() - started

    assert (result.returncode, result.stdout) == (0, "0\n"), result.stderr
    # 80,000 new indexes took 18 s.
    assert elapsed < 5.0, f"80,000 removals took {elapsed:.2f}s"
    print(f"removals: {elapsed:.2f}s")
