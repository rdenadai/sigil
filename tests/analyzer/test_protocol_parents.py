"""Protocols that extend others, bounds with `&`, and static requirements: the rules and their errors."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

# Coverage: docs/examples/03-advanced/16d-protocol-parents.sl


def analyze(source: str):
    lines = dedent(source).strip().splitlines()
    return SemanticAnalyzer(Parser(Lexer("protocols.sl", lines).tokenize(), lines).parse()).analyze()


def failures(source: str) -> list[SemanticError]:
    with pytest.raises((SemanticError, SemanticExceptionGroup)) as caught:
        analyze(source)
    return list(getattr(caught.value, "exceptions", [caught.value]))


def errors(source: str) -> list[tuple[str | None, int | None, int | None, str]]:
    return [(error.code, error.line, error.column, error.message) for error in failures(source)]


def helps(source: str) -> list[str | None]:
    return [error.help for error in failures(source)]


def test_a_protocol_has_the_members_of_its_parents() -> None:
    result = analyze(
        """
        protocol Later(Named, Source[string]):
            type Item
            fn item(self) -> Item
        protocol Named:
            name: string
        protocol Source[T]:
            fn get(self) -> T
        """
    )
    later = result["symbols"]["Later"]
    assert list(later.attributes) == ["name"]
    assert later.methods["get"].type.returns == "string"
    assert list(later.methods) == ["get", "item"]
    assert later.associated_types == ("Item",)


def test_a_member_can_be_named_again_with_the_same_meaning() -> None:
    result = analyze(
        """
        protocol A:
            fn get(self) -> int32
        protocol B:
            fn get(self) -> int32
        protocol C(A, B):
            fn get(self) -> int32
        """
    )
    assert list(result["symbols"]["C"].methods) == ["get"]


def test_diamond_of_parents() -> None:
    result = analyze(
        """
        protocol Top:
            fn get(self) -> int32
        protocol Left(Top):
            pass
        protocol Right(Top):
            ...
        protocol Bottom(Left, Right):
            pass
        fn read(value: Top) -> int32:
            return value.get()
        fn use(value: Bottom) -> int32:
            return read(value)
        """
    )
    assert list(result["symbols"]["Bottom"].methods) == ["get"]


CYCLE = """
protocol A(B):
    fn a(self) -> int32
protocol B(A):
    pass
protocol C(C):
    pass
"""


def test_cycles() -> None:
    assert errors(CYCLE) == [
        ("E0386", 1, 1, "Protocol 'A' extends itself"),
        ("E0386", 3, 1, "Protocol 'B' extends itself"),
        ("E0386", 5, 1, "Protocol 'C' extends itself"),
    ]


def test_growing_generic_cycle_ends() -> None:
    assert errors("protocol A[T](A[list[T]]):\n    fn a(self) -> T\n") == [
        ("E0386", 1, 1, "Protocol 'A' extends itself")
    ]


@pytest.mark.parametrize(
    ("body", "line", "column", "name"),
    [
        ("protocol C(A, B):\n    pass", 6, 1, "get"),
        ("protocol C(A):\n    fn get(self, at: int32) -> int32", 7, 5, "get"),
        ("protocol C(A):\n    size: string", 7, 5, "size"),
        ("protocol C(A):\n    fn size(self) -> int32", 7, 5, "size"),
        ("protocol C(A):\n    static fn get() -> int32", 7, 12, "get"),
    ],
)
def test_two_meanings_of_a_name(body: str, line: int, column: int, name: str) -> None:
    source = (
        f"protocol A:\n    fn get(self) -> int32\n    size: int32\nprotocol B:\n    fn get(self) -> string\n{body}\n"
    )
    assert errors(source) == [("E0386", line, column, f"Protocol 'C' gets two different requirements named '{name}'")]
    assert helps(source) == ["A type could never have both. Rename one of them"]


@pytest.mark.parametrize(
    ("parents", "code", "message"),
    [
        ("Nope", "E0361", "Unknown protocol 'Nope'"),
        ("Kind", "E0372", "Protocol 'P' can extend only protocols, and 'Kind' is not one"),
        ("int32", "E0372", "Protocol 'P' can extend only protocols, and 'int32' is not one"),
        ("list[int32]", "E0372", "Protocol 'P' can extend only protocols, and 'list[int32]' is not one"),
        ("{ x: int32 }", "E0372", "Protocol 'P' can extend only protocols, and '{x: int32}' is not one"),
        ("Box", "E0372", "Generic protocol bound 'Box' expects 1 argument(s), got 0"),
        ("Box[Nope]", "E0361", "Unknown type 'Nope'"),
        ("A, A", "E0386", "Protocol 'P' names the parent 'A' twice"),
    ],
)
def test_parents_that_are_not_protocols(parents: str, code: str, message: str) -> None:
    source = f"""
