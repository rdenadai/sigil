"""What a protocol, a bound or a base class promises about its members. See docs/examples/04-expert/29-pure-functions.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

WEAK = "Callable[int32, int32]"
PURE = "Callable[int32, int32] & {}"
TYPES = """\
let total: int32 = 0
let seen: list[int32] = []
fn inc(x: int32) -> int32:
    return x + 1
fn loud(x: int32) -> int32:
    print(x)
    return x
fn bump(x: int32) -> int32:
    total := total + x
    return total
fn grow(xs: list[int32]) -> int32:
    xs.append(1)
    return 1
class Quiet:
    pub fn size(self) -> int32:
        return 1
    pub fn to_string(self) -> string:
        return 'q'
    pub static fn make() -> int32:
        return 1
class Loud:
    pub fn size(self) -> int32:
        print('!')
        return 1
    pub fn to_string(self) -> string:
        print('!')
        return 'l'
    pub static fn make() -> int32:
        print('!')
        return 1
protocol Sized:
    pure fn size(self) -> int32
protocol Named:
    pure fn to_string(self) -> string
protocol Maker:
    static pure fn make() -> int32
protocol Plain:
    fn size(self) -> int32
"""


def codes(folder: Path, source: str) -> list[str | None]:
    return [code for code, _, _ in errors(folder, TYPES + source)]


# Function types of members.

MEMBERS = {
    "field": ("f: {}", "pub f: {} = inc"),
    "option": ("f: Option[{}]", "pub f: Option[{}] = inc"),
    "list": ("f: list[{}]", "pub f: list[{}] = [inc]"),
    "result": ("pure fn m(self) -> ({})", "pub pure fn m(self) -> ({}):\n        return inc"),
    "parameter": ("fn m(self, g: {}) -> int32", "pub fn m(self, g: {}) -> int32:\n        return 1"),
}


@pytest.mark.parametrize("member", MEMBERS)
@pytest.mark.parametrize(("wanted", "found"), [(PURE, WEAK), (WEAK, PURE), (PURE, PURE), (WEAK, WEAK)])
@pytest.mark.parametrize("use", ["fn go(x: Holder) -> int32:", "fn go[T: Holder](x: T) -> int32:"])
def test_a_member_has_the_function_type_of_the_protocol(
    member: str, wanted: str, found: str, use: str, tmp_path: Path
) -> None:
    required, own = MEMBERS[member]
    source = f"""protocol Holder:
    {required.format(wanted)}
class Box:
    {own.format(found)}
{use}
    return 1
print(go(Box()))
"""
    expected = [] if wanted == found else ["E0304" if "[T" in use else "E0305"]
    assert codes(tmp_path, source) == expected


@pytest.mark.parametrize(
    "protocols",
    [
        f"protocol Base:\n    f: {PURE}\nprotocol Holder(Base):\n    fn z(self) -> int32\n",
        f"protocol Base[T]:\n    f: T\nprotocol Holder(Base[{PURE}]):\n    fn z(self) -> int32\n",
    ],
    ids=["parent", "generic parent"],
)
def test_a_member_of_a_parent_keeps_its_function_type(protocols: str, tmp_path: Path) -> None:
    source = f"""{protocols}class Box:
    pub f: {WEAK} = loud
    pub fn z(self) -> int32:
        return 1
fn go(x: Holder) -> int32:
    return 1
print(go(Box()))
"""
    assert codes(tmp_path, source) == ["E0305"]


@pytest.mark.parametrize(
    "head",
    [
        f"protocol Source:\n    type Item\n    pure fn get(self) -> Item\npure fn go[S: Source[Item = {PURE}]](s: S)",
        f"protocol Source[T]:\n    pure fn get(self) -> T\npure fn go[S: Source[{PURE}]](s: S)",
    ],
    ids=["associated type", "type argument"],
)
def test_a_type_argument_of_a_protocol_keeps_its_function_type(head: str, tmp_path: Path) -> None:
    source = f"""{head} -> int32:
    let g = s.get()
    return g(1)
class Box:
    pub pure fn get(self) -> {WEAK}:
        return loud
