"""Each operation that verification models gives what the compiled program gives, or stops where it stops.

Every function runs natively for all its arguments (or for the edges of a wide type), with a signal handler that
records a trap. The model of the same function then has to give the same, for the same arguments.

With `--verify=remove` the compiled program has fewer checks. It must give the same for all arguments, also where a check
that stays has to stop it.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

import os
import re
import subprocess
from array import array
from collections.abc import Callable
from itertools import product
from pathlib import Path
from typing import Any

import pytest

from src.analyzer.types import BOOL, BYTE, INT8, INT32, INT64, SemanticType
from src.verification import Request, verify
from src.verification.conditions import _Follower
from src.verification.program import Program
from src.verification.script import WIDTHS, constant, limits, sort
from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.e2e.verification import composed_values
from tests.verification.programs import analyze
from tests.verification.smt import compile_terms, compile_whole_terms
from tests.verification.solver import needs_z3

pytestmark = [pytest.mark.e2e, E2E_SKIP]

KINDS = {"int8": INT8, "byte": BYTE, "int32": INT32, "int64": INT64, "bool": BOOL}
C_TYPES = {"int8": "int8_t", "byte": "uint8_t", "int32": "int32_t", "int64": "int64_t", "bool": "bool"}
COMPARISONS = {"eq": "==", "ne": "!=", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}
ARITHMETIC = {"add": "+", "sub": "-", "mul": "*", "quo": "//", "mod": "%"}
BITWISE = {"and": "&", "or": "|", "xor": "^", "shl": "<<", "shr": ">>"}


def _edges(kind: SemanticType) -> list[int]:
    lowest, highest = limits(kind)
    numbers = {0, 1, 2, 3, 7, 8, 31, 32, 33, 63, 64, 65, 100, 46340, 46341, 65536, 3037000499, 3037000500}
    numbers |= {limit + step for kind in (INT8, BYTE, INT32, INT64) for limit in limits(kind) for step in (-1, 0, 1)}
    numbers |= {-number for number in numbers}
    return sorted(number for number in numbers if lowest <= number <= highest)


def _all(kind: str) -> list[int]:
    if kind == "bool":
        return [0, 1]
    lowest, highest = limits(KINDS[kind])
    return list(range(lowest, highest + 1)) if highest < 256 else _edges(KINDS[kind])


def _binary(kind: str, result: str, operators: dict[str, str]) -> dict[str, tuple[list[str], str, str]]:
    return {f"{name}_{kind}": ([kind, kind], result, f"return a {sign} b") for name, sign in operators.items()}


FUNCTIONS: dict[str, tuple[list[str], str, str]] = {
    **{
        name: function
        for kind in ("int8", "int32", "int64")
        for name, function in {
            **_binary(kind, kind, ARITHMETIC | BITWISE),
            **_binary(kind, "bool", COMPARISONS),
        }.items()
    },
    **_binary("byte", "int32", ARITHMETIC | BITWISE),
    **_binary("byte", "bool", COMPARISONS),
    **_binary("bool", "bool", {"eq": "==", "ne": "!=", "both": "and", "either": "or"}),
    "mixed_add": (["byte", "int8"], "int32", "return a + b"),
    "mixed_shift": (["int8", "byte"], "int32", "return a << b"),
    "wide_mixed": (["byte", "int32"], "int32", "return a * b"),
    **{f"negated_{kind}": ([kind], kind, "return -a") for kind in ("int8", "int32", "int64")},
    **{f"complement_{kind}": ([kind], kind, "return ~a") for kind in ("int8", "int32", "int64")},
    **{f"abs_{kind}": ([kind], kind, "return abs(a)") for kind in ("int8", "byte", "int32", "int64")},
    **{f"min_{kind}": ([kind, kind], kind, "return min(a, b)") for kind in ("int8", "byte")},
    **{f"max_{kind}": ([kind, kind], kind, "return max(a, b)") for kind in ("int8", "byte")},
    **{
        f"{source}_to_{target}": ([source], target, f"return {target}(a)")
        for source in ("int8", "byte", "int32", "int64")
        for target in KINDS
    },
    "inverted": (["bool"], "bool", "return not a"),
    "ternary": (["int8", "int8"], "int8", "return a > b ? a - b : b - a"),
    "lazy_and": (["int8", "int8"], "bool", "return b != 0 and a // b > 2"),
    "lazy_or": (["int8", "int8"], "bool", "return b == 0 or a % b == 1"),
    "chained": (["int8", "int8"], "bool", "return a < b <= 100 // a"),
    "compound": (
        ["int8", "int8"],
        "int8",
        "let c = a\n    c += b\n    c -= 3\n    c *= 2\n    c //= b\n    c %= a\n    return c",
    ),
    "branches": (
        ["int8", "int8"],
        "int8",
        "let c = a\n    if a > b:\n        c := a - b\n    else if a == b:\n        return 7\n    else:\n"
        "        if b > 50:\n            return b // a\n        c := c + 1\n    return c * 2",
    ),
    "shadowed": (
        ["int8", "int8"],
        "int8",
        "let c: int8 = 1\n    if a > 0:\n        let c: int8 = b\n        c += 1\n    return c + a",
    ),
    "called": (["int8", "int8"], "int8", "return difference(a, b) + difference(b, a) // 2"),
    "literals": (
        ["int8", "int8"],
        "int8",
        "return match a:\n        3 or 4 => b\n        -7 => 1\n        10..20 => a + b\n        20..=30 => a - b\n"
        "        n if n > b => n // b\n        _ as other => other",
    ),
    "matched_bool": (["bool", "bool"], "bool", "return match a:\n        true => not b\n        _ => b"),
    "matched_byte": (
        ["byte", "byte"],
        "bool",
        "return match a:\n        b if b > byte(9) => true\n        _ => a == b",
    ),
    "option": (
        ["int8", "int8"],
        "int8",
        "let found = quotient(a, b)\n    return match found:\n        None => b\n"
        "        n: int8 if n > 100 => n - a\n        n: int8 => n",
    ),
    "option_literals": (
        ["int8", "int8"],
        "int8",
        "return match wide(a, b):\n        5 or -1 => a\n        2..9 => 77\n        n: int32 if n > 100 => b\n"
        "        None => 3\n        _: int32 => 4",
    ),
    "option_fallback": (["int8", "int8"], "int8", "return quotient(a, b) ?? a * 2"),
    "option_presence": (
        ["int8", "int8"],
        "bool",
        "let found = quotient(a, b)\n    if found is None:\n        return a > 9\n    return found is int8 and found is not None",
    ),
    "option_narrowed": (
        ["int8", "int8"],
        "int8",
        "let found = quotient(a, b)\n    if found is int8:\n        return found + b\n    return 1",
    ),
    "option_equality": (["int8", "int8"], "bool", "return quotient(a, b) == quotient(b, a)"),
    "option_ternary": (
        ["int8", "int8"],
        "int8",
        "let c: Option[int8] = a > b ? a : None\n    if b == 3:\n        c := b\n    return c ?? 0",
    ),
    "result": (
        ["int8", "int8"],
        "int8",
        "return match checked(a, b):\n        Ok(0) => 9\n        Ok(n) if n > 5 => n + 100\n        Err(false) => b\n"
        "        Ok(n) => n\n        Err(_) => a",
    ),
    "result_equality": (["int8", "int8"], "bool", "return checked(a, b) != checked(b, a)"),
    "shape": (
        ["int8", "int8"],
        "int8",
        "return match shape_of(a, b):\n        Rect { width: 4, height } => height\n"
        "        Rect { width, ..._ } if width > 50 => width + a\n        Rect { width, height } => width - height\n"
        "        Held { inner: Point or Rect { width: 7 } } => 1\n        Held { inner: Rect { width: w } } => w\n"
        "        Point => a + b\n        Held => 3",
    ),
    "shape_equality": (["int8", "int8"], "bool", "return shape_of(a, b) == shape_of(b, a)"),
    "shape_either": (
        ["int8", "int8"],
        "bool",
        "return match shape_of(a, b):\n        Point or Held => true\n        _ => false",
    ),
    "statement": (
        ["int8", "int8"],
        "int8",
        "let c = a\n    match shape_of(a, b):\n        Rect { width } => c := c + width\n        Point => c := b\n"
        "        _ => c := 5\n    return c",
    ),
    **composed_values.FUNCTIONS,
}

# What `requires` allows, and how many checks the solver can then take out. The others keep all that they need.
PROVEN: dict[str, tuple[list[str], str, str, str, int]] = {
    **{
        f"{name}_{kind}": (
            [kind, kind],
            kind,
            f"{limits(KINDS[kind])[0]} <= {wide}(a) {sign} {wide}(b) <= {limits(KINDS[kind])[1]}"
            if kind != "int64"
            else "-1000000000 <= a <= 1000000000 and -1000000000 <= b <= 1000000000",
            f"return a {sign} b",
            1 + (kind != "int64"),  # The clause has one too.
        )
        for kind, wide in (("int8", "int32"), ("int32", "int64"), ("int64", "int64"))
        for name, sign in (("add", "+"), ("sub", "-"), ("mul", "*"))
    },
    **{
        f"quo_{kind}": ([kind, kind], kind, "b != 0 and (b != -1 or a > 0)", "return a // b", 2)
        for kind in ("int8", "int32", "int64")
    },
    **{f"mod_{kind}": ([kind, kind], kind, "b != 0", "return a % b", 1) for kind in ("int8", "int32", "int64")},
    **{
        f"{name}_{kind}": ([kind, kind], kind, f"0 <= b < {WIDTHS[KINDS[kind]]}", f"return a {sign} b", 1)
        for kind in ("int8", "int32", "int64")
        for name, sign in (("shl", "<<"), ("shr", ">>"))
    },
    "byte_mod": (["byte", "byte"], "int32", "b != byte(0)", "return a % b", 1),
    "byte_shift": (["byte", "byte"], "int32", "b < byte(32)", "return a << b", 1),
    **{f"negated_{kind}": ([kind], kind, "a > -100", "return -a", 1) for kind in ("int8", "int32", "int64")},
    **{f"abs_{kind}": ([kind], kind, "a > -100", "return abs(a)", 1) for kind in ("int8", "int32", "int64")},
    "compound": (
        ["int8", "int8"],
        "int8",
        "0 <= a <= 60 and 0 < b <= 60",
        "let c = a\n    c += b\n    c -= 3\n    c //= b\n    c %= b\n    return c",
        5,
    ),
    # The sum may not fit, so its check stays, and what comes after it may not use that it did.
    "after_a_failure": (["int8", "int8"], "int8", "b != 0", "let c = a + b\n    return c // b", 1),
    "after_an_assert": (["int8", "int8"], "int8", "b >= 0", "assert b > 0\n    return a % b", 0),
    "in_a_branch": (
        ["int8", "int8"],
        "int8",
        "true",
        "if b > 0:\n        return a // b\n    return b == 0 ? 0 : a - b",
        2,
    ),
    "in_a_loop": (
        ["int8", "int8"],
        "int32",
        "0 <= a <= 100",
        "let t = 0\n    for i in 0..int32(a):\n        invariant 0 <= t <= 128 * i\n        if i == int32(b):\n"
        "            continue\n        t += abs(int32(b))\n    return t",
        4,
    ),
    "in_a_backward_loop": (
        ["byte", "byte"],
        "int32",
        "true",
        "let t = 1\n    for i in a..=b:\n"
        "        invariant a <= b ? t - 1 == int32(i) - int32(a) : t - 1 == int32(a) - int32(i)\n"
        "        t += 1\n    return t",
        6,
    ),
    "in_an_endless_loop": (
        ["int8", "int8"],
        "int8",
        "a >= 0 and b > 0",
        "let c = a\n    loop:\n        invariant 0 <= c <= a\n        decreases c\n        if c < b:\n            break\n"
        "        c -= b\n    return c",
        4,
    ),
}

SOURCE = """type Small = int8 where -50 <= value <= 50
type Limited = int32 where -50 <= value <= 50

