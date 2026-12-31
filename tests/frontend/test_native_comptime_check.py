"""Read-only checks defer values until a build has primed the evaluator."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.comptime.test_check import PROGRAM
from tests.comptime.valid_programs import VALID_PROGRAMS
from tests.frontend.native_check import build_errors, run_check


def write_program(folder: Path, source: str) -> None:
    """Write the program that a test builds, without asking the compiler to check it first."""
    (folder / "main.sl").write_text(source, encoding="utf-8")


def checked(binary: Path, folder: Path, source: str) -> list[str]:
    (folder / "main.sl").write_text(source, encoding="utf-8")
    before = {p: p.stat().st_mtime_ns for p in folder.rglob("*")}
    result = run_check(binary, folder, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    assert before == {p: p.stat().st_mtime_ns for p in folder.rglob("*")}
    return [item["code"] for item in json.loads(result.stdout)["diagnostics"]]


@pytest.mark.parametrize("source", VALID_PROGRAMS.values(), ids=VALID_PROGRAMS)
def test_native_unknown_values(native_check_binary: Path, tmp_path: Path, source: str) -> None:
    assert checked(native_check_binary, tmp_path, source) == []


def test_native_unknown_length_still_checks_types(native_check_binary: Path, tmp_path: Path) -> None:
    assert checked(native_check_binary, tmp_path, PROGRAM) == []
    assert checked(native_check_binary, tmp_path, PROGRAM.replace("print(comptime square(3))", "print(missing)")) == [
        "E0361"
    ]
    assert checked(native_check_binary, tmp_path, "const A: int8 = comptime 'text'\n") == ["E0300"]
    assert checked(native_check_binary, tmp_path, "const A = comptime 4\nconst B: array[int32, A] = !['text']\n")


def test_native_check_after_build(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    binary, environment = standalone_linker
    valid = PROGRAM.replace("[1, 2, 3]", "[1, 2, 3, 4]")
    assert checked(binary, tmp_path, valid) == []
    built = subprocess.run(
        [binary, "build", "main.sl"], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=30
    )
    assert built.returncode == 0, built.stderr
    assert checked(binary, tmp_path, valid) == []
    assert checked(binary, tmp_path, PROGRAM) == ["E0380"]
    assert "E0408" in checked(binary, tmp_path, PROGRAM.replace("x * x", "x // (x - 3)"))
    endless = "fn spin() -> int32:\n    loop:\n        continue\n    return 1\nconst N = comptime spin()\n"
    assert checked(binary, tmp_path, endless) == []


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("fn f(x: int32) -> int32:\n    return comptime (x + 1)\n", "E0405"),
        ("let N = 2\nfn read() -> int32:\n    return N\nconst V = comptime read()\n", "E0405"),
        ("fn say() -> int32:\n    print(1)\n    return 1\nconst V = comptime say()\n", "E0406"),
        ("const N = comptime 1\nconst B: array[int32, 2] = ![1]\n", "E0380"),
        ("fn read(n: int32) -> int8:\n    return n + comptime 1\n", "E0300"),
    ],
)
def test_native_unknown_cannot_hide_static_errors(
    native_check_binary: Path, tmp_path: Path, source: str, code: str
) -> None:
    assert code in checked(native_check_binary, tmp_path, source)


def test_native_cold_check_follows_imported_calls(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "worker.sl").write_text(
        "fn say() -> int32:\n    print('called')\n    return 1\nexport fn run() -> int32:\n    return say()\n",
        encoding="utf-8",
    )
    assert "E0406" in checked(native_check_binary, tmp_path, "from worker import run\nconst N = comptime run()\n")
    assert "E0406" in checked(native_check_binary, tmp_path, "import worker as w\nconst N = comptime w.run()\n")


def test_native_verify_also_defers_unknown_lengths(native_check_binary: Path, tmp_path: Path) -> None:
    source = PROGRAM.replace("print(comptime square(3))", "print(missing)")
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--verify", "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    assert [item["code"] for item in json.loads(result.stdout)["diagnostics"]] == ["E0361"]
    assert not (tmp_path / "build").exists()


@pytest.mark.parametrize("value", ["![1, 2]", "[1, 2]", "comptime ![1, 2]", "comptime [1, 2]"])
def test_native_unknown_rejects_write_through_alias(native_check_binary: Path, tmp_path: Path, value: str) -> None:
    source = f"""const SHARED = {value}
