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


@pytest.mark.parametrize("name", ["values", "gadts", "gadt_places", "gadt_shapes", "gadt_expected"])
def test_optimized_program(tmp_path: Path, name: str) -> None:
    program = Path(__file__).parent / f"programs/{name}.sl"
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


def test_imported_enums_with_result_types(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15h-gadts.sl
    (tmp_path / "shapes.sl").write_text("""export record Point:
    x: int32

export enum Value[T]:
    Num { value: int64 } -> Value[int64]
    At { point: Point } -> Value[Point]
    Nil -> Value[None]
    Two { one: Value[T], two: Value[T] }

export fn eval[T](value: Value[T], spare: T) -> T:
    return match value:
        Num { value: held } => held
        At { point } => point
        Nil => None
        Two { two } => eval(two, spare)
""")
    result = run_program(
        tmp_path,
        """import shapes
from shapes import Point, Value, eval as run

enum Own[T]:
    A { value: Value[Point] } -> Own[Point]
    B { value: Value[T] }
    C -> Own[Point]

fn look[T](own: Own[T], spare: T) -> T:
    return match own:
        A { value: At { point } } => point
        A { value } => run(value, spare)
        B { value: Num } => spare
        B { value } => run(value, spare)
        C => Point { x: 9 }

fn main() -> None:
    let at = shapes.Value.At { point: Point { x: 3 } }
    print(run(at, Point { x: 1 }))
    print(look(Own.A { value: at }, Point { x: 1 }))
    print(look(Own.B { value: Value.Num { value: 4 } }, int64(1)))
    print(look(Own.C, Point { x: 1 }))
    print(run(Value.Two { one: at, two: at }, Point { x: 1 }))
""",
        capture_native_output=True,
    )
    points = "Point { x: 3 }\nPoint { x: 3 }\n1\nPoint { x: 9 }\nPoint { x: 3 }\n"
    assert result.stdout == points, result.stderr


def test_imported_enums_with_parts_of_types(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15h-gadts.sl
    (tmp_path / "shapes.sl").write_text("""export enum Value[T]:
    Num { value: int64 } -> Value[int64]
    Many { items: list[T], more: Value[T] } -> Value[list[T]]
    Pair { one: T, two: Value[T] } -> Value[tuple[T, T]]
    Held { it: T }

export enum Same[A, B]:
    Refl -> Same[A, A]

export fn show[T](value: Value[T]) -> string:
    return match value:
        Num { value: n } => `n{n}`
        Many { items, more } => `{all_texts(items)} {show(more)}`
        Pair { one, two } => `{one} {show(two)}`
        Held { it } => `{it}`

export pure fn cast[A, B](proof: Same[A, B], value: A) -> B:
    return match proof:
        Refl => value

export fn all_texts[T](items: list[T]) -> list[string]:
    let texts: list[string] = []
    for item in items:
        texts.append(`{item}`)
    return texts
""")
    result = run_program(
        tmp_path,
        """import shapes
from shapes import Value, Same as Eq, cast

fn here[T](value: Value[T], spare: T) -> T:
    return match value:
        Many { items: [x, ...rest], more } if len(rest) > 0 => [x, first(more, x), ...spare]
        shapes.Value.Pair { one, two: Held { it } } => (it, one)
        Num { value: n } => n + spare
        _ => spare

fn first[T](value: Value[T], spare: T) -> T:
    return match value:
        Held { it } => it
        _ => spare

let v = Value.Many { items: ['a', 'b'], more: Value.Held { it: 'c' } }
print(shapes.show(v))
print(here(v, ['z']))
print(here(Value.Pair { one: 1, two: shapes.Value.Held { it: 2 } }, (0, 0)))
print(shapes.show(Value.Pair { one: [1], two: Value.Many { items: [2], more: Value.Held { it: 3 } } }))
let proof: Eq[string, string] = Eq.Refl
print(cast(proof, 'kept'))
""",
        capture_native_output=True,
    )
    assert result.stdout == "[a, b] c\n[a, c, z]\n(2, 1)\n[1] [2] 3\nkept\n", result.stderr
