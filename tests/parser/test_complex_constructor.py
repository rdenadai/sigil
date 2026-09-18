"""Parser contract tests for the dedicated complex constructor."""

from typing import Any, Callable

import pytest

from src.parser import ASTType, ParserError

from conftest import find_first


@pytest.mark.parametrize(
    ("source", "real", "imag"),
    [
        ("complex(3)", "3", "0.0"),
        ("complex(3, 4)", "3", "4"),
        ("complex(real=3)", "3", "0.0"),
        ("complex(imag=4)", "0.0", "4"),
        ("complex(imag=4, real=3)", "3", "4"),
    ],
)
def test_complex_constructor_normalizes_components(
    parse: Callable[[str], dict[str, Any]], source: str, real: str, imag: str
) -> None:
    ast = parse(f"fn main() -> None:\n    let value = {source}\n")
    constructor = find_first(ast, ASTType.CAST_EXPRESSION)

    assert constructor is not None
    assert constructor.value == "COMPLEX"
    assert [child.value for child in constructor.children] == [real, imag]


@pytest.mark.parametrize(
    "source",
    [
        "complex()",
        "complex(1, 2, 3)",
        "complex(real=1, real=2)",
        "complex(foo=1)",
        "complex(1, imag=2)",
    ],
)
def test_complex_constructor_rejects_invalid_arguments(parse: Callable[[str], dict[str, Any]], source: str) -> None:
    with pytest.raises(ExceptionGroup) as excinfo:
        parse(f"fn main() -> None:\n    let value = {source}\n")

    assert any(isinstance(error, ParserError) for error in excinfo.value.exceptions)
