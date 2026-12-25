"""What `comptime` accepts and what it reports, as in docs/examples/04-expert/33-comptime.sl."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from src.comptime import evaluate
from src.comptime.runner import Runner
from src.module_compiler import analyze_module_graph, compile_module_graph
from tests.comptime.programs import constants, errors, graph_of

MAIN = "\nfn main() -> None:\n    print(1)\n"
SQUARE = "fn square(x: int64) -> int64:\n    return x * x\n"


def reported(folder: Path, runner: Runner, source: str, **modules: str) -> list[tuple[str | None, int | None, str]]:
    return [(error.code, error.line, error.message) for error in errors(folder, runner, source, **modules)]


def test_a_value_is_a_constant(tmp_path: Path, runner: Runner) -> None:
    source = f"""{SQUARE}
const SIZE = comptime square(2) + 1
const INNER = comptime square(comptime square(3))
const TEXT = comptime `a{{square(5)}}\\\\`
let values: array[int32, SIZE] = ![1, 2, 3, 4, 5]
let more: array[int32, comptime square(1)] = ![1]

fn sized(x: array[int32, SIZE]) -> array[int32, comptime square(2)]:
    return ![1, 2, 3, 4]
{MAIN}"""
    found = constants(tmp_path, runner, source)
    assert (found["INNER"], found["TEXT"]) == ("81", "a25\\\\")


def test_floats_keep_every_bit(tmp_path: Path, runner: Runner) -> None:
    source = """
fn ratio(a: float64, b: float64) -> float64:
    return a / b
const NEGATIVE = comptime ratio(-0.0, 1.0)
const NOTHING = comptime ratio(0.0, 0.0)
const TABLE = comptime ![ratio(0.0, 0.0), ratio(1.0, 3.0), ratio(-1.0, 0.0)]
"""
    found = constants(tmp_path, runner, source + MAIN)
    assert found["NEGATIVE"] == "-0.0"
    assert found["NOTHING"] in {"nan", "-nan"}
    assert struct.unpack("3d", found["TABLE"])[1:] == (1 / 3, float("-inf"))


def test_a_std_module_with_async_functions_computes(tmp_path: Path, runner: Runner) -> None:
    source = f"import std.chrono.time as time\nconst MINUTES = comptime time.hours(1.5).minutes()\n{MAIN}"
    assert constants(tmp_path, runner, source)["MINUTES"] == "90.0"
    waits = "import std.chrono.time as time\nasync fn f() -> int32:\n    return 1\nfn g() -> int32:\n    cancel(f())\n    return 1\n"
    [(code, _, message)] = reported(tmp_path, runner, f"{waits}const N = comptime g()\n{MAIN}")
    assert (code, message) == ("E0406", "async code cannot run at compile time")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("return comptime square(x)", "the value of 'x' is not known at compile time"),
        ("let y: int64 = 3\n    return comptime square(y)", "the value of 'y' is not known at compile time"),
        ("const y = x\n    return comptime square(y)", "the value of 'x' is not known at compile time"),
        ("return comptime square(COUNT)", "`comptime` cannot read 'COUNT', because a `let` of a module can change"),
        ("return comptime reads()", "`comptime` cannot read 'COUNT', because a `let` of a module can change"),
        (
            "fn inside(z: int64) -> int64:\n        return z\n    return comptime inside(1)",
            "the value of 'inside' is not known at compile time",
        ),
        (
            "return comptime int64(abs(1))",
            "`comptime` cannot call 'abs', because the compiler does not have the C function",
        ),
        ("return comptime f(1)", "the value of this `comptime` expression needs the value itself"),
    ],
)
def test_an_operand_reads_only_what_is_known(tmp_path: Path, runner: Runner, body: str, message: str) -> None:
    source = f"extern 'C' fn abs(x: int32) -> int32 & {{}}\nlet COUNT: int64 = 3\n{SQUARE}fn reads() -> int64:\n    return COUNT\nfn f(x: int64) -> int64:\n    {body}\n"
    found = reported(tmp_path, runner, source + MAIN)
    assert [(code, text) for code, _, text in found] == [("E0405", message)]


def test_a_type_parameter_and_self_are_not_known(tmp_path: Path, runner: Runner) -> None:
    source = """
fn count[T](x: list[T]) -> int64:
    return len(x)
