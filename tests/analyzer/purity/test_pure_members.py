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
