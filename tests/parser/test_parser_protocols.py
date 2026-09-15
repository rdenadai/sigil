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
