"""Code that a constructor runs before a field has a value. See docs/examples/02-intermediate/15-constructors-and-c3.sl."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser

# The constructor of `A` in each of these programs.
CLASS = """\
class A:
    pub a: string
    pub n: int32 = 1
    pub o: Option[string]
    fn new(a: string):
"""
METHODS = """\
    pub fn show(self) -> None:
        print(self.a)
    pub fn deep(self) -> None:
        self.show()
    pub fn free(self) -> None:
        print(self.n)
        print(self.o ?? '')
    pub fn put(self) -> None:
        self.a := 'x'
    pub fn leak(self) -> A:
        return self
    pub fn rec(self, n: int32) -> int32:
        return n == 0 ? 0 : self.rec(n - 1)
fn take(a: A) -> None:
    print(a.a)
"""
REJECTED_BODIES = {
    "direct": """\
        self.show()
        self.a = a
""",
    "deep": """\
        self.deep()
        self.a = a
""",
    "put": """\
        self.put()
        self.a = a
""",
    "leak": """\
        let x = self.leak()
        self.a = a
""",
    "arg": """\
        take(self)
        self.a = a
""",
    "alias": """\
        let me = self
        self.a = a
""",
    "template": """\
        print(`{self}`)
        self.a = a
""",
    "list": """\
        let xs = [self]
        self.a = a
""",
    "branch": """\
        if a == 'x':
            self.a = a
        else:
            self.show()
            self.a = a
""",
    "loop": """\
        for i in 0..2:
            self.show()
        self.a = a
""",
    "cond": """\
        if a == 'x' and self.leak().n == 1:
            print(1)
        self.a = a
""",
    "match": """\
        match a:
            'x' => self.show()
            _ => print(1)
        self.a = a
""",
    "arg-of-print": """\
        print(self.rec(1))
        print(self.leak().n)
        self.a = a
""",
}

ACCEPTED_BODIES = {
    "after": """\
        self.a = a
        self.show()
        self.deep()
        self.put()
        take(self)
        let me = self
        print(`{self}`)
""",
    "free": """\
        self.free()
        self.rec(3)
        self.a = a
        self.show()
""",
    "branches": """\
        if a == 'x':
            self.a = a
        else:
            self.a = 'z'
        self.show()
""",
    "in-branch": """\
        if a == 'x':
            self.a = a
            self.show()
        else:
            self.a = a
""",
}

REJECTED = {
    "override": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: string
    fn new(b: int32, s: string):
        super(b)
        self.s = s
    pub override fn hook(self) -> None:
        print(self.s)
""",
    "override-named": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: string
    fn new(b: int32, s: string):
        super(b=b)
        self.s = s
    pub override fn hook(self) -> None:
        print(self.s)
""",
    "third": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: string
    fn new(b: int32, s: string):
        super(b)
        self.s = s
    pub override fn hook(self) -> None:
        print(self.s)
class Third(Sub):
    pub t: int32 = 0
""",
    "diamond": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class L(Base):
    pub l: int32 = 0
class R(Base):
    pub r: string
    fn new(q: int32, r: string):
        super(q)
        self.r = r
    pub override fn hook(self) -> None:
        print(self.r)
class D(L, R):
    fn new(b: int32, q: int32, r: string):
        super(b=b, q=q, r=r)
""",
    "generic": """\
class Box[T]:
    pub item: T
    fn new(item: T):
        self.show()
        self.item = item
    pub fn show(self) -> None:
        print(`{self.item}`)
let b = Box(1)
""",
    "abstract": """\
abstract class S:
    fn new():
        self.draw()
    fn draw(self) -> None:
        pass
class C(S):
    pub r: int32
    fn new(r: int32):
        super()
        self.r = r
    pub override fn draw(self) -> None:
        print(self.r)
""",
    "init": """\
class I:
    pub a: string
    pub fn get(self) -> int32:
        print(self.a)
        return 1
    pub n: int32 = self.get()
    fn new(a: string):
        self.a = a
