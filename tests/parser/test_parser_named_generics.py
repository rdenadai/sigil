from src.lexer import Lexer, TokenAnnotationTypes
from src.parser import ASTType, Parser


def parse(source: str) -> dict:
    return Parser(Lexer("named-generics.sl", source.splitlines()).tokenize()).parse()


def test_named_generic_annotation_is_preserved_in_ast() -> None:
    ast = parse("fn main() -> None:\n    let value: Option[int32] = None\n")

    declaration = ast["body"][0].children[0].value
    generic = declaration.declared_type

    assert generic.type == ASTType.GENERIC_TYPE
    assert generic.value == "Option"
    assert generic.children[0].value == TokenAnnotationTypes.INT32


def test_multi_argument_named_generic_annotation_is_preserved() -> None:
    ast = parse("fn main() -> None:\n    let value: Result[int32, string] = None\n")

    generic = ast["body"][0].children[0].value.declared_type

    assert generic.value == "Result"
    assert [child.value for child in generic.children] == [TokenAnnotationTypes.INT32, TokenAnnotationTypes.STRING]


def test_named_generic_function_return_is_preserved() -> None:
    ast = parse("fn compute() -> Result[int32, string]:\n    return None\n")

    declaration = ast["body"][0].value

    assert declaration.return_type == TokenAnnotationTypes.OBJECT
    assert declaration.return_type_name == "Result"
    assert declaration.return_type_node.value == "Result"


def test_named_generic_function_parameter_is_preserved() -> None:
    ast = parse("fn first(values: list[int32]) -> int32:\n    return values[0]\n")

    parameter = ast["body"][0].value.params[0]

    assert parameter.declared_type.type == ASTType.GENERIC_TYPE
    assert parameter.declared_type.value == TokenAnnotationTypes.LIST
