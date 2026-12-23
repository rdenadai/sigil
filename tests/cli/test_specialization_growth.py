"""Specializations that grow without end, for docs/examples/03-advanced/20-generics.sl."""

from pathlib import Path

import pytest

from src.analyzer.schema import TypeMismatchError
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser


def check(tmp_path: Path, files: dict[str, str]):
    for name, source in files.items():
        (tmp_path / name).write_text(source, encoding="utf-8")
    entry = tmp_path / "main.sl"
    source = files["main.sl"]
    ast = Parser(Lexer(filename=entry.name, lines=source.splitlines()).tokenize()).parse()
    return analyze_module_graph(load_module_graph(entry, ast, 10 * 1024 * 1024))


def growth_error(tmp_path: Path, files: dict[str, str]) -> TypeMismatchError:
    with pytest.raises((TypeMismatchError, ExceptionGroup)) as raised:
        check(tmp_path, files)
    [error] = getattr(raised.value, "exceptions", [raised.value])
    assert error.code == "E0379"
    assert "recursively expands type arguments" in error.message
    return error


def cycle(kind: str, length: int) -> str:
    """Bodies that call the next one in a circle; the first of them wraps the type once more."""
    parts = []
    for index in range(length):
        following = (index + 1) % length
        if kind == "functions":
            call = "v" if index else "[v]"
            argument = "T" if index else "list[T]"
            parts.append(f"fn f{index}[T](v: T) -> int32:\n    return f{following}[{argument}]({call})\n")
        else:
            argument = "T" if index else "Option[T]"
            parts.append(
                f"class C{index}[T]:\n    fn go(self) -> int32:\n"
                f"        let c = C{following}[{argument}]()\n        return 1\n"
            )
    start = "f0(1)" if kind == "functions" else "C0[int32]().go()"
    return "".join(parts) + f"fn main() -> None:\n    print({start})\n"


@pytest.mark.parametrize("kind", ["functions"])
def test_a_long_circle_that_grows_does_not_overflow_the_stack(tmp_path: Path, kind: str) -> None:
    growth_error(tmp_path, {"main.sl": cycle(kind, 40)})


def test_a_long_chain_of_generic_calls_does_not_overflow_the_stack(tmp_path: Path) -> None:
    length = 1200
    calls = "".join(f"fn f{index}[T](v: T) -> int32:\n    return f{index + 1}[T](v)\n" for index in range(length))
    source = f"{calls}fn f{length}[T](v: T) -> int32:\n    return 5\nfn main() -> None:\n    print(f0(1))\n"

    [analysis] = check(tmp_path, {"main.sl": source}).values()

    assert len(analysis["module_generic_specializations"]) == length + 1
