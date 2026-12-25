"""Where a pure function is required, for docs/examples/04-expert/29-pure-functions.sl."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from src.analyzer.purity import frames, program
from src.analyzer.types import INT32, CollectionType, FunctionType, can_assign
from src.parser.schema import ASTNode, ASTType
from tests.analyzer.purity import programs


@pytest.fixture
def analyze_program(tmp_path: Path) -> Callable[..., dict[str, Any]]:
    return partial(programs.analyze, tmp_path)


@pytest.fixture
def purity_errors(tmp_path: Path) -> Callable[..., list[tuple[str | None, int | None, str]]]:
    return partial(programs.errors, tmp_path)


FUNCTIONS = """fn noisy(x: int32) -> int32:
    print(x)
    return x
fn quiet(x: int32) -> int32:
    return x
pure fn square(x: int32) -> int32:
    return x * x
fn ap(f: Callable[int32, int32] & {}) -> int32:
    return f(3)
fn plain(f: Callable[int32, int32]) -> int32:
    return f(3)
"""
NEEDS_TYPE = "E0393"


@pytest.mark.parametrize(
    "statement",
    [
        "print(ap(square))",
        "print(ap(quiet))",
        "print(ap(lambda x => x + 1))",
        "let f = quiet\n    print(ap(f))",
        "print(plain(square))",
        "let f: Callable[int32, int32] = square\n    print(ap(f))",
        "let table: list[Callable[int32, int32] & {}] = [square, quiet]\n    print(table.len())",
        "let table: list[Callable[int32, int32]] = [square, noisy]\n    print(table.len())",
        "let n = 2\n    print(ap(lambda x => x + n))",
    ],
)
def test_a_function_without_effects_is_accepted(purity_errors, statement: str) -> None:
    assert purity_errors(f"{FUNCTIONS}fn main() -> None:\n    {statement}\n") == []


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("print(ap(noisy))", "'noisy' is not pure: it prints"),
        ("print(ap(lambda x => noisy(x)))", "This function is not pure: it calls 'noisy', which prints"),
        ("let f = quiet\n    f := noisy\n    print(ap(f))", "'f' is not pure: it prints"),
        ("let f: Callable[int32, int32] & {} = noisy", "'noisy' is not pure: it prints"),
        ("let f: Option[Callable[int32, int32] & {}] = noisy", "'noisy' is not pure: it prints"),
        ("let f = true ? square : noisy\n    print(ap(f))", "'f' is not pure: it prints"),
        ("let t: list[Callable[int32, int32] & {}] = [square, noisy]", "'noisy' is not pure: it prints"),
        (
            "let seen = [1]\n    fn step(x: int32) -> int32:\n        seen.append(x)\n        return x\n    print(ap(step))",
            "'step' is not pure: it changes a value of the function around it",
        ),
    ],
)
def test_a_function_with_effects_is_rejected(purity_errors, statement: str, message: str) -> None:
    found = purity_errors(f"{FUNCTIONS}fn main() -> None:\n    {statement}\n")
    assert [(code, text) for code, _, text in found] == [(NEEDS_TYPE, message)]


@pytest.mark.parametrize(
    ("source", "line", "message"),
    [
        ("fn f(g: Callable[int32, int32]) -> int32:\n    return ap(g)", 13, "'g' is not pure: its type does not end with `& {}`"),
        ("fn f(g: Callable[int32, int32] & {} = noisy) -> int32:\n    return g(1)", 12, "'noisy' is not pure: it prints"),
        ("class H:\n    pub f: Callable[int32, int32] & {} = noisy", 13, "'noisy' is not pure: it prints"),
        ("fn f() -> (Callable[int32, int32] & {}):\n    return noisy", 13, "'noisy' is not pure: it prints"),
    ],
)  # fmt: skip
def test_every_place_that_stores_a_function_checks_it(purity_errors, source: str, line: int, message: str) -> None:
    assert purity_errors(f"{FUNCTIONS}{source}\n") == [(NEEDS_TYPE, line, message)]


def test_the_default_of_a_pure_parameter_is_checked_once_for_all_calls(purity_errors) -> None:
    source = f"""{FUNCTIONS}fn f(x: int32, g: Callable[int32, int32] & {{}} = quiet) -> int32:
    return g(x)
fn main() -> None:
    print(f(1) + f(2, square))
