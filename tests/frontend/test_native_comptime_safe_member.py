"""Exercise lazy Option member access in the standalone compile-time evaluator."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check
from tests.frontend.native_linker import invoke


@pytest.mark.e2e
def test_native_comptime_safe_members_keep_the_option_shape_and_skip_absent_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """record Town:
    name: string

record Account:
    town: Option[Town]

const FORWARD = comptime(deferred(None))

fn deferred(value: Option[string]) -> Option[int64]:
    return value?.len()

pure fn length(value: Option[string]) -> int64:
    return value?.len() ?? -1

fn name_length(value: Option[Account]) -> int64:
    return value?.town?.name?.len() ?? -1

fn find(value: Option[map[string, int32]], item: string) -> Option[int32]:
    return value?.get(item)

fn risky(value: int64) -> int64:
    return 10 // value

fn lookup(value: Option[list[int32]], divisor: int64) -> int32:
    return value?.get(risky(divisor)) ?? -1

fn narrowed(value: Option[string]) -> int64:
    if value is string:
        return value?.len() ?? -1
    return -1

fn cleared(value: Option[list[int32]]) -> bool:
    return value?.clear() is None

fn main():
    print(FORWARD)
    print(comptime(length('olá')))
    print(comptime(length(None)))
    print(comptime(name_length(Account { town: Town { name: 'olá' } })))
    print(comptime(name_length(Account { town: None })))
    print(comptime(name_length(None)))
    print(comptime(find({'found': 7}, 'found')))
    print(comptime(find({'found': 7}, 'missing')))
    print(comptime(find(None, 'missing')))
    print(comptime(lookup(None, 0)))
    print(comptime(lookup([7, 8], 10)))
    print(comptime(narrowed('λ')))
    print(comptime(cleared([1])))
    print(comptime(cleared(None)))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "None\n3\n-1\n3\n-1\n-1\n7\nNone\nNone\n-1\n8\n1\nfalse\ntrue\n",
        "",
    )


def test_native_comptime_safe_member_evaluates_arguments_for_a_present_receiver(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """fn risky(value: int64) -> int64:
    return 10 // value

fn lookup(value: Option[list[int32]], divisor: int64) -> int32:
    return value?.get(risky(divisor)) ?? -1

fn main():
    print(comptime(lookup([7, 8], 0)))
""",
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    [diagnostic] = json.loads(result.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0408", 8, 11)
    assert diagnostic["message"] == "the evaluation failed: division by zero"
    assert diagnostic["note"] == "in 'risky', called by 'lookup'"


@pytest.mark.e2e
def test_native_comptime_safe_member_calls_imported_regex_methods(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "finder.sl").write_text(
        """import std.formats.regex as regex

export fn describe(pattern: string, input: string) -> string:
    return match regex.parse(pattern):
        Ok(compiled) => compiled.find(input)?.text() ?? 'absent'
        Err(_) => 'invalid'
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from finder import describe

fn main():
    print(comptime(describe('λ+', 'é! λλ?')))
    print(comptime(describe('[0-9]+', 'olá')))
    print(comptime(describe('(', 'é')))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "λλ\nabsent\ninvalid\n", "")


@pytest.mark.e2e
def test_native_safe_member_statement_runs_only_for_a_present_receiver(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn clean(value: Option[list[int32]]) -> int64:
    value?.clear()
    return value?.len() ?? -1

fn main():
    print(comptime(clean([1, 2])))
    print(comptime(clean(None)))
    print(clean([1, 2]))
    print(clean(None))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\n-1\n0\n-1\n", "")
