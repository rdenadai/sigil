"""Unions with a complex member next to managed members, for docs/examples/03-advanced/15e-union-members.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_complex_member_next_to_string_releases_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let z: complex = 1.0 + 2.0i
    let u: Union[complex, string] = z
    let w: Union[complex, string] = 'text'
    print(u == u)
    print(w == w)
""",
        "true\ntrue\n",
    )


def test_complex_member_converts_copies_and_compares(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn wave(n: int32) -> complex:
    return complex(1.0, 2.0) * complex(n, 0.0)

fn pick(n: int32) -> (Union[complex, string]):
    if n > 0:
        return wave(n)
    return `t{n}`

class Holder:
    value: Union[complex, string]

    fn new(value: Union[complex, string]):
        self.value = value

fn main() -> None:
    let z: complex = 1.0 + 2.0i
    let u: Union[complex, string] = z
    let w: Union[complex, string] = 'text'
    let t: Union[complex, string] = 3.0 + 4.0i
    let c: Union[complex, string] = wave(2)
    print(u == u)
    print(w == w)
    print(u == z and t != u and c == wave(2))
    let copy = u
    u := `x{1}`
    u := t
    print(copy == z and u == t)
    let wide: Union[complex, string, int32] = c
    print(wide == c)
    for i in -1..2:
        let picked = pick(i)
        print(picked == pick(i))
    let h = Holder(pick(1))
    h.value := pick(-1)
    h.value := z
    print(h.value == u)
    let seen: set[Union[complex, string]] = {u, t, w, `text`}
    print(len(seen))
    let named: map[Union[complex, string], int32] = {z: 1, 'k': 2}
    print(named.get(z, 0) + named.get('k', 0))
    let values: list[Union[complex, string]] = [z, 'v', wave(1)]
    print(z in values and len(values) == 3)
""",
        "true\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\nfalse\n2\n3\ntrue\n",
    )


def test_complex_member_crosses_effects_and_destructuring(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Union[complex, string]:
        ...

fn chosen() -> Union[complex, string] & {Choice}:
    let first = perform Choice.pick()
    return first

fn main() -> None:
    let z: complex = 1.0 + 2.0i
    let u: Union[complex, string] = z
    let r = handle chosen():
        effect Choice.pick() => resume z
    print(r == u)
    let (a, b) = (u, 'b')
    print(a == z and b == 'b')
""",
        "true\ntrue\n",
    )
