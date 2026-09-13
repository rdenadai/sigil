from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("constructors.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_class_new_signature_validates_constructor_call() -> None:
    result = analyze(
        """
        class Counter:
            value: int32 = 0

            fn new(initial: int32) -> Counter:
                return self

        fn main() -> None:
            let counter: Counter = Counter(10)
        """
    )

    assert result["body"]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("Counter()", "expects 1 arguments, got 0"),
        ("Counter('wrong')", "expects int32, got string"),
    ],
)
def test_class_new_signature_rejects_invalid_calls(source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            class Counter:
                fn new(initial: int32) -> Counter:
                    return self

            fn main() -> None:
                let counter: Counter = {source}
            """
        )

    assert any(message in str(item) for item in error.value.exceptions)


def test_class_without_new_has_zero_argument_constructor() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Empty:
                value: int32 = 0

            fn main() -> None:
                let value: Empty = Empty(1)
            """
        )

    assert any("expects 0 arguments, got 1" in str(item) for item in error.value.exceptions)
