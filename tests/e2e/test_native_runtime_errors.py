"""An invalid operation says what failed and where, after the output that the program printed before it.

docs/examples/02-intermediate/09-testing.sl
"""

from __future__ import annotations

import resource
import signal
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

TRAP = -signal.SIGILL
HEAD = """protocol Named:
    n: int32

protocol Ranked:
    fn above(self, other: Self) -> bool

record P:
    n: int32

class A:
    pub o: Option[int32] = None

class Low:
    pub fn above(self, other: Low) -> bool:
        return false

class High:
    pub fn above(self, other: High) -> bool:
        return true

fn zero() -> int32:
    return 0

fn least() -> int32:
    return -2147483647 - 1 + zero()

"""
LINE = HEAD.count("\n") + 3
FITS = "the parsed value does not fit the integer type"
# The operation, the status, the message, and the column when the message has a position.
OPERATIONS = {
    "division": ("print(10 // zero())", TRAP, "division by zero", 14),
    "remainder": ("print(10 % zero())", TRAP, "division by zero", 14),
    "quotient": ("print(least() // (zero() - 1))", TRAP, "integer overflow", 19),
    "shift": (
        "print(1 << (zero() + 40))",
        TRAP,
        "the shift count is negative, or not less than the number of bits",
        13,
    ),
    "sum": ("print(2147483647 + (zero() + 1))", TRAP, "integer overflow", 22),
    "negation": ("print(-least())", TRAP, "integer overflow", 11),
    "power": ("print(10 ** (zero() + 40))", TRAP, "integer overflow", 14),
    "exponent": ("print(2 ** (zero() - 1))", TRAP, "integer power with a negative exponent", 13),
    "abs": ("print(abs(least()))", TRAP, "abs: integer overflow", 11),
    "float-cast": (
        "print(int32(1.0e20 + float64(zero())))",
        TRAP,
        "the float value does not fit the integer type",
        11,
    ),
    "byte-cast": ("print(byte(zero() - 1))", TRAP, "the value does not fit byte", 11),
    "parsed-cast": ("print(int8(string(zero() + 300)))", TRAP, FITS, 11),
    "char-cast": ("print(char('ab'))", TRAP, "char: the string does not hold exactly one character", 11),
    "complex": ("print(complex(1.0, 1.0) / complex(0.0, 0.0))", TRAP, "complex division by zero", 29),
    "range": ("let r = range(0, 5, zero())", TRAP, "the step of a range is zero", 13),
    "loop": ("for i in range(0, 5, zero()): print(i)", TRAP, "the step of a range is zero", 14),
    "option-field": ("A().o += 1", TRAP, "compound assignment to None", 11),
    "option-fields": ("let a: any[A] = any(A(), A()); a.o += 1", TRAP, "compound assignment to None", 9),
    "junction-index": ("print(any(1, 2, 3)[zero() + 7])", 1, "junction index 7 out of range for length 3", 23),
    "negative-index": ("print(any(1, 2, 3)[zero() - 1])", 1, "junction index -1 out of range for length 3", 23),
    "protocol-field": (
        "let p: Named = P { n: 1 }; p.n := 2",
        TRAP,
        "a record field cannot be assigned through a protocol",
        None,
    ),
    "protocol-self": (
        "let a: Ranked = Low(); let b: Ranked = High(); print(a.above(b))",
        TRAP,
        "the two values of a protocol method have different types",
        None,
    ),
}


def _lines(body: str) -> str:
    """Put each statement of `a; b` on its own line, and the body of a loop too."""
    return "".join(f"    {line}\n" for line in body.replace("): ", "):\n        ").split("; "))


@pytest.mark.parametrize("operation", OPERATIONS)
def test_an_invalid_operation_prints_its_message(tmp_path: Path, operation: str) -> None:
    body, status, message, column = OPERATIONS[operation]
    source = f"{HEAD}fn main() -> None:\n    print('before')\n{_lines(body)}    print('after')\n"

    result = run_program(tmp_path, source, capture_native_output=True)

    # The code between a protocol and a type belongs to no position.
    place = f"  --> program.sl:{LINE + body.count('; ')}:{column}\n" if column else ""
    assert (result.returncode, result.stdout) == (status, "before\n")
    assert result.stderr == f"Runtime error: {message}\n{place}"


