"""Which classes compare and hash with their own methods, and the errors of the others."""

from pathlib import Path
from textwrap import dedent

import pytest

from tests.analyzer.purity.programs import errors
from tests.analyzer.test_core_protocols import analyze, failure

# Coverage: docs/examples/03-advanced/16f-equality-and-hashing.sl

EQUALS = "Declare it as `fn equals(self, other: Self) -> bool`, or give the method another name"
HASH = "Declare `fn hash(self) -> int64`, equal for equal objects"
NO_HASH = "'Key' has 'equals' and no 'hash': a set would lose equal objects with different hashes"
ONLY_EQUALS = """
class Key:
    pub fn equals(self, other: Self) -> bool:
        return true
"""
OTHER = """
class Key:
    pub fn equals(self, other: string) -> bool:
        return true
fn same[T](a: T, b: T) -> bool:
    return a == b
"""


def error_in_main(classes: str, statement: str):
    error = failure(f"{dedent(classes)}\nfn main() -> None:\n    let key = Key()\n    {statement}\n")
    return error.code, error.message, error.note, error.help


@pytest.mark.parametrize(
    ("statement", "kind"),
    [
        ("print(key == key)", "Key"),
        ("print(key != key)", "Key"),
        ("print(key in [key])", "Key"),
        ("print([key].contains(key))", "Key"),
        ("print({1: key}.contains(key, by=MapPart.Value))", "Key"),
        ("print((key, 1) == (key, 1))", "tuple[Key, int32]"),
        ("print([[key]] == [[key]])", "list[list[Key]]"),
        ("print(same(key, key))", "Key"),
    ],
)
def test_a_method_with_another_signature_is_not_the_equality(statement: str, kind: str) -> None:
    note = "'Key.equals' does not have the signature that the built-in operation calls"
    assert error_in_main(OTHER, statement) == ("E0300", f"Cannot compare values of type {kind}", note, EQUALS)


def test_identity_does_not_need_the_method() -> None:
    analyze(
        f"{dedent(OTHER)}\nfn main() -> None:\n    let key = Key()\n    print(key is key)\n    print(key.equals('a'))\n"
    )


@pytest.mark.parametrize(
    ("statement", "use", "kind"),
    [
        ("print({key}.len())", "Set element", "Key"),
        ("let keys: set[Key] = {}", "Set element", "Key"),
        ("let table: map[tuple[Key, int32], int32] = {}", "Map key", "Key"),
        ("print(hash(key))", "Hashed value", "Key"),
        ("print(hash((1, key)))", "Hashed value", "Key"),
        ("print(count(key))", "Set element", "Key"),
        ("print(code(key))", "Hashed value", "Key"),
    ],
)
def test_equals_without_hash_makes_no_key(statement: str, use: str, kind: str) -> None:
    helpers = """
fn count[T](value: T) -> int64:
    let values = {value}
    return values.len()
fn code[T](value: T) -> int64:
    return hash(value)
"""
    message = f"{use} type '{kind}' is not hashable"
    assert error_in_main(ONLY_EQUALS + helpers, statement) == ("E0305", message, NO_HASH, HASH)


@pytest.mark.parametrize("statement", ["print({items}.len())", "print(hash(items))", "print(need(items))"])
@pytest.mark.parametrize(("element", "value"), [("list[int32]", "[1]"), ("Key", "Key()")])
def test_a_persistent_collection_is_a_key_only_with_its_elements(
    tmp_path: Path, statement: str, element: str, value: str
) -> None:
    source = dedent(f"""
        from std.data.collections import PersistentVector
        fn need[T: Hashable](value: T) -> int64:
            return value.hash()
        fn main() -> None:
            let items = PersistentVector[{element}]([{value}])
            {statement}
    """)
    ((code, _, message),) = errors(tmp_path, source.replace("fn need", f"{ONLY_EQUALS}fn need", 1))
    assert code == "E0305"
    assert message.endswith(f"type '{element}' is not hashable")


