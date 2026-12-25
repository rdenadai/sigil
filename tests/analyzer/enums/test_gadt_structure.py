"""Result types with type parameters inside other types, for docs/examples/03-advanced/15h-gadts.sl."""

from pathlib import Path

import pytest

from tests.analyzer.enums.test_gadts import assert_errors, errors_of
from tests.analyzer.purity.programs import errors

ENUMS = """enum E[T]:
    N { value: int64 } -> E[int64]
    B -> E[bool]
    L { items: list[T] } -> E[list[T]]
    S { items: set[T] } -> E[set[T]]
    M { table: map[string, T] } -> E[map[string, T]]
    O { v: T }
enum P[A, B]:
    Same -> P[A, A]
    Turn { a: A, b: B } -> P[B, A]
    Deep { a: A } -> P[A, list[A]]
"""


def body(signature: str, subject: str, *arms: str) -> str:
    return f"{ENUMS}fn f{signature}:\n    return match {subject}:\n" + "".join(f"        {arm}\n" for arm in arms)


@pytest.mark.parametrize(
    ("signature", "subject", "arms"),
    [
        ("(a: E[list[int32]]) -> list[int32]", "a", ("L { items } => items", "O { v } => v")),
        ("[T](a: E[T], y: T) -> T", "a", ("L { items: [x, ..._] } => [x, ...y]", "S { items } => items", "_ => y")),
        ("[T](a: P[T, T]) -> T", "a", ("Same => f(a)", "Turn { a, b } => true ? a : b")),
        ("(a: P[int32, string]) -> int32", "a", ("Turn { b } => b",)),
        ("[T, U](p: P[T, U], x: T, y: U) -> U", "p", ("Same => x", "Turn { a } => a", "Deep { a } => [a, x]")),
        # An equality that a later part of the pattern gives holds in the earlier ones too.
        ("[T](e: E[T], x: T) -> bool", "(x, e)", ("([], L) => true", "(true, B) => true", "_ => false")),
        ("[T](a: E[list[T]], y: T) -> T", "a", ("L { items: [x, ..._] } => x", "O { v: [x, ..._] } => x", "_ => y")),
    ],
)
def test_a_match_knows_the_parts_of_a_type(signature: str, subject: str, arms: tuple[str, ...]) -> None:
    assert errors_of(body(signature, subject, *arms)) == []


@pytest.mark.parametrize(
    ("signature", "subject", "arms", "code", "text"),
    [
        (
            "[T](a: P[T, list[T]]) -> int32",
            "a",
            ("Same => 1", "_ => 2"),
            "E0321",
            "Same builds P[A, A], so it never matches a value of P[T, list[T]]",
        ),
        (
            "[T](a: E[T], b: E[T]) -> int32",
            "(a, b)",
            ("(L, S) => 1", "_ => 2"),
            "E0321",
            "S builds E[set[T]], so it never matches a value of E[list[T.element]]",
        ),
        ("(a: P[int32, list[int32]]) -> int32", "a", ("Turn => 1",), "E0320", "missing variant: Deep"),
        (
            "[T](e: E[T], y: T) -> T",
            "e",
            ("L { items } => [1]", "_ => y"),
            "E0300",
            "This arm gives list[int32], and the match has the type list[T.element] here",
        ),
        (
            "[T, U](p: P[T, U], x: T, y: U) -> U",
            "p",
            ("Turn { b } => b", "_ => y"),
            "E0300",
            "Cannot return Union[T, U] from function returning U",
        ),
    ],
)
def test_a_match_that_asks_too_much(signature: str, subject: str, arms: tuple[str, ...], code: str, text: str) -> None:
    assert_errors(body(signature, subject, *arms), (code, text))


@pytest.mark.parametrize(
    "statement",
    [
        "let a: E[list[int64]] = E.L { items: [1] }",
        "let a: E[list[string]] = E.L { items: [] }",
        "let a: P[string, int32] = P.Turn { a: 1, b: 'x' }",
        "let a = P[string, int32].Turn { a: 1, b: 'x' }",
        "let a: P[int64, int64] = P.Same",
    ],
)
def test_the_type_that_is_expected_decides_the_parameters(statement: str) -> None:
    assert errors_of(f"{ENUMS}{statement}\n") == []


@pytest.mark.parametrize(
    ("statement", "code", "text"),
    [
        ("let a: E[int32] = E.L { items: [1] }", "E0300", "E.L builds E[list[T]], expected E[int32]"),
        ("let a: P[int64, int32] = P.Same", "E0300", "P.Same builds P[A, A], expected P[int64, int32]"),
        ("let a: E[list[string]] = E.L { items: [1] }", "E0303", "Cannot assign list[int32] to list[string]"),
        ("let a = P.Same", "E0373", "Cannot infer the type of 'a' from a variant"),
    ],
)
def test_a_variant_that_does_not_build_the_expected_type(statement: str, code: str, text: str) -> None:
    assert_errors(f"{ENUMS}{statement}\n", (code, text))


