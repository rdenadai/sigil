"""A printed counterexample is an expression: pasted into a program, it gives the same value again.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.properties.process import PropertyProcess
from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.properties.programs import counterexample, property_binary, results

pytestmark = [pytest.mark.e2e, E2E_SKIP]

RECORDS = """record Point:
    x: float64
    label: string

record Box[T]:
    value: T
    note: Option[string]

"""

TYPES = [
    "bool",
    "byte",
    "char",
    "string",
    "int8",
    "int32",
    "int64",
    "float32",
    "float64",
    "list[float64]",
    "list[byte]",
    "list[list[string]]",
    "set[int8]",
    "map[string, float32]",
    "map[int64, list[bool]]",
    "array[float32, 3]",
    "tuple[bool, char, float64]",
    "tuple[int8, ...]",
    "Option[float64]",
    "Option[Option[int8]]",
    "Result[byte, string]",
    "Result[None, float32]",
    "Union[int64, float64]",
    "Union[float32, float64, string]",
    "Union[int8, int32, bool]",
    "Union[byte, int64]",
    # Not a list of int32 and float64: a list literal turns every number into float64 first.
    "list[Union[int32, string]]",
    "Option[Union[int32, string]]",
    "list[Option[int32]]",
    "Union[int32, list[float64]]",
]
# Types with a condition; `Low`, `Pair` and `Trio` have no literal, so their text converts.
REFINEMENTS = """type Port = int32 where 1 <= value <= 65535
type Word = string where len(value) > 0
type Rate = float64 where value > 0.0
type Low = byte where value < byte(9)
type Pair = tuple[Port, Word] where true
type Trio = tuple[int8, ...] where len(value) == 3

"""
REFINED = [
    "Port",
    "Word",
    "list[Option[Port]]",
    "map[Word, Port]",
    "Union[Port, string]",
    "Union[Rate, bool]",
    "Rate",
    "Low",
    "Pair",
    "Trio",
    "tuple[Pair, Low]",
    "Union[list[Port], string]",
    "Union[int32, tuple[Port, bool], list[Word]]",
    "Union[list[int8], string]",
    "Result[Rate, Port]",
    "set[Port]",
    "array[Pair, 2]",
]
CASES = 40


def shown_values(tmp_path: Path, source: str, tests: int, cases: int) -> list[list[str]]:
    """The text of the argument of each test in each case."""
    binary = property_binary(tmp_path, source)
    values = []
    for test in range(tests):
        process = PropertyProcess(binary, test, str(tmp_path))
        endings = [process.run_cases(5, case, 1, 10, show=True) for case in range(cases)]
        assert all(ending.passed for ending in endings), endings
        values.append([(ending.shown or {})["value"] for ending in endings])
    return values


@pytest.mark.parametrize(("head", "types"), [("", TYPES), (REFINEMENTS, REFINED)], ids=["builtin", "refined"])
def test_pasted_counterexamples_give_the_same_value(tmp_path: Path, head: str, types: list[str]) -> None:
    source = head + "".join(f"test '{index}'(value: {name}):\n    assert true\n\n" for index, name in enumerate(types))
    generated = shown_values(tmp_path, source, len(types), CASES)
    # The numbers that need more than their digits, whether or not a case had them.
    special = {
        "float64": ["-0.0", "float64('inf')", "float64('-inf')", "float64('nan')", "1e+22", "5e-324"],
        "float32": ["-0.0", "float32('inf')", "float32('-inf')", "float32('nan')", "3.4028235e+38", "1e-45"],
        "Union[int64, float64]": ["int64(0)", "float64(0.0)", "float64(-0.0)", "float64('inf')"],
        "int64": ["-9223372036854775808"],
        "Rate": ["Rate(float64('inf'))"],
        "Union[Rate, bool]": ["Rate(1.5)", "Rate(float64('inf'))"],
    }
    pasted = [
        (name, text)
        for name, values in zip(types, generated, strict=True)
        for text in dict.fromkeys(
            [*special.get(name, []), *sorted(set(values), key=lambda text: (len(text), text))[:12]]
        )
        # An empty list as a member of a union does not compile yet, in any program.
        if not (name.startswith("Union") and text == "[]")
    ]
    source = head + "".join(
        f"fn make_{index}() -> {name}:\n    let value: {name} = {text}\n    return value\n\n"
        f"test '{index}'(value: {name} from make_{index}()):\n    assert true\n\n"
        for index, (name, text) in enumerate(pasted)
    )
    again = shown_values(tmp_path, source, len(pasted), 1)
    assert [(name, text) for (name, _), [text] in zip(pasted, again, strict=True)] == pasted


def test_pasted_records_give_the_same_value(tmp_path: Path) -> None:
    texts = {
        "Point": "Point { x: -0.0, label: 'a\\'b' }",
        "Box[Union[int32, float64]]": "Box { value: float64(3.0), note: 'n' }",
        "Box[list[byte]]": "Box { value: [byte(7)], note: None }",
    }
    source = RECORDS + "".join(
        f"fn make_{index}() -> {name}:\n    let value: {name} = {text}\n    return value\n\n"
        f"test '{index}'(value: {name} from make_{index}()):\n    assert true\n\n"
        for index, (name, text) in enumerate(texts.items())
    )
    assert shown_values(tmp_path, source, len(texts), 1) == [[text] for text in texts.values()]


GENERATORS = """from std.language.testing import Draw

fn small() -> int32 & {Draw}:
    return perform Draw.int32(3, 9)

fn maybe() -> Option[int32] & {Draw}:
    let value: Option[int32] = small()
    return value

fn either() -> Union[int32, string] & {Draw}:
    let number = small()
    let value: Union[int32, string] = number
    return value

test 'x'(a: Option[int32] from maybe(), b: Union[int32, string] from either(), c: Option[int32] from None, d: float64 from 0.1, e: int64 from small(), f: Result[int32, string] from Ok(small())):
    assert false
"""


def test_a_generator_gives_the_type_of_its_parameter(tmp_path: Path) -> None:
    assert counterexample(results(tmp_path, GENERATORS)["x"]) == {
        "a": "3",
        "b": "int32(3)",
        "c": "None",
        "d": "0.1",
        "e": "3",
        "f": "Ok(3)",
    }
