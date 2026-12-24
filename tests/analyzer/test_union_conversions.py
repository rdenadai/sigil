"""A union converts where each of its members does, for docs/examples/03-advanced/15f-union-patterns.sl."""

from __future__ import annotations

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

HEADER = """protocol Named:
    fn name(self) -> string:
        ...
class Animal:
    pub tag: string
    fn new(self, tag: string) -> None:
        self.tag = tag
    fn name(self) -> string:
        return self.tag
class Cat(Animal):
    fn new(self, tag: string) -> None:
        super(tag)
class Dog(Animal):
    fn new(self, tag: string) -> None:
        super(tag)
class Rock:
    pub weight: int32
    fn new(self, weight: int32) -> None:
        self.weight = weight
fn takes(who: Animal) -> None:
    print(who.name())
fn shared(pet: Union[Cat, Dog], other: Union[Cat, Rock], number: Union[int64, float32], one: Named, s: string) -> None:
"""


def analyze(body: str) -> None:
    source = HEADER + "".join(f"    {line}\n" for line in body.splitlines())
    SemanticAnalyzer(Parser(Lexer("unions.sl", source.splitlines()).tokenize()).parse()).analyze()


@pytest.mark.parametrize(
    "body",
    [
        "let v: Animal = pet",
        "let v: Named = pet",
        "let v: Option[Option[Named]] = pet",
        "let v: Union[Animal, string] = pet",
        "let v: float64 = number is float32 ? number : 1.0",
        "let v: complex = number",
        "let v: Named = s == 'a' ? Cat(s) : Dog(s)",
        # A protocol value beside an object: neither is a member of a union.
        "let v: Named = s == 'a' ? one : Dog(s)",
        "let v: Named = match s:\n    'a' => one\n    'b' => pet\n    _ => Cat(s)",
        "let v: Option[Named] = s == 'a' ? one : None",
        "let v: any[Named] = any(pet, Cat(s))",
        "let v: list[Animal] = [pet]\nlet w: list[Union[Cat, Dog]] = [pet]\nlet x: list[Animal] = w",
    ],
)
def test_a_union_is_accepted_where_each_member_is(body: str) -> None:
    analyze(body)


@pytest.mark.parametrize(
    ("body", "code", "note"),
    [
        ("let v: Animal = other", "E0300", "Rock, a member of Union[Cat, Rock], does not convert to Animal"),
        ("let v: Option[Animal] = other", "E0300", "Rock, a member of Union[Cat, Rock], does not convert to"),
        ("let v: Union[Animal, string] = other", "E0300", "Rock, a member of Union[Cat, Rock], does not convert to"),
        ("let v: list[Animal] = [Cat(s)]\nv.append(other)", "E0307", "Rock, a member of Union[Cat, Rock], does not"),
        ("let v = [other]\nlet w: list[Animal] = v", "E0300", "Rock, a member of Union[Cat, Rock], does not convert"),
        ("takes(other)", "E0307", "Rock, a member of Union[Cat, Rock], does not convert to Animal"),
        ("let v: Animal = s == 'a' ? Cat(s) : Rock(1)", "E0300", "Rock, a member of Union[Cat, Rock], does not"),
        ("let v: Named = other", "E0305", "Rock is a member of Union[Cat, Rock]"),
        ("let v: Named = s == 'a' ? Cat(s) : Rock(1)", "E0305", "Rock is a member of Union[Cat, Rock]"),
        ("let v: any[Animal] = any(other)", "E0382", "Rock, a member of Union[Cat, Rock], does not convert to Animal"),
        ("let v: float32 = number", "E0300", "int64, a member of Union[float32, int64], does not convert to float32"),
    ],
)
def test_the_error_names_the_member_that_does_not_convert(body: str, code: str, note: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(body)
    first = error.value.exceptions[0]
    assert (first.code, note in (first.note or "")) == (code, True), (str(first), first.note)