fn change() -> None:
    let other = SHARED
    other.set(0, 5)
fn read() -> int32:
    return comptime (SHARED.get(0) + 1)
"""
    assert checked(native_check_binary, tmp_path, source) == ["E0405"]
    assert checked(native_check_binary, tmp_path, source.replace("other.set(0, 5)", "print(other)")) == []


@pytest.mark.parametrize(
    ("source", "code", "message"),
    [
        (
            "extern 'C' fn abs(x: int32) -> int32 & {}\nconst N = comptime abs(1)\n",
            "E0405",
            "`comptime` cannot call 'abs', because the compiler does not have the C function",
        ),
        (
            "fn ask() -> int64:\n    print('asked')\n    return 1\nconst ANSWER = ask()\nconst N = comptime ANSWER\n",
            "E0406",
            "`comptime` needs an expression without effects, but 'ANSWER', which this expression reads, calls 'ask', which prints",
        ),
        (
            "fn noisy() -> int32 & {Blocking}:\n    input()\n    return 1\n"
            "fn middle() -> int32 & {Blocking}:\n    return noisy()\nconst N = comptime middle()\n",
            "E0406",
            "`comptime` needs an expression without effects, but this expression calls 'middle', which calls 'input', which reads the keyboard",
        ),
    ],
)
def test_native_check_explains_static_rejection(
    native_check_binary: Path, tmp_path: Path, source: str, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    [issue] = json.loads(result.stdout)["diagnostics"]
    assert (issue["code"], issue["message"]) == (code, message)


PATTERN_SHADOWS_A_MODULE_CONSTANT = """const B: int64 = 1
fn same(x: int64) -> int64:
    return x
fn f() -> int64:
    return match 4:
        B if B > 0 => comptime same(B)
        _ => 0
fn main() -> None:
    print(1)
"""


def test_native_check_reports_the_pattern_that_shadows_a_module_constant(
    native_check_binary: Path, tmp_path: Path
) -> None:
    assert checked(native_check_binary, tmp_path, PATTERN_SHADOWS_A_MODULE_CONSTANT) == ["E0405"]


def test_native_build_reports_the_pattern_that_shadows_a_module_constant(native_codegen: Path, tmp_path: Path) -> None:
    write_program(tmp_path, PATTERN_SHADOWS_A_MODULE_CONSTANT)
    result = subprocess.run(
        [native_codegen, "build", "main.sl"], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert result.returncode != 0
    assert "E0405" in result.stderr and "the value of 'B' is not known at compile time" in result.stderr


@pytest.mark.parametrize(
    "body",
    [
        "const saved: int64 = B\n    let B: int64 = 9\n    return comptime same(saved)",
        "let size: int64 = 9\n    return comptime (Point { size: 4 }).size",
        "let a: int64 = 9\n    return comptime (match Val.C { a: 4 }:\n        C { a } => a\n        _ => 0\n    )",
    ],
)
def test_comptime_uses_declaration_and_pattern_scopes(native_check_binary: Path, tmp_path: Path, body: str) -> None:
    source = f"""enum Val:
    B
    C {{ a: int64 }}
record Point:
    size: int64
const B: int64 = 4
fn same(x: int64) -> int64:
    return x
fn f() -> int64:
    {body}
fn main() -> None:
    print(f())
"""
    assert checked(native_check_binary, tmp_path, source) == []


@pytest.mark.e2e
@pytest.mark.parametrize(("action", "expected"), [("resume value * 2", "9"), ("abort value * 2", "8")])
def test_comptime_handles_local_operation(native_codegen: Path, tmp_path: Path, action: str, expected: str) -> None:
    from tests.frontend.test_native_objects import build_and_run

    source = f"""effect Ask:
    fn next(n: int64) -> int64:
        ...
fn read() -> int64 & {{Ask}}:
    let answer = perform Ask.next(4)
    return answer + 1
fn compute() -> int64:
    return handle read():
        effect Ask.next(value):
            return {action}
const VALUE = comptime compute()
fn main() -> None:
    print(VALUE)
