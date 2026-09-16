from src.lexer import TokenAnnotationTypes
from src.parser import ASTType


def test_protocol_declaration_preserves_name_and_self_method(parse) -> None:
    ast = parse("protocol Comparable:\n    fn compare(self, other: Self) -> int32\n")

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


def test_protocol_declaration_preserves_generic_associated_type_and_field(parse) -> None:
    ast = parse("protocol Container[T]:\n    type Item\n    length: int32\n    fn get(self, index: int32) -> T\n")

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


def test_class_preserves_protocol_implementations_and_associated_bindings(parse) -> None:
    ast = parse("class Box:\n    implements Iterator[Item = int32], Comparable\n    value: int32\n")

    declaration = ast["body"][0]
    implementations = declaration.metadata["implements"]
    assert [implementation.value for implementation in implementations] == ["Iterator", "Comparable"]
    iterator = implementations[0]
    assert iterator.type == ASTType.GENERIC_TYPE
    binding = iterator.children[0]
    assert binding.type == ASTType.NAMED_ARGUMENT
    assert binding.value == "Item"
    assert binding.children[0].value == TokenAnnotationTypes.INT32


def test_class_preserves_positional_protocol_type_arguments(parse) -> None:
    ast = parse("class Box:\n    implements Container[int32]\n")

    implementation = ast["body"][0].metadata["implements"][0]
    assert implementation.type == ASTType.GENERIC_TYPE
    assert [argument.value for argument in implementation.children] == [TokenAnnotationTypes.INT32]