enum Shape:
    Point
    Rect { width: int8, height: int8 }
    Held { inner: Shape }

pure fn quotient(a: int8, b: int8) -> Option[int8]:
    return b == 0 or a % b != 0 ? None : a // b

pure fn wide(a: int8, b: int8) -> Option[int32]:
    return a == b ? None : int32(a) * int32(b)

pure fn checked(a: int8, b: int8) -> Result[int8, bool]:
    if b == 0:
        return Err(a > 0)
    if a == -128 and b == -1:
        return Err(false)
    return Ok(a // b)

pure fn shape_of(a: int8, b: int8) -> Shape:
    if a == b:
        return Shape.Point
    if a > 60:
        return Shape.Held { inner: b > 0 ? Shape.Rect { width: b, height: 1 } : Shape.Point }
    return Shape.Rect { width: a, height: b }

"""
SOURCE += "pure fn difference(a: int8, b: int8) -> int8:\n    if a < b:\n        return b - a\n    return a - b\n\n"
SOURCE += composed_values.SOURCE

# The compiler written in Sigil stops where these lose a value. The Python reference wraps, and this model is its
# verifier's, so `test_narrowing.py` covers them for the other compiler.
CHECKED_BY_SIGIL = (
    {"byte_to_int8", "int32_to_int8", "int64_to_int8", "int64_to_int32"}
    if os.environ.get("SIGIL_STANDALONE_E2E")
    else set()
)

DRIVER = """#include <setjmp.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

static sigjmp_buf back;
static void stopped(int signal) { siglongjmp(back, signal); }
/* An index out of range ends the program with a status. The linker sends that call here. */
void __wrap_exit(int status) { siglongjmp(back, status); }

static void put(int64_t trapped, int64_t value) {
    int64_t both[2] = {trapped, value};
    fwrite(both, sizeof both, 1, stdout);
}
"""


Functions = dict[str, tuple[list[str], str, str]]


def _program(functions: Functions, others: str = SOURCE, word: str = "pure fn") -> str:
    parts = [others]
    for name, (kinds, result, body) in functions.items():
        parameters = ", ".join(f"{letter}: {kind}" for letter, kind in zip("ab", kinds, strict=False))
        arguments = ", ".join("ab"[: len(kinds)])
        parts.append(f"{word} {name}({parameters}) -> {result}:\n    {body}\n")
        parts.append(f"export extern 'C' fn c_{name}({parameters}) -> {result}:\n    return {name}({arguments})\n")
    return "\n".join(parts)


def _run_natively(
    tmp_path: Path, functions: Functions, *options: str, others: str = SOURCE, word: str = "pure fn"
) -> tuple[dict[str, list[int | None]], str]:
    """Return the results of each function for all its arguments, None where it stopped, and what the compiler said.

    `stops.txt` has the reasons of the stops.
    """
    source = tmp_path / "operations.sl"
    source.write_text(_program(functions, others, word))
    built = compile_program(source, tmp_path, "--emit=staticlib", *options)
    assert built.returncode == 0, built.stderr
    code = [DRIVER]
    calls = []
    for name, (kinds, result, _) in functions.items():
        code.append(f"extern {C_TYPES[result]} c_{name}({', '.join(C_TYPES[kind] for kind in kinds)});")
        loops, arguments = "", []
        for letter, kind in zip("ab", kinds, strict=False):
            numbers = _all(kind)
            values = ", ".join(f"(int64_t){number % 2**64}ULL" for number in numbers)
            code.append(f"static const int64_t {name}_{letter}[] = {{{values}}};")
            loops += f"for (int i{letter} = 0; i{letter} < {len(numbers)}; i{letter}++) "
            arguments.append(f"({C_TYPES[kind]}){name}_{letter}[i{letter}]")
        calls.append(
            f"{loops}if (sigsetjmp(back, 1) == 0) put(0, (int64_t)c_{name}({', '.join(arguments)})); else put(1, 0);"
        )
    code.append(
        "int main(void) {\n    signal(SIGABRT, stopped);\n    signal(SIGILL, stopped);\n    signal(SIGTRAP, stopped);"
    )
    code += [*(f"    {{ {call} }}" for call in calls), "    return 0;\n}\n"]
    driver, binary = tmp_path / "driver.c", tmp_path / "driver"
    driver.write_text("\n".join(code))
    library = str(tmp_path / "liboperations.a")
    subprocess.run(
        ["cc", "-w", "-o", str(binary), str(driver), library, "-lm", "-lpthread", "-Wl,--wrap=exit"], check=True
    )
    with (tmp_path / "stops.txt").open("wb") as stops:
        done = subprocess.run([str(binary)], stdout=subprocess.PIPE, stderr=stops, check=True, timeout=120)
    numbers = array("q", done.stdout)
    results, at = {}, 0
    for name, (kinds, _, _) in functions.items():
        count = 1
        for kind in kinds:
            count *= len(_all(kind))
        pairs = numbers[at : at + 2 * count]
        results[name] = [None if trapped else value for trapped, value in zip(pairs[::2], pairs[1::2], strict=True)]
        at += 2 * count
    assert at == len(numbers)
    return results, built.stderr


def _sampled(kind: str) -> list[int]:
    """A few edges: the first test covers every value, and this one only the meaning of the SMT-LIB operators."""
    numbers = _all(kind)
    return numbers if kind == "bool" else sorted({*_edges(KINDS[kind])[::4], numbers[0], numbers[-1]})


def _rows(kinds: list[str], values: Callable[[str], list[int]]) -> list[tuple[int, ...]]:
    return list(product(*(values(kind) for kind in kinds)))


def _encoded(value: int, kind: str) -> int:
    return value if kind == "bool" else value % 2 ** WIDTHS[KINDS[kind]]


def _shown(rows: list[tuple[tuple[int, ...], object, object]]) -> str:
    return "; ".join(f"{row} is {model}, not {native}" for row, model, native in rows[:5])


def _definitions(lines: list[str], parameters: list[str]) -> list[str]:
    """The definitions of a script. A name without a value is of something that no function here reads, so it gets 0."""
    found = []
    for line in lines:
        if line.startswith("(define-fun"):
            found.append(line)
        elif (declared := re.match(r"\(declare-fun (\w+) \(\) (Bool|Int|\(_ BitVec (\d+)\))\)", line)) is not None:
            name, kind, width = declared.groups()
            zero = "false" if kind == "Bool" else f"(_ bv0 {width})" if width else "0"
            if name not in parameters:
                found.append(f"(define-fun {name} () {kind} {zero})")
    return found


class _Model:
    """What verification knows of one function: whether each check holds, and the result."""

    def __init__(self, program: Program, name: str, functions: Functions = FUNCTIONS) -> None:
        self.kinds, self.result, _ = functions[name]
        module, subject = next(item for item in program.subjects() if item[1].name == name)
        follower = _Follower(program)
        follower.follow(module, subject)
        *others, (_, last, _) = follower.frame.results
        assert last is not None
        value = last.term
        for path, other, _ in reversed(others):
            assert other is not None
            value = f"(ite {path} {other.term} {value})"
        self.value = value
        self.fine = f"(and true {' '.join(f'(=> {item.path} {item.goal})' for item in follower.obligations)})"
        # Without the facts: they say that no check failed, which is what this has to find out.
        self.parameters = [value.term for _, value in follower.parameters]
        self.lines = _definitions(follower.script.lines, self.parameters)
        self.whole_lines = _definitions(follower.script.whole_lines, self.parameters)
        self.is_whole = follower.script.first_unknown is None

    def differences(self, native: list[int | None]) -> str:
        """Compare the model with the compiled program for all arguments."""
        widths = [0 if kind == "bool" else WIDTHS[KINDS[kind]] for kind in self.kinds]
        run = compile_terms(dict(zip(self.parameters, widths, strict=True)), self.lines, self.fine, self.value)
        found = []
        for row, expected in zip(_rows(self.kinds, _all), native, strict=True):
            fine, value = run(*map(_encoded, row, self.kinds))
            wanted = None if expected is None else _encoded(expected, self.result)
            if (value if fine else None) != wanted:
                found.append((row, value if fine else None, wanted))
        return _shown(found)

    def whole_differences(self, native: list[int | None]) -> str:
        """Compare the model with integers of mathematics with the compiled program for all arguments."""
        if not self.is_whole:
            return ""
        run = compile_whole_terms(self.parameters, self.whole_lines, self.fine, self.value)
        found = []
        for row, expected in zip(_rows(self.kinds, _all), native, strict=True):
            fine, value = run(*row)
            if (
                fine != (expected is not None)
                or fine
                and _encoded(value, self.result) != _encoded(expected, self.result)
            ):
                found.append((row, value if fine else None, expected))
        return _shown(found)

    def solver_differences(self, native: list[int | None]) -> str:
        """Compare what the solver says with the compiled program, for the edges of each type."""
        table = dict(zip(_rows(self.kinds, _all), native, strict=True))
        rows = _rows(self.kinds, _sampled)
        script = []
        for row in rows:
            expected = table[row]
            same = "true" if expected is None else f"(= {self.value} {_literal(expected, self.result)})"
            # The arguments are definitions of their own. As parameters of one function, z3 4.8.12 runs out of memory.
            arguments = (
                f"(define-fun {name} () {sort(KINDS[kind])} {_literal(value, kind)})"
                for name, kind, value in zip(self.parameters, self.kinds, row, strict=True)
            )
            checked = f"(simplify (and (= {self.fine} {str(expected is not None).lower()}) {same}))"
            script += ["(push)", *arguments, *self.lines, checked, "(pop)"]
        done = subprocess.run(["z3", "-in"], input="\n".join(script), capture_output=True, text=True, check=False)
        answers = done.stdout.split()
        assert len(answers) == len(rows), done.stdout[:500] + done.stderr[:500]
        return _shown([(row, "another", table[row]) for row, same in zip(rows, answers, strict=True) if same != "true"])


def _literal(value: int, kind: str) -> str:
    return str(bool(value)).lower() if kind == "bool" else constant(value, KINDS[kind]).term


@pytest.fixture(scope="module")
def tables(tmp_path_factory: pytest.TempPathFactory) -> tuple[Program, dict[str, list[int | None]]]:
    folder = tmp_path_factory.mktemp("operations")
    return Program(*analyze(folder, _program(FUNCTIONS))), _run_natively(folder, FUNCTIONS)[0]


def test_the_model_agrees_with_the_compiled_program_for_all_arguments(tables: Any) -> None:
    program, native = tables
    found = {name: _Model(program, name).differences(native[name]) for name in FUNCTIONS.keys() - CHECKED_BY_SIGIL}
    assert {name: text for name, text in found.items() if text} == {}
    # The table is worth something only when both ways of ending are in it.
    assert native["add_int8"].count(None) == 16384


def test_integers_of_mathematics_agree_with_the_compiled_program_for_all_arguments(tables: Any) -> None:
    program, native = tables
    models = {name: _Model(program, name) for name in FUNCTIONS.keys() - CHECKED_BY_SIGIL}
    found = {name: model.whole_differences(native[name]) for name, model in models.items()}
    assert {name: text for name, text in found.items() if text} == {}
    # Only bits have these.
    unknown = {name.partition("_")[0] for name, model in models.items() if not model.is_whole}
    assert unknown == {"and", "or", "xor", "shl", "shr", "mixed"}
    assert models["mixed_add"].is_whole


@needs_z3
def test_the_solver_agrees_with_the_compiled_program_at_the_edges(tables: Any) -> None:
    program, native = tables
    found = {
        name: _Model(program, name).solver_differences(native[name]) for name in FUNCTIONS.keys() - CHECKED_BY_SIGIL
    }
    assert {name: text for name, text in found.items() if text} == {}


@needs_z3
def test_a_program_without_its_proven_checks_does_the_same_for_all_arguments(tmp_path: Path) -> None:
    functions = {
        name: (kinds, result, f"requires {allowed}\n    {body}")
        for name, (kinds, result, allowed, body, _) in PROVEN.items()
    }
    expected, _ = _run_natively(tmp_path, functions)
    assert expected["after_a_failure"].count(None) > 256
    assert expected["after_an_assert"].count(None) > 128 * 256
    for options in ([], ["--optimize"]):
        found, said = _run_natively(tmp_path, functions, "--verify=remove", *options)
        wrong = [name for name in functions if found[name] != expected[name]]
        assert wrong == [], options
        assert "removed " in said


@needs_z3
@pytest.mark.parametrize("name", PROVEN)
def test_only_proven_checks_are_removed(tmp_path: Path, name: str) -> None:
    kinds, result, allowed, body, removed = PROVEN[name]
    source = _program({name: (kinds, result, f"requires {allowed}\n    {body}")})
    report = verify(*analyze(tmp_path, source), Request(removes=True))
    others = verify(*analyze(tmp_path, _program({})), Request(removes=True)).removed
    assert others is not None and report.removed is not None
    assert report.removed - others == removed


@needs_z3
def test_the_condition_of_a_type_keeps_its_checks_for_other_callers(tmp_path: Path) -> None:
    # The name of the type ends as the name of the function that is proven.
    source = """type a__f = int32 where 100 // value > 1

pure fn f(x: int32) -> int32:
    requires x > 0
    return int32(a__f(x))

fn main() -> None:
    print(f(3))
    let z = 0
    let y = a__f(z)
    print(y)
"""
    path = tmp_path / "names.sl"
    path.write_text(source)
    built = compile_program(path, tmp_path, "--verify=remove")
    assert built.returncode == 0, built.stderr
    done = subprocess.run([str(tmp_path / "names")], capture_output=True, text=True, check=False)
    assert (done.returncode < 0, done.stdout) == (True, "3\n")
    assert done.stderr == (
        "Runtime error: division by zero\n  --> names.sl:1:29\n"
        "inside contract: a__f requires 100 // value > 1\n  --> names.sl:1:19\n"
    )


@needs_z3
@pytest.mark.parametrize(
    ("change", "said"),
    [
        ("Pair { x: 100, y: 1 } + Pair { x: 100, y: 1 }", "Runtime error: integer overflow"),
        ("-Pair { x: int8(-100) - 28, y: 1 }", "Runtime error: integer overflow"),
        ("Pair { x: 1, y: 60 } + Pair { x: 1, y: 60 }", "contract violated: Percent requires value <= 100"),
    ],
)
def test_the_operations_of_a_record_keep_their_checks(tmp_path: Path, change: str, said: str) -> None:
    # Coverage program: docs/examples/03-advanced/16j-arithmetic-protocols.sl
    source = f"""type Percent = int8 where value <= 100

@derive(Addable, Negatable)
record Pair:
    x: int8
    y: Percent

pure fn low(n: int8) -> int8:
    requires 0 <= n < 9
    return -n + (n + n)

fn main() -> None:
    print(low(4))
    print({change})
"""
    path = tmp_path / "pairs.sl"
    path.write_text(source)
    built = compile_program(path, tmp_path, "--verify=remove")
    assert (built.returncode, "removed 3 check(s)" in built.stdout + built.stderr) == (0, True), built.stderr
    done = subprocess.run([str(tmp_path / "pairs")], capture_output=True, text=True, check=False)
    assert (done.returncode < 0, done.stdout) == (True, "4\n")
    assert done.stderr.startswith(said + "\n"), done.stderr