"""
    assert purity_errors(source) == []


def test_another_name_for_a_list_of_pure_functions_keeps_the_promise(purity_errors) -> None:
    source = f"""{FUNCTIONS}fn main() -> None:
    let promised: list[Callable[int32, int32] & {{}}] = [square]
    let other: list[Callable[int32, int32]] = promised
"""
    assert purity_errors(source) == [("E0300", 14, "Cannot assign list[callable & {}] to list[callable]")]


def test_an_override_of_a_pure_method_must_be_pure(purity_errors) -> None:
    source = """abstract class Shape:
    pure fn area(self) -> int32:
        pass
class Square(Shape):
    override fn area(self) -> int32:
        return 4
class Loud(Shape):
    override fn area(self) -> int32:
        print('area')
        return 5
pure fn twice(shape: Shape) -> int32:
    return shape.area() * 2
"""
    assert purity_errors(source) == [
        ("E0393", 8, "'Loud.area' overrides a pure method but is not pure: it prints"),
    ]


PROTOCOLS = """protocol Named:
    fn name(self) -> string
protocol PureNamed:
    pure fn name(self) -> string
class Dog:
    fn name(self) -> string:
        return 'dog'
class Shout:
    fn name(self) -> string:
        print('!')
        return 's'
class Box[T: Named]:
    value: T
    fn new(value: T):
        self.value = value
    pure fn show(self) -> string:
        return self.value.name()
pure fn describe[T: Named](x: T) -> string:
    return x.name()
fn relay[T: Named](x: T) -> string:
    return describe(x)
pure fn strict[T: PureNamed](x: T) -> string:
    return x.name()
pure fn through(x: PureNamed) -> string:
    return x.name()
"""


def test_a_protocol_or_a_type_argument_that_keeps_the_promise_is_accepted(purity_errors) -> None:
    calls = ("describe(Dog())", "relay(Dog())", "strict(Dog())", "through(Dog())", "Box(Dog()).show()")
    body = "".join(f"    print({call})\n" for call in calls)
    assert purity_errors(f"{PROTOCOLS}fn main() -> None:\n{body}") == []


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("describe(Shout())", "'describe' is declared pure but 'Shout.name' is not"),
        ("relay(Shout())", "'describe' is declared pure but 'Shout.name' is not"),
        ("Box(Shout()).show()", "'Box.show' is declared pure but 'Shout.name' is not"),
        ("strict(Shout())", "'Shout' does not fit 'PureNamed': 'Shout.name' is not pure: it prints"),
        ("through(Shout())", "'Shout' does not fit 'PureNamed': 'Shout.name' is not pure: it prints"),
    ],
)
def test_a_type_that_breaks_the_promise_is_an_error_where_it_is_given(purity_errors, call: str, message: str) -> None:
    found = purity_errors(f"{PROTOCOLS}fn main() -> None:\n    print({call})\n")
    assert found == [("E0393", 27, message)]


def test_a_pure_function_cannot_call_a_protocol_method_that_promises_nothing(purity_errors) -> None:
    [found] = purity_errors(f"{PROTOCOLS}pure fn f(x: Named) -> string:\n    return x.name()\n")
    assert found == (
        "E0390",
        27,
        "'f' is declared pure but calls 'Named.name', which the protocol does not declare pure",
    )


DECORATORS = """fn log(f: Callable[int32, int32]) -> Callable[int32, int32]:
    return lambda x: int32 -> int32 => f(x)
fn keep(f: Callable[int32, int32] & {}) -> (Callable[int32, int32] & {}):
    return lambda x: int32 -> int32 => f(x)
"""


def test_a_decorator_decides_whether_the_name_is_pure(purity_errors) -> None:
    source = f"""{DECORATORS}@keep
fn quiet(x: int32) -> int32:
    return x
pure fn uses(x: int32) -> int32:
    return quiet(x)
@log
pure fn hidden(x: int32) -> int32:
    return x
@keep
fn noisy(x: int32) -> int32:
    print(x)
    return x
