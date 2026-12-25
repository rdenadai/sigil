"""Type tests on protocol values, and the conversion of an error by `try`."""

import pytest

from src.analyzer import SemanticAnalyzer
from tests.cli.std_modules import analyze as analyze_modules
from tests.cli.std_modules import errors as module_errors

# Coverage: docs/examples/03-advanced/16l-errors-of-several-types.sl

TYPES = """
enum Reason:
    Missing { message: string }
record Lost:
    message: string
    n: int32
record Other:
    code: string
record Box[T]:
    message: string
    v: T
class Heavy:
    pub message: string
    pub fn new(message: string):
        self.message = message
"""


def analyze(parse, body: str) -> dict:
    return SemanticAnalyzer(parse(TYPES + body)).analyze()


def failures(parse, body: str) -> list:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(parse, body)
    return list(caught.value.exceptions)


@pytest.mark.parametrize(
    "body",
    [
        "    return e is Lost ? e.n : 0\n",
        "    if e is not Lost:\n        return 0\n    return e.n\n",
        "    return match e:\n        Lost { n } => n\n        _ => 0\n",
        "    return match e:\n        lost: Lost => lost.n\n        _ => 0\n",
        "    return match e:\n        Box { v }: Box[int32] => v\n        box: Box[bool] => 1\n        _ => 0\n",
        "    return e is Heavy and e.message == '' ? 1 : 0\n",
    ],
)
def test_a_test_gives_the_type(parse, body: str) -> None:
    analyze(parse, f"fn f(e: Error) -> int32:\n{body}")


@pytest.mark.parametrize(
    ("test", "code", "message"),
    [
        ("e is Other", "E0322", "A value of protocol Error never holds Other"),
        ("e is int32", "E0322", "A value of protocol Error cannot be tested for int32"),
        ("e is Reason", "E0322", "A value of protocol Error cannot be tested for Reason"),
        ("e is Error", "E0322", "A value of protocol Error cannot be tested for Error"),
        ("e is Box", "E0372", "Generic type 'Box' expects 1 argument(s), got 0"),
    ],
)
def test_type_that_a_protocol_value_never_has(parse, test: str, code: str, message: str) -> None:
    (error,) = failures(parse, f"fn f(e: Error) -> bool:\n    return {test}\n")
    assert (error.code, error.message) == (code, message)


@pytest.mark.parametrize(
    ("arms", "code", "message"),
    [
        ("        Lost { n } => n\n", "E0376", "Match block must end with a bare '_' wildcard arm"),
        ("        Box { v } => 1\n        _ => 0\n", "E0322", "The test for 'Box' needs its type arguments"),
        ("        Nope { v } => 1\n        _ => 0\n", "E0361", "Unknown record or class 'Nope'"),
        ("        Other { code } => 1\n        _ => 0\n", "E0322", "A value of protocol Error never holds Other"),
    ],
)
def test_patterns_that_are_rejected(parse, arms: str, code: str, message: str) -> None:
    error = failures(parse, f"fn f(e: Error) -> int32:\n    return match e:\n{arms}")[0]
    assert (error.code, error.message) == (code, message)


def test_a_failed_test_keeps_the_protocol(parse) -> None:
    (error,) = failures(parse, "fn f(e: Error) -> int32:\n    if e is Lost:\n        return 0\n    return e.n\n")
    assert "Unknown member 'n' on 'Error'" in str(error)


def test_a_type_parameter_has_no_type_test(parse) -> None:
    (error,) = failures(parse, "fn f[E: Error](e: E) -> bool:\n    return e is Lost\n")
    assert error.code == "E0323"


def test_an_enum_is_no_error(parse) -> None:
    source = "fn f[E: Error](e: E) -> string:\n    return e.message\nlet x = f(Reason.Missing { message: 'm' })\n"
    (error,) = failures(parse, source)
    assert error.code == "E0304"
    assert error.help == "Keep the Reason in a field of a record that has the fields of the protocol"