HOLDER = """import std.numbers.matrix as matrix
from std.numbers.matrix import linspace

class Item:
    pub n: int32 = 1

protocol HasN:
    n: int32

fn use(at: int32, m: Matrix[int32], items: list[int32]) -> None:
"""
# An operation of the runtime, the message, and the column of the operation.
RUNTIME_OPERATIONS = {
    "list-get": ("print(items.get(at))", "Runtime error: list.get: index 7 out of range for length 1", 11),
    "list-insert": ("items.insert(at, 1)", "Runtime error: list.insert: index 7 out of range for length 1", 5),
    "list-remove": ("print(items.remove(at))", "Runtime error: list.remove: index 7 out of range for length 1", 11),
    "split": ("print('a'.split(''))", "Runtime error: string.split: separator must not be empty", 15),
    "int32": ("print(int32(`x{at}`))", "cannot parse 'x7' as int32", 11),
    "byte": ("print(byte(`x{at}`))", "cannot parse 'x7' as int32", 11),
    "float64": ("print(float64(`x{at}`))", "cannot parse 'x7' as float64", 11),
    "bool": ("print(bool(`x{at}`))", "cannot parse 'x7' as bool", 11),
    "matrix-get": (
        "print(m.get([at, 0]))",
        "Runtime error: matrix.get: index 7 out of range for axis 0 with length 2",
        11,
    ),
    "matrix-list": (
        "let q: list[int64] = [9, 9]; print(m.get(q))",
        "Runtime error: matrix.get: index 9 out of range for axis 0 with length 2",
        11,
    ),
    "matrix-axis": ("print(m.sum(4))", "Runtime error: matrix.sum: axis 4 out of range for the shape [2, 2]", 11),
    "matrix-function": (
        "print(matrix.eye[int32](-1))",
        "Runtime error: matrix.eye: dimension 0 is negative in the shape [-1, -1]",
        11,
    ),
    "matrix-imported-function": (
        "print(linspace[float64](0.0, 1.0, -1))",
        "Runtime error: matrix.linspace: dimension 0 is negative in the shape [-1]",
        11,
    ),
    # Nobody knows where a function value was written, and the position of the call before it would be wrong.
    "matrix-value": (
        "let make = matrix.eye[int32]; print(matrix.ones[int32]([1]).sum(0)); print(make(-1))",
        "Runtime error: matrix.eye: dimension 0 is negative in the shape [-1, -1]",
        0,
    ),
    "frozen-object": (
        "let row = (Item(),); let (kept,) = row; kept.n := 2",
        "cannot change a frozen object",
        12,
    ),
    "frozen-by-protocol": (
        "let row = (Item(),); let (kept,) = row; let seen: HasN = kept; seen.n := 2",
        "cannot change a frozen object",
        0,
    ),
}


@pytest.mark.parametrize("operation", RUNTIME_OPERATIONS)
def test_an_operation_of_the_runtime_says_where_it_failed(tmp_path: Path, operation: str) -> None:
    body, message, column = RUNTIME_OPERATIONS[operation]
    call = "fn main() -> None:\n    use(7, matrix.ones[int32]([2, 2]), [1])\n"

    result = run_program(tmp_path, f"{HOLDER}{_lines(body)}\n{call}", capture_native_output=True)

    place = f"  --> program.sl:{HOLDER.count(chr(10)) + 1 + body.count('; ')}:{column}\n" if column else ""
    assert (result.returncode, result.stderr) == (-6 if "parse" in message else 1, f"{message}\n{place}")


HANDLED = """effect Ask:
    fn ask(n: int32) -> int32:
        ...

fn use(n: int32) -> int32 & {Ask}:
    let got = perform Ask.ask(n)
    return got + 1

"""
# Where the operation runs: the program, and the position of its `%`.
CONTEXTS = {
    "task": (
        """async fn work(n: int32) -> int32:
    return 10 % n

async fn main() -> None:
    print('before')
    print(await work(0))
""",
        "2:15",
    ),
    "generator": (
        """fn items(n: int32) -> Iterator[int32]:
    yield n
    yield 10 % n

fn main() -> None:
    print('before')
    print(to_list(items(0)))
""",
        "3:14",
    ),
    "clause": (
        HANDLED
        + """fn main() -> None:
    print('before')
    let got = handle use(0):
        effect Ask.ask(n) => resume 10 % n
    print(got)
""",
        "12:40",
    ),
    "resumed": (
        """effect Ask:
    fn ask(n: int32) -> int32:
        ...

fn use(n: int32) -> int32 & {Ask}:
    let got = perform Ask.ask(n)
    return 10 % got

fn main() -> None:
    print('before')
    let got = handle use(0):
        effect Ask.ask(n) => resume n
    print(got)
""",
        "7:15",
    ),
    "lambda": (
        """fn main() -> None:
    let rest = lambda n: int32 -> int32 => 10 % n
    print('before')
    print(rest(0))
""",
        "2:47",
    ),
}


@pytest.mark.parametrize("context", CONTEXTS)
def test_the_position_is_the_operation_also_in_another_context(tmp_path: Path, context: str) -> None:
    source, place = CONTEXTS[context]

    result = run_program(tmp_path, source, capture_native_output=True)

    assert (result.returncode, result.stdout.splitlines()[0]) == (TRAP, "before")
    assert result.stderr == f"Runtime error: division by zero\n  --> program.sl:{place}\n"


