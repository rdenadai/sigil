"""What the analyzer rejects around enums, for docs/examples/03-advanced/15g-enums.sl."""

import pytest

from src.analyzer import SemanticAnalyzer, SemanticError
from src.lexer import Lexer
from src.parser import Parser

DECLARATIONS = """enum Shape:
    Circle { radius: float64 }
    Rect { width: float64, height: float64 = 1.0 }
    Empty

enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

enum Other:
    Circle
    Fast { speed: float64 }

"""


def analyze(source: str) -> None:
    SemanticAnalyzer(Parser(Lexer("enums.sl", source.splitlines()).tokenize()).parse()).analyze()


def assert_error(source: str, code: str, *texts: str) -> None:
    # A failed declaration is raised alone, and the errors of the statements together.
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        analyze(source)
    errors = raised.value.exceptions if isinstance(raised.value, ExceptionGroup) else [raised.value]
    found = [(error.code, f"{error} {error.note} {error.help}") for error in errors]
    assert len(found) == 1, found
    assert found[0][0] == code, found
    for text in texts:
        assert text in found[0][1], found


def in_main(*lines: str) -> str:
    return DECLARATIONS + "fn main() -> None:\n" + "".join(f"    {line}\n" for line in lines)


def matching(subject: str, *arms: str) -> str:
    return in_main(f"let s: {subject}", "let r = match s:", *(f"    {arm}" for arm in arms))


@pytest.mark.parametrize(
    ("statement", "code", "texts"),
    [
        ("let s = Shape.Square", "E0362", ["Enum 'Shape' has no variant 'Square'", "Circle, Rect, Empty"]),
        ("let s = Shape.Square { a: 1 }", "E0362", ["Enum 'Shape' has no variant 'Square'"]),
        ("let s = Shape.Circle", "E0302", ["Variant 'Shape.Circle' has fields", "Shape.Circle { radius: ... }"]),
        ("let s = Shape.Circle(1.0)", "E0302", ["is built with braces", "Shape.Circle { radius: ... }"]),
        ("let s = Shape.Empty()", "E0308", ["Variant 'Shape.Empty' has no fields", "Write `Shape.Empty` alone"]),
        ("let s = Shape.Empty {}", "E0308", ["Variant 'Shape.Empty' has no fields"]),
        ("let s = Shape.Rect { height: 2.0 }", "E0302", ["Missing required field 'width'", "Variant 'Shape.Rect'"]),
        ("let s = Shape.Circle { radius: 1.0, b: 2 }", "E0308", ["Unknown field 'b'"]),
        ("let s = Shape.Circle { radius: 1.0, radius: 2.0 }", "E0360", ["Duplicate field 'radius'"]),
        ("let s = Shape.Circle { radius: 'x' }", "E0303", ["Cannot assign string to float64", "Variant field"]),
        ("let s = Shape.Circle { ...Shape.Empty }", "E0300", ["takes no spread", "Write each field"]),
        ("let s = Shape { radius: 1.0 }", "E0300", ["a value needs one of its variants"]),
        ("let s = Circle { radius: 1.0 }", "E0361", ["Unknown record 'Circle'"]),
        ("let s = Empty", "E0361", ["Undefined variable 'Empty'"]),
        ("let s = Shape", "E0300", ["'Shape' names a type, not a value"]),
        ("let s: Shape.Circle = Shape.Circle { radius: 1.0 }", "E0300", ["is a variant, not a type", "type `Shape`"]),
        ("let s: list[Shape.Circle] = []", "E0300", ["is a variant, not a type"]),
        ("let f = lambda s: Shape.Circle -> int32 => 1", "E0300", ["is a variant, not a type"]),
        ("let s: Shape = 3", "E0300", ["Cannot assign int32 to Shape"]),
        ("let s: Shape = Other.Circle", "E0300", ["Cannot assign Other to Shape"]),
        ("let s: int32 = Shape.Empty", "E0300", ["Cannot assign Shape to int32"]),
        ("let s = int32(Shape.Empty)", "E0300", ["Cannot cast Shape to int32"]),
        ("print(Shape.Empty == Other.Circle)", "E0300", ["Cannot compare Shape with Other"]),
        ("print(Shape.Empty < Shape.Empty)", "E0300", ["Cannot compare Shape with Shape"]),
        ("print(Shape.Circle { radius: 1.0 }.radius)", "E0362", ["has no members", "Use `match`"]),
        ("let Circle { radius } = Shape.Circle { radius: 1.0 }", "E0376", ["Use `match`"]),
        ("print(Shape.Empty is Shape)", "E0323", ["Compare with `==`"]),
        ("let s: Stringable = Shape.Empty", "E0305", ["as a bound only"]),
        ("let s = Tree.Leaf", "E0373", ["Cannot infer the type of 's'", "Tree[int32] = Tree.Leaf"]),
        ("print(Tree.Leaf)", "E0373", ["Cannot infer the type of 'Tree.Leaf'"]),
        ("let s = Tree[int32, string].Leaf", "E0372", ["expects 1 type argument(s), got 2"]),
        ("let s = Shape[int32].Empty", "E0372", ["expects 0 type argument(s), got 1"]),
        ("let s: map[Tree[list[int32]], int32] = {}", "E0305", ["'list[int32]' is not hashable"]),
    ],
)
def test_values(statement: str, code: str, texts: list[str]) -> None:
    assert_error(in_main(statement), code, *texts)


