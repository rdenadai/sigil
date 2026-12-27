"""Loops over dynamic ranges, as in docs/examples/02-intermediate/09-ranges.sl."""

import re
import shutil
from itertools import islice, product
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

LIMITS = {
    "int8": (-(2**7), 2**7 - 1),
    "byte": (0, 2**8 - 1),
    "int32": (-(2**31), 2**31 - 1),
    "int64": (-(2**63), 2**63 - 1),
}


def _numbers(kind: str, values: list[int]) -> str:
    return "[" + ", ".join(f"{kind}('{value}')" for value in values) + "]"


def _walk(name: str, parameters: str, values: str) -> str:
    # Stop after four visits so even a range covering all of int64 can be tested.
    return f"""\
fn {name}({parameters}) -> None:
    let seen: list[int64] = []
    for i in {values}:
        seen.append(int64(i))
        if seen.len() == 4:
            break
    print(seen)
"""


@pytest.mark.parametrize("optimize", [False, True])
def test_ranges_at_the_limits_of_each_width(tmp_path: Path, optimize: bool) -> None:
    functions, calls, expected = [], [], []
    for kind, (low, high) in LIMITS.items():
        bounds = f"a: {kind}, b: {kind}"
        functions += [_walk(f"open_{kind}", bounds, "a..b"), _walk(f"closed_{kind}", bounds, "a..=b")]
        functions.append(_walk(f"held_{kind}", f"values: range[{kind}]", "values"))
        ends = sorted({low, low + 1, low + 2, 0, 1, high - 2, high - 1, high})
        calls.append(f"""\
    let ends_{kind} = {_numbers(kind, ends)}
    for first in ends_{kind}:
        for last in ends_{kind}:
            open_{kind}(first, last)
            closed_{kind}(first, last)
            held_{kind}(first..last)
            held_{kind}(first..=last)
""")
        for first, last in product(ends, repeat=2):
            step = -1 if first > last else 1
            expected += [str(list(islice(range(first, stop, step), 4))) for stop in (last, last + step)] * 2
        if kind not in {"int32", "int64"}:
            continue
        steps = [1, 2, 3, high, -1, -2, -3, low + 1, low]
        functions.append(_walk(f"step_{kind}", f"{bounds}, s: {kind}", "range(a, b, s)"))
        calls.append(f"""\
    for first in ends_{kind}:
        for last in ends_{kind}:
            for step in {_numbers(kind, steps)}:
                step_{kind}(first, last, step)
                held_{kind}(range(first, last, step))
""")
        for arguments in product(ends, ends, steps):
            expected += [str(list(islice(range(*arguments), 4)))] * 2
    source = "".join(functions) + "fn main() -> None:\n" + "".join(calls)
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == expected


def test_range_bounds_run_once_and_the_binding_does_not_control_the_loop(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """\
fn bound(name: string, value: int32) -> int32:
    print(name)
    return value

fn main() -> None:
    let last = 3
    for i in bound('start', 0)..bound('stop', last):
        last := 0
        i += 5
        if i == 6:
            continue
        print(i)
    for i in range(...(bound('a', 5), bound('b', 0), bound('c', -2))):
        for j in 0..i:
            if j == 1:
                break
            print(i)
    let names = ['x', 'y']
    for i in range(names.len()):
        names := ['z']
        print(i)
""",
        "start\nstop\n5\n7\na\nb\nc\n5\n3\n1\n0\n1\n",
    )


@pytest.mark.skipif(shutil.which("opt") is None, reason="LLVM opt is required")
def test_optimized_dynamic_width_loop_uses_vectors(tmp_path: Path) -> None:
    # Export the kernel so its width cannot be specialized to the value in main.
    source = """\
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(data: ptr[byte])
extern 'C' fn row(src: ptr[float64], dst: ptr[float64], width: int64, x: float64):
    unsafe:
        for j in 0..width:
            let at = dst.offset(j)
            at.write(at.read() + x * src.offset(j).read())

fn main():
    unsafe:
        let a = ptr[float64](calloc(9, 8))
        let b = ptr[float64](calloc(9, 8))
        a.offset(8).write(2.0)
        row(a, b, 9, 3.0)
        print(b.offset(8).read())
        free(ptr[byte](a))
        free(ptr[byte](b))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n"
    ir = (tmp_path / "build" / "program_opt.ll").read_text()
    row = re.split(r"^define [^\n]*@row\(", ir, maxsplit=1, flags=re.MULTILINE)[1].split("\n}", 1)[0]
    assert re.search(r"fmul <\d+ x double>", row)
    assert re.search(r"fadd <\d+ x double>", row)
