"""Effects that the lowering cannot run where they stand, which the check rejects at their position."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


# docs/examples/04-expert/20f-effect-places.sl: the computation of a `handle` may be an expression with effects.

COMPUTATIONS = """effect Ask:
    fn next(k: int32) -> int32:
        ...
class Reader:
    fn read(self, k: int32) -> int32 & {Ask}:
        return perform Ask.next(k)
fn parse(k: int32) -> Result[int32, string]:
    return Ok(k)
fn work(k: int32, by: int32 = perform Ask.next(3)) -> int32 & {Ask}:
    return perform Ask.next(k) + by
fn failing(k: int32) -> Result[int32, string] & {Ask}:
    return Ok(perform Ask.next(k))
fn plain(k: int32) -> int32:
    return k
fn body(reader: Reader) -> Result[int32, string]:
    let r: int32 = handle FORM:
        effect Ask.next(k) => resume k
    return Ok(r)
"""
CLAUSES = """effect Ask:
    fn next(k: int32) -> int32:
        ...
fn work(k: int32) -> int32 & {Ask}:
    return perform Ask.next(k)
fn plain(k: int32) -> int32:
    return k
fn body() -> int32:
    return handle work(1):
        effect Ask.next(k):
            let r: int32 = handle FORM:
                effect Ask.next(k) => resume k
            return r
"""
JUNCTIONS = """effect Ask:
    fn next(k: int32) -> int32:
        ...
class Reader:
    pub n: int32
    fn new(n: int32) -> Self & {Ask}:
        self.n = perform Ask.next(n)
    fn read(self, k: int32) -> int32 & {Ask}:
        return perform Ask.next(k)
    fn same(self, k: int32, by: int32 = perform Ask.next(1)) -> int32:
        return k + by
class Loud(Reader):
    pub fn shout(self) -> None:
        print(self.n)
fn work(k: int32) -> int32 & {Ask}:
    return perform Ask.next(k)
fn plain(k: int32, by: int32 = perform Ask.next(1)) -> int32:
    return k + by
fn whole(j: any[int32]) -> any[int32] & {Ask}:
    return j + perform Ask.next(1)
fn body(j: any[int32], r: any[Reader], one: Reader, n: any[any[Loud]]) -> None & {Ask}:
    let calls: any[Callable[int32, int32] & {Ask}] = any(work)
    FORM
"""


def errors(source: str) -> list[tuple[str, int, int]]:
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    try:
        SemanticAnalyzer(ast).analyze()
    except ExceptionGroup as group:
        return [(error.code, error.line, error.column) for error in group.exceptions]
    return []


def position(source: str, form: str, name: str) -> tuple[int, int]:
    """Return the line and the column of a name in the form that a program holds."""
    before = source[: source.index(form) + form.index(name)]
    return before.count("\n") + 1, len(before) - before.rfind("\n")


@pytest.mark.parametrize(
    "form",
    [
        "try failing(1)",
        "work(1) + try parse(1)",
        "plain(try parse(1)) + work(1)",
        "work(try failing(1))",
        "perform Ask.next(try parse(1))",
        "reader.read(1) + (try parse(1))",
        "plain(handle work(try failing(1)):\n        effect Ask.next(k) => resume k)",
    ],
)
def test_a_try_cannot_leave_a_computation_that_is_more_than_a_call(form: str) -> None:
    source = COMPUTATIONS.replace("FORM", form)
    assert errors(source) == [("E0430", *position(source, form, "try "))]


@pytest.mark.parametrize(
    "form",
    [
        "try parse(1)",
        "(try parse(1)) + 1",
        "plain(try parse(1))",
        "work(try parse(1))",
        "work(try parse(1), try parse(2))",
        "reader.read(try parse(1))",
        "work(1) + perform Ask.next(2)",
    ],
)
def test_a_try_may_stand_in_a_call_or_in_a_computation_that_does_not_suspend(form: str) -> None:
    assert errors(COMPUTATIONS.replace("FORM", form)) == []


@pytest.mark.parametrize("form", ["resume 1", "work(resume 1)", "plain(resume 1)", "work(1) + (resume 2)"])
def test_a_resume_cannot_stand_in_the_computation_of_another_handle(form: str) -> None:
    source = CLAUSES.replace("FORM", form)
    assert errors(source) == [("E0430", *position(source, form, "resume "))]


def test_a_clause_inside_a_computation_has_its_own_resume() -> None:
    form = "plain(handle work(1):\n                effect Ask.next(k) => resume k)"
    assert errors(CLAUSES.replace("FORM", form)) == []


@pytest.mark.parametrize(
    ("form", "name"),
    [
        ("print(work(j))", "work(j)"),
        ("print(work(any(1, 2)))", "work(any"),
        ("print(r.read(1))", "read(1))"),
        ("print(n.read(1))", "read(1))"),
        ("print(one.read(j))", "read(j)"),
        ("print(calls(1))", "calls(1)"),
        ("print(calls[0](1))", "(1)"),
        ("print(Reader(j).n)", "Reader(j)"),
    ],
)
def test_a_junction_cannot_run_a_function_with_effects_for_each_member(form: str, name: str) -> None:
    source = JUNCTIONS.replace("FORM", form)
    assert errors(source) == [("E0431", *position(source, form, name))]


@pytest.mark.parametrize(
    "caller",
    [
        "class Child(Reader):\n    fn go(self) -> int32 & {Ask}:\n        print(super.read(any(1, 2)))\n        return 1\n",
        "protocol Reads:\n    fn read(self, k: int32) -> int32 & {Ask}\n"
        "fn go[T: Reads](a: T) -> int32 & {Ask}:\n    print(a.read(any(1, 2)))\n    return 1\n",
    ],
)
def test_super_and_a_bound_cannot_perform_for_each_member(caller: str) -> None:
    source = JUNCTIONS.replace("FORM", "print(1)") + caller
    assert errors(source) == [("E0431", *position(source, "read(any(1", "read"))]


@pytest.mark.parametrize(
    "form",
    [
        "print(whole(j))",
        "print(plain(j))",
        "print(r.same(1))",
        "print(one.same(j))",
        "print(work(perform Ask.next(1)))",
    ],
)
def test_a_call_that_suspends_once_takes_a_junction(form: str) -> None:
    assert errors(JUNCTIONS.replace("FORM", form)) == []
