"""A string literal is one constant of the program: nothing counts it, allocates it or frees it.

A program under AddressSanitizer gets a counted object for each literal instead, so that a wrong release is found.
Coverage program: docs/examples/01-basics/05-strings-and-interpolation.sl
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import (
    E2E_SKIP,
    ROOT,
    asan_binary,
    compile_program,
    require_asan,
    run_program,
    run_with_asan,
)

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.skipif(sys.platform != "linux", reason="the GNU linker counts the allocations")
@pytest.mark.parametrize("options", [(), ("--optimize",)], ids=["plain", "optimized"])
def test_a_literal_allocates_nothing(tmp_path: Path, options: tuple[str, ...]) -> None:
    source = tmp_path / "program.sl"
    source.write_text("""extern 'C' fn allocation_calls() -> int64

fn kind(n: int32) -> string:
    return n % 3 == 0 ? 'fizz' : n % 5 == 0 ? 'buzz' : 'other'

fn main() -> None:
    let ages: map[string, int32] = {'ana': 1, 'rui': 2}
    let count = 0
    unsafe:
        let before = allocation_calls()
    for i in 0..1000:
        let name = i % 2 == 0 ? 'ana' : 'rui'
        if kind(i) == 'buzz':
            count += ages.get(name, 0) + ages.get('eva', 5)
    unsafe:
        print(allocation_calls() - before)
    print(count)
""")
    wrapped = ",".join(f"--wrap={name}" for name in ("malloc", "calloc", "realloc", "free"))
    counter = ROOT / "tests/benchmarks/persistent_versions/allocations.c"
    built = compile_program(source, tmp_path, f"--link-arg={counter}", f"--link-arg=-Wl,{wrapped}", *options)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(tmp_path / "program")], capture_output=True, text=True, check=False, timeout=60)
    buzz = [i for i in range(1000) if i % 3 and i % 5 == 0]
    assert result.stdout == f"0\n{sum(i % 2 + 6 for i in buzz)}\n", result.stderr


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
def test_a_literal_outlives_everything_that_held_it(tmp_path: Path, optimize: bool) -> None:
    """The constant is in memory that cannot be written, so a change of its count would stop the program."""
    source = """class Box:
    pub text: string = 'default'

record Named:
    name: string

let shared: string = 'module'

fn kept(texts: list[string]) -> list[string]:
    let copy = [...texts]
    texts.clear()
    copy.append('more')
    copy.append(shared)
    return copy

fn main() -> None:
    let last: list[string] = []
    for i in 0..100:
        let box = Box()
        let named = Named { name: 'record' }
        let rows = [('one', 1), ('two', 2), ('three', 3), ('four', 4)]
        let (word, _) = rows.get(i % 4)
        let seen: map[string, string] = {'key': 'value'}
        seen.set('key', 'other')
        let maybe: Option[string] = i % 2 == 0 ? 'some' : None
        last := kept([box.text, named.name, word, seen.get('key', 'none'), maybe ?? 'nothing', ''])
        box.text := 'changed'
    print(last)
    print('módulo'.upper())
"""
    run_with_asan(
        tmp_path, source, "[default, record, four, other, nothing, , more, module]\nMÓDULO\n", optimize=optimize
    )


@pytest.mark.parametrize(
    ("releases", "report"), [(0, "LeakSanitizer: detected memory leaks"), (2, "heap-use-after-free")]
)
def test_a_wrong_release_of_a_literal_is_found_by_asan(tmp_path: Path, releases: int, report: str) -> None:
    require_asan()
    built = run_program(tmp_path, "fn main() -> None:\n    let text = 'here'\n    print(text)\n")
    assert built.returncode == 0, built.stderr
    program = tmp_path / "build/program.ll"
    release = re.compile(r"^  call void @sigil_string_release\(.*\)\n", re.MULTILINE)
    llvm_ir, found = release.subn(lambda call: call[0] * releases, program.read_text())
    assert found == 1
    program.write_text(llvm_ir)
    binary = asan_binary(tmp_path, program)
    checked = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=60)
    assert checked.returncode != 0 and report in checked.stderr
