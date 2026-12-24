"""The declared type reaches a new value: inside a union, a generic class, and a parameter."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


# docs/examples/02-intermediate/08h-empty-literals.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEAD = """type Small = int32 where 0 <= value <= 100
class Two[T]:
    pub o: T
    pub r: Result[T, string]
    fn new(self, o: T, r: Result[T, string]) -> None:
        self.o = o
        self.r = r
record Pair[T]:
    o: T
    r: Result[T, string]
fn some() -> Option[Small]:
    return Small(5)
"""


def test_a_declared_generic_class_decides_its_type_arguments(tmp_path: Path) -> None:
    source = f"""{HEAD}fn made() -> Two[int64]:
    return Two(1, Ok(2))
fn main() -> None:
    let big: int64 = 5000000000
    let a: Two[int64] = Two(1, Ok(2))
    a.o := big
    print(a.o)
    print(a.r)
    let b: Option[Two[int64]] = Two(1, Err(`e{{1}}`))
    match b:
        v: Two[int64] => print(v.r)
        None => print('none')
    print(made().r)
    print(Two[int64](1, Ok(2)).r)
    let c: Union[Two[int64], string] = Two(1, Ok(2))
    print(c is string)
    let d: Union[Pair[int64], string] = Pair {{ o: 1, r: Ok(2) }}
    print(d is string)
    let e: tuple[list[Two[int64]], int32] = ([Two(1, Ok(2))], 1)
    let (_, n) = e
    print(n)
"""
    run_with_asan(tmp_path, source, "5000000000\nOk(2)\nErr(e1)\nOk(2)\nOk(2)\nfalse\nfalse\n1\n")


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("Two('a', Ok(2))", "Argument 1 expects int64, got string"),
        ("Two(1, Ok('a'))", "Ok payload string is not assignable to int64"),
    ],
)
def test_a_value_that_the_declared_class_cannot_hold_is_rejected(tmp_path: Path, call: str, message: str) -> None:
    result = run_program(tmp_path, f"{HEAD}fn main() -> None:\n    let a: Two[int64] = {call}\n")
    assert message in result.stderr


def test_a_literal_takes_the_type_of_its_member_of_a_union(tmp_path: Path) -> None:
    source = f"""{HEAD}class Holder:
    pub v: Union[list[Option[int32]], string] = [some(), None]
effect Step:
    fn next() -> None:
        ...
fn text(v: Union[list[Option[int32]], map[string, int64], tuple[Option[int32], int64], string]) -> string:
    return match v:
        s: string => s
        l: list[Option[int32]] => `{{l}}`
        m: map[string, int64] => `{{m}}`
        t: tuple[Option[int32], int64] => `{{t}}`
fn returned() -> Union[list[Option[int32]], string] & {{Step}}:
    let v: Union[list[Option[int32]], string] = [some(), None]
    perform Step.next()
    return v
fn main() -> None:
    print(text([some(), None]))
    print(text([700, None]))
    print(text([]))
    print(text({{'a': 1}}))
    print(text({{}}))
    print(text((None, 1)))
    print(text(`s{{1}}`))
    print(Holder().v is string)
    let ready = true
    let a: Union[list[Option[int32]], string] = ready ? [some(), None] : 'a'
    let b: Union[list[Option[int32]], string] = match 1:
        1 => [some(), None]
        _ => 'a'
    print(`{{a is string}} {{b is string}}`)
    let c: list[Union[list[Option[int32]], string]] = [[some()], 'a', [None]]
    print(len(c))
    let d: Union[list[Option[int32]], list[string]] = [some(), None]
    match d:
        l: list[Option[int32]] => print(l)
        l: list[string] => print('text')
    let e: Option[tuple[list[Option[int32]], int32]] = ([some()], 1)
    print(e)
    print((handle returned():
        effect Step.next():
            let once = resume None
            return resume None
    ) is string)
"""
    expected = (
        "[5, None]\n[700, None]\n[]\n{a: 1}\n{}\n(None, 1)\ns1\nfalse\nfalse false\n3\n[5, None]\n([5], 1)\nfalse\n"
    )
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("literal", "message"),
    [
        ("[1, None]", "The literal fits list[Option[int32]] and list[Option[int64]], both in Union["),
        ("[]", "= note: It fits list[Option[int32]] and list[Option[int64]]"),
    ],
)
def test_a_literal_that_fits_two_members_is_rejected(tmp_path: Path, literal: str, message: str) -> None:
    kind = "Union[list[Option[int32]], list[Option[int64]]]"
    assert message in run_program(tmp_path, f"fn main() -> None:\n    let a: {kind} = {literal}\n").stderr


# docs/proposals/019-junctions.md: a parameter that can store a junction takes the whole one.
def test_a_union_parameter_takes_a_whole_junction(tmp_path: Path) -> None:
    source = """class Printer:
    pub n: int32 = 0
    fn show(self, v: Union[Option[any[int32]], string]) -> None:
        shown(v)
fn shown(v: Union[Option[any[int32]], string]) -> None:
    match v:
        s: string => print(s)
        j: Option[any[int32]] => print(j)
fn main() -> None:
    shown(any(1, 2))
    shown('a')
    let n = 1
    shown(n == 1 ? any(3, 4) : 'a')
    let kept = any(5, 6)
    shown(v=kept)
    Printer().show(any(7, 8))
"""
    expected = "any(1, 2)\na\nany(3, 4)\nany(5, 6)\nany(7, 8)\n"
    run_with_asan(tmp_path, source, expected)
