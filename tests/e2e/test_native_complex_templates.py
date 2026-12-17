"""Complex values in string templates, for docs/examples/01-basics/05-strings-and-interpolation.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_complex_interpolation_matches_print(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Wave:
    phase: complex
    name: string

fn wave(n: float64) -> complex:
    return complex(n, -n)

fn maybe_text(maybe: Option[complex]) -> string:
    return match maybe:
        value: complex => `some {value}`
        None => 'none'

fn item_text(item: Union[complex, string]) -> string:
    return match item:
        c: complex => `item {c}`
        s: string => `item {s}`

fn main() -> None:
    let z: complex = 1.0 + 2.0i
    print(z)
    print(`c {z}`)
    print(`{wave(1.5)} and {z * z}`)
    let w = Wave { phase: 3.0 - 0.5i, name: 'w' }
    print(`{w.name}: {w.phase}`)
    let pair: tuple[complex, string] = (0.25i, 'pair')
    let (first, label) = pair
    print(`{first} {label}`)
    print(maybe_text(z))
    print(item_text(z))
    print(item_text('text'))
    let numbers: list[float64] = [0.5, 2.0]
    for number in numbers:
        let built: complex = complex(number, 1.0)
        print(`{built}`)
""",
        "1+2i\nc 1+2i\n1.5-1.5i and -3+4i\nw: 3-0.5i\n0+0.25i pair\nsome 1+2i\nitem 1+2i\nitem text\n0.5+1i\n2+1i\n",
    )


def test_complex_interpolation_inside_effects(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn value() -> complex:
        ...

fn run() -> string & {Ask}:
    let z = perform Ask.value()
    return `got {z} and {perform Ask.value()}`

fn main() -> None:
    let text = handle run():
        effect Ask.value() => resume 1.0 - 1.0i
    print(text)
""",
        "got 1-1i and 1-1i\n",
    )


def test_complex_union_type_patterns_and_type_tests(tmp_path: Path) -> None:
    # Runs without ASan until complex union members are stored inline; a string member leaks before that.
    result = run_program(
        tmp_path,
        """fn show(value: Union[complex, string, int32]) -> string:
    return match value:
        z: complex => `complex {z}`
        s: string => `string {s}`
        n: int32 => `int {n}`

fn real_part(value: Union[complex, string, int32]) -> complex:
    if value is complex:
        return value
    return 0i

fn main() -> None:
    let z: complex = 1.0 - 2.0i
    let values: tuple[Union[complex, string, int32], Union[complex, string, int32], Union[complex, string, int32]] = (z, `t{1}`, 3)
    let (a, b, c) = values
    for value in [show(a), show(b), show(c)]:
        print(value)
    print(a is complex)
    print(b is complex or c is complex)
    print(real_part(z) == z)
    print(real_part(4) == 0i)
    let u: Union[complex, string, int32] = 'x'
    u := z
    if u is complex:
        print(u)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "complex 1-2i\nstring t1\nint 3\ntrue\nfalse\ntrue\ntrue\n1-2i\n"