fn generic[T](x: T) -> int64:
    const empty: list[T] = []
    return comptime count(empty)
class Box:
    size: int64 = 3
    fn double(self) -> int64:
        return comptime (self.size * 2)
"""
    assert [text for _, _, text in reported(tmp_path, runner, source + MAIN)] == [
        "the value of 'T' is not known at compile time",
        "the value of 'self' is not known at compile time",
    ]


@pytest.mark.parametrize(
    ("body", "effect"),
    [
        ("print(x)\n    return x", "calls 'middle', which prints"),
        ("input()\n    return x", "calls 'middle', which calls 'input', which reads the keyboard"),
    ],
)
def test_an_operand_has_no_effects(tmp_path: Path, runner: Runner, body: str, effect: str) -> None:
    source = f"""
fn noisy(x: int64) -> int64 & {{Blocking}}:
    {body}
fn middle(x: int64) -> int64 & {{Blocking}}:
    return noisy(x)
const VALUE = comptime middle(1)
"""
    ((code, line, message),) = reported(tmp_path, runner, source + MAIN)
    assert (code, line) == ("E0406", source.count("\n"))
    assert message == f"`comptime` needs an expression without effects, but this expression {effect}"


def test_a_constant_that_needs_an_effect_does_not_run(tmp_path: Path, runner: Runner) -> None:
    source = f"{SQUARE}fn ask() -> int64:\n    print('asked')\n    return 1\nconst ANSWER = ask()\n"
    ((code, _, message),) = reported(tmp_path, runner, f"{source}const VALUE = comptime square(ANSWER)\n{MAIN}")
    assert code == "E0406"
    assert "'ANSWER', which this expression reads, calls 'ask', which prints" in message


def test_a_variant_in_a_pattern_is_not_a_constant_of_the_same_name(tmp_path: Path, runner: Runner) -> None:
    source = """
enum Kind:
    A
    B { x: int64 }
    C { x: int64 }
fn value(n: int64) -> int64:
    let kind = n == 1 ? Kind.A : Kind.B { x: n }
    return match kind:
        A => 5
        B { x } or C { x } => x
const B = comptime value(2)
const C = comptime value(1)
"""
    found = constants(tmp_path, runner, source + MAIN)
    assert (found["B"], found["C"]) == ("2", "5")


def test_a_constant_that_the_program_changes_is_not_known(tmp_path: Path, runner: Runner) -> None:
    source = """
class Counter:
    count: int64 = 1
const SHARED = Counter()
fn read() -> int64:
    return SHARED.count
fn change() -> None:
    SHARED.count := 5
const VALUE = comptime read()
"""
    ((code, line, message),) = reported(tmp_path, runner, source + MAIN)
    assert (code, line) == ("E0405", 9)
    assert message == "`comptime` cannot read 'SHARED', because the program changes a part of it"
    assert reported(tmp_path, runner, source.replace("SHARED.count := 5", "return") + MAIN) == []


@pytest.mark.parametrize("value", ["![1, 2]", "[1, 2]", "comptime ![1, 2]", "comptime [1, 2]"])
def test_a_collection_that_the_program_changes_is_not_known(tmp_path: Path, runner: Runner, value: str) -> None:
    source = f"""
const SHARED = {value}
fn change() -> None:
    let other = SHARED
    other.set(0, 5)
fn read() -> int32:
    return comptime (SHARED.get(0) + 1)
"""
    assert [(code, line) for code, line, _ in reported(tmp_path, runner, source + MAIN)] == [("E0405", 7)]
    assert reported(tmp_path, runner, source.replace("other.set(0, 5)", "print(other)") + MAIN) == []


@pytest.mark.parametrize(
    "value",
    [
        "lambda => 1",
        "Node()",
        "[Node()]",
        "(1, square)",
        "(0..3)",
        "complex(1.0, 2.0)",
        "m![1, 2]",
        "parsed()",
        "either()",
    ],
)
def test_other_results_are_rejected(tmp_path: Path, runner: Runner, value: str) -> None:
    source = f"""{SQUARE}
class Node:
    kids: list[Node] = []
fn parsed() -> Result[int32, string]:
    return Ok(1)
fn either() -> list[Union[int32, string]]:
    return [1]
