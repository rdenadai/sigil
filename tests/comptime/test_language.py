"""Contracts, refinement types, `compare` and matrices inside an evaluation, as in docs/examples/04-expert/33-comptime.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.comptime.runner import Runner
from tests.comptime.programs import NEEDS_POSIX, constants, errors

pytestmark = pytest.mark.skipif(NEEDS_POSIX, reason="the evaluation needs a POSIX system")

DECLARATIONS = """import std.numbers.matrix as matrix

type Port = int32 where 1 <= value <= 65535
type Low = Port where below(value)
type Items = tuple[int32, ...] where len(value) == 2

const LIMIT: int32 = comptime 512 * 2

pure fn below(n: int32) -> bool:
    return n < LIMIT

record Span:
    low: int32
    high: int32
    invariant low <= high

type Wide = Span where value.high - value.low > 5

class Version:
    pub major: int32
    pub minor: int32

    fn new(self, major: int32, minor: int32):
        self.major = major
        self.minor = minor

    pub fn compare(self, other: Self) -> int32:
        if self.major != other.major:
            return self.major.compare(other.major)
        return self.minor.compare(other.minor)

class Server:
    pub port: Port

    fn new(self, port: Port):
        self.port = port

    pub fn move(self, by: int32) -> None:
        self.port := Port(self.port + by)

fn moved(start: int32, by: int32) -> int32:
    requires start > 0
    ensures result > start
    let server = Server(Port(start))
    server.move(by)
    return server.port

fn ports() -> array[Port, 2]:
    let found: list[Port] = [80, Port(LIMIT + 1)]
    return ![found.get(0), found.get(1)]

fn parsed(n: int32) -> string:
    return match Low.from(n):
        Ok(port) => `low {port}`
        Err(error) => `{error.type_name} {error.message}`

fn width(low: int32, high: int32) -> int32:
    let span: Wide = Wide(Span { low: low, high: high })
    return span.high - span.low

fn newest() -> int32:
    let found = [Version(1, 9), Version(3, 1), Version(3, 0)]
    found.sort()
    let last = found.get(2)
    let top = max(Version(2, 2), last)
    return top.major * 100 + top.minor * 10 + int32(Version(1, 0) < Version(1, 1) ? 1 : 0)

fn product() -> array[float64, 2]:
    let a = m![[1.0, 2.0], [3.0, 4.0]]
    let b = match matrix.matmul(a, m![1.0, 1.0]):
        Ok(found) => found * 2.0
        Err(_) => m![0.0, 0.0]
    return ![b.sum(), a.max()]

fn cells() -> Matrix[int32]:
    let a: Matrix[int32] = m![[1, 2], [3, 4]]
    return a + a

fn cell_total() -> int32:
    return cells().sum()

fn unequal() -> float64:
    let a = m![[1.0, 2.0], [3.0, 4.0]]
    return (a.transpose() + long(3)).sum()

fn long(count: int32) -> Matrix[float64]:
    return matrix.zeros([count])
"""
MAIN = "\nfn main() -> None:\n    print(1)\n"


def test_what_an_evaluation_can_use(tmp_path: Path, runner: Runner) -> None:
    values = {
        "moved(80, 5)": "85",
        "parsed(3)": "low 3",
        "parsed(5000)": "Low requires below(value)",
        "width(1, 9)": "8",
        "newest()": "311",
        "cell_total()": "20",
        "product().get(0)": "20.0",
    }
    names = {f"VALUE_{index}": text for index, text in enumerate(values)}
    lines = "".join(f"const {name} = comptime {text}\n" for name, text in names.items())
    found = constants(tmp_path, runner, f"{DECLARATIONS}{lines}const PORTS: array[int32, 2] = comptime ports(){MAIN}")
    assert {text: found[name] for name, text in names.items()} == values
    assert found["PORTS"] == b"\x50\0\0\0\x01\x04\0\0"


@pytest.mark.parametrize(
    ("operand", "message"),
    [
        ("moved(1 - 1, 5)", "contract violated: requires start > 0"),
        ("moved(80, -5)", "contract violated: ensures result > start"),
        ("moved(80, 65535)", "contract violated: Port requires 1 <= value <= 65535"),
        ("width(9, 1)", "contract violated: invariant low <= high"),
        ("width(1, 2)", "contract violated: Wide requires value.high - value.low > 5"),
        ("unequal()", "the shapes [2, 2] and [3] do not fit together"),
    ],
)
def test_what_stops_an_evaluation(tmp_path: Path, runner: Runner, operand: str, message: str) -> None:
    source = f"{DECLARATIONS}const VALUE = comptime {operand}{MAIN}"
    (error,) = errors(tmp_path, runner, source)
    assert error.code == "E0408"
    assert message in error.message


def test_a_failure_hides_no_other_value(tmp_path: Path, runner: Runner) -> None:
    source = f"{DECLARATIONS}const A: int32 = comptime moved(1 - 1, 1)\nconst B: Port = comptime moved(1, 1)\nconst C: int8 = A{MAIN}"
    assert [(error.code, error.message.split(": ")[0]) for error in errors(tmp_path, runner, source)] == [
        ("E0408", "the evaluation failed")
    ]


def test_a_record_that_derives_the_protocols_of_json(tmp_path: Path, runner: Runner) -> None:
    """As in docs/examples/02-intermediate/28d-toml-documents.sl."""
    shapes = (
        "module shapes\n\nfrom std.formats.json import FromJson as Readable, ToJson\n\n"
        "@derive(Readable, ToJson)\nexport record Point:\n    x: int32\n\n"
        "export pure fn point_in(text: string) -> int32:\n"
        "    return match json.parse_as[Point](text):\n        Ok(point) => point.x\n        Err(_) => 0\n"
    ).replace("\n\nfrom", "\n\nimport std.formats.json as json\nfrom", 1)
    source = (
        "import std.formats.json as json\nfrom std.formats.json import FromJson\nfrom shapes import point_in\n\n"
        "@derive(FromJson)\nrecord Server:\n    port: int32\n\n"
        "pure fn port_in(text: string) -> int32:\n"
        "    return match json.parse_as[Server](text):\n        Ok(server) => server.port\n        Err(_) => 0\n\n"
        "const PORT = comptime port_in('{\"port\": 80}')\nconst X = comptime point_in('{\"x\": 7}')\n" + MAIN
    )
    found = constants(tmp_path, runner, source, shapes=shapes)
    assert (found["PORT"], found["X"]) == ("80", "7")