@pytest.mark.parametrize(
    ("source", "code", "texts"),
    [
        (
            matching("Shape = Shape.Empty", "Circle => 1"),
            "E0320",
            ["match does not cover every variant of Shape", "missing variants: Rect, Empty", "`Rect { width, height }"],
        ),
        (
            matching("Shape = Shape.Empty", "Circle { radius: 1.0 } => 1", "Rect => 2", "Empty => 3"),
            "E0320",
            ["missing variant: Circle"],
        ),
        (
            matching("Shape = Shape.Empty", "Circle if 1 > 2 => 1", "Rect => 2", "Empty => 3"),
            "E0320",
            ["missing variant: Circle"],
        ),
        (
            matching("Option[Shape] = None", "Circle => 1", "Rect => 2"),
            "E0320",
            ["missing members: None, Shape.Empty"],
        ),
        (
            matching("Union[Shape, int32] = 3", "Circle => 1", "n: int32 => 2"),
            "E0320",
            ["missing members: Shape.Rect, Shape.Empty"],
        ),
        (
            matching("Shape = Shape.Empty", "Circle => 1", "Circle { radius } => 2", "_ => 3"),
            "E0321",
            ["earlier arms cover every variant it selects"],
        ),
        (
            matching("Shape = Shape.Empty", "Circle => 1", "Rect => 2", "Empty => 3", "_ => 4"),
            "E0321",
            ["earlier arms cover every variant it selects"],
        ),
        (
            matching("Shape = Shape.Empty", "Circel => 1", "Empty => 2"),
            "E0321",
            ["`Circel` is not a variant, so it names every value"],
        ),
        (
            matching("Shape = Shape.Empty", "Circle { radius } or Empty => 1", "_ => 4"),
            "E0376",
            ["must define the same bindings"],
        ),
        (matching("Shape = Shape.Empty", "Shape.Square => 1", "_ => 2"), "E0362", ["no variant 'Square'"]),
        (matching("Shape = Shape.Empty", "Square { a } => 1", "_ => 2"), "E0362", ["no variant 'Square'"]),
        (matching("Shape = Shape.Empty", "Other.Circle => 1", "_ => 2"), "E0300", ["and the subject is Shape"]),
        (matching("int32 = 3", "Shape.Empty => 1", "_ => 2"), "E0300", ["and the subject is int32"]),
        (matching("Shape = Shape.Empty", "Circle { r } => 1", "_ => 2"), "E0308", ["Unknown variant field 'r'"]),
        (
            matching("Shape = Shape.Empty", "Circle { radius: 'x' } => 1", "_ => 2"),
            "E0300",
            ["Match pattern type does not match subject"],
        ),
    ],
)
def test_matches(source: str, code: str, texts: list[str]) -> None:
    assert_error(source, code, *texts)