const VALUE = comptime {value}
"""
    ((code, _, message),) = reported(tmp_path, runner, source + MAIN)
    assert code == "E0407"
    assert message.startswith("a `comptime` value cannot have the type ")


def test_a_failure_names_its_reason_and_the_calls(tmp_path: Path, runner: Runner) -> None:
    source = """
fn inner(x: int64) -> int64:
    return x * 9223372036854775807
fn outer(x: int64) -> int64:
    let result = inner(x)
    return result
fn divide(x: int32) -> int32:
    return 1 // x
fn positive(x: int32) -> int32:
    assert x > 0
    return x
fn pick(x: int32) -> int32:
    return [1, 2].get(x)
fn member(x: int32) -> bool:
    return any(1, 2)[x] == 1
fn counted(step: int32) -> int32:
    let total = 0
    for i in range(0, 3, step):
        total += i
    return total
const A = comptime outer(2)
const B = comptime divide(0)
const C = comptime positive(-1)
const D = comptime pick(7)
const E = comptime divide(1)
const F = comptime member(4)
const G = comptime counted(0)
"""
    found = errors(tmp_path, runner, source + MAIN)
    assert [(error.code, error.line, error.message, error.note) for error in found] == [
        ("E0408", 21, "the evaluation failed: integer overflow", "in 'inner', called by 'outer'"),
        ("E0408", 22, "the evaluation failed: division by zero", "in 'divide'"),
        ("E0408", 23, "the evaluation failed: assertion failed: assert x > 0", "at main.sl:10:5, in 'positive'"),
        (
            "E0408",
            24,
            "the evaluation failed: Runtime error: list.get: index 7 out of range for length 2",
            "at main.sl:13:19, in 'pick'",
        ),
        (
            "E0408",
            26,
            "the evaluation failed: Runtime error: junction index 4 out of range for length 2",
            "at main.sl:15:21, in 'member'",
        ),
        ("E0408", 27, "the evaluation failed: zero step", "in 'counted'"),
    ]


def test_an_error_of_the_operand_is_reported_once(tmp_path: Path, runner: Runner) -> None:
    source = f"{SQUARE}const A = comptime square('x')\nconst B = comptime missing(1)\nconst C = comptime square(2)\n"
    assert [(code, line) for code, line, _ in reported(tmp_path, runner, source + MAIN)] == [("E0307", 3), ("E0361", 4)]


def test_a_failed_length_is_reported_without_more_errors(tmp_path: Path, runner: Runner) -> None:
    source = f"""{SQUARE}
const SIZE = comptime square(9223372036854775807)
let values: array[int32, SIZE] = ![1]
let others: array[int32, comptime square(9223372036854775806)] = ![1]
{MAIN}"""
    assert [(code, line) for code, line, _ in reported(tmp_path, runner, source)] == [("E0408", 4), ("E0408", 6)]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("loop:\n        n += 1", "the evaluation takes longer than 1 seconds of processor time"),
        ("return deep(n + 1) + 1", "the calls are too deep for the 8 MiB of stack that an evaluation has"),
        ("return hold()", "the evaluation needs more than 256 MiB of memory"),
    ],
)
def test_limits(tmp_path: Path, runner: Runner, monkeypatch: pytest.MonkeyPatch, body: str, message: str) -> None:
    monkeypatch.setattr(evaluate, "SECONDS", 1.0 if "loop" in body else 30.0)
    source = f"""
fn hold() -> int64:
    let items: list[string] = []
    loop:
        items.append(`{{len(items)}} and some more text to fill the memory of this evaluation`)
    return len(items)
fn deep(x: int64) -> int64:
    let n = x
    {body}
    return n
const VALUE = comptime deep(1)
"""
    ((code, line, found),) = reported(tmp_path, runner, source + MAIN)
    assert (code, line, found) == ("E0409", 11 if "loop" not in body else 12, message)


def test_a_large_value_is_rejected(tmp_path: Path, runner: Runner) -> None:
    source = """
fn long(doublings: int32) -> string:
    let text = 'x'
    for _ in 0..doublings:
        text := `{text}{text}`
    return text
const FITS = comptime long(20)
const LARGE = comptime long(21)
"""
    assert reported(tmp_path, runner, source + MAIN) == [("E0409", 8, "the value is larger than 1 MiB")]


NESTED = """
enum Chain:
    End
    Link { next: Chain, other: Chain }
fn chain(length: int32) -> Chain:
    let found = Chain.End
    for _ in 0..length:
        found := Chain.Link { next: found, other: Chain.End }
    return found