""",
    "init-override": """\
class I:
    pub fn get(self) -> int32:
        return 1
    pub n: int32 = self.get()
class J(I):
    pub xs: list[int32] = [1]
    pub override fn get(self) -> int32:
        print(self.xs.len())
        return 1
""",
    "base-arg": """\
fn keep(b: B) -> None:
    print(1)
class B:
    fn new():
        keep(self)
class C(B):
    pub s: string
    fn new(s: string):
        super()
        self.s = s
""",
    "super-method": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: string
    fn new(b: int32, s: string):
        super(b)
        super.hook()
        self.go()
        self.s = s
    pub fn go(self) -> None:
        print(self.s)
""",
    "pattern-in-method": """\
class P:
    pub a: int32
    fn new(a: int32):
        self.every()
        self.a = a
    pub fn every(self) -> None:
        let P { a: x } = self
""",
    "async": """\
class T:
    pub a: string
    fn new(a: string):
        let t = self.go()
        self.a = a
    pub async fn go(self) -> int32:
        print(self.a)
        return 1
""",
    "generator": """\
class T:
    pub a: int32
    fn new(a: int32):
        let t = self.go()
        self.a = a
    pub fn go(self) -> Iterator[int32]:
        yield self.a
""",
    "method-local-function": """\
class T:
    pub a: int32
    fn new(a: int32):
        self.go()
        self.a = a
    pub fn go(self) -> None:
        fn show() -> None:
            print(self.a)
        show()
""",
    "handler": """\
effect E:
    fn ask() -> int32:
        ...
fn w() -> int32 & {E}:
    return perform E.ask()
class T:
    pub a: int32
    fn new(a: int32):
        let v = handle w():
            effect E.ask() => resume self.go()
        self.a = a
    pub fn go(self) -> int32:
        return self.a
""",
    "try-finally": """\
class T:
    pub a: int32
    fn new(a: int32):
        try:
            self.a = a
        finally:
            self.go()
    pub fn go(self) -> None:
        print(self.a)
""",
    "nested-value": """\
class N:
    pub v: int32 = 0
class T:
    pub n: N
    fn new(n: N):
        self.go()
        self.n = n
    pub fn go(self) -> None:
        self.n.v := 2
""",
    "ternary": """\
class T:
    pub a: int32
    fn new(a: int32):
        let x = a > 1 ? self.go() : 1
        self.a = a
    pub fn go(self) -> int32:
        return self.a
""",
}