print(go(Box()))
"""
    assert codes(tmp_path, source) == ["E0304"]


@pytest.mark.parametrize(
    "tail",
    [
        "protocol Both(First, Second):\n    ...\n",
        "fn go[T: First & Second](x: T) -> int32:\n    return 1\n",
        f"protocol Both(First):\n    f: {PURE}\n",
    ],
    ids=["parents", "bounds", "its own field"],
)
def test_two_requirements_of_a_field_have_one_function_type(tail: str, tmp_path: Path) -> None:
    source = f"protocol First:\n    f: {WEAK}\nprotocol Second:\n    f: {PURE}\n{tail}"

    found = errors(tmp_path, TYPES + source)

    assert [code for code, _, _ in found] == ["E0386"]
    assert "two different requirements named 'f'" in found[0][2]


@pytest.mark.parametrize(
    ("taken", "target"),
    [
        (f"Callable[{PURE}, int32]", f"g: {WEAK}) -> int32:\n    return g(1)"),
        (f"Callable[{WEAK}, int32]", f"g: {PURE}) -> int32:\n    return g(1)"),
        (f"Callable[int32, {PURE}]", f"g: int32) -> {WEAK}:\n    return loud"),
    ],
    ids=["pure parameter", "parameter", "result"],
)
def test_a_decorator_takes_the_function_types_of_its_target(taken: str, target: str, tmp_path: Path) -> None:
    source = f"fn keep(f: {taken}) -> ({taken}):\n    return f\n@keep\nfn target({target}\n"

    assert codes(tmp_path, source) == ["E0384"]


# Defaults of a protocol method.

DEFAULTS = {
    "module write": ("m(self, x: int32 = bump(1))", "E0390"),
    "print": ("m(self, x: int32 = loud(1))", "E0390"),
    "module read": ("m(self, x: int32 = total)", "E0392"),
    "text": ("m(self, x: string = `{Loud()}`)", "E0390"),
    "another parameter": ("m(self, xs: list[int32], x: int32 = grow(xs))", "E0391"),
}


@pytest.mark.parametrize("default", DEFAULTS)
@pytest.mark.parametrize("parent", [False, True])
@pytest.mark.parametrize(
    ("pure", "head"),
    [
        ("pure ", "go(p: Used"),
        *((pure, head) for pure in ("pure ", "") for head in ("go[T: Used](p: T", "go[T: Used & Plain](p: T")),
    ],
)
def test_the_caller_evaluates_the_default_of_a_requirement(
    default: str, pure: str, parent: bool, head: str, tmp_path: Path
) -> None:
    method, code = DEFAULTS[default]
    name = "Base" if parent else "Used"
    own = method.replace(" = bump(1)", "").replace(" = loud(1)", "").replace(" = total", "")
    own = own.replace(" = `{Loud()}`", "").replace(" = grow(xs)", "")
    lists = "xs" in method
    source = f"""protocol {name}:
    {pure}fn {method} -> int32
{"protocol Used(Base):" if parent else "protocol Other:"}
    fn size(self) -> int32
class Item:
    pub fn {own} -> int32:
        return 1
    pub fn size(self) -> int32:
        return 1
pure fn {head}{", xs: list[int32]" if lists else ""}) -> int32:
    return p.m({"xs" if lists else ""})
fn main() -> None:
    total := 2
    print(go(Item(){", [1]" if lists else ""}))
"""
    assert codes(tmp_path, source) == [code]


def test_the_default_of_a_static_requirement_counts(tmp_path: Path) -> None:
    source = """protocol Used:
    static pure fn m(x: int32 = bump(1)) -> int32
class Item:
    pub static fn m(x: int32) -> int32:
        return x
pure fn go[T: Used](p: T) -> int32:
    return T.m({})
print(go(Item()))
"""
    assert codes(tmp_path, source.format("")) == ["E0390"]
    assert codes(tmp_path, source.format("1")) == []


@pytest.mark.parametrize(
    ("default", "call"), [("bump(1)", "p.m([1], 3)"), ("inc(1)", "p.m([1])"), ("grow(xs)", "p.m([1])")]
)
def test_a_default_without_an_effect_on_others_is_no_effect(default: str, call: str, tmp_path: Path) -> None:
    # The class has a default too, which a call through the protocol does not use.
    source = f"""protocol Used:
    pure fn m(self, xs: list[int32], x: int32 = {default}) -> int32
class Item:
    pub fn m(self, xs: list[int32], x: int32 = loud(1)) -> int32:
        return x
pure fn go[T: Used](p: T) -> int32:
    return {call}