def test_the_methods_can_follow_the_use_as_a_key() -> None:
    use = "class Registry:\n    pub keys: set[Key] = {}\n"
    analyze(f"{use}{dedent(ONLY_EQUALS)}    pub fn hash(self) -> int64:\n        return 1\n")
    error = failure(use + dedent(ONLY_EQUALS))
    assert (error.code, error.line, error.note) == ("E0305", 2, NO_HASH)


def test_a_bound_asks_for_the_hash() -> None:
    classes = f"{ONLY_EQUALS}fn code[T: Hashable](value: T) -> int64:\n    return value.hash()\n"
    code, message, _, _ = error_in_main(classes, "print(code(key))")
    assert (code, message) == ("E0304", "Protocol 'Hashable' requires method 'hash'")


@pytest.mark.parametrize("equals", ["", "    pub fn equals(self, other: string) -> bool:\n        return true\n"])
def test_hash_needs_equals(equals: str) -> None:
    error = failure(f"class Key:\n{equals}    pub fn hash(self) -> int64:\n        return 1\n")
    assert (error.code, error.message) == ("E0377", "Class 'Key' has 'hash' and no 'equals'")
    assert error.help == "Declare `fn equals(self, other: Self) -> bool` too, or give 'hash' another name"


HASH_BELOW = """class A:
    pub id: int32 = 1
class B(A):
    pub fn equals(self, other: Self) -> bool:
        return true
class C(B):
    pub fn hash(self) -> int64:
        return 5
class D(C):
    pub override fn hash(self) -> int64:
        return 6
"""


def test_hash_belongs_beside_equals() -> None:
    error = failure(HASH_BELOW)
    assert (error.code, error.line) == ("E0377", 7)
    assert error.message == "Class 'C' declares 'hash', and 'B', which declares 'equals', has none"
    assert error.help == "Declare `fn hash(self) -> int64` in 'B', beside 'equals'"


def test_a_subclass_can_override_the_hash() -> None:
    both = "    pub fn equals(self, other: Self) -> bool:\n        return true\n"
    both += "    pub fn hash(self) -> int64:\n        return 5\n"
    analyze(f"class B:\n{both}class C(B):\n    pub override fn hash(self) -> int64:\n        return 6\n")


GENERIC_KEYS = """
fn pairs[T](value: T) -> int64:
    return {(value, 1): 1}.len()
fn outer[T](value: T) -> int64:
    return pairs(value)
fn group[T](value: T) -> int64:
    return {(value, 1)}.len()
class Table[T]:
    pub fn count(self, value: T) -> int64:
        return {value: 1}.len()
class Groups[T]:
    pub static fn total(value: T) -> int64:
        return [{value}].len()
"""


@pytest.mark.parametrize(("value", "kind"), [("Key()", "Key"), ("[1]", "list[int32]")])
@pytest.mark.parametrize(
    ("call", "use"),
    [
        ("pairs({value})", "Map key"),
        ("outer({value})", "Map key"),
        ("group({value})", "Set element"),
        ("Table[{kind}]().count({value})", "Map key"),
        ("Groups[{kind}].total({value})", "Set element"),
    ],
)
def test_a_generic_body_repeats_the_check_of_its_keys(
    tmp_path: Path, call: str, use: str, value: str, kind: str
) -> None:
    main = f"fn main() -> None:\n    print({call.format(value=value, kind=kind)})\n"
    found = errors(tmp_path, ONLY_EQUALS + GENERIC_KEYS + main)
    assert {(code, message) for code, _, message in found} == {("E0305", f"{use} type '{kind}' is not hashable")}


def test_a_hash_with_another_signature_is_an_ordinary_method() -> None:
    analyze(
        """
        class Key:
            pub fn hash(self, text: string) -> string:
                return text
        fn main() -> None:
            print({Key()}.len())
            print(Key().hash('a'))
        """
    )