ACCEPTED = {
    "override-init": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: string = 'q'
    fn new(b: int32, s: string):
        super(b)
        self.s := s
    pub override fn hook(self) -> None:
        print(self.s)
""",
    "override-option": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: Option[string]
    fn new(b: int32, s: Option[string]):
        super(b)
        self.s = s
    pub override fn hook(self) -> None:
        print(self.s ?? '')
""",
    "override-base-field": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: string
    fn new(b: int32, s: string):
        super(b)
        self.s = s
    pub override fn hook(self) -> None:
        print(self.b)
""",
    "super-hook": """\
class Base:
    pub b: int32
    fn new(b: int32):
        self.b = b
        self.hook()
    pub fn hook(self) -> None:
        print(self.b)
class Sub(Base):
    pub s: string
    fn new(b: int32, s: string):
        super(b)
        self.s = s
    pub override fn hook(self) -> None:
        super.hook()
""",
    "base-arg-full": """\
fn keep(b: B) -> None:
    print(1)
class B:
    fn new():
        keep(self)
class C(B):
    pub s: string = ''
""",
    "init": """\
class I:
    pub a: int32 = 2
    pub fn get(self) -> int32:
        return self.a
    pub n: int32 = self.get()
""",
    "return-self": """\
class R:
    fn new():
        return self
class Q(R):
    pub s: string
    fn new(s: string):
        super()
        self.s = s
""",
    "abstract": """\
abstract class S:
    fn new():
        self.draw()
    fn draw(self) -> None:
        pass
class C(S):
    pub r: int32
    fn new(r: int32):
        super()
        self.r = r
    pub override fn draw(self) -> None:
        print(1)
""",
    "pattern-in-method": """\
class P:
    pub a: int32
    pub z: int32
    fn new(a: int32, z: int32):
        self.a = a
        self.every()
        self.z = z
    pub fn every(self) -> None:
        let P { a: x } = self
""",
    "callable-field": """\
class T:
    pub a: int32
    pub b: int32
    fn new(a: int32, b: int32):
        self.a = a
        self.go()
        self.b = b
    pub fn go(self) -> None:
        print(self.a)
        self.a := self.a + 1
""",
}

REJECTED |= {name: CLASS + body + METHODS for name, body in REJECTED_BODIES.items()}
ACCEPTED |= {name: CLASS + body + METHODS for name, body in ACCEPTED_BODIES.items()}


def errors(folder: Path, source: str, **modules: str) -> list[Any]:
    for name, text in modules.items():
        (folder / f"{name}.sl").write_text(text)
    path = folder / "main.sl"
    path.write_text(source)
    lines = source.splitlines()
    tree = Parser(Lexer(filename="main.sl", lines=lines).tokenize(), lines).parse()
    try:
        analyze_module_graph(load_module_graph(path, tree, 1_000_000))
    except ExceptionGroup as group:
        return list(group.exceptions)
    return []


@pytest.mark.parametrize("source", REJECTED.values(), ids=REJECTED)
def test_a_constructor_cannot_reach_a_field_without_a_value(tmp_path: Path, source: str) -> None:
    assert [error.code for error in errors(tmp_path, source)] == ["E0367"]


@pytest.mark.parametrize("source", ACCEPTED.values(), ids=ACCEPTED)
def test_a_constructor_can_use_what_has_a_value(tmp_path: Path, source: str) -> None:
    assert errors(tmp_path, source) == []


def test_the_error_names_the_method_that_reads_the_field(tmp_path: Path) -> None:
    [error] = errors(tmp_path, REJECTED["deep"])

    assert error.line == 6
    assert "calls 'deep', which reaches 'show', which reads field 'a'" in error.message
    assert error.note == "The use of `self` is on line 9"
    assert error.help == "Set 'a' before this, or give it an initializer"


def test_the_error_of_an_override_is_at_the_super_call(tmp_path: Path) -> None:
    [error] = errors(tmp_path, REJECTED["override"])

    assert error.line == 11
    assert "The constructor of 'Base' calls 'hook', which reads field 's' of 'Sub'" in error.message


BASE = """\
export class Base:
    pub kind: int32 = 1
    fn new():
        self.hook()
    pub fn hook(self) -> None:
        print(self.kind)
"""
DERIVED = """\
from base import Base
class Derived(Base):
    pub name: string
    fn new(name: string):
        super()
        self.name = name
    pub override fn hook(self) -> None:
        print({value})
"""


@pytest.mark.parametrize(("value", "codes"), [("self.name", ["E0367"]), ("self.kind", [])])
def test_a_base_of_another_module_runs_the_override(tmp_path: Path, value: str, codes: list[str]) -> None:
    found = errors(tmp_path, DERIVED.format(value=value), base=BASE)

    assert [error.code for error in found] == codes
    assert [error.line for error in found] == [5] * len(codes)


def test_a_method_of_a_base_in_another_module_is_followed(tmp_path: Path) -> None:
    base = BASE.replace("        self.hook()\n", "        print(1)\n").replace("print(self.kind)", "self.draw()")
    source = DERIVED.format(value="1").replace("super()\n", "super()\n        self.hook()\n")
    base += "    pub fn draw(self) -> None:\n        print(2)\n"
    source = source.replace("override fn hook", "override fn draw").replace("print(1)", "print(self.name)")

    [error] = errors(tmp_path, source, base=base)

    assert (error.code, error.line) == ("E0367", 6)
    assert "calls 'hook', which reaches 'draw', which reads field 'name'" in error.message