@pytest.mark.parametrize(
    ("error", "accepted"), [("Lost", True), ("Heavy", True), ("Box[int32]", True), ("Other", False)]
)
def test_try_converts_an_error_that_conforms(parse, error: str, accepted: bool) -> None:
    body = f"fn f(r: Result[int32, {error}]) -> Result[int32, Error]:\n    return Ok(try r)\n"
    if accepted:
        analyze(parse, body)
        return
    (found,) = failures(parse, body)
    assert (found.code, found.message) == ("E0305", "Protocol 'Error' requires field 'message'")


@pytest.mark.parametrize("prefix", ["", "async "])
def test_main_can_fail_with_an_error(parse, prefix: str) -> None:
    analyze(parse, f"{prefix}fn main() -> Result[None, Error]:\n    return Ok(None)\n")


def test_main_rejects_an_own_protocol_with_that_name(parse) -> None:
    source = "protocol Error:\n    message: string\nfn main() -> Result[None, Error]:\n    return Ok(None)\n"
    assert failures(parse, source)[0].code == "E0369"


STD = """
import std.files.fs as fs
import std.files.io as io
import std.network.net as net
import std.system.process as process
import std.system.shared as shared
from std.data.collections import PersistentMap, PersistentSet, PersistentVector
from std.numbers.matrix import MatrixError
from std.concurrent.worker import WorkerError

fn need_{name}[T: {bound}](value: T) -> None:
    print('')
fn give_{name}(value: {kind}) -> None:
    need_{name}(value)
fn main() -> None:
    print('')
"""
ERROR_RECORDS = [
    "io.IoError",
    "net.NetError",
    "process.ProcessError",
    "shared.SharedError",
    "WorkerError",
    "MatrixError",
]
CONFORMING = [
    *(
        (kind, bound)
        for kind in ERROR_RECORDS
        for bound in ("Error", "Equatable", "Hashable", "Stringable", "Cloneable")
    ),
    *(
        (kind, bound)
        for kind in ("fs.FileInfo", "process.ExitStatus")
        for bound in ("Equatable", "Hashable", "Cloneable")
    ),
    ("process.ProcessResult", "Equatable"),
    ("process.ProcessResult", "Cloneable"),
    ("io.File", "Closeable[io.IoError]"),
    ("io.File", "Stringable"),
    ("io.Buffer", "Default"),
    ("io.Buffer", "Sized"),
    ("PersistentVector[int32]", "Default"),
    ("PersistentMap[string, int32]", "Default"),
    ("PersistentSet[int32]", "Default"),
]
NOT_CONFORMING = [
    *((kind, bound) for kind in ERROR_RECORDS for bound in ("Comparable", "Default")),
    ("process.ProcessResult", "Hashable"),
    ("process.ProcessResult", "Error"),
    ("io.File", "Cloneable"),
    ("io.File", "Default"),
    ("io.Buffer", "Cloneable"),
    ("io.Buffer", "Closeable[io.IoError]"),
    ("net.TcpStream", "Cloneable"),
    ("net.TcpStream", "Closeable[net.NetError]"),
    ("process.Child", "Cloneable"),
]


@pytest.mark.parametrize("bounds", [CONFORMING, NOT_CONFORMING], ids=["yes", "no"])
def test_core_protocols_of_the_std_types(tmp_path, bounds: list[tuple[str, str]]) -> None:
    head, rest = STD.split("fn need_", 1)
    pair, main = ("fn need_" + rest).split("fn main", 1)
    pairs = "".join(pair.format(name=i, kind=kind, bound=bound) for i, (kind, bound) in enumerate(bounds))
    source = f"{head}{pairs}fn main{main}"
    if bounds is CONFORMING:
        analyze_modules(tmp_path, source)
        return
    found = module_errors(tmp_path, source).splitlines()
    assert len([line for line in found if "conform" in line or "Protocol" in line]) == len(bounds), found