"""
    assert purity_errors(source) == [
        ("E0393", 11, "'hidden' is declared pure but its decorator can return a function that is not"),
        ("E0393", 13, "'noisy' is not pure: it prints"),
    ]


def test_a_pure_function_type_converts_to_a_plain_one_and_not_back() -> None:
    pure = FunctionType("callable", (INT32,), INT32, pure=True)
    plain = FunctionType("callable", (INT32,), INT32)
    assert str(pure) == "callable & {}"
    assert (can_assign(plain, pure), can_assign(pure, plain)) == (True, False)
    assert not can_assign(CollectionType("list", plain), CollectionType("list", pure))


def test_a_program_without_promises_is_not_scanned(analyze_program, monkeypatch) -> None:
    def scanned(*_: object) -> None:
        raise AssertionError("the program was scanned")

    monkeypatch.setattr(program, "BodyScanner", scanned)
    analyze_program(f"{FUNCTIONS.replace('pure ', '').replace(' & {}', '')}fn main() -> None:\n    print(ap(quiet))\n")


def test_the_analysis_tells_whether_any_call_has_an_effect(analyze_program) -> None:
    source = """effect Ask:
    fn ask() -> int32:
        ...
fn noisy(x: int32) -> int32:
    print(x)
    return x
fn quiet(x: int32) -> int32:
    return x + 1
fn push(xs: list[int32]) -> None:
    xs.append(1)
fn asks() -> int32 & {Ask}:
    return perform Ask.ask()
fn main() -> None:
    let xs = [1]
    noisy(1)
    quiet(2)
    push(xs)
    let r = handle asks():
        effect Ask.ask() => resume 1
"""
    analysis = next(reversed(analyze_program(source).values()))
    body = next(node for node in analysis["body"] if node.type == ASTType.MAIN_DECLARATION).children
    calls: list[ASTNode] = [*body[1:4], body[4].children[0].children[0]]
    found = [analysis["purity"].call_impurity(call) for call in calls]
    assert [impurity.steps[-1].text if impurity else None for impurity in found] == [
        "prints",
        None,
        "calls 'append' on it",
        "calls 'asks', which has the effect 'Ask'",
    ]


def test_a_long_chain_of_calls_is_scanned_a_few_times_each(analyze_program, monkeypatch) -> None:
    scans = 0
    scan = program.PurityAnalysis._scan

    def counted(self: program.PurityAnalysis, unit: object) -> object:
        nonlocal scans
        scans += 1
        return scan(self, unit)

    monkeypatch.setattr(program.PurityAnalysis, "_scan", counted)
    chain = "".join(f"fn f{i}(x: int32) -> int32:\n    return f{i + 1}(x)\n" for i in range(200))
    analyze_program(
        f"{chain}fn f200(x: int32) -> int32:\n    return x\npure fn start(x: int32) -> int32:\n    return f0(x)\n"
    )
    assert scans < 700


def test_a_long_chain_of_local_functions_is_settled_a_few_times_each(analyze_program, monkeypatch) -> None:
    settles = 0
    settle = frames.FrameMixin.settle

    def counted(self: Any, frame: frames.Frame) -> object:
        nonlocal settles
        settles += 1
        return settle(self, frame)

    monkeypatch.setattr(frames.FrameMixin, "settle", counted)
    kind = "xs: list[int32]) -> list[int32]"
    chain = "".join(f"    fn f{i}({kind}:\n        return f{i - 1}(xs)\n" for i in range(1, 100))
    first = f"    fn f0({kind}:\n        xs.append(1)\n        return xs\n"
    analyze_program(f"pure fn start() -> int64:\n{first}{chain}    return f99([1]).len()\n")
    assert settles < 400


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("[inc, inc]", None),
        ("[lambda x: int32 -> int32 => x]", None),
        ("[...box.table, inc]", None),
        ("[inc, noisy]", "'noisy' is not pure: it prints"),
        ("[inc, given]", "'given' is not pure: its type does not end with `& {}`"),
        ("[...others]", "This function is not pure: its type does not end with `& {}`"),
    ],
)
def test_a_literal_in_a_field_is_checked_by_its_elements(value: str, message: str | None, tmp_path: Path) -> None:
    source = f"""fn inc(x: int32) -> int32:
    return x + 1
fn noisy(x: int32) -> int32:
    print(x)
    return x
class Box:
    pub table: list[Callable[int32, int32] & {{}}] = [inc]
fn fill(box: Box, given: Callable[int32, int32], others: list[Callable[int32, int32]]) -> None:
    box.table := {value}
"""
    assert [text for _, _, text in programs.errors(tmp_path, source)] == ([message] if message else [])


def test_a_number_as_part_of_a_union_is_a_new_value(purity_errors: Callable[..., Any]):
    source = """fn made(flag: bool) -> Union[int64, list[int32]]:
    let number: int64 = 7
    return flag ? -number : number
pure fn total() -> int32:
    let value = made(true)
    if value is list[int32]:
        value.append(1)
    return 0
"""

    assert purity_errors(source) == []