print(go(Item()))
"""
    assert codes(tmp_path, source) == []


# The bound of a base class.

BASES = {
    "direct": "class Last(Box[{}]):\n    fn new():\n        super({}())\n",
    "two levels": "class Mid[U: {bound}](Box[U]):\n    fn new(item: U):\n        super(item)\n"
    "class Last(Mid[{}]):\n    fn new():\n        super({}())\n",
}


@pytest.mark.parametrize("bound", ["Sized", "Plain & Sized", "Maker", "Named"])
@pytest.mark.parametrize("base", BASES)
def test_the_type_argument_of_a_base_class_keeps_the_promise(bound: str, base: str, tmp_path: Path) -> None:
    calls = {"Maker": "T.make()", "Named": "string(self.item) == 'q' ? 1 : 2"}
    source = f"""class Box[T: {bound}]:
    pub item: T
    fn new(item: T):
        self.item = item
    pub pure fn go(self) -> int32:
        return {calls.get(bound, "self.item.size()")}
{BASES[base].replace("{bound}", bound)}print(Last().go())
"""
    rejected = errors(tmp_path, TYPES + source.replace("{}", "Loud"))

    assert {code for code, _, _ in rejected} == {"E0393"}
    assert f"'Loud' does not fit '{bound}'" in rejected[0][2]
    assert codes(tmp_path, source.replace("{}", "Quiet")) == []


def test_a_subclass_of_the_type_argument_keeps_the_promise(tmp_path: Path) -> None:
    source = """class Box[T: Sized]:
    pub item: Option[T]
class Last(Box[Quiet]):
    pub kind: int32 = 1
class Shouting(Quiet):
    pub override fn size(self) -> int32:
        print('!')
        return 1
"""
    [(code, _, message)] = errors(tmp_path, TYPES + source)

    assert code == "E0393"
    assert "'Shouting.size' is not pure" in message


# Overrides of a pure generic method.

SHAPES = """abstract class Shape:
    pub pure fn show[U](self, item: U) -> string:
        pass
class Square(Shape):
    pub override {pure}fn show[{name}](self, item: {name}) -> string:
        return `{{item}}`
pure fn go(s: Shape) -> string:
    return s.show({given}())
print(go(Square()))
"""


@pytest.mark.parametrize("name", ["U", "V"])
@pytest.mark.parametrize("given", ["Quiet", "Loud"])
def test_an_override_that_depends_on_its_type_parameter_says_pure(name: str, given: str, tmp_path: Path) -> None:
    line = TYPES.count("\n") + 5
    found = errors(tmp_path, TYPES + SHAPES.format(pure="", name=name, given=given))

    assert found[0] == (
        "E0393",
        line,
        f"'Square.show' overrides a pure method but is not pure: it calls '{name}.to_string'",
    )
    assert codes(tmp_path, SHAPES.format(pure="pure ", name=name, given="Quiet")) == []


@pytest.mark.parametrize("name", ["U", "V"])
def test_a_call_through_the_base_checks_the_type_that_it_gives(name: str, tmp_path: Path) -> None:
    line = TYPES.count("\n") + 8
    found = errors(tmp_path, TYPES + SHAPES.format(pure="pure ", name=name, given="Loud"))

    assert ("E0393", line, "'Square.show' is declared pure but 'Loud.to_string' is not") in found


def test_the_constructor_of_a_generic_base_knows_its_type_argument(tmp_path: Path) -> None:
    source = """class Box[T]:
    pub text: string = ''
    fn new(item: T):
        self.text := `{item}`
class Own(Box[Quiet]):
    pub kind: int32 = 1
    fn new(item: Quiet):
        super(item)
class Same(Box[Quiet]):
    pub kind: int32 = 1
pure fn go(item: Quiet) -> int32:
    return Own(item).kind + Same(item).kind
print(go(Quiet()))
"""
    assert codes(tmp_path, source) == []
    assert "E0390" in codes(tmp_path, source.replace("Quiet", "Loud"))


@pytest.mark.parametrize(
    ("default", "body", "expected"),
    [
        ("loud(1)", "self.kind := 2", ["E0390"]),
        ("loud(1)", "super()", ["E0390"]),
        ("loud(1)", "super(3)", []),
        ("inc(1)", "self.kind := 2", []),
    ],
)
def test_a_base_constructor_runs_with_its_defaults(
    default: str, body: str, expected: list[str], tmp_path: Path
) -> None:
    source = f"""class Box:
    pub size: int32 = 0
    fn new(start: int32 = {default}):
        self.size := start
class Own(Box):
    pub kind: int32 = 1
    fn new():
        {body}
pure fn go(x: int32) -> int32:
    return Own().size + x
print(go(1))
"""
    assert codes(tmp_path, source) == expected


@pytest.mark.parametrize(
    ("base", "expected"),
    [("bump(1)", ["E0390"]), ("3", [])],
)
def test_an_argument_is_not_for_a_base_parameter_of_the_same_name(
    base: str, expected: list[str], tmp_path: Path
) -> None:
    # Without `super(...)` the constructor of the base runs with its defaults.
    source = f"""class A:
    pub a: int32 = 0
    fn new(b: int32 = {base}):
        self.a := b
class B(A):
    pub b: int32 = 0
    fn new(b: int32):
        self.b := b
pure fn f() -> int32:
    return B(1).b
print(f())
"""
    assert codes(tmp_path, source) == expected