@pytest.mark.parametrize(
    ("source", "code", "texts"),
    [
        ("enum A:\n    X\n    X\n", "E0360", ["Variant 'A.X' already declared"]),
        ("enum A:\n    X { a: int32, a: int32 }\n", "E0360", ["Duplicate variant field 'a'"]),
        ("enum A:\n    X\nenum A:\n    Y\n", "E0360", ["Enum 'A' already declared"]),
        ("record A:\n    x: int32\nenum A:\n    X\n", "E0360", ["Enum 'A' already declared"]),
        ("class K:\n    pub a: int32 = 0\nenum A:\n    X { k: K }\n", "E0381", ["Variant field cannot store 'K'"]),
        ("enum A:\n    X { k: Foo }\n", "E0361", ["Unknown type 'Foo'"]),
        ("enum A:\n    X { k: int32 = 'a' }\n", "E0303", ["Variant field 'k' is declared as int32"]),
        ("enum A:\n    X\nenum B:\n    Y { a: A.X }\n", "E0300", ["'A.X' is a variant, not a type"]),
        ("enum A:\n    X { k: A = A.Y {} }\n    Y { a: A }\n", "E0302", ["Missing required field 'a'"]),
        ("enum A:\n    X { k: A = A.Y { a: 'x' } }\n    Y { a: A }\n", "E0303", ["field 'a' is declared as A"]),
        ("enum A:\n    X { k: A = A.Y { a: A.Z, c: 1 } }\n    Y { a: A }\n    Z\n", "E0308", ["Unknown field 'c'"]),
        (
            "record R:\n    n: int32 = R { n: 1, v: 5 }.v\n    v = 4\n",
            "E0373",
            ["The type of field 'v' of 'R' is not known yet"],
        ),
        ("enum A[T]:\n    X { k: A[list[T]] }\n    Y\n", "E0379", ["The type of field 'k' of 'A.X' has no end"]),
        ("fn main() -> None:\n    enum A:\n        X\n", "E0371", ["Enum declarations require module scope"]),
        ("enum T:\n    Leaf\n    N { k: T = T.N {} }\n", "E0379", ["The default of field 'k' of 'T.N' needs itself"]),
        ("enum T:\n    Leaf\n    N { k: list[T] = [T.N {}] }\n", "E0379", ["needs itself"]),
        (
            "enum T:\n    Leaf\n    N { k: U = U.M {} }\nenum U:\n    M { j: Option[R] = R {} }\n"
            "record R:\n    t: Option[T] = T.N {}\n",
            "E0379",
            ["The default of field 'k' of 'T.N' needs itself"],
        ),
        (
            "fn count(r: R) -> int32:\n    return 1\nrecord R:\n    k: int32 = count(R {})\n",
            "E0379",
            ["The default of field 'k' of 'R' needs itself"],
        ),
        (
            "record R:\n    a: S\nrecord S:\n    b: R\nenum A:\n    X { r: R }\n    Y\n",
            "E0379",
            ["Recursive record field involving 'R'"],
        ),
    ],
)
def test_declarations(source: str, code: str, texts: list[str]) -> None:
    assert_error(source, code, *texts)


def test_a_bound_holds_for_a_variant_without_fields() -> None:
    source = (
        "protocol Priced:\n    fn price(self) -> int32:\n        ...\n"
        "enum Offer[T: Priced]:\n    One { count: int32 }\n    Nothing\n"
        "let offer = Offer[int32].Nothing\n"
    )
    assert_error(source, "E0304", "Type 'int32' does not conform to protocol 'Priced'")


@pytest.mark.parametrize(
    "source",
    [
        # Records and enums may contain each other: the enum is the indirection.
        "record R:\n    a: A\nenum A:\n    X { r: R }\n    Y\n",
        "enum A[T]:\n    X { b: B[T] }\n    N\nenum B[T]:\n    Y { a: A[T] }\n    M\n",
        # A variant is a pattern only for the enum of its subject: elsewhere the name is free.
        "enum A:\n    X\nfn f(X: int32) -> int32:\n    return match X:\n        X if X > 1 => X\n        _ => 0\n",
        matching("Shape = Shape.Empty", "Circle { radius: a } or Rect { width: a } => a", "Empty => 4.0"),
        matching("Shape = Shape.Empty", "Circle or Rect => 1", "Empty => 2"),
        matching("Option[Shape] = None", "None => 0", "Circle => 1", "Rect => 2", "Empty => 3"),
    ],
)
def test_accepted(source: str) -> None:
    analyze(source)


SHARED_NAME = "enum S:\n    Rect { w: int32 }\n    Dot\n%s\nfn f(v: Union[S, %s]) -> int32:\n    return match v:\n%s        _ => 0\n"


@pytest.mark.parametrize(
    ("declaration", "member", "arm", "texts"),
    [
        (
            "record Rect:\n    w: int32",
            "Rect",
            "Rect { w } => w",
            ["S.Rect and Rect", "`S.Rect { w }` for the variant, or `Rect { w }: Rect`"],
        ),
        ("class Rect:\n    pub w: int32 = 0", "Rect", "Rect { w } => w", ["or `Rect { w }: Rect`"]),
        ("record Rect[T]:\n    w: T", "Rect[string]", "Rect { w: 1 } => 1", ["or `Rect { w }: Rect[string]`"]),
        ("record Rect:\n    w: int32", "Rect", "Rect { ..._ } => 1", ["`S.Rect { ..._ }`"]),
        ("record Dot:\n    w: int32", "Dot", "Dot { w } => w", ["Write `Dot { w }: Dot`"]),
    ],
)
def test_a_variant_and_a_member_with_one_name(declaration: str, member: str, arm: str, texts: list[str]) -> None:
    source = SHARED_NAME % (declaration, member, f"        {arm}\n")
    assert_error(source, "E0324", "could match more than one member of", *texts)


