"""Type patterns, coverage, and type tests on unions, for docs/examples/03-advanced/15f-union-patterns.sl."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import BOOL, INT32, INT64, STRING, UnionType
from src.lexer import Lexer
from src.parser import ASTType, Parser
from conftest import find_all, find_first

SHAPES = """record Point:
    x: int32
    y: int32

record Box[T]:
    value: T

class Sensor:
    pub id: int32

    fn new(id: int32):
        self.id = id

"""


def analyze(source: str):
    ast = Parser(Lexer("union.sl", dedent(source).splitlines()).tokenize()).parse()
    return ast, SemanticAnalyzer(ast).analyze()


def errors(source: str) -> list:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    return list(error.value.exceptions)


def assert_error(source: str, code: str, text: str) -> None:
    found = [(item.code, f"{item} {item.note} {item.help}") for item in errors(source)]
    assert any(item_code == code and text in detail for item_code, detail in found), found


def test_type_patterns_cover_every_member_without_final_wildcard() -> None:
    ast, result = analyze(
        SHAPES
        + """fn describe(value: Union[int32, string, Point, Sensor]) -> string:
    return match value:
        0 => 'zero'
        n: int32 if n < 0 => `negative {n}`
        n: int32 => `int {n}`
        s: string => s
        Point { x, y } => `point {x},{y}`
        Sensor { id } => `sensor {id}`
"""
    )
    patterns = find_all(ast, ASTType.TYPE_PATTERN)
    assert [pattern.metadata["union_select"] for pattern in patterns] == [INT32, INT32, STRING]
    points = find_all(ast, ASTType.STRUCT_PATTERN)
    assert [str(pattern.metadata["union_select"]) for pattern in points] == ["Point", "Sensor"]
    assert find_first(ast, ASTType.MATCH_EXPRESSION).metadata["covers_all_members"]


def test_union_type_pattern_binds_a_narrower_union() -> None:
    ast, result = analyze(
        """fn kind(value: Union[int32, int64, string]) -> string:
    return match value:
        n: Union[int32, int64] => 'number'
        _: string => 'text'
"""
    )
    binding = find_first(ast, ASTType.TYPE_PATTERN).children[0]
    assert result["node_types"][id(binding)] == UnionType((INT32, INT64))


def test_option_subject_covers_absence_and_members() -> None:
    analyze(
        """fn kind(maybe: Option[Union[int64, string]]) -> string:
    return match maybe:
        None => 'none'
        _: int64 => 'number'
        _: string => 'text'
"""
    )
    analyze(
        """fn kind(maybe: Option[int32]) -> int32:
    return match maybe:
        None => 0
        n: int32 => n
"""
    )


def test_literals_and_ranges_select_their_member() -> None:
    analyze(
        """fn kind(value: Union[int64, string]) -> string:
    return match value:
        0 => 'zero'
        1..=9 => 'digit'
        '' => 'empty'
        _: int64 => 'number'
        s: string => s
"""
    )


def test_guards_and_literals_do_not_cover() -> None:
    assert_error(
        """fn kind(value: Union[bool, string]) -> string:
    return match value:
        true => 'yes'
        false => 'no'
        s: string if len(s) > 0 => s
""",
        "E0320",
        "missing members: bool, string",
    )


def test_missing_member_lists_every_member() -> None:
    found = errors(
        SHAPES
        + """fn kind(value: Union[int32, string, Point]) -> string:
    return match value:
        n: int32 => 'number'
"""
    )
    assert [item.code for item in found] == ["E0320"]
    assert found[0].note == "missing members: Point, string"
    assert "or a final `_` arm" in found[0].help


def test_missing_absence_is_reported() -> None:
    assert_error(
        """fn kind(maybe: Option[int32]) -> int32:
    return match maybe:
        n: int32 => n
