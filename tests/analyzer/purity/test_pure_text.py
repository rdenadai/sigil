"""The text of a value runs the `to_string` of the real class of each object in it. See docs/examples/03-advanced/16e-text-of-values.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

CLASSES = """\
let seen: list[int64] = []
class Quiet:
    pub v: list[int64] = []
    pub fn to_string(self) -> string:
        return 'q'
class Loud:
    pub v: list[int64] = []
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'l'
class Grows:
    pub v: list[int64] = []
    pub fn to_string(self) -> string:
        self.v.append(1)
        return 'g'
class Plain:
    pub v: list[int64] = []
class LoudPlain(Plain):
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'x'
class Silent:
    pub v: list[int64] = []
record Pt:
    x: list[int32]
class Box[T]:
    pub item: T
    fn new(item: T):
        self.item = item
    pub fn to_string(self) -> string:
        return `<{self.item}>`
fn show[T](x: T) -> string:
    return `{x}`
fn show_all[T](x: list[T]) -> string:
    return string(x)
pure fn pshow[T](x: T) -> string:
    return `{x}`
"""

BAD = {
    "template": """\
pure fn f(x: Loud) -> string:
    return `{x}`
""",
    "cast": """\
pure fn f(x: Loud) -> string:
    return string(x)
""",
    "method": """\
pure fn f(x: Loud) -> string:
    return x.to_string()
""",
    "grows": """\
pure fn f(x: Grows) -> string:
    return `{x}`
""",
    "grows-cast": """\
pure fn f(x: Grows) -> string:
    return string(x)
""",
    "list": """\
pure fn f(x: list[Loud]) -> string:
    return string(x)
""",
    "list-template": """\
pure fn f(x: list[Loud]) -> string:
    return `{x}`
""",
    "list-method": """\
pure fn f(x: list[Loud]) -> string:
    return x.to_string()
""",
    "list-grows": """\
pure fn f(x: list[Grows]) -> string:
    return string(x)
""",
    "map": """\
pure fn f(x: map[string, Loud]) -> string:
    return `{x}`
""",
    "option": """\
pure fn f(x: Option[Grows]) -> string:
    return `{x}`
""",
    "result": """\
pure fn f(x: Result[int32, Loud]) -> string:
    return string(x)
""",
    "tuple": """\
pure fn f(x: tuple[int32, Loud]) -> string:
    return string(x)
""",
    "union": """\
pure fn f(x: Union[int32, Loud]) -> string:
    return string(x)
""",
    "record": """\
pure fn f(x: Option[list[Loud]]) -> string:
    return string(x)
""",
    "record-method": """\
pure fn f(x: Option[list[Loud]]) -> string:
    return x.to_string()
""",
    "record-grows": """\
pure fn f(x: Option[list[Grows]]) -> string:
    return `{x}`
""",
    "list-record": """\
pure fn f(x: list[Option[Loud]]) -> string:
    return `{x}`
""",
    "subclass-text": """\
pure fn f(x: Plain) -> string:
    return `{x}`
""",
    "subclass-list": """\
pure fn f(x: list[Plain]) -> string:
    return string(x)
""",
    "subclass-method": """\
pure fn f(x: Plain) -> string:
    return x.to_string()
""",
    "stringable": """\
pure fn f(x: Stringable) -> string:
    return `{x}`
""",
    "stringable-method": """\
pure fn f(x: Stringable) -> string:
    return x.to_string()
""",
    "stringable-list": """\
pure fn f(x: list[Stringable]) -> string:
    return string(x)
""",
    "generic": """\
pure fn f(x: Loud) -> string:
    return show(x)
""",
    "generic-list": """\
pure fn f(x: Loud) -> string:
    return show_all([x])
""",
    "generic-of-list": """\
pure fn f(x: list[Loud]) -> string:
    return show(x)
""",
    "generic-grows": """\
pure fn f(x: Grows) -> string:
    return show(x)
""",
    "generic-list-grows": """\
pure fn f(x: list[Grows]) -> string:
    return show(x)
""",
    "generic-record": """\
pure fn f(x: Option[list[Grows]]) -> string:
    return show(x)
""",
    "generic-plain": """\
pure fn f(x: Plain) -> string:
    return show(x)
""",
    "generic-pure": """\
pure fn f(x: Loud) -> string:
    return pshow(x)
""",
    "generic-pure-list": """\
pure fn f(x: list[Loud]) -> string:
    return pshow(x)
""",
    "box": """\
pure fn f(x: Box[Loud]) -> string:
    return `{x}`
""",
    "box-list": """\
pure fn f(x: Box[list[Grows]]) -> string:
    return string(x)
""",
    "box-show": """\
pure fn f(x: Box[Option[Loud]]) -> string:
    return show(x)
""",
    "assert_eq": """\
pure fn f(x: Loud, y: Loud) -> int32:
    assert_eq(x, y)
    return 1
""",
    "assert_ne-list": """\
pure fn f(x: list[Grows]) -> int32:
    assert_ne(x, [])
    return 1
