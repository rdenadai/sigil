"""Enum values in every part of the language, for docs/examples/03-advanced/15g-enums.sl.

Each program in programs/ runs natively and under AddressSanitizer with leak detection.
"""

from pathlib import Path

import pytest

from tests.e2e.enums.random_programs import RandomProgram
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAMS = sorted((Path(__file__).parent / "programs").glob("*.sl"))


@pytest.mark.parametrize("program", PROGRAMS, ids=[program.stem for program in PROGRAMS])
def test_program(tmp_path: Path, program: Path) -> None:
    run_with_asan(tmp_path, program.read_text(), program.with_suffix(".txt").read_text())


def test_optimized_program(tmp_path: Path) -> None:
    program = Path(__file__).parent / "programs/values.sl"
    run_with_asan(tmp_path, program.read_text(), program.with_suffix(".txt").read_text(), optimize=True)


@pytest.mark.parametrize("seed", range(6))
def test_random_program(tmp_path: Path, seed: int) -> None:
    program = RandomProgram(seed)
    run_with_asan(tmp_path, program.source(), "".join(f"{line}\n" for line in program.output))


GEOMETRY = """export enum Shape:
    Circle { radius: float64 = 1.0 }
    Named { label: string, tags: list[string] }
    Empty

export enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

enum Hidden:
    A
    B { shape: Shape }

export fn hidden(n: int32) -> Hidden:
    return n > 0 ? Hidden.B { shape: Shape.Empty } : Hidden.A

export fn describe(shape: Shape) -> string:
    return match shape:
        Circle { radius } => `circle {radius}`
        Named { label } => label
        Empty => 'empty'

export fn single[T](value: T) -> Tree[T]:
    return Tree.Node { left: Tree.Leaf, value: value, right: Tree.Leaf }

export fn size[T](tree: Tree[T]) -> int32:
    return match tree:
        Leaf => 0
        Node { left, right } => size(left) + size(right) + 1
"""


def test_imported_enums(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(GEOMETRY)
    (tmp_path / "middle.sl").write_text(
        "from geometry import Shape\nexport fn make(n: int32) -> Shape:\n"
        "    return n == 0 ? Shape.Empty : Shape.Named { label: `n{n}`, tags: ['t'] }\n"
    )
    result = run_program(
        tmp_path,
        """from geometry import Shape, Tree as T3, describe, single, size, hidden
from middle import make

enum Own:
    Wrap { shape: Shape }
    Empty

fn show(own: Own) -> string:
    return match own:
        Wrap { shape: Shape.Empty } => 'wrapped empty'
        Wrap { shape: Named { label } } => `wrapped {label}`
        Wrap { shape } => describe(shape)
        Own.Empty => 'own empty'

fn main() -> None:
    print(describe(Shape.Circle {}))
    print(make(3))
    print(make(0) == Shape.Empty)
    print(show(Own.Wrap { shape: make(0) }))
    print(show(Own.Wrap { shape: make(1) }))
    print(show(Own.Wrap { shape: Shape.Circle { radius: 4.0 } }))
    print(show(Own.Empty))
    let tree: T3[int32] = T3.Leaf
    print(size(tree))
    print(size(single(single('x'))))
    print(hidden(1))
    print(hidden(0) == hidden(1))
""",
        capture_native_output=True,
    )
    assert result.stdout == (
        "circle 1\nNamed { label: n3, tags: [t] }\ntrue\nwrapped empty\nwrapped n1\ncircle 4\nown empty\n0\n1\n"
        "B { shape: Empty }\nfalse\n"
    ), result.stderr


def test_qualified_enums(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(GEOMETRY)
    result = run_program(
        tmp_path,
        """import geometry
import geometry as g

fn number(shape: geometry.Shape) -> int32:
    return match shape:
        geometry.Shape.Circle { radius } => 1
        Named => 2
        g.Shape.Empty => 3

fn main() -> None:
    print(number(geometry.Shape.Empty))
    print(number(g.Shape.Named { label: 'a', tags: [] }))
    print(geometry.Tree.Node { left: geometry.Tree[int32].Leaf, value: 1, right: g.Tree.Leaf })
    print(geometry.Tree[string].Node { left: g.Tree.Leaf, value: 'q', right: g.Tree.Leaf })
    print(geometry.size(g.Tree[int32].Leaf))
    print(g.Tree[g.Shape].Leaf == geometry.Tree[geometry.Shape].Leaf)
""",
        capture_native_output=True,
    )
    assert result.stdout == (
        "3\n2\nNode { left: Leaf, value: 1, right: Leaf }\nNode { left: Leaf, value: q, right: Leaf }\n0\ntrue\n"
    ), result.stderr