def test_one_function_reports_the_position_of_each_check(tmp_path: Path) -> None:
    source = """fn rest(a: int32, b: int32) -> int32:
    let first = 10 % a
    let second = first % b
    return second

fn main() -> None:
    print(rest(7, 2))
    print(rest(7, 0))
"""

    result = run_program(tmp_path, source, capture_native_output=True)

    assert (result.returncode, result.stdout) == (TRAP, "1\n")
    assert result.stderr == "Runtime error: division by zero\n  --> program.sl:3:24\n"


def test_a_refused_change_says_where_it_happened(tmp_path: Path) -> None:
    source = """fn main() -> None:
    print('before')
    let rows = ([1],)
    let (row,) = rows
    row.append(1)
"""

    result = run_program(tmp_path, source, capture_native_output=True)

    assert (result.returncode, result.stdout) == (TRAP, "before\n")
    assert result.stderr == "cannot change a frozen list\n  --> program.sl:5:5\n"


@pytest.mark.parametrize(
    ("statement", "place"),
    [("rows.append(i)", "  --> program.sl:6:9\n"), ("text := `{text}{text}`", "")],
    ids=["generated", "runtime"],
)
def test_a_program_without_memory_says_so(tmp_path: Path, statement: str, place: str) -> None:
    source = tmp_path / "program.sl"
    source.write_text(
        "fn main() -> None:\n    print('before')\n    let rows: list[int32] = []\n    let text = 'abcdefgh'\n"
        f"    for i in 0..2000000000:\n        {statement}\n"
    )
    compiled = compile_program(source, tmp_path / "build")
    assert compiled.returncode == 0, compiled.stderr

    result = subprocess.run(
        [tmp_path / "build" / "program"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (2**28, 2**28)),
    )

    assert result.returncode in {TRAP, -signal.SIGABRT}
    assert (result.stdout, result.stderr) == ("before\n", f"Runtime error: out of memory\n{place}")


_WIDE = "record Wide:\n" + "".join(f"    f{index}: int64\n" for index in range(128)) + "\n"
_WIDE_VALUE = f"Wide {{ {', '.join(f'f{index}: 1' for index in range(128))} }}"


@pytest.mark.parametrize(
    ("declaration", "main", "held", "value"),
    [
        (
            "class Node:\n    held: Option[Node]\n    fn new(held: Option[Node]):\n        self.held = held\n",
            "fn main",
            "Node",
            "Node(held)",
        ),
        (
            "protocol First:\n    f0: int64\nclass Node:\n    held: Option[Node]\n    value: First\n"
            "    fn new(held: Option[Node], value: First):\n        self.held = held\n        self.value = value\n",
            "fn main",
            "Node",
            "Node(held, wide)",
        ),
        (
            "fn chain(held: Option[Iterator[int64]], wide: Wide) -> Iterator[int64]:\n    yield wide.f0\n",
            "fn main",
            "Iterator[int64]",
            "chain(held, wide)",
        ),
        (
            "async fn chain(held: Option[Task[int64]], wide: Wide) -> int64:\n    return wide.f0\n",
            "async fn main",
            "Task[int64]",
            "chain(held, wide)",
        ),
    ],
    ids=["object", "protocol_value", "generator", "task"],
)
def test_a_chain_that_uses_all_the_memory_says_so(
    tmp_path: Path, declaration: str, main: str, held: str, value: str
) -> None:
    source = tmp_path / "program.sl"
    source.write_text(
        f"{_WIDE}{declaration}{main}() -> None:\n    print('before')\n    let wide = {_WIDE_VALUE}\n"
        f"    let held: Option[{held}] = None\n    for i in 0..2000000000:\n        held := {value}\n"
    )
    compiled = compile_program(source, tmp_path / "build")
    assert compiled.returncode == 0, compiled.stderr

    result = subprocess.run(
        [tmp_path / "build" / "program"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (2**28, 2**28)),
    )

    assert (result.returncode, result.stdout) == (-signal.SIGABRT, "before\n"), result.stderr
    assert result.stderr == "Runtime error: out of memory\n"


@pytest.mark.parametrize(
    "value",
    [
        # Counted in 64 bits, the first two sizes are 4 bytes and 1 byte.
        "'abcd'.repeat(4611686018427387905).len()",
        "'a'.pad_end(4611686018427387905, '\\u{1F600}').len()",
        "(try random.secure_bytes(9223372036854775807)).len()",
    ],
)
def test_a_size_that_no_memory_has_ends_the_program(tmp_path: Path, value: str) -> None:
    source = (
        "import std.numbers.random as random\nfrom std.numbers.random import RandomError\n\n"
        f"fn main() -> Result[None, RandomError]:\n    print('before')\n    print({value})\n    return Ok(None)\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)

    assert (result.returncode, result.stdout) == (-signal.SIGABRT, "before\n"), result.stderr
    assert result.stderr == "Runtime error: out of memory\n"