""",
        "E0320",
        "missing member: None",
    )


@pytest.mark.parametrize(
    "arms",
    [
        "        n: int32 => 'a'\n        s: string => s\n        _ => 'x'\n",
        "        _: int32 => 'a'\n        n: int32 => 'b'\n        _: string => 'c'\n",
        "        v => 'a'\n        _: string => 'b'\n",
    ],
)
def test_arm_after_coverage_is_unreachable(arms: str) -> None:
    assert_error(
        "fn kind(value: Union[int32, string]) -> string:\n    return match value:\n" + arms,
        "E0321",
        "can never match",
    )


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ("fn f(v: Union[int32, string]) -> bool:\n    return v is int64\n", "int64 is not a member"),
        (
            "fn f(v: Union[int32, string]) -> int32:\n    return match v:\n        n: int64 => 1\n        _ => 2\n",
            "int64 is not a member",
        ),
        ("fn f(v: Union[int32, string]) -> bool:\n    return v is Union[int32, bool]\n", "is not a member"),
        ("fn f(v: Union[int32, string]) -> bool:\n    return v is any[int32]\n", "is not a member"),
        ("fn f(v: Union[int32, string]) -> int32:\n    return match v:\n        1.5 => 1\n        _ => 2\n", "float"),
    ],
)
def test_type_outside_the_member_set(source: str, text: str) -> None:
    assert_error(source, "E0322", text)


def test_subclass_of_a_member_is_not_a_member() -> None:
    assert_error(
        """class Base:
    x: int32 = 0

class Derived(Base):
    y: int32 = 0

fn f(v: Union[Base, string]) -> bool:
    return v is Derived
""",
        "E0322",
        "Derived is not a member",
    )


@pytest.mark.parametrize(
    "source",
    [
        "fn f(v: int32) -> bool:\n    return v is int32\n",
        "fn f[T](v: T) -> bool:\n    return v is int32\n",
        "fn f(v: int32) -> int32:\n    return match v:\n        n: int32 => n\n        _ => 0\n",
        "fn f() -> bool:\n    let j = any(1, 2)\n    return j is int32\n",
    ],
)
def test_type_test_requires_a_union_or_option(source: str) -> None:
    assert_error(source, "E0323", "requires a union or Option subject")


def test_ambiguous_shapes_need_an_annotation() -> None:
    assert_error(
        SHAPES
        + """fn f(v: Union[Box[int32], Box[string]]) -> int32:
    return match v:
        Box { value } => 1
        _ => 2
""",
        "E0324",
        "could match more than one member",
    )
    analyze(
        SHAPES
        + """fn f(v: Union[Box[int32], Box[string]]) -> int32:
    return match v:
        Box { value }: Box[int32] => value
        Box { value }: Box[string] => 0
"""
    )


@pytest.mark.parametrize(
    "declaration",
    [
        "fn f(v: Union[Base, Derived]) -> None:\n    return\n",
        "fn f() -> None:\n    let v: Union[string, Derived, Base] = 'a'\n",
        "fn f(flag: bool) -> None:\n    let v = flag ? Derived() : Base()\n    let items = ['a', Derived(), Base()]\n",
        "fn f(v: Union[Holder[int32], Special[int32]]) -> None:\n    return\n",
    ],
)
def test_union_with_related_class_members_is_rejected(declaration: str) -> None:
    found = errors(
        """class Base:
    x: int32 = 0

class Derived(Base):
    y: int32 = 0

class Holder[T]:
    value: T

    fn new(value: T):
        self.value = value

class Special[T](Holder[T]):
    fn new(value: T):
        super(value)

"""
        + declaration
    )
    related = [item for item in found if item.code == "E0325"]
    assert related, [(item.code, str(item)) for item in found]
    assert "related by inheritance" in str(related[0])


def test_unrelated_generic_instantiations_are_accepted() -> None:
    analyze(
        """class Holder[T]:
    value: T

    fn new(value: T):
        self.value = value

fn f(v: Union[Holder[int32], Holder[string]]) -> bool:
    return v is Holder[int32]
