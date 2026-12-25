import pytest

from src.lexer import Lexer
from src.lexer.token import TokenAnnotationTypes, TokenLiteral


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("None", TokenLiteral.NONE),
        ("Ellipsis", TokenAnnotationTypes.ELLIPSIS),
        ("Object", TokenAnnotationTypes.OBJECT),
        ("Callable", TokenAnnotationTypes.CALLABLE),
    ],
)
def test_special_types_use_titlecase(source, expected) -> None:
    token = Lexer("types.sl", [source]).tokenize()[0]

    assert token.type == expected


@pytest.mark.parametrize("source", ["none", "ellipsis", "object", "callable"])
def test_special_types_reject_lowercase(source) -> None:
    with pytest.raises(ExceptionGroup) as error:
        Lexer("types.sl", [source]).tokenize()

    assert "Invalid casing" in str(error.value.exceptions[0])


@pytest.mark.parametrize(
    ("source", "spelling"), [("Any", "any"), ("none", "None"), ("SELF", "self"), ("Int", "int"), ("callable", "Callable")]
)
def test_the_error_names_the_right_spelling(source: str, spelling: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        Lexer("types.sl", [source]).tokenize()

    assert f"write '{spelling}', or choose another name" in str(error.value.exceptions[0])


def test_boolean_literals_remain_lowercase() -> None:
    tokens = Lexer("types.sl", ["true false"]).tokenize()

    assert [token.value for token in tokens[:2]] == ["true", "false"]
