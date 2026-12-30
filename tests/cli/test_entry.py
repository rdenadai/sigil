"""Entry files without `main`: docs/examples/01-basics/11-script-without-main.sl."""

import os
from pathlib import Path

import pytest

from src.cli.entry import complete_entry
from src.lexer import Lexer
from src.parser import ASTType, Parser
from tests.cli.legacy_checks import legacy_command as main, public_command as sigil


def _body(source: str) -> list:
    lines = source.splitlines()
    return Parser(Lexer("script.sl", lines).tokenize(), lines).parse()["body"]


@pytest.mark.parametrize("statement", ["print('hi')", "let x = 1\nx := 2", "let xs = [1]\nxs.append(2)"])
def test_top_level_statements_get_a_main(statement: str) -> None:
    body = _body(statement)
    assert complete_entry(body, "script.sl") is None
    assert [node.type for node in body].count(ASTType.MAIN_DECLARATION) == 1


def test_a_main_is_kept() -> None:
    body = _body("print('hi')\nfn main() -> None:\n    print('main')")
    assert complete_entry(body, "script.sl") is None
    assert len(body) == 2


@pytest.mark.parametrize(
    "source", ["", "fn f() -> int32:\n    return 1", "import std.numbers.math\nconst A = std.numbers.math.sqrt(4.0)"]
)
def test_a_library_module_has_nothing_to_run(source: str) -> None:
    body = _body(source)
    problem = complete_entry(body, "lib.sl")
    assert problem == "'lib.sl' has nothing to run: it has no `fn main()` and no top-level statements"
    assert all(node.type != ASTType.MAIN_DECLARATION for node in body)


def test_a_test_file_names_the_test_command() -> None:
    problem = complete_entry(_body("test 'one':\n    assert 1 == 1"), "one_test.sl")
    assert problem is not None and problem.endswith("run its tests with `sigil test one_test.sl`")


def test_a_library_module_checks_but_does_not_build(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "lib.sl"
    source.write_text("fn f() -> int32:\n    return 1\n")
    assert main([str(source), "--check"]) == 0
    assert main([str(source)]) == 1
    assert "Error: 'lib.sl' has nothing to run" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a folder that cannot be written")
@pytest.mark.parametrize("command", [["build"], ["run"], ["test"], None])
def test_a_build_folder_that_cannot_be_written_is_an_error(
    tmp_path: Path, command: list[str] | None, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("print(1)\ntest 'one':\n    assert 1 == 1\n")
    build = tmp_path / "build"
    build.mkdir(mode=0o555)
    status = main([str(source)]) if command is None else sigil([*command, str(source)])
    assert status == 1
    assert f"Error: cannot write to build dir '{build}': Permission denied" in capsys.readouterr().err


def test_its_own_errors_come_before_nothing_to_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "lib.sl"
    source.write_text("fn f() -> int32:\n    return 'a'\n")
    assert main([str(source)]) == 1
    error = capsys.readouterr().err
    assert "E0300" in error and "nothing to run" not in error


def test_a_top_level_statement_that_needs_a_function_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "script.sl"
    source.write_text("if true:\n    print(1)\n")
    assert main([str(source), "--check"]) == 1
    assert "Put it in a function; the program starts at `fn main()`" in capsys.readouterr().err


def test_test_only_entry_suggests_the_test_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "only_test.sl"
    source.write_text("test 'one':\n    assert true\n")
    assert sigil(["run", str(source)]) == 1
    assert "run its tests with `sigil test only_test.sl`" in capsys.readouterr().err
