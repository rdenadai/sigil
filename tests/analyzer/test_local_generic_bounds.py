"""Bounds of generic functions (docs/examples/01-basics/07c-local-functions-captures-and-generics.sl)."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


DECLARATIONS = """protocol Named:
    fn name(self) -> string:
        ...
protocol Source[X]:
    fn get(self) -> X:
        ...
class Sensor:
    pub fn name(self) -> string:
        return 'roof'
    pub fn get(self) -> int32:
        return 3
"""


def _errors(source: str) -> list[tuple[str | None, str]]:
    lines = source.splitlines()
    try:
        SemanticAnalyzer(Parser(Lexer("bounds.sl", lines).tokenize(), lines).parse()).analyze()
    except ExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]  # type: ignore[attr-defined]
    except SemanticError as error:
        return [(error.code, error.message)]
    return []


@pytest.mark.parametrize("local", [True, False])
@pytest.mark.parametrize(
    ("bound", "code", "message"),
    [
        ("Missing", "E0361", "Unknown protocol bound 'Missing'"),
        ("Missing[int32]", "E0361", "Unknown generic type 'Missing'"),
        ("Sensor", "E0361", "Unknown protocol bound 'Sensor'"),
        ("Source", "E0372", "Generic protocol bound 'Source' expects 1 argument(s), got 0"),
        ("Source[int32, int32]", "E0372", "Generic type 'Source' expects 1 argument(s), got 2"),
        ("Named[int32]", "E0372", None),
    ],
)
def test_an_invalid_bound_is_one_error(bound: str, code: str, message: str | None, local: bool) -> None:
    function = f"fn first[U, T: {bound}](a: U, v: T) -> int32:\n    return v.get(0)\n"
    if local:
        body = "".join(f"    {line}\n" for line in function.splitlines())
        source = f"{DECLARATIONS}fn main() -> None:\n{body}    print(first(1, Sensor()))\n"
    else:
        source = f"{DECLARATIONS}{function}fn main() -> None:\n    print(first(1, Sensor()))\n"

    errors = _errors(source)

    assert [error[0] for error in errors] == [code]
    assert message is None or errors[0][1] == message


@pytest.mark.parametrize(
    ("call", "codes"),
    [("label(Sensor())", []), ("label[Sensor](Sensor())", []), ("label(3)", ["E0304"])],
)
def test_calls_of_a_local_function_check_its_bound(call: str, codes: list[str]) -> None:
    source = (
        f"{DECLARATIONS}fn main() -> None:\n    fn label[T: Named](v: T) -> string:\n        return v.name()\n"
        f"    print({call})\n"
    )

    assert [error[0] for error in _errors(source)] == codes
