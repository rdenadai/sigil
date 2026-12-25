"""Get and set of the numbers in an array or a list, through programs. The compiler emits them without a runtime call."""

import signal
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, compile_program, run_asan_binary, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Each element type with a first value, and one that replaces it.
ELEMENTS = {
    "int8": ("-128", "127"),
    "int32": ("-2147483648", "2147483647"),
    "int64": ("-9223372036854775807", "9223372036854775807"),
    "float32": ("0.5", "-1.5"),
    "float64": ("0.1", "-1.7e+300"),
    "bool": ("true", "false"),
    "byte": ("byte(255)", "byte(128)"),
    "char": ("c'é'", "c'😀'"),
}


def shown(value: str) -> str:
    return value[2:-1] if value.startswith("c'") else value.removeprefix("byte(").removesuffix(")")


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
def test_every_element_type(tmp_path: Path, optimize: bool) -> None:
    lines = []
    expected = []
    for kind, (first, second) in ELEMENTS.items():
        lines += [
            f"    let list_{kind}: list[{kind}] = [{first}, {second}, {first}]",
            f"    let array_{kind}: array[{kind}, 3] = ![{first}, {second}, {first}]",
        ]
        for name in (f"list_{kind}", f"array_{kind}"):
            lines += [
                f"    {name}.set(two - 2, {second})",
                f"    {name}.set(two, {name}.get(1))",
                f"    {name}.set(1, {first})",
                f"    print({name}.get(two - 1))",
                f"    for item in {name}:",
                "        print(item)",
            ]
            expected += [first, second, first, second]
    source = "fn main() -> None:\n    let two = [1, 2].len()\n" + "\n".join(lines) + "\n"
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [shown(value) for value in expected]


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
def test_aliases_growth_and_floats(tmp_path: Path, optimize: bool) -> None:
    source = """
fn main() -> None:
    let values: list[int32] = [1, 2]
    let same = values
    # The list grows, and moves in memory, while the loop reads it.
    for value in values:
        if values.len() < 100:
            same.append(value + 2)
            values.set(0, int32(same.len()))
    print(`{values.len()} {values.get(0)} {values.get(99)} {values is same}`)
    # The list shrinks while the loop reads it.
    let seen = 0
    for value in values:
        same.pop()
        seen += 1
    print(`{seen} {values.len()}`)

    let fixed: array[int64, 3] = ![1, 2, 3]
    let other = fixed
    for i, value in fixed:
        other.set(2 - i, value * 10)
    print(fixed)

    # -0.0 is equal to 0.0, but it is still stored, and so is NaN.
    let floats: list[float64] = [0.0, 1.0]
    floats.set(0, -0.0)
    print(1.0 / floats.get(0) < 0.0)
    let zero = floats.get(0)
    floats.set(1, zero / zero)
    floats.set(1, floats.get(1))
    print(floats.get(1) == floats.get(1))
"""
    run_with_asan(tmp_path, source, "100 100 100 true\n50 50\n[100, 20, 10]\ntrue\nfalse\n", optimize=optimize)


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
def test_a_length_in_a_loop_condition_is_read_again(tmp_path: Path, optimize: bool) -> None:
    source = """
fn grow(values: list[string]) -> int64:
    values.append('more')
    return values.len()

fn main() -> None:
    let words: list[string] = ['one']
    let same = words
    let i: int64 = 0
    # The length changes through a function, through another name, and when the name takes another list.
    loop i < words.len():
        if i < 3:
            grow(words)
        else if i == 3:
            same.pop()
        i += 1
    print(`{i} {words.len()} {len(same)}`)
    words := []
    print(`{words.len()} {len(words)} {same.len()}`)

    let steps = 0
    let queue: list[int32] = [3]
    loop queue.len() > 0:
        let next = queue.pop() ?? 0
        steps += 1
        if next > 0:
            queue.append(next - 1)
            queue.append(next - 1)
    print(steps)

    let fixed: array[string, 2] = !['a', 'b']
    let nothing: list[bool] = []
    print(`{fixed.len()} {len(fixed)} {nothing.len()}`)
"""
    run_with_asan(tmp_path, source, "4 3 3\n0 0 3\n15\n2 2 0\n", optimize=optimize)


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
def test_a_computation_that_resumes_twice(tmp_path: Path, optimize: bool) -> None:
    source = """
effect Pick:
    fn pick(limit: int32) -> int32:
        ...

fn total(values: list[int32], fixed: array[int64, 2]) -> int32 & {Pick}:
    let sum = 0
    for value in values:
        let chosen = perform Pick.pick(value)
        values.set(0, values.get(0) + chosen)
        fixed.set(1, fixed.get(1) + int64(chosen))
        sum += chosen * value + values.get(0)
    for value in fixed:
        sum += perform Pick.pick(int32(value))
    return sum

fn main() -> None:
    let values: list[int32] = [1, 2]
    let fixed: array[int64, 2] = ![1, 2]
    let result = handle total(values, fixed):
        effect Pick.pick(limit):
            let first = resume limit
            let second = resume 1
            return first + second
    print(result)
    print(values)
    print(fixed)
"""
    run_with_asan(tmp_path, source, "316\n[9, 2]\n[1, 10]\n", optimize=optimize)


PLACES = {"list": "let values: list[{kind}] = [1, 2]", "array": "let values: array[{kind}, 2] = ![1, 2]"}


@pytest.mark.parametrize("optimize", [False, True], ids=["plain", "optimized"])
@pytest.mark.parametrize("kind", ["int8", "float64"])
@pytest.mark.parametrize("owner", PLACES)
def test_a_refused_access_reports_its_position(tmp_path: Path, owner: str, kind: str, optimize: bool) -> None:
    program = tmp_path / "program.sl"
    program.write_text(
        f"""import std.system.env as env

fn main() -> None:
    let index = int64(env.args().get(1))
    {PLACES[owner].format(kind=kind)}
    let pair = (values,)
    let (frozen,) = pair
    match env.args().get(0):
        'get' => print(values.get(index))
        'set' => values.set(index, 3)
        _ => frozen.set(index, 3)
    print(values)
"""
    )
    built = compile_program(program, tmp_path / "build", *(("--optimize",) if optimize else ()))
    assert built.returncode == 0, built.stderr
    binary = asan_binary(tmp_path, tmp_path / "build" / ("program_opt.ll" if optimize else "program.ll"))

    for index in (2, -1, -9223372036854775808):
        for operation, place in (("get", "9:24"), ("set", "10:18")):
            result = run_asan_binary(binary, operation, str(index))
            message = f"Runtime error: {owner}.{operation}: index {index} out of range for length 2"
            assert (result.returncode, result.stderr) == (1, f"{message}\n  --> program.sl:{place}\n")
    frozen = run_asan_binary(binary, "frozen", "1")
    assert (frozen.returncode, frozen.stderr) == (
        -signal.SIGILL,
        f"cannot change a frozen {owner}\n  --> program.sl:11:14\n",
    )
    assert run_asan_binary(binary, "set", "1").stdout == "[1, 3]\n"
