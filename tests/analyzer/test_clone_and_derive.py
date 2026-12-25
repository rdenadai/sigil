"""What `clone` and `@derive` accept, and the errors of the rest."""

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors
from tests.analyzer.test_core_protocols import analyze, failure

# Coverage: docs/examples/03-advanced/16i-clone-and-derive.sl

PLAIN = "class Plain:\n    pub x: int32 = 1\n\n"
POINT = "@derive(Cloneable)\nclass Point:\n    pub x: int32 = 1\n\n"
MAIN = "fn main() -> None:\n    print(1)\n"
BOX = """
class Plain:
    pub x: int32 = 1

@derive(Equatable, Hashable, Comparable, Cloneable, Stringable)
class Box[T]:
    pub value: T
    fn new(self, value: T) -> None:
        self.value = value

"""


def in_main(before: str, *lines: str) -> str:
    return before + "fn main() -> None:\n" + "".join(f"    {line}\n" for line in lines)


@pytest.mark.parametrize(
    ("value", "note"),
    [
        ("Plain()", "'Plain' has no method 'clone'"),
        ("[Plain()]", "'Plain' has no method 'clone'"),
        ("{'a': [Plain()]}", "'Plain' has no method 'clone'"),
        ("lambda x: int32 => x + 1", "A function has no copy: it can hold variables that change"),
        ("(1, lambda x: int32 => x + 1)", "A function has no copy: it can hold variables that change"),
        ("iter([1])", "An iterator has no copy: reading it changes it"),
        ("any(1, 2)", None),
    ],
)
def test_a_value_without_a_copy(value: str, note: str | None) -> None:
    error = failure(in_main(PLAIN, f"let copy = clone({value})"))
    assert (error.code, error.note) == ("E0305", note)


@pytest.mark.parametrize(
    "value",
    ["1", "'a'", "true", "(1, [Plain()])", "[1]", "{1}", "{1: [2]}", "![1]", "0..3", "Point()", "[[Point()]]", "1i"],
)
def test_a_copy_has_the_type_of_the_value(value: str) -> None:
    analyze(in_main(PLAIN + POINT, f"let copy = {value}", "copy := clone(copy)", "copy := (copy).clone()"))


@pytest.mark.parametrize(
    ("method", "note"),
    [
        (
            "clone(self, deep: bool) -> Plain",
            "'Plain.clone' does not have the signature that the built-in operation calls",
        ),
        ("clone(self) -> int32", "'Plain.clone' does not have the signature that the built-in operation calls"),
        (
            "clone(self) -> Plain & {Ask}",
            "'Plain.clone' performs Ask, and the runtime calls it where no handler can run",
        ),
    ],
)
def test_a_method_that_clone_cannot_call(method: str, note: str) -> None:
    body = "return 1" if "int32" in method else "return Plain()"
    source = (
        f"effect Ask:\n    fn ask() -> bool:\n        ...\n\nclass Plain:\n    pub fn {method}:\n        {body}\n\n"
    )
    error = failure(in_main(source, "let copy = clone(Plain())"))
    assert (error.code, error.note) == ("E0305", note)


def test_clone_in_generic_code_needs_the_bound() -> None:
    error = failure("fn twice[T](x: T) -> T:\n    return clone(x)\n\n" + MAIN)
    assert (error.code, error.help) == ("E0305", "Declare it as [T: Cloneable]")
    analyze("fn twice[T: Cloneable](x: T) -> T:\n    return clone(x)\n\n" + in_main("", "print(twice([1]))"))


def test_a_program_can_use_the_name_clone() -> None:
    analyze("fn clone(x: int32) -> string:\n    return string(x)\n\n" + in_main("", "let a: string = clone(1)"))


@pytest.mark.parametrize("word", ["linear", "affine"])
@pytest.mark.parametrize("call", ["clone(point)", "point.clone()"])
def test_a_variable_with_one_owner_has_no_copy(word: str, call: str) -> None:
    source = (
        "@derive(Cloneable)\nclass Point:\n    x: int32 = 1\n    @finishes\n    pub fn close(self) -> None:\n"
        "        print(1)\n\n"
    )
    error = failure(in_main(source, f"{word} let point = Point()", f"let copy = {call}", "point.close()"))
    assert (error.code, error.message) == ("E0395", f"`point` is {word} and cannot have a copy")


def test_a_subclass_needs_its_own_clone() -> None:
    child = "class Child(Point):\n    y: int32 = 1\n\n"
    error = failure(POINT + child + MAIN)
    assert (error.code, error.message) == ("E0377", "Class 'Child' inherits 'clone', which gives an object of 'Point'")
    analyze(POINT + "@derive(Cloneable)\n" + child + in_main("", "let child: Child = Child().clone()"))
    analyze(POINT + "abstract " + child + MAIN)