@pytest.mark.parametrize(
    ("body", "performs"),
    [("perform Log.log('a')\n        return true", "Log"), ("return input() == 'a'", "Blocking")],
)
def test_a_method_that_performs_an_effect_is_not_the_equality(body: str, performs: str) -> None:
    effects = " & {Log}" if performs == "Log" else ""
    classes = f"""
effect Log:
    fn log(text: string) -> None:
        ...
class Key:
    pub fn equals(self, other: Self) -> bool{effects}:
        {body}
"""
    note = f"'Key.equals' performs {performs}, and the runtime calls it where no handler can run"
    assert error_in_main(classes, "print(key == key)") == ("E0300", "Cannot compare values of type Key", note, EQUALS)


def test_an_override_compares_with_the_class_that_declares_the_method() -> None:
    classes = "class Base:\n    pub fn equals(self, other: Self) -> bool:\n        return true\nclass Key(Base):\n"
    analyze(f"{classes}    pub override fn equals(self, other: Base) -> bool:\n        return false\n")
    error = failure(f"{classes}    pub override fn equals(self, other: Self) -> bool:\n        return false\n")
    assert (error.code, error.note) == ("E0377", "The method of 'Base' takes (Base) and returns bool")


@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("print(hash())", "E0306", "hash expects exactly one value"),
        ("print(hash(1, 2))", "E0306", "hash expects exactly one value"),
        ("print(hash([1]))", "E0305", "Hashed value type 'list[int32]' is not hashable"),
        ("print(hash(...(1,)))", "E0381", "hash cannot spread its argument"),
        ("print('a'.equals(1))", "E0307", "Argument 1 expects string, got int32"),
        ("let value: Equatable = Plain()", "E0305", "Protocol 'Equatable' requires method 'equals'"),
        ("let value: Equatable = 1", "E0305", "A value of type int32 cannot become a value of protocol 'Equatable'"),
    ],
)
def test_wrong_uses(statement: str, code: str, message: str) -> None:
    error = failure(f"class Plain:\n    pub size: int32 = 1\nfn main() -> None:\n    {statement}\n")
    assert (error.code, error.message) == (code, message)


@pytest.mark.parametrize(
    ("kind", "bound"),
    [
        ("list[int32]", "Hashable"),
        ("map[string, int32]", "Hashable"),
        ("tuple[int32, list[int32]]", "Hashable"),
        ("Matrix[int32]", "Hashable"),
    ],
)
def test_types_without_the_protocol(kind: str, bound: str) -> None:
    error = failure(
        f"fn need[T: {bound}](value: T) -> None:\n    print(1)\nfn give(value: {kind}) -> None:\n    need(value)\n"
    )
    assert (error.code, error.message) == ("E0304", f"Type '{kind}' does not conform to protocol '{bound}'")


def test_a_function_is_not_equatable() -> None:
    source = """
        fn need[T: Equatable](value: T) -> None:
            print(1)
        fn double(value: int32) -> int32:
            return value * 2
        fn main() -> None:
            need(double)
    """
    assert failure(source).code == "E0304"


def test_a_program_can_have_its_own_names() -> None:
    analyze(
        """
        protocol Equatable:
            fn balance(self) -> int32
        fn hash(text: string) -> int32:
            return 1
        fn both[T: Hashable](value: T) -> bool:
            return value.equals(value)
        fn main() -> None:
            print(hash('a') + 1)
            print(both(1))
        """
    )


def test_a_bound_names_the_method_that_is_missing() -> None:
    source = "fn code[T: Hashable](value: T) -> int64:\n    return hash(value)\nfn main() -> None:\n    code(Key())\n"
    error = failure(dedent(ONLY_EQUALS) + source)
    assert (error.code, error.help) == ("E0304", "Declare `fn hash(self) -> int64` in 'Key'")


def test_a_junction_has_no_hash() -> None:
    error = failure("fn main() -> None:\n    print(hash(any(1, 2)))\n")
    assert (error.code, error.message) == ("E0305", "A junction has no hash")