@pytest.mark.parametrize(
    ("lines", "text"),
    [
        (
            ("let x = match e:", "    L { items } => items", "    _ => []", "return 1"),
            "The type of the match would be list[T.element], and only the arm knows T.element",
        ),
        (
            ("let best = None", "match e:", "    L { items } => best := items", "    _ => print(1)", "return 1"),
            "The type of 'best' would be Option[list[T.element]], and only the arm knows T.element",
        ),
    ],
)
def test_a_part_does_not_leave_its_arm(lines: tuple[str, ...], text: str) -> None:
    source = "".join(f"    {line}\n" for line in lines)
    assert_errors(f"{ENUMS}fn f[T](e: E[T]) -> int32:\n{source}", ("E0373", text))


@pytest.mark.parametrize(("parameters", "kind", "accepted"), [("", "list[int32]", True), ("[T]", "T", False)])
def test_only_the_arm_of_a_match_selects_a_variant_with_an_equality(parameters: str, kind: str, accepted: bool) -> None:
    source = (
        f"{ENUMS}fn may[T](e: E[T]) -> Result[int32, E[T]]:\n    return Err(e)\n"
        f"fn f{parameters}(e: E[{kind}]) -> Result[int32, E[{kind}]]:\n"
        "    try:\n        return Ok(try may(e))\n    catch L { items }:\n        return Ok(1)\n    return Ok(2)\n"
    )
    if accepted:
        assert errors_of(source) == []
    else:
        assert_errors(source, ("E0435", "only the arm of a match can select it in E[T]"))


CALLS = """fn same[X](value: X) -> X:
    return value
fn both[X](value: X, other: X) -> bool:
    return true
"""


@pytest.mark.parametrize(
    "statement",
    [
        "let y: T = again ? x : {}",
        "let y: list[T] = [x, {}]",
        "let y: map[string, T] = {{'k': {}}}",
        "let y: tuple[bool, T] = (true, {})",
        "let y: Option[T] = {}",
        "let y: T = same({})",
        "let y = same[T]({})",
        "let y = both(x, {})",
        "let y: E[T] = E.O {{ v: {} }}",
    ],
)
def test_the_expected_type_reaches_a_match_in_a_value(statement: str) -> None:
    match = "match e:\n        N {{ value }} => {}\n        L {{ items: [z, ..._] }} => [z]\n        _ => x\n    "
    head = f"{ENUMS}{CALLS}fn f[T](e: E[T], x: T, again: bool) -> None:\n    "
    assert errors_of(f"{head}{statement.format(match.format('value'))}\n") == []
    wrong = errors_of(f"{head}{statement.format(match.format('true'))}\n")
    assert wrong[0][0] == "E0300"
    assert "This arm gives bool, and the match has the type " in wrong[0][1]
    assert "int64" in wrong[0][1]


def test_an_error_in_an_arm_names_its_equalities() -> None:
    source = body("[T](e: E[T], x: T) -> T", "e", "N { value } => 'a'", "L => x + 1", "_ => x")
    found = errors_of(source)
    assert [code for code, _ in found] == ["E0300", "E0300"], found
    assert "In this arm T is int64" in found[0][1]
    assert "In this arm T is list[T.element]" in found[1][1]


def test_a_call_with_a_type_that_grows_has_an_end() -> None:
    enum = "enum D[T]:\n    End { v: T }\n    Pop { inner: D[T] } -> D[list[T]]\n"
    depth = "fn depth[T](d: D[T]) -> int64:\n    return match d:\n        End => 0\n        Pop { inner } => 1 + depth(inner)\n"
    assert errors_of(f"{enum}{depth}print(depth(D.Pop {{ inner: D.End {{ v: 1 }} }}))\n") == []
    grows = (
        "fn grow[T](d: D[T]) -> int64:\n    return match d:\n        End => grow(D.Pop { inner: d })\n        _ => 0\n"
    )
    assert_errors(f"{enum}{grows}print(grow(D.End {{ v: 1 }}))\n", ("E0379", "recursively expands type arguments"))
    push = "enum D[T]:\n    End { v: T }\n    Push { inner: D[list[T]] }\n    Pop { inner: D[T] } -> D[list[T]]\n"
    assert_errors(push, ("E0379", "The type of field 'inner' of 'D.Push' has no end"))


@pytest.mark.parametrize(
    ("kind", "code", "text"),
    [
        ("int64", None, ""),
        ("list[string]", "E0305", "'list[string]' is not hashable"),
        ("bool", "E0305", "is not hashable"),
    ],
)
def test_a_set_looks_only_at_the_variants_of_the_type_argument(
    tmp_path: Path, kind: str, code: str | None, text: str
) -> None:
    source = (
        "import std.concurrent.worker as worker\n"
        "enum Expr[T]:\n    Num { value: int64 } -> Expr[int64]\n    Names { names: list[string] } -> Expr[list[string]]\n"
        f"    Wait {{ of: worker.Worker[int64] }} -> Expr[bool]\nlet seen: set[Expr[{kind}]] = {{}}\n"
    )
    found = errors(tmp_path, source)
    assert [item[0] for item in found] == ([code] if code else []), found
    assert all(text in item[2] for item in found)