def test_only_clone_overrides_with_its_own_class() -> None:
    source = (
        "class A:\n    pub fn copy(self) -> A:\n        return A()\n\n"
        "class B(A):\n    pub override fn copy(self) -> B:\n        return B()\n\n"
    )
    assert failure(source + MAIN).code == "E0377"
    analyze(source.replace("copy", "clone") + MAIN)


@pytest.mark.parametrize(
    ("protocol", "field", "note"),
    [
        ("Cloneable", "Plain = Plain()", "'Plain' has no method 'clone'"),
        ("Comparable", "Plain = Plain()", "'Plain' has no method 'compare'"),
        ("Comparable", "list[int32] = [1]", "Values of type list[int32] have no order"),
        ("Hashable", "list[int32] = [1]", "Values of type list[int32] cannot be hashed"),
        ("Stringable", "Callable[int32, int32] = lambda x: int32 => x", "A function has no text"),
    ],
)
def test_a_field_without_the_protocol(protocol: str, field: str, note: str) -> None:
    error = failure(f"{PLAIN}@derive({protocol})\nclass Point:\n    x: int32 = 1\n    y: {field}\n\n{MAIN}")
    message = f"'Point' cannot derive {protocol}: the field 'y' does not have it"
    assert (error.code, error.message, error.line, error.note) == ("E0410", message, 7, note)


def test_an_inherited_field_without_the_protocol_is_an_error_at_the_attribute() -> None:
    source = "class Base:\n    x: list[int32] = [1]\n\n@derive(Comparable)\nclass Point(Base):\n    y: int32 = 1\n\n"
    error = failure(source + MAIN)
    assert (error.code, error.line) == ("E0410", 4)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@derive(Printable)\nclass A:\n    x: int32 = 1\n", "'Printable' cannot be derived"),
        ("@derive(Equatable)\nrecord A:\n    x: int32\n", "Every record is Equatable already"),
        ("@derive(Cloneable)\nenum A:\n    B\n", "Every enum is Cloneable already"),
        (
            "@derive(Equatable, Cloneable, Equatable)\nclass A:\n    x: int32 = 1\n",
            "'Equatable' is already in this @derive",
        ),
        ("@derive(Comparable, Comparable)\nrecord A:\n    x: int32\n", "'Comparable' is already in this @derive"),
        (
            "@derive(Comparable)\nrecord A:\n    x: list[int32]\n",
            "'A' cannot derive Comparable: the field 'x' does not have it",
        ),
        (
            "@derive(Comparable)\nenum A:\n    B { x: {int32} }\n".replace("{int32}", "set[int32]"),
            "'A' cannot derive Comparable: the field 'x' does not have it",
        ),
        ("@derive(Cloneable)\nabstract class A:\n    x: int32 = 1\n", "'A' is abstract, so it has no objects to copy"),
        (
            "@derive(Hashable)\nclass A:\n    pub fn equals(self, other: A) -> bool:\n        return true\n",
            "'A' declares 'equals', so its 'hash' cannot be derived",
        ),
        (
            "@derive(Equatable)\nclass A:\n    x: int32 = 1\n\n@derive(Equatable)\nclass B(A):\n    y: int32 = 1\n",
            "'B' cannot derive 'equals', which it inherits from 'A'",
        ),
    ],
)
def test_what_cannot_be_derived(source: str, message: str) -> None:
    error = failure(f"{source}\n{MAIN}")
    assert (error.code, error.message) == ("E0410", message)


@pytest.mark.parametrize(
    "declaration",
    [
        "record A:\n    x: list[int32] = [1]",
        "class A:\n    pub x: list[int32] = [1]",
        "class A[T]:\n    pub x: list[T] = []",
    ],
)
def test_a_failed_derive_is_one_error(tmp_path: Path, declaration: str) -> None:
    value = "A {}" if declaration.startswith("record") else "A[int32]()" if "[T]" in declaration else "A()"
    uses = f"let all_ = [{value}]", "all_.sort()", f"print({value} < {value})"
    found = errors(tmp_path, in_main(f"@derive(Comparable)\n{declaration}\n\n", *uses))
    assert [message for _, _, message in found] == ["'A' cannot derive Comparable: the field 'x' does not have it"]


def test_a_method_of_the_class_wins() -> None:
    source = "@derive(Stringable, Equatable)\nclass A:\n    pub fn to_string(self) -> string:\n        return 'a'\n\n"
    analyze(in_main(source, "print(A())", "print(A() == A())"))