"""
    (tmp_path / "main.sl").write_text(source)
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected + "\n", "")


def test_comptime_handler_cannot_hide_print(native_check_binary: Path, tmp_path: Path) -> None:
    source = """effect Ask:
    fn read() -> int64:
        ...
fn request() -> int64 & {Ask}:
    return perform Ask.read()
fn compute() -> int64:
    return handle request():
        effect Ask.read():
            print(4)
            return resume 4
const VALUE = comptime compute()
"""
    assert "E0406" in checked(native_check_binary, tmp_path, source)


REFINED_PARTS = [
    ("list[Port]", "[80, 0]", "E0401"),
    ("map[string, Port]", "{'http': 0}", "E0401"),
    ("Option[list[Port]]", "[0]", "E0401"),
    ("list[Tiny]", "[300]", "E0380"),
]


def refined_parts_program(target: str, expression: str) -> str:
    return f"""type Port = int32 where 1 <= value <= 65535
type Tiny = int8 where value > 0
const VALUE: {target} = comptime {expression}
fn main():
    print(VALUE)
"""


@pytest.mark.parametrize(("target", "expression"), [(target, expression) for target, expression, _ in REFINED_PARTS])
def test_native_refined_parts_wait_for_their_values(
    native_check_binary: Path, tmp_path: Path, target: str, expression: str
) -> None:
    assert checked(native_check_binary, tmp_path, refined_parts_program(target, expression)) == []


@pytest.mark.parametrize(("target", "expression", "code"), REFINED_PARTS)
def test_native_build_refuses_the_refined_parts_until_they_have_their_values(
    native_codegen: Path, tmp_path: Path, target: str, expression: str, code: str
) -> None:
    write_program(tmp_path, refined_parts_program(target, expression))
    (error,) = build_errors(native_codegen, tmp_path)
    assert (error["code"], error["line"]) == (code, 3)


@pytest.mark.parametrize(("target", "expression"), [("list[Port]", "['bad']"), ("array[Port, 1]", "![1, 2]")])
def test_native_refined_parts_still_require_the_right_shape(
    native_check_binary: Path, tmp_path: Path, target: str, expression: str
) -> None:
    source = f"type Port = int32 where value > 0\nconst VALUE: {target} = comptime {expression}\n"
    assert checked(native_check_binary, tmp_path, source) == ["E0300"]


CONDITION_AS_A_BUILD = """type Even = int32 where even(value)

pure fn even(value: int32) -> bool:
    let remainder = value % 2
    return remainder == 0

fn main():
    let good: Even = 6
    print(good)
    let bad: Even = 5
    print(bad)
"""


def test_native_check_runs_the_condition_as_a_build_does(native_check_binary: Path, tmp_path: Path) -> None:
    assert checked(native_check_binary, tmp_path, CONDITION_AS_A_BUILD) == ["E0401"]


def test_native_build_runs_the_condition_as_a_build_does(native_codegen: Path, tmp_path: Path) -> None:
    write_program(tmp_path, CONDITION_AS_A_BUILD)
    (error,) = build_errors(native_codegen, tmp_path)
    assert (error["code"], error["line"], error["column"]) == ("E0401", 10, 21)
    assert error["message"] == "5 is not a valid Even: requires even(value)"


def condition_collection_program(choices: str) -> str:
    return f"""const NAMES = ['a', 'b']
type Letter = string where value in {choices}

fn main():
    let NAMES = ['x']
    let good: Letter = 'b'
    let bad: Letter = 'x'
    print(good)
    print(bad)
    print(NAMES)
