"""Exercise Sigil's regex engine from the standalone compile-time evaluator."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check
from tests.frontend.native_linker import invoke


@pytest.mark.e2e
def test_native_comptime_regex_matches_the_runtime_engine(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        r"""import std.formats.regex as regex
from std.formats.regex import compile as make_regex

fn matches(pattern: string, input: string) -> bool:
    let expression = make_regex(pattern)
    return expression.match(input)

fn main():
    print(comptime(regex.compile(r'\d').match('a1')))
    print(comptime(matches(r'^\p{L}+$', 'olá')))
    print(comptime(matches(r'^\p{L}+$', 'olá123')))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\ntrue\nfalse\n", "")


@pytest.mark.parametrize(
    ("inside", "code", "message", "note"),
    [
        ("'('", "E0399", "Wrong pattern at position 0: expected a ')' for this '('", None),
        ("pattern()", "E0408", "regex.compile: expected a ')' for this '(' (position 0)", "in 'compile'"),
    ],
)
def test_native_comptime_regex_reports_invalid_patterns_without_stopping_the_compiler(
    native_check_binary: Path, tmp_path: Path, inside: str, code: str, message: str, note: str | None
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"""from std.formats.regex import compile

fn pattern() -> string:
    return '('

fn main():
    print(comptime(compile({inside}).match('a')))
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", source.name)
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == code
    assert message in diagnostic["message"]
    assert diagnostic["note"] == note


@pytest.mark.e2e
def test_native_comptime_regex_parse_preserves_the_result_and_error_fields(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        r"""import std.formats.regex as regex
from std.formats.regex import RegexError, parse as parse_pattern

fn lookup(pattern: string, text: string) -> Result[bool, RegexError]:
    let compiled = try parse_pattern(pattern)
    return Ok(compiled.match(text))

fn verdict(pattern: string, text: string) -> string:
    return match lookup(pattern, text):
        Ok(found) => found ? 'yes' : 'no'
        Err(issue) => `{issue.position}: {issue.message}`

fn failure(pattern: string) -> RegexError:
    return match regex.parse(pattern):
        Ok(_) => RegexError { message: 'valid', position: -1 }
        Err(issue) => issue

const MISTAKE = comptime(failure('é('))

fn main():
    print(comptime(verdict(r'^\p{L}+$', 'olá')))
    print(comptime(verdict(r'^\p{L}+$', 'olá123')))
    print(comptime(verdict('(', 'abc')))
    print(MISTAKE.position)
    print(MISTAKE.message)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "yes\nno\n0: expected a ')' for this '('\n1\nexpected a ')' for this '('\n",
        "",
    )


def test_native_comptime_regex_parse_cannot_embed_an_opaque_program(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.regex as regex
from std.formats.regex import Regex

fn extract() -> list[Regex]:
    return match regex.parse('x'):
        Ok(program) => [program]
        Err(_) => []

fn main():
    let programs = comptime(extract())
    print(programs.len())
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0407", 10, 20)
    assert diagnostic["message"] == "native comptime cannot embed a class inside this value yet"