def test_a_field_and_a_variant_with_one_name() -> None:
    source = "enum E:\n    W { n: E }\n    n\nfn f(e: E) -> int32:\n    return match e:\n        W { n } => 1\n        _ => 0\n"
    texts = ["'n' names the field and a variant of E", "Write `n: other` to bind the field, or `n: E.n`"]
    assert_error(source, "E0324", *texts)


@pytest.mark.parametrize(
    ("subject", "arms", "code", "text"),
    [
        ("Q", ["Alpha => 1", "Bta => 2", "_ => 3"], "E0321", "`Bta` is not a variant"),
        ("Q", ["Alpha or Bta => 1", "_ => 3"], "E0376", "`Bta` is not a variant"),
        ("W[Q]", ["V { v: Bta } => 1", "V { v: Beta } => 2", "N => 3"], "E0321", "`Bta` is not a variant"),
        ("W[Q]", ["V { v: Alpha or beta } => 1", "_ => 2"], "E0376", "`beta` is not a variant"),
        ("tuple[Q, Q]", ["(Q.Alpha, _) => 0", "(Bta, _) => 1", "_ => 2"], "E0321", "`Bta` is not a variant"),
        ("Union[Q, int32]", ["Bta => 1", "_ => 2"], "E0321", "`Bta` is not a variant"),
    ],
)
def test_a_misspelled_variant(subject: str, arms: list[str], code: str, text: str) -> None:
    source = (
        "enum Q:\n    Alpha\n    Beta { n: int32 }\nenum W[T]:\n    N\n    V { v: T }\n"
        f"fn f(q: {subject}) -> int32:\n    return match q:\n" + "".join(f"        {arm}\n" for arm in arms)
    )
    assert_error(source, code, text, "did you mean `Beta`?")


def test_a_name_unlike_a_variant_gets_no_spelling_help() -> None:
    source = matching("Shape = Shape.Empty", "other => 1", "_ => 2")
    assert_error(source, "E0321", "Remove the arm")


@pytest.mark.parametrize(
    ("value", "texts"),
    [
        ("Tree.Leaf", ["`let empty: Tree[int32] = Tree.Leaf`"]),
        ("[Way.Down { next: Way.Up }]", ["type of 's' from a variant", "`let empty: Way[int32] = Way.Up`"]),
        ("Way.Down { next: [] }", ["`let empty: list[int32] = []`"]),
        ("Either.Left { value: 'x' }", ["write `Either[string, int32].Left` in place of `Either.Left`"]),
    ],
)
def test_the_help_for_an_open_type_is_valid_code(value: str, texts: list[str]) -> None:
    source = "enum Way[T]:\n    Up\n    Down { next: T }\nenum Either[A, B]:\n    Left { value: A }\n    Right { value: B }\n"
    assert_error(source + in_main(f"let s = {value}"), "E0373", *texts)


@pytest.mark.parametrize("name", ["First", "Second", "Third"])
def test_a_problem_is_found_from_every_enum_of_a_cycle(name: str) -> None:
    # Only the last field of the last enum has the problem, and every enum is reached on several paths.
    source = (
        "enum First:\n    A\n    B { a: Second, b: Third, c: First }\n"
        "enum Second:\n    C\n    D { a: First, b: Third }\n"
        "enum Third:\n    E\n    F { a: First, b: Second, c: PROBLEM }\n"
    )
    leaf = {"First": "A", "Second": "C", "Third": "E"}[name]
    main = f"fn main() -> None:\n    let v = {name}.{leaf}\n    print("
    assert_error(source.replace("PROBLEM", "Task[int32]") + main + "v)\n", "E0307", "Task[int32] values have no text")
    assert_error(source.replace("PROBLEM", "Task[int32]") + main + "v == v)\n", "E0300", "Task values have no ==")
    text = "Set element type 'list[int32]' is not hashable"
    assert_error(source.replace("PROBLEM", "list[int32]") + main + "{v})\n", "E0305", text)


@pytest.mark.parametrize("source", ["W[P, P].N", "W[n].N", "W[P].Z"])
def test_type_arguments_before_a_variant(source: str) -> None:
    declarations = "enum P:\n    A\nenum W[T]:\n    N\n    V { v: T }\nfn main() -> None:\n    let n = 1\n"
    code = "E0362" if source.endswith("Z") else "E0372"
    assert_error(f"{declarations}    print({source})\n", code)