@pytest.mark.parametrize(("kind", "accepted"), [("int64", True), ("list[string]", True), ("bool", False)])
def test_a_worker_takes_an_enum_by_the_variants_of_its_type_argument(tmp_path: Path, kind: str, accepted: bool) -> None:
    source = (
        "import std.concurrent.worker as worker\n"
        "enum Expr[T]:\n    Num { value: int64 } -> Expr[int64]\n    Names { names: list[string] } -> Expr[list[string]]\n"
        "    Wait { of: worker.Worker[int64] } -> Expr[bool]\n"
        f"fn work(e: Expr[{kind}]) -> int64:\n    return 1\n"
        f"fn send(e: Expr[{kind}]) -> None:\n    let _ = worker.spawn(work, e)\n"
    )
    found = errors(tmp_path, source)
    assert [item[0] for item in found] == ([] if accepted else ["E0329"]), found
    assert all("it holds 'Worker[int64]'" in item[2] for item in found)


def test_a_pure_function_follows_only_the_parts_that_exist(tmp_path: Path) -> None:
    source = (
        "enum E[T]:\n    N { value: int64 } -> E[int64]\n    M { keys: list[T], v: T } -> E[map[T, int64]]\n"
        "    L { items: list[E[T]] } -> E[list[T]]\n"
        "pure fn build[T](e: E[T]) -> T:\n    return match e:\n        N { value } => value\n"
        "        M { keys, v } => {v: 1}\n        L { items } => all_of(items)\n"
        "pure fn all_of[T](items: list[E[T]]) -> list[T]:\n    let built: list[T] = []\n"
        "    for item in items:\n        built.append(build(item))\n    return built\n"
    )
    calls = (
        "print(build(E.L { items: [E.N { value: 1 }] }))\nprint(build(E.L { items: [E.M { keys: ['a'], v: 'b' }] }))\n"
    )
    assert errors(tmp_path, source + calls) == []


@pytest.mark.parametrize(
    ("variant", "part", "types"),
    [
        ("D", "x.get(0)", ("list[{}]", "[{}]")),
        ("DD", "x.get(0).get(0)", ("list[list[{}]]", "[[{}]]")),
    ],
)
def test_a_pure_function_sees_the_methods_of_a_part(
    tmp_path: Path, variant: str, part: str, types: tuple[str, str]
) -> None:
    source = (
        "class Noisy:\n    fn new(self):\n        print('new')\n"
        "    fn to_string(self) -> string:\n        print('noise')\n        return 'x'\n"
        "enum E[T]:\n    D { n: int32 } -> E[list[T]]\n    DD { n: int32 } -> E[list[list[T]]]\n    O\n"
        f"pure fn show[T](e: E[T], x: T) -> string:\n    return match e:\n        {variant} => `{{{part}}}`\n"
        "        _ => ''\n"
    )

    def call(kind: str, value: str) -> str:
        return f"let e: E[{types[0].format(kind)}] = E.O\nprint(show(e, {types[1].format(value)}))\n"

    assert errors(tmp_path, source + call("int32", "1")) == []
    found = errors(tmp_path, source + call("Noisy", "Noisy()"))
    assert [item[0] for item in found] == ["E0393"], found
    assert "to_string' is not" in found[0][2]


@pytest.mark.parametrize(("kind", "accepted"), [("int64", True), ("string", True), ("bool", False)])
def test_a_copy_and_an_order_look_only_at_the_variants_of_the_type_argument(
    tmp_path: Path, kind: str, accepted: bool
) -> None:
    source = (
        "import std.concurrent.worker as worker\n"
        "enum Expr[T]:\n    Num { value: T }\n    Wait { of: worker.Worker[int64] } -> Expr[bool]\n"
        f"fn copy(e: Expr[{kind}]) -> Expr[{kind}]:\n    return e.clone()\n"
    )
    assert [item[0] for item in errors(tmp_path, source)] == ([] if accepted else ["E0305"])


@pytest.mark.parametrize(("kind", "accepted"), [("int64", True), ("list[int64]", False)])
def test_the_derived_order_of_an_enum_with_result_types(tmp_path: Path, kind: str, accepted: bool) -> None:
    source = (
        "@derive(Comparable)\nenum Expr[T]:\n    Num { value: int64 } -> Expr[int64]\n    Some { value: T }\n"
        f"    Two {{ one: T, two: T }} -> Expr[tuple[T, T]]\nfn low(a: Expr[{kind}]) -> bool:\n    return a < a\n"
    )
    assert [item[0] for item in errors(tmp_path, source)] == ([] if accepted else ["E0300"])