class Kind:
    size: int32 = 0
protocol A:
    fn a(self) -> int32
protocol Box[T]:
    fn get(self) -> T
protocol P({parents}):
    fn own(self) -> int32
"""
    found = errors(source)
    assert [(item[0], item[1], item[3]) for item in found] == [(code, 7, message)]


BASE = """
protocol Named:
    fn name(self) -> string
protocol Aged:
    fn age(self) -> int32
protocol Person(Named, Aged):
    pass
protocol Default:
    static fn default() -> Self
class Cat:
    pub fn name(self) -> string:
        return 'cat'
    pub fn default(self) -> Cat:
        return self
class Bob:
    pub fn name(self) -> string:
        return 'bob'
    pub fn age(self) -> int32:
        return 3
    pub static fn default() -> Bob:
        return Bob()
fn named[T: Named](value: T) -> string:
    return value.name()
fn both[T: Named & Aged](value: T) -> string:
    return named(value)
fn person[T: Person](value: T) -> string:
    return both(value)
"""
FIRST = BASE.strip().count("\n") + 2


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("let value: Person = Cat()", ("E0305", "Protocol 'Aged' requires method 'age'")),
        ("print(both(Cat()))", ("E0304", "Protocol 'Aged' requires method 'age'")),
        ("print(person(Cat()))", ("E0304", "Protocol 'Aged' requires method 'age'")),
        ("print(both(3))", ("E0304", "Type 'int32' does not conform to protocol 'Named'")),
        ("let value: Named = Bob()\n    let other: Person = value", ("E0305", "Type 'Named' does not conform to protocol 'Person'")),
    ],
)  # fmt: skip
def test_values_that_miss_a_parent(code: str, expected: tuple[str, str]) -> None:
    found = errors(f"{BASE}fn main() -> None:\n    {code}\n")
    assert [(item[0], item[3]) for item in found] == [expected]
    assert found[0][1] == FIRST + 1 + code.count("\n")


@pytest.mark.parametrize(
    ("bound", "call", "missing"),
    [("Named", "both", "Aged"), ("Aged", "named", "Named"), ("Named & Aged", "person", "Person"), ("Named", "made", "Default")],
)  # fmt: skip
def test_a_type_parameter_passed_on_needs_every_bound(bound: str, call: str, missing: str) -> None:
    source = f"""{BASE}fn made[T: Named & Default](value: T) -> string:
    return value.name()
fn outer[T: {bound}](value: T) -> string:
    return {call}(value)
