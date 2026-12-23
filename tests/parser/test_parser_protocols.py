import pytest

from src.lexer import TokenAnnotationTypes
from src.parser import ASTType


def test_protocol_declaration_preserves_name_and_self_method(parse) -> None:
    ast = parse("protocol Comparable:\n    fn compare(self, other: Self) -> int32:\n        ...\n")

    protocol = ast["body"][0]
    assert protocol.type == ASTType.PROTOCOL_DECLARATION
    assert protocol.value.name == "Comparable"
    method = protocol.children[0]
    assert method.type == ASTType.PROTOCOL_METHOD
    assert method.value.fn.name == "compare"
    assert [param.name for param in method.value.fn.params] == ["self", "other"]
    assert method.value.fn.params[1].type_name == "Self"
    assert method.value.fn.return_type == TokenAnnotationTypes.INT32
    assert method.children == []


@pytest.mark.parametrize("marker", ["...", "pass"])
def test_protocol_method_accepts_explicit_stub(parse, marker: str) -> None:
    ast = parse(f"protocol Reader:\n    fn read(self) -> string:\n        {marker}\n")
    assert ast["body"][0].children[0].children == []


def test_protocol_method_accepts_bodyless_signature(parse) -> None:
    ast = parse("protocol Reader:\n    fn read(self) -> string\n")
    assert ast["body"][0].children[0].children == []


@pytest.mark.parametrize(
    "method",
    [
        "fn read(self) -> string:",
        "fn read(self) -> string:\n        return 'value'",
        "fn read(self) -> string:\n        ...\n        pass",
    ],
)
def test_protocol_method_rejects_missing_or_executable_stub(parse, method: str) -> None:
    with pytest.raises(ExceptionGroup, match="Parsing errors occurred"):
        parse(f"protocol Reader:\n    {method}\n")


def test_protocol_declaration_preserves_generic_associated_type_and_field(parse) -> None:
    ast = parse(
        "protocol Container[T]:\n    type Item\n    length: int32\n    fn get(self, index: int32) -> T:\n        ...\n"
    )

    protocol = ast["body"][0]
    assert protocol.value.name == "Container"
    assert protocol.value.type_parameters == ("T",)
    assert protocol.children[0].type == ASTType.PROTOCOL_ASSOCIATED_TYPE
    assert protocol.children[0].value.name == "Item"
    field = protocol.children[1]
    assert field.type == ASTType.PROTOCOL_FIELD
    assert field.value.name == "length"
    assert field.value.attr_type == TokenAnnotationTypes.INT32
    assert protocol.children[2].value.fn.return_type_name == "T"


def test_declarations_preserve_bounded_type_parameter_metadata(parse) -> None:
    ast = parse(
        "protocol Sized:\n"
        "    length: int32\n"
        "\n"
        "fn use[T: Sized](value: T) -> T:\n"
        "    return value\n"
        "\n"
        "class Box[T: Sized]:\n"
        "    value: T\n"
        "\n"
        "protocol Wrapped[T: Sized]:\n"
        "    value: T\n"
    )

    function, cls, protocol = ast["body"][1], ast["body"][2], ast["body"][3]
    assert function.value.type_parameter_bounds == ("Sized",)
    assert cls.metadata["type_parameter_bounds"] == ("Sized",)
    assert protocol.value.type_parameters == ("T",)
    assert protocol.metadata["type_parameter_bounds"] == ("Sized",)


def test_declarations_preserve_parameterized_bound_metadata(parse) -> None:
    ast = parse(
        "protocol Container[T]:\n    value: T\n\nfn use[U: Container[int32]](value: U) -> U:\n    return value\n"
    )

    function = ast["body"][1]
    bound = function.value.type_parameter_bounds[0]
    assert bound.type == ASTType.GENERIC_TYPE
    assert bound.value == "Container"
    assert bound.children[0].value == TokenAnnotationTypes.INT32


def test_declarations_parse_type_expression_bounds(parse) -> None:
    ast = parse(
        "protocol Sized:\n    length: int32\n\nfn use[T: union[Sized, string]](value: T) -> T:\n    return value\n"
    )

    bound = ast["body"][1].value.type_parameter_bounds[0]
    assert bound.type == ASTType.GENERIC_TYPE
    assert bound.value == "union"


def test_protocol_parents_and_static_methods(parse) -> None:
    ast = parse(
        "protocol Shown(Named, app.Source[int32]):\n    static fn make(count: int32) -> Self\n    fn show(self) -> string\n"
    )

    protocol = ast["body"][0]
    assert [(parent.type, parent.value) for parent in protocol.value.parents] == [
        (ASTType.IDENTIFIER, "Named"),
        (ASTType.GENERIC_TYPE, "app.Source"),
    ]
    assert [(method.value.fn.name, method.value.is_static) for method in protocol.children] == [
        ("make", True),
        ("show", False),
    ]


@pytest.mark.parametrize("body", ["pass", "..."])
def test_protocol_that_only_joins_its_parents(parse, body: str) -> None:
    protocol = parse(f"protocol Both(A, B):\n    {body}\n")["body"][0]
    assert len(protocol.value.parents) == 2
    assert protocol.children == []


def test_several_bounds(parse) -> None:
    bound = parse("fn use[T: Named & Source[int32], U](value: T) -> None:\n    pass\n")["body"][0]
    first, second = bound.value.type_parameter_bounds
    assert first.type == ASTType.BOUND_LIST
    assert first.value == "Named & Source[int32]"
    assert [child.value for child in first.children] == ["Named", "Source"]
    assert second is None


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("protocol A():\n    pass\n", "Expected a type but got ')'"),
        ("protocol A(B:\n    pass\n", "Expected ')' but got ':'"),
        ("protocol A(B,):\n    pass\n", "Expected a type but got ')'"),
        ("protocol A:\n    static size: int32\n", "Expected 'fn' but got 'size'"),
        ("protocol A:\n    static fn make(self) -> Self\n", "Expected a name but got 'self'"),
        ("fn use[T: A &](value: T) -> None:\n    pass\n", "Expected a type but got ']'"),
        ("fn use[T: & A](value: T) -> None:\n    pass\n", "Expected a type but got '&'"),
    ],
)
def test_parents_statics_and_bounds_that_do_not_parse(parse, source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        parse(source)
    assert [message in str(error) for error in caught.value.exceptions] == [True]