"""


@pytest.mark.parametrize("choices", ["NAMES", "['a', ...['b']]"])
def test_native_condition_reads_its_own_collection(native_check_binary: Path, tmp_path: Path, choices: str) -> None:
    assert checked(native_check_binary, tmp_path, condition_collection_program(choices)) == ["E0401"]


@pytest.mark.parametrize("choices", ["NAMES", "['a', ...['b']]"])
def test_native_build_reads_the_condition_as_a_build_does(native_codegen: Path, tmp_path: Path, choices: str) -> None:
    write_program(tmp_path, condition_collection_program(choices))
    (error,) = build_errors(native_codegen, tmp_path)
    assert (error["code"], error["line"], error["column"]) == ("E0401", 7, 23)
    assert error["message"] == f"'x' is not a valid Letter: requires value in {choices}"


CONSTANTS_THAT_BREAK_A_REFINEMENT = [
    ("import std.chrono.date as date\nfn main():\n    let p: date.Pattern = 'MMMMM'\n    print(p)\n", "Pattern"),
    ("import std.formats.uuid as uuid\nfn main():\n    let u: uuid.Uuid = 'no'\n    print(u)\n", "Uuid"),
    (
        "type Short = string where ok(value)\npure fn ok(text: string) -> bool:\n    let long = ['abc']\n"
        "    return not long.contains(text)\nfn main():\n    let s: Short = 'abc'\n    print(s)\n",
        "Short",
    ),
]


@pytest.mark.parametrize(("source", "name"), CONSTANTS_THAT_BREAK_A_REFINEMENT)
def test_native_check_reports_a_constant_that_breaks_a_refinement(
    native_check_binary: Path, tmp_path: Path, source: str, name: str
) -> None:
    assert checked(native_check_binary, tmp_path, source) == ["E0401"], name


@pytest.mark.parametrize(("source", "name"), CONSTANTS_THAT_BREAK_A_REFINEMENT)
def test_native_build_reports_a_constant_that_breaks_a_refinement(
    native_codegen: Path, tmp_path: Path, source: str, name: str
) -> None:
    write_program(tmp_path, source)
    (error,) = build_errors(native_codegen, tmp_path)
    assert error["code"] == "E0401" and f"is not a valid {name}" in error["message"]


@pytest.mark.e2e
@pytest.mark.parametrize("value", ["![1, 2]", "[1, 2]", "comptime ![1, 2]", "comptime [1, 2]"])
def test_native_build_reads_only_unchanged_constant_collections(
    native_codegen: Path, tmp_path: Path, value: str
) -> None:
    from tests.frontend.test_native_objects import build_and_run

    entry = tmp_path / "main.sl"
    source = f"""const SHARED = {value}
fn change() -> None:
    let other = SHARED
    other.set(0, 5)
fn read() -> int32:
    return comptime (SHARED.get(0) + 1)
fn main():
    print(read())
"""
    entry.write_text(source)
    (error,) = build_errors(native_codegen, tmp_path)
    assert (error["code"], error["line"], error["column"]) == ("E0405", 6, 12)
    assert error["message"] == "`comptime` cannot read 'SHARED', because the program changes a part of it"
    entry.write_text(source.replace("other.set(0, 5)", "print(other)"))
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\n", "")


MATCH_BINDING_SHADOWS_A_VARIANT = """enum Val:
    B
    C { a: int64 }
record Pair:
    B: int32
fn f() -> int32:
    const B: int32 = 1
    return comptime (match 4:
        B if B > 0 => B
        _ => 0
    )
fn main() -> None:
    print(f())
"""


def test_native_check_reports_the_match_binding_that_shadows_a_variant(
    native_check_binary: Path, tmp_path: Path
) -> None:
    assert checked(native_check_binary, tmp_path, MATCH_BINDING_SHADOWS_A_VARIANT) == ["E0405"]


@pytest.mark.e2e
def test_match_binding_may_name_a_variant_in_comptime(native_codegen: Path, tmp_path: Path) -> None:
    from tests.frontend.test_native_objects import build_and_run

    write_program(tmp_path, MATCH_BINDING_SHADOWS_A_VARIANT)
    (error,) = build_errors(native_codegen, tmp_path)
    assert (error["line"], error["column"]) == (8, 12)
    assert error["message"] == "the value of 'B' is not known at compile time"

    # The selector is not a read of the ambiguous name. In the absence of
    # a variant the pattern simply shadows the constant.
    selector = MATCH_BINDING_SHADOWS_A_VARIANT.replace("B if B > 0 => B", "B if true => (Pair { B: 7 }).B")
    named = selector.replace("    return comptime", "    const pair = Pair { B: 7 }\n    return comptime")
    named = named.replace("(Pair { B: 7 }).B", "pair.B")
    plain = MATCH_BINDING_SHADOWS_A_VARIANT.replace("    B\n", "    A\n")
    for program, expected in ((selector, "7\n"), (named, "7\n"), (plain, "4\n")):
        assert checked(native_codegen, tmp_path, program) == []
        run = build_and_run(native_codegen, tmp_path)
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, "")
