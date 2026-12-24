"""Programs whose `to_string` changes what the runtime is showing, as in 03-advanced/16e-text-of-values.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_program, run_with_asan

pytestmark = E2E_SKIP

SHAPES = """class Shape:
    pub size: int32 = 1
"""


@pytest.mark.parametrize(
    ("shown", "change", "fill", "kind"),
    [
        ("list[Shape] = []", "for _ in range(20):\n            shown.append(Shape())", "shown.append(Noisy())", "list"),
        ("list[Shape] = []", "shown.clear()", "shown.append(Noisy())", "list"),
        ("array[Shape, 2] = ![Shape(), Shape()]", "shown.set(0, Shape())", "shown.set(0, Noisy())", "array"),
        ("set[Shape] = {}", "shown.clear()", "shown.add(Noisy())", "set"),
        ("map[int32, Shape] = {}", "shown.set(self.size + 7, Shape())", "shown.set(1, Noisy())", "map"),
    ],
)
def test_to_string_cannot_change_the_collection_that_is_shown(
    tmp_path: Path, shown: str, change: str, fill: str, kind: str
) -> None:
    source = f"""{SHAPES}let shown: {shown}

class Noisy(Shape):
    pub fn to_string(self) -> string:
        {change}
        return `noisy {{self.size}}`

fn main() -> None:
    {fill}
    print(shown)
"""
    message = f"cannot change a {kind} while a method of its elements runs"
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode < 0 and message in result.stderr
    checked = run_asan_binary(binaries(tmp_path, source)[1])
    assert message in checked.stderr and "use-after-free" not in checked.stderr


def test_to_string_can_replace_the_variable_that_is_shown(tmp_path: Path) -> None:
    source = f"""{SHAPES}let shapes: list[Shape] = []
let pair: Option[tuple[Shape, string, Shape]] = None
let one: Union[Shape, int32] = 1

class Noisy(Shape):
    pub name: string = `noisy {{1}}`
    pub fn to_string(self) -> string:
        shapes := [Shape()]
        pair := None
        one := 1
        return self.name

fn main() -> None:
    shapes := [Noisy(), Noisy()]
    print(shapes)
    pair := (Noisy(), `and {{2}}`, Noisy())
    print(pair)
    pair := (Noisy(), `and {{2}}`, Noisy())
    print(`{{pair}}`)
    one := Noisy()
    print(one)
"""
    run_with_asan(
        tmp_path, source, "[noisy 1, noisy 1]\n(noisy 1, and 2, noisy 1)\n(noisy 1, and 2, noisy 1)\nnoisy 1\n"
    )
