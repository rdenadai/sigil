"""Following the help of an incomplete match gives a program that compiles. docs/examples/03-advanced/15g-enums.sl."""

import re
from pathlib import Path

import pytest

from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser

SHAPES = """export enum Shape:
    Dot
    Rect { w: int32, h: int32 }
export record Point:
    x: int32
"""
MAIN = """import shapes
import std.system.process as process
enum Color:
    red
    mixed { red: Color2, other: int32 }
enum Color2:
    red
    blue
enum Holder[T]:
    Full { v: T }
    Empty
record Rect:
    w: int32
class Box[T]:
    pub v: list[T] = []
"""


def match_help(tmp_path: Path, subject: str, arms: list[str]) -> str | None:
    """Return the help of the one error in a match with these arms, or None when it compiles."""
    (tmp_path / "shapes.sl").write_text(SHAPES)
    entry = tmp_path / "main.sl"
    lines = "".join(f"        {arm} => 1\n" for arm in arms)
    source = f"{MAIN}fn go(given: {subject}) -> int32:\n    return match given:\n{lines}"
    entry.write_text(source)
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    try:
        analyze_module_graph(load_module_graph(entry, ast, 10 * 1024 * 1024))
    except ExceptionGroup as errors:
        [error] = errors.exceptions
        assert error.code == "E0320", error  # type: ignore[attr-defined]
        return error.help  # type: ignore[attr-defined]
    return None


@pytest.mark.parametrize(
    ("subject", "arms"),
    [
        ("Color", ["mixed { red: _, other }", "red"]),
        ("Option[Color]", ["Color.mixed { red: _, other }", "Color.red", "None"]),
        ("Option[shapes.Shape]", ["None", "shapes.Shape.Dot", "shapes.Shape.Rect { w, h }"]),
        ("Option[shapes.Point]", ["None", "p: shapes.Point"]),
        ("Option[process.Pipe]", ["None", "p: process.Pipe"]),
        (
            "Union[Holder[int32], Holder[string]]",
            [
                "Holder.Empty: Holder[int32]",
                "Holder.Empty: Holder[string]",
                "Holder.Full { v }: Holder[int32]",
                "Holder.Full { v }: Holder[string]",
            ],
        ),
        ("Union[shapes.Shape, Rect]", ["r: Rect", "shapes.Shape.Dot", "shapes.Shape.Rect { w, h }"]),
        ("Union[Box[int32], Rect, int8]", ["b: Box[int32]", "i: int8", "r: Rect"]),
        ("Option[list[shapes.Point]]", ["None", "l: list[shapes.Point]"]),
    ],
)
def test_each_suggested_arm_compiles(tmp_path: Path, subject: str, arms: list[str]) -> None:
    first = "red" if subject == "Color" else arms[-1]
    written = [first]
    while (help := match_help(tmp_path, subject, written)) is not None:
        [example] = re.findall(r"`(.*) => \.\.\.`", help)
        written.append(example)
        assert len(written) <= len(arms)
    assert sorted(written) == sorted(arms)


def test_a_type_that_no_pattern_can_name_gets_only_the_final_arm(tmp_path: Path) -> None:
    subject = "Option[Callable[int32, int32]]"
    assert match_help(tmp_path, subject, ["None"]) == "Add a final `_` arm"
    assert match_help(tmp_path, subject, ["None", "_"]) is None