fn shared(length: int32) -> Chain:
    let found = Chain.End
    for _ in 0..length:
        found := Chain.Link { next: found, other: found }
    return found
fn many(length: int32) -> list[int8]:
    let found: list[int8] = []
    for _ in 0..length:
        found.append(1)
    return found
"""


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("chain(64)", None),
        ("chain(65)", "the value has more than 64 values inside each other"),
        ("shared(40)", "the value is larger than 1 MiB"),
        ("many(1048576)", None),
        ("many(1048577)", "the value is larger than 1 MiB"),
    ],
)
def test_a_value_inside_values_has_limits(tmp_path: Path, runner: Runner, value: str, message: str | None) -> None:
    source = f"{NESTED}const VALUE = comptime {value}\n"
    found = reported(tmp_path, runner, source + MAIN)
    assert found == ([] if message is None else [("E0409", source.count("\n"), message)])


def test_the_time_limit_is_for_a_module(tmp_path: Path, runner: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evaluate, "SECONDS", 1.0)
    source = """
fn endless() -> int64:
    let n = 0
    loop:
        n := 1
    return 1
const A = comptime endless()
const B = comptime endless()
"""
    found = [(line, text) for _, line, text in reported(tmp_path, runner, source + MAIN)]
    assert found[0] == (7, "the evaluation takes longer than 1 seconds of processor time")
    assert found[1] == (8, "the evaluations of this module take longer than 1 seconds of processor time together")


def test_the_time_limit_counts_only_the_evaluation(
    tmp_path: Path, runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The start of the child process and its code generation take 0.4 seconds or more, and a fork for each evaluation
    # takes longer in a large process, such as a compiler with a large program.
    ballast = bytearray(500_000_000)
    ballast[::4096] = b"x" * len(ballast[::4096])
    monkeypatch.setattr(evaluate, "SECONDS", 0.01)
    source = f"{SQUARE}const A = comptime square(3)\nconst B = comptime square(int64(A) + 1)\n"
    assert reported(tmp_path, runner, source + MAIN) == []


def test_a_module_without_comptime_starts_nothing(tmp_path: Path) -> None:
    class Unused(Runner):
        def run(self, *arguments: object, **options: object) -> None:
            raise AssertionError("nothing to evaluate")

        def runtime(self) -> None:
            raise AssertionError("nothing to evaluate")

    assert errors(tmp_path, Unused(tmp_path, check=False), SQUARE + MAIN) == []


def test_values_of_an_imported_module(tmp_path: Path, runner: Runner) -> None:
    sizes = (
        f"{SQUARE}export const SIZE = comptime square(2)\nexport fn bad() -> int64:\n    return comptime square(x)\n"
    )
    source = f"from sizes import SIZE\nlet values: array[int32, SIZE] = ![1, 2, 3, 4]\n{MAIN}"
    found = errors(tmp_path, runner, source, sizes=sizes)
    assert [(error.code, error.filename) for error in found] == [("E0361", "sizes.sl")]  # type: ignore[attr-defined]
    good = sizes.replace("square(x)\n", "square(3)\n")
    assert errors(tmp_path, runner, source, sizes=good) == []


def test_the_value_is_kept_for_the_next_build(
    tmp_path: Path, comptime_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import build_cache

    monkeypatch.setattr(build_cache, "_STARTED", 1 << 62)
    source = f"{SQUARE}const VALUE = comptime square(1234)\n"
    first = Runner(comptime_folder, check=False)
    assert constants(tmp_path, first, source + MAIN) == {"VALUE": "1522756"}

    def fail(*arguments: object, **options: object) -> None:
        raise AssertionError("the value is known")

    monkeypatch.setattr(first, "run", fail)
    # Other places of the same code, and code that the expression does not reach, change nothing.
    moved = f"\n\nfn other() -> None:\n    print(2)\n{source}"
    assert constants(tmp_path, first, moved + MAIN) == {"VALUE": "1522756"}
    with pytest.raises(AssertionError, match="the value is known"):
        constants(tmp_path, first, source.replace("x * x", "x + x") + MAIN)


@pytest.mark.parametrize(
    ("length", "expected"),
    [
        ("square(2)", "Write `comptime square(2)` to compute it at compile time"),
        ("SIZE", "Write `comptime square(...)` as the value of 'SIZE' to compute it at compile time"),
        ("OTHER", None),
    ],
)
def test_a_length_that_is_not_known_suggests_comptime(tmp_path: Path, length: str, expected: str | None) -> None:
    source = (
        f"{SQUARE}const SIZE = square(1 + 1)\nlet OTHER = square(4)\nlet x: array[int32, {length}] = ![1, 2, 3, 4]\n"
    )
    (error,) = errors(tmp_path, None, source + MAIN)
    assert (error.code, error.help) == ("E0380", expected)


def test_a_kept_value_has_the_type_of_the_program(
    tmp_path: Path, comptime_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import build_cache

    monkeypatch.setattr(build_cache, "_STARTED", 1 << 62)
    source = "record Cell:\n    text: string\nfn cell() -> list[Cell]:\n    return [Cell { text: 'a' }]\nconst VALUE = comptime cell()\n"
    runner = Runner(comptime_folder, check=False)
    # In a program with more modules, the record has the name of its module, too.
    for start in ("", "import other\n", ""):
        for _ in range(2):
            graph = graph_of(tmp_path, start + source + MAIN, other="export const ONE = 1\n")
            analyses = analyze_module_graph(graph, runner)
            assert "Cell" in compile_module_graph(graph, analyses)


def test_strings_and_templates_as_arguments(tmp_path: Path, runner: Runner) -> None:
    found = constants(
        tmp_path, runner, f"const TEXT = comptime `{{1 + 2}}-{{'a'}}`\nconst LETTER = comptime c'\\n'\n{MAIN}"
    )
    assert found["TEXT"] == "3-a"


def test_a_broken_contract_is_a_compile_error(tmp_path: Path, runner: Runner) -> None:
    # docs/examples/04-expert/30-contracts.sl
    source = """