"""
    )


@pytest.mark.parametrize(
    "test",
    ["v is None", "v is not None"],
)
def test_none_test_on_union_points_at_the_option_member(test: str) -> None:
    found = errors(f"fn f(v: Union[Option[int32], string]) -> bool:\n    return {test}\n")
    assert [item.code for item in found] == ["E0322"]
    assert "None is not a member" in str(found[0])
    assert "o: Option[int32] => ..." in found[0].help


def test_none_pattern_on_union_is_rejected() -> None:
    assert_error(
        "fn f(v: Union[int32, string]) -> int32:\n    return match v:\n        None => 1\n        _ => 2\n",
        "E0322",
        "None is not a member",
    )


def test_none_test_on_option_keeps_its_meaning() -> None:
    analyze("fn f(o: Option[int32]) -> bool:\n    return o is None or o is not None\n")


def test_is_with_type_names_and_type_keywords() -> None:
    ast, result = analyze(
        SHAPES
        + """fn f(v: Union[Point, Sensor, string]) -> None:
    let point = v is Point
    let not_sensor = v is not Sensor
    let text = v is string
"""
    )
    tests = find_all(ast, ASTType.TYPE_TEST)
    assert len(tests) == 3
    assert all(result["node_types"][id(test)] == BOOL for test in tests)


def test_type_test_on_option_members() -> None:
    analyze(
        "fn f(o: Option[Union[int64, string]]) -> None:\n"
        "    let number = o is int64\n"
        "    let present = o is Union[int64, string]\n"
    )


def test_generic_union_with_type_parameter_member() -> None:
    analyze(
        """fn show[T](value: Union[T, string]) -> int32:
    return match value:
        t: T => 1
        s: string => 2
"""
    )


def test_type_pattern_heads_check_their_member() -> None:
    analyze(
        """fn f(value: Union[tuple[int32, string], list[int32]]) -> int32:
    return match value:
        (n, s) => n
        [first, ...rest] => first
        _ => 0
"""
    )
    assert_error(
        SHAPES + "fn f(value: Union[int32, string]) -> int32:\n    return match value:\n"
        "        Point { x } => x\n        _ => 0\n",
        "E0322",
        "matches no member",
    )


@pytest.mark.parametrize(
    ("body", "help_text"),
    [
        ("    return v\n", "Take the int32 member out with `match` or an `is int32` test"),
        ("    let n: int32 = v\n    return n\n", "Take the int32 member out"),
        ("    let n: int32 = 0\n    n := v\n    return n\n", "Take the int32 member out"),
        ("    let n: bool = v\n    return 0\n", "Provide a value of type bool"),
    ],
)
def test_union_used_as_a_member_suggests_match_or_is(body: str, help_text: str) -> None:
    assert_error("fn f(v: Union[int32, string]) -> int32:\n" + body, "E0300", help_text)


@pytest.mark.parametrize(
    ("header", "value", "member"),
    [
        ("", "lambda x: int32 -> int32 => x", "<lambda>"),
        ("", "any(1, 2)", "any[int32, int32]"),
        ("", "1..3", "range[int32]"),
        ("async fn run() -> int32:\n    return 1\n", "run()", "Task[int32]"),
        ("fn run() -> Iterator[int32]:\n    yield 1\n", "run()", "Iterator[int32]"),
        ("fn run() -> Result[int32, string]:\n    return Ok(1)\n", "run()", "Result[int32, string]"),
    ],
)
def test_a_literal_cannot_infer_a_union_member_without_a_payload(header: str, value: str, member: str) -> None:
    assert_error(f"{header}fn main() -> None:\n    let mixed = ['a', {value}]\n", "E0300", f"a member of type {member}")


@pytest.mark.parametrize(
    ("header", "value", "element"),
    [
        ("", "lambda x: int32 -> int32 => x", "Callable[int32, int32]"),
        ("", "any(1, 2)", "any[int32]"),
        ("async fn run() -> int32:\n    return 1\n", "run()", "Task[int32]"),
        ("fn run() -> Iterator[int32]:\n    yield 1\n", "run()", "Iterator[int32]"),
        ("fn run() -> Result[int32, string]:\n    return Ok(1)\n", "run()", "Result[int32, string]"),
    ],
)
def test_a_literal_with_none_takes_its_declared_option_element(header: str, value: str, element: str) -> None:
    analyze(
        f"{header}fn main() -> None:\n"
        f"    let listed: list[Option[{element}]] = [None, {value}]\n"
        f"    let mapped: map[string, Option[{element}]] = {{'a': {value}, 'b': None}}\n"
    )
