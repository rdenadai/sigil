"""Analysis, lowering, linking and options of tests with parameters.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from llvmlite import binding

from src import main as main_module
from src.runtime_sources import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

DECLARATIONS = (
    "from std.files.fs import exists\nfrom std.language.testing import Draw, list_of\n\n"
    "record Point:\n    x: int32\n\n"
    "effect Clock:\n    fn now() -> int32:\n        ...\n\n"
    "fn points() -> Point & {Draw}:\n    return Point { x: perform Draw.int32(0, 9) }\n\n"
    "fn late() -> int32 & {Clock}:\n    return perform Clock.now()\n\n"
    "fn reads() -> bool:\n    return exists('/')\n\n"
)


def with_test(parameters: str) -> str:
    return f"{DECLARATIONS}test 'x'({parameters}):\n    assert true\n"


@pytest.mark.parametrize(
    "parameters",
    [
        "a: bool, b: byte, c: char, d: int8, e: int32, f: int64, g: float32, h: float64, i: string",
        "a: list[map[string, set[int32]]], b: array[tuple[int32, string], 3], c: tuple[int32, ...]",
        "a: Option[Result[None, string]], b: Union[int32, list[bool]]",
        "a: Point from points(), b: list[Point] from list_of(points), c: int32 from 4",
        "a: int32 from perform Draw.int32(1, 6)",
    ],
)
def test_parameters_with_a_generator_pass(tmp_path: Path, parameters: str) -> None:
    analyze(tmp_path, with_test(parameters))


@pytest.mark.parametrize(
    ("parameters", "code", "message"),
    [
        ("a: Point", "E0396", "Test parameter 'a' has no builtin generator for 'Point'"),
        ("a: list[Option[Point]]", "E0396", "Test parameter 'a' has no builtin generator for 'Point'"),
        ("a: Callable[int32]", "E0396", "Test parameter 'a' has no builtin generator"),
        ("a: int32 from late()", "E0375", "Unhandled effect 'Clock'"),
        ("a: bool from reads()", "E0375", "A generator can perform only Draw"),
        ("a: int32 from 'text'", "E0300", "Cannot assign string to int32"),
        ("a: Option[Point] from points()", "E0300", "The generator gives Point, not Option[Point]"),
        ("a: Union[Point, string] from points()", "E0300", "The generator gives Point, not Union[Point, string]"),
        ("a: int32, b: int32 from a", "E0361", "Undefined variable 'a'"),
        ("a: int32, a: int32", "E0360", "Parameter 'a' already declared"),
    ],
)
def test_parameters_without_one_fail(tmp_path: Path, parameters: str, code: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, with_test(parameters))
    [error] = caught.value.exceptions
    assert (error.code, message in str(error)) == (code, True), str(error)


@pytest.mark.parametrize(
    ("parameter", "message"),
    [
        ("a: Option[int8] from 400", "Value 400 out of range for int8"),
        ("a: Option[list[int8]] from [400]", "Value 400 out of range for int8"),
        ("a: Union[int8, string] from 400", "Value 400 out of range for int8"),
    ],
)
def test_a_literal_that_does_not_fit_has_one_error(tmp_path: Path, parameter: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, with_test(parameter))
    assert [error.message for error in caught.value.exceptions] == [message]


def test_the_answers_to_draw_are_private(tmp_path: Path) -> None:
    imported = errors(tmp_path, "from std.language.testing import draw_int32\n\nfn main() -> None:\n    print(1)\n")
    assert "Unknown symbol 'draw_int32' in module 'std.language.testing'" in imported


def test_a_file_need_not_import_draw_and_can_use_its_name(tmp_path: Path) -> None:
    source = "fn Draw() -> int32:\n    return 3\n\ntest 'x'(a: int32 from Draw()):\n    assert a == 3\n"
    graph, analyses = analyze(tmp_path, source)
    binding.parse_assembly(compile_module_graph(graph, analyses, test_mode=True)).verify()


def test_only_test_binaries_with_a_property_link_its_runtime(tmp_path: Path) -> None:
    source = with_test("a: Point from points()") + "\nfn main() -> None:\n    print(1)\n"
    for test_mode in (False, True):
        graph, analyses = analyze(tmp_path, source)
        ir_text = compile_module_graph(graph, analyses, test_mode=test_mode)
        options = runtime_link_options(analyses, ENTRY_MODULE_KEY, ir_text, test_mode=test_mode)
        assert options.properties is test_mode
        assert ("sigil_draw_int32" in ir_text) is test_mode
    graph, analyses = analyze(tmp_path, "test 'x':\n    assert true\n")
    ir_text = compile_module_graph(graph, analyses, test_mode=True)
    assert not runtime_link_options(analyses, ENTRY_MODULE_KEY, ir_text, test_mode=True).properties


@pytest.mark.parametrize("option", [("--cases", "5"), ("--seed", "5"), ("--max-shrinks", "5")])
def test_the_options_need_test_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: tuple[str, str]
) -> None:
    assert main_module.main([str(tmp_path / "x.sl"), *option]) == 1
    assert "--cases, --seed, and --max-shrinks require --test" in capsys.readouterr().err


@pytest.mark.parametrize("option", [("--cases", "0"), ("--seed", "-1"), ("--seed", str(2**64)), ("--max-shrinks", "x")])
def test_the_options_take_whole_numbers(capsys: pytest.CaptureFixture[str], option: tuple[str, str]) -> None:
    with pytest.raises(SystemExit):
        main_module.main(["x.sl", "--test", *option])
    assert "expected a whole number from" in capsys.readouterr().err