"""
    assert errors(source) == [
        ("E0304", FIRST + 3, 12, f"Type 'T' does not conform to protocol '{missing}'"),
    ]
    assert helps(source) == [f"Use a type that satisfies protocol '{missing}'"]


@pytest.mark.parametrize(
    ("bound", "code", "message"),
    [
        ("Named & Nope", "E0361", "Unknown protocol bound 'Nope'"),
        ("Named & Cat", "E0372", "Type bound 'Cat' is not a protocol"),
        ("Named & int32", "E0372", "Type bound 'int32' is not a protocol"),
        ("Named & Named", "E0386", "Bound 'Named' is repeated"),
    ],
)
def test_bound_lists_that_are_not_protocols(bound: str, code: str, message: str) -> None:
    assert errors(f"{BASE}fn odd[T: {bound}](value: T) -> None:\n    print(1)\n") == [(code, FIRST, 19, message)]


def test_bounds_that_no_type_can_satisfy() -> None:
    source = """
    protocol A:
        fn get(self) -> int32
    protocol B:
        fn get(self) -> string
    fn odd[T: A & B](value: T) -> None:
        print(1)
    """
    assert errors(source) == [("E0386", 5, 11, "Protocol 'A & B' gets two different requirements named 'get'")]


def test_a_method_can_repeat_the_bounds_that_it_overrides() -> None:
    """The bounds of an override were compared as nodes, so a bound with type arguments never matched."""
    analyze(
        """
        protocol Box[T]:
            fn get(self) -> T
        protocol Named:
            fn name(self) -> string
        class A:
            pub fn read[C: Box[int32] & Named, D: Box[int32]](self, value: C, other: D) -> int32:
                return value.get()
        class B(A):
            pub override fn read[C: Box[int32] & Named, D: Box[int32]](self, value: C, other: D) -> int32:
                return other.get()
        """
    )


def test_a_bound_can_name_another_type_parameter() -> None:
    source = """
    protocol Box[T]:
        fn get(self) -> T
    class Number:
        pub fn get(self) -> int32:
            return 4
    fn first[T, C: Box[T]](value: C, other: T) -> T:
        return value.get()
    class Reader[T]:
        pub fn read[C: Box[T]](self, value: C) -> T:
            return value.get()
    fn main() -> None:
        print(first(Number(), 3))
        print(Reader[int32]().read(Number()))
    """
    analyze(source)
    wrong = source.replace("first(Number(), 3)", "first(Number(), 'a')").replace("Reader[int32]", "Reader[string]")
    assert [(item[0], item[1], item[3]) for item in errors(wrong)] == [
        ("E0304", 12, "Protocol 'Box' method 'get' has incompatible signature"),
        ("E0304", 13, "Protocol 'Box' method 'get' has incompatible signature"),
    ]


STATIC = "Protocol 'Default' has a static method, so it can only be a bound"


@pytest.mark.parametrize(
    ("code", "line", "column"),
    [
        ("fn use(value: Default) -> None:\n    print(1)", 0, 15),
        ("fn use(value: list[Default]) -> None:\n    print(1)", 0, 20),
        ("fn use() -> Option[Default]:\n    return None", 0, 20),
        ("class Use:\n    item: Option[Default] = None", 1, 18),
        ("class Use:\n    item: Default", 1, 11),
        ("protocol Use:\n    fn take(self, value: Default) -> None", 1, 26),
        ("protocol Use:\n    fn give(self) -> list[Default]", 1, 27),
        ("protocol Use:\n    item: Default", 1, 11),
        ("fn main() -> None:\n    let value: Default = Bob()", 1, 16),
        ("fn main() -> None:\n    let read = lambda value: Default => 1", 1, 30),
    ],
)
def test_a_protocol_with_a_static_member_is_only_a_bound(code: str, line: int, column: int) -> None:
    source = f"{BASE}{code}\n"
    assert errors(source) == [("E0386", FIRST + line, column, STATIC)]
    assert helps(source) == ["Use a type parameter: [T: Default]"]


def test_the_static_member_of_a_parent_counts() -> None:
    source = f"{BASE}protocol More(Default):\n    pass\nfn use(value: list[More]) -> None:\n    print(1)\n"
    assert [item[3] for item in errors(source)] == ["Protocol 'More' has a static method, so it can only be a bound"]


@pytest.mark.parametrize(
    ("bound", "code", "expected", "advice"),
    [
        ("Named", "T.default()", ("E0362", "Type parameter 'T' has no static method 'default'"), "Give 'T' a bound that requires `static fn default(...)`"),
        ("Named & Default", "T.name()", ("E0368", "Method 'name' must be called on a value of type 'T'"), None),
        ("Named & Default", "value.default()", ("E0368", "Static method 'default' must be called on its type"), "Write `T.default(...)`"),
        ("Default", "T.default(1)", ("E0306", "'default' expects 0 arguments, got 1"), "Provide 0 arguments"),
        ("Default", "T.size", ("E0362", "Type parameter 'T' has no static method 'size'"), "Give 'T' a bound that requires `static fn size(...)`"),
    ],
)  # fmt: skip
def test_static_calls(bound: str, code: str, expected: tuple[str, str], advice: str | None) -> None:
    source = f"{BASE}fn use[T: {bound}](value: T) -> None:\n    let made = {code}\n"
    assert [(item[0], item[3]) for item in errors(source)] == [expected]
    assert helps(source) == [advice]


def test_a_class_needs_the_static_method_and_not_an_instance_one() -> None:
    source = f"{BASE}fn use[T: Default](value: T) -> None:\n    print(1)\nfn main() -> None:\n    use(Cat())\n"
    assert [(item[0], item[3]) for item in errors(source)] == [
        ("E0304", "Protocol 'Default' requires a static method 'default'")
    ]


def test_an_unbounded_type_parameter_has_no_static_methods() -> None:
    assert [item[:1] + item[3:] for item in errors("fn use[T](value: T) -> None:\n    T.make()\n")] == [
        ("E0362", "Type parameter 'T' has no static method 'make'")
    ]


def test_a_static_requirement_performs_no_effects() -> None:
    source = """
    effect Log:
        fn log(text: string) -> None:
            ...
    protocol Made:
        static fn make() -> Self & {Log}
    """
    assert errors(source) == [("E0386", 5, 12, "Static requirement 'make' cannot perform effects")]


def chain(levels: int) -> str:
    """Return protocols where each one extends the last and adds a method, and a class that satisfies them."""
    protocols = "".join(
        f"protocol P{level}(P{level - 1}):\n    fn m{level}(self) -> int32\n" for level in range(1, levels)
    )
    methods = "".join(f"    pub fn m{level}(self) -> int32:\n        return 1\n" for level in range(levels))
    return (
        f"protocol P0:\n    fn m0(self) -> int32\n{protocols}class C:\n{methods}"
        f"fn main() -> None:\n    let low: P{levels - 1} = C()\n    let top: P0 = low\n    print(top.m0())\n"
    )


def diamonds(levels: int) -> str:
    """Return levels of two protocols, each of which extends both protocols of the level above."""
    protocols = "".join(
        f"protocol {side}{level}(L{level - 1}, R{level - 1}):\n    pass\n"
        for level in range(1, levels)
        for side in "LR"
    )
    return (
        f"protocol L0:\n    fn m(self) -> int32\nprotocol R0(L0):\n    pass\n{protocols}"
        "class C:\n    pub fn m(self) -> int32:\n        return 1\n"
        f"fn main() -> None:\n    let low: L{levels - 1} = C()\n    let top: L0 = low\n    print(top.m())\n"
    )


@pytest.mark.parametrize("program", [chain, diamonds])
def test_deep_parents_are_checked_once(program, monkeypatch) -> None:
    levels = 30
    checks = 0
    check = SemanticAnalyzer._validate_protocol_methods

    def counted(*arguments, **options):
        nonlocal checks
        checks += 1
        assert checks < 10 * levels, "the check of a child checks the parents of each parent again"
        return check(*arguments, **options)

    monkeypatch.setattr(SemanticAnalyzer, "_validate_protocol_methods", counted)
    analyze(program(levels))


OWN_BOUND = """
protocol Named:
    fn name(self) -> string
protocol Aged(Named):
    age: int32
protocol Same:
    fn same(self, other: Self) -> bool
fn name[T: Named](value: T) -> string:
    return value.name()
fn same[T: Same](value: T) -> bool:
    return value.same(value)
fn go(named: Named, aged: Aged, same_value: Same) -> None:
"""


def test_a_protocol_value_satisfies_the_bounds_of_its_protocol() -> None:
    analyze(f"{OWN_BOUND}    print(name(named))\n    print(name(aged))\nfn main() -> None:\n    return\n")


def test_two_values_of_a_protocol_can_have_different_types() -> None:
    [error] = failures(f"{OWN_BOUND}    print(same(same_value))\nfn main() -> None:\n    return\n")
    assert (error.code, error.message) == ("E0304", "Type 'Same' does not conform to protocol 'Same'")
    assert error.note == "A method takes another 'Self', and two values of 'Same' can have different types"
