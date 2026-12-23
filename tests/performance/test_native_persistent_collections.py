"""An update of a `PersistentVector` copies one path of its tree, not the tree.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


@pytest.mark.parametrize(
    "update",
    ["vector.set(i * 7919 % 100000, i)", "vector.append(i)", "vector.append(i).pop()"],
    ids=["set", "append", "pop"],
)
def test_updates_of_a_large_vector_share_its_tree(tmp_path: Path, update: str) -> None:
    program = tmp_path / "program.sl"
    program.write_text(f"""from std.collections import PersistentVector

fn main() -> None:
    let items: list[int64] = []
    for i in range(int64(100000)):
        items.append(i)
    let vector = PersistentVector[int64](items)
    for i in range(int64(20000)):
        vector := {update}
    print(vector.get(50000) >= 0)
""")
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr

    started = time.perf_counter()
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=60)
    elapsed = time.perf_counter() - started

    assert (result.returncode, result.stdout) == (0, "true\n"), result.stderr
    # 20,000 copies of 100,000 elements take 40 s or more; path copies take less than one second.
    assert elapsed < 5.0, f"20,000 updates took {elapsed:.2f}s"
    print(f"20,000 updates: {elapsed:.2f}s")