""",
    "assert_matches": """\
pure fn f(x: Option[Loud]) -> int32:
    assert_matches(x, None)
    return 1
""",
    "self-text": """\
class A:
    pub v: int32 = 0
    pure fn text(self) -> string:
        return `{self}`
class B(A):
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'b'
fn mk() -> A:
    return B()
""",
    "protocol-pure-by-name": """\
protocol P(Stringable):
    pure fn to_string(self) -> string
pure fn f(x: P) -> string:
    return `{x}`
fn g(x: Plain) -> string:
    return f(x)
""",
    "protocol-pure-record": """\
protocol P(Stringable):
    pure fn to_string(self) -> string
pure fn f(x: P) -> string:
    return `{x}`
fn g(x: Plain) -> string:
    return f(x)
""",
    "bound-pure-list": """\
protocol P(Stringable):
    pure fn to_string(self) -> string
pure fn f[T: P](x: T) -> string:
    return x.to_string()
fn g(x: list[Loud]) -> string:
    return f(x)
""",
    "bound-stringable": """\
pure fn f[T: Stringable](x: T) -> string:
    return x.to_string()
pure fn g(x: list[Loud]) -> string:
    return f(x)
""",
    "map-lambda": """\
pure fn f(x: list[Loud]) -> Result[list[string], PipelineError]:
    let o: list[string] = []
    for s in iter(x) |> transform(lambda l => string(l)):
        o.append(s)
    return Ok(o)
""",
    "field": """\
class H:
    pub l: Loud = Loud()
pure fn f(x: H) -> string:
    return `{x.l}`
""",
    "local": """\
pure fn f(x: Loud) -> string:
    fn g() -> string:
        return `{x}`
    return g()
""",
    "helper": """\
fn g(x: Loud) -> string:
    return `{x}`
pure fn f(x: Loud) -> string:
    return g(x)
""",
    "init": """\
class Z:
    pub t: string = string([Loud()])
pure fn f() -> Z:
    return Z()
""",
    "default": """\
fn g(t: string = string([Loud()])) -> string:
    return t
pure fn f() -> string:
    return g()
""",
    "narrow": """\
pure fn f(x: Union[int32, Loud]) -> string:
    return x is Loud ? `{x}` : ''
""",
    "set-map-value": """\
pure fn f(m: map[string, list[Loud]]) -> string:
    return `{m}`
""",
    "array": """\
pure fn f(m: array[Loud, 2]) -> string:
    return `{m}`
""",
    "get-grow": """\
pure fn f(g: Grows) -> string:
    let xs = [g]
    return string(xs)
""",
}

GOOD = {
    "template": """\
pure fn f(x: Quiet) -> string:
    return `{x}`
""",
    "list": """\
pure fn f(x: list[Quiet]) -> string:
    return string(x)
""",
    "name": """\
pure fn f(x: Silent) -> string:
    return `{x}`
""",
    "name-list": """\
pure fn f(x: list[Silent]) -> string:
    return string(x)
""",
    "name-method": """\
pure fn f(x: Silent) -> string:
    return x.to_string()
""",
    "record": """\
pure fn f(x: Option[list[Quiet]]) -> string:
    return string(x)
""",
    "generic": """\
pure fn f(x: Quiet) -> string:
    return show(x)
""",
    "generic-list": """\
pure fn f(x: list[Quiet]) -> string:
    return show(x)
""",
    "generic-int": """\
pure fn f(x: list[int32]) -> string:
    return show(x)
""",
    "generic-pure": """\
pure fn f(x: Option[list[Quiet]]) -> string:
    return pshow(x)
""",
    "box": """\
pure fn f(x: Box[Quiet]) -> string:
    return `{x}`
""",
    "box-int": """\
pure fn f(x: Box[int32]) -> string:
    return show(x)
""",
    "numbers": """\
pure fn f(x: map[string, list[int32]]) -> string:
    return `{x}`
""",
    "loud-sub": """\
pure fn f() -> string:
    let g = Grows()
    return `{g} {[g]}`
""",
    "assert_eq": """\
pure fn f(x: Quiet, y: Quiet) -> int32:
    assert_eq(x, y)
    return 1
""",
    "own-record": """\
pure fn f() -> string:
    let g = Pt { x: [1] }
    return string(g)
""",
    "own-grow": """\
pure fn f() -> string:
    let xs = [Grows()]
    return string(xs)
""",
}


@pytest.mark.parametrize("program", BAD.values(), ids=BAD)
def test_text_with_an_effect_is_not_pure(tmp_path: Path, program: str) -> None:
    found = errors(tmp_path, CLASSES + program)

    assert found
    assert {code for code, *_ in found} <= {"E0390", "E0391", "E0392", "E0393"}


@pytest.mark.parametrize("program", GOOD.values(), ids=GOOD)
def test_text_without_an_effect_is_pure(tmp_path: Path, program: str) -> None:
    assert errors(tmp_path, CLASSES + program) == []