def test_a_derived_method_reads_the_private_fields_of_a_base() -> None:
    source = (
        "class Base:\n    secret: int32 = 1\n\n@derive(Equatable, Comparable)\nclass A(Base):\n    x: int32 = 1\n\n"
    )
    analyze(in_main(source, "print(A() < A())"))


@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("let a = clone(Box(Plain()))", "E0305"),
        ("let a = Box(Plain()).clone()", "E0305"),
        ("let a = copied(Box(Plain()))", "E0304"),
        ("let a: Cloneable = Box(Plain())", "E0305"),
        ("let a = hash(Box([1]))", "E0305"),
        ("let a = {Box([1])}", "E0305"),
        ("let a = Box([1]) < Box([2])", "E0300"),
        ("let a = Box([1]).compare(Box([2]))", "E0305"),
        ("print(Box(lambda x: int32 => x))", "E0300"),
    ],
)
def test_a_type_argument_without_the_protocol(statement: str, code: str) -> None:
    copied = "fn copied[T: Cloneable](x: T) -> T:\n    return x.clone()\n\n"
    assert failure(in_main(BOX + copied, statement)).code == code


def test_a_type_argument_with_the_protocol() -> None:
    analyze(
        in_main(BOX, "let a = clone(Box([1]))", "print(Box(1) < Box(2))", "print({Box('a')})", "print(Box(Plain()))")
    )


@pytest.mark.parametrize(
    ("method", "code"),
    [
        ("equals(self, other: A) -> bool", "a == b"),
        ("hash(self) -> int64", "hash(x)"),
        ("compare(self, other: A) -> int32", "a < b"),
        ("contains(self, value: int32) -> bool", "x in values"),
        ("clone(self) -> A", "clone(x)"),
        ("to_string(self) -> string", "print(x)"),
    ],
)
def test_a_core_method_cannot_finish_its_object(method: str, code: str) -> None:
    name = method.partition("(")[0]
    message = f"'{name}' cannot have @finishes, because `{code}` calls it"
    value = {"bool": "true", "int64": "1", "int32": "1", "A": "A()", "string": "'a'"}[method.rpartition(" ")[2]]
    found = failure(f"class A:\n    @finishes\n    pub fn {method}:\n        return {value}\n\n{MAIN}")
    assert (found.code, found.message) == ("E0411", message)
    found = failure(f"protocol P:\n    @finishes\n    fn {method.replace('A', 'Self')}\n\n{MAIN}")
    assert (found.code, found.message) == ("E0411", message)


def test_another_signature_can_finish_its_object() -> None:
    analyze(f"class A:\n    @finishes\n    pub fn clone(self, x: int32) -> int32:\n        return x\n\n{MAIN}")


def test_a_pure_function_changes_its_clone_only(tmp_path: Path) -> None:
    change = "pure fn f(p: Point) -> int32:\n    let copy = {}\n    copy.x := 2\n    return copy.x\n\n"
    assert errors(tmp_path, POINT + change.format("clone(p)") + MAIN) == []
    assert errors(tmp_path, POINT + change.format("p") + MAIN) != []
    itself = "class Point:\n    pub x: int32 = 1\n    pub fn clone(self) -> Point:\n        return self\n\n"
    assert errors(tmp_path, itself + change.format("clone(p)") + MAIN) != []


@pytest.mark.parametrize(
    ("declaration", "value", "note"),
    [
        (
            "record Pair[T]:\n    first: T\n",
            "Pair[list[int32]] { first: [1] }",
            "Field 'Pair.first': Values of type list[int32] have no order",
        ),
        (
            "enum Maybe[T]:\n    Nothing\n    Just { value: T }\n",
            "Maybe[bool].Nothing",
            "Field 'Just.value': Values of type bool have no order",
        ),
    ],
)
def test_the_order_of_a_generic_record_names_the_field_without_one(declaration: str, value: str, note: str) -> None:
    error = failure(f"@derive(Comparable)\n{declaration}\n" + in_main("", f"let a = {value}", "print(a < a)"))
    assert (error.code, error.note) == ("E0300", note)


def test_a_wrong_field_of_a_base_is_the_only_error_of_a_derive(tmp_path: Path) -> None:
    source = in_main(
        "class Base:\n    x: int32 = 'a'\n@derive(Comparable, Cloneable)\nclass Point(Base):\n    y: int32 = 1\n",
        "print(Point().compare(Point().clone()))",
    )
    assert errors(tmp_path, source) == [("E0300", 2, "Cannot assign string to int32")]