fn half(x: int64) -> int64:
    requires x % 2 == 0, 'x must be even'
    ensures result != 6
    return x // 2
fn wrap(x: int64) -> int64:
    return half(x + 1)
record Account:
    balance: int64
    invariant balance >= 0
fn spend(amount: int64) -> int64:
    return Account { balance: 2 - amount }.balance
const GOOD = comptime wrap(7) + spend(1)
const A = comptime wrap(8)
const B = comptime half(12)
const C = comptime spend(3)
"""
    found = errors(tmp_path, runner, source + MAIN)
    assert [(error.code, error.line, error.message, error.note) for error in found] == [
        (
            "E0408",
            14,
            "the evaluation failed: contract violated: requires x % 2 == 0: x must be even",
            "at main.sl:3:5, caller: main.sl:7:12, blame: caller, in 'half', called by 'wrap'",
        ),
        (
            "E0408",
            15,
            "the evaluation failed: contract violated: ensures result != 6",
            "at main.sl:4:5, blame: function, in 'half'",
        ),
        (
            "E0408",
            16,
            "the evaluation failed: contract violated: invariant balance >= 0",
            "at main.sl:10:5, literal: main.sl:12:12, blame: record literal, in 'spend'",
        ),
    ]
    good = source[: source.index("const A")]
    assert errors(tmp_path, runner, good + MAIN) == []
    # A clause reads the parameters and `result`, which only a run knows.
    clause = "fn low(x: int64) -> int64:\n    requires comptime half(x) > 0\n    ensures comptime half(result) > 0\n    return x\n"
    assert [error.message for error in errors(tmp_path, runner, good + clause + MAIN)] == [
        "the value of 'x' is not known at compile time",
        "the value of 'result' is not known at compile time",
    ]
    # A call that breaks a contract without a run is reported as it is without `comptime`.
    (error,) = errors(tmp_path, runner, f"{good}const D = comptime half(3)\n{MAIN}")
    assert (error.code, error.message) == ("E0401", "This call breaks the contract of 'half': requires x % 2 == 0")


def test_a_saved_value_gives_the_same_program_as_an_evaluation(tmp_path: Path, runner: Runner) -> None:
    source = """fn total(names: list[string]) -> int64:
    return names.len() + 90210
const TOTAL = comptime total(['a', 'b'])
fn main() -> None:
    print(total(['c']) + TOTAL)
"""

    def compiled() -> str:
        graph = graph_of(tmp_path, source)
        return compile_module_graph(graph, analyze_module_graph(graph, runner))

    assert compiled() == compiled()
