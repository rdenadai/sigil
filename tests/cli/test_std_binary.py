"""Types and contracts of `std.formats.binary`.

Coverage program: docs/examples/02-intermediate/34-binary-data.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.main import RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.formats.binary as binary\nfrom std.formats.binary import BinaryError, BinaryReason, Order, Reader, Writer\n\n"
MAIN = "\nfn main() -> None:\n    print(1)\n"


def test_every_method_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}fn reading(data: list[byte]) -> Result[None, BinaryError]:\n"
        "    let source = Reader(data=data, order=Order.Little)\n"
        "    let one: int64 = try source.uint(bytes=1, order=Order.Big)\n"
        "    let two: int64 = try source.int(bytes=2, order=Order.Big)\n"
        "    let three: float64 = try source.float(bytes=4, order=Order.Big)\n"
        "    let four: list[byte] = try source.bytes(count=1)\n"
        "    let five: string = try source.text(count=1)\n"
        "    try source.skip(count=1)\n"
        "    let six: tuple[int64, int64] = (source.left(), source.position())\n"
        "    return Ok(None)\n\n"
        "fn writing(data: list[byte]) -> Result[list[byte], BinaryError]:\n"
        "    let out = Writer(order=Order.Little)\n"
        "    try out.uint(value=1, bytes=1, order=Order.Big)\n"
        "    try out.int(value=1, bytes=1, order=Order.Big)\n"
        "    out.float(value=1.0, bytes=8, order=Order.Big)\n"
        "    out.bytes(data=data)\n"
        "    out.text(value='a')\n"
        "    let size: int64 = out.len()\n"
        "    return Ok(out.to_bytes())\n\n"
        "fn told(error: BinaryError) -> string:\n"
        "    let place: int64 = error.position\n"
        "    return match error.reason:\n"
        "        BinaryReason.TooShort => 'short'\n"
        "        BinaryReason.DoesNotFit => 'large'\n"
        f"        BinaryReason.NotText => error.message\n{MAIN}",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("Writer().float(1.0, bytes=3)", "requires bytes == 4 or bytes == 8"),
        ("Reader([byte(1)]).at", "at"),
        ("Reader([1, 2])", "list[byte]"),
        ("Writer('little')", "Order"),
        ("binary.float_bits(1.0, 8)", "float_bits"),
        ("binary.part_of([byte(1)], 0, 1)", "part_of"),
        ("binary.append_bytes([byte(1)], [byte(2)], 0, 1)", "append_bytes"),
    ],
)
def test_wrong_uses_are_errors(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    let value = {line}\n")


def test_a_writer_that_a_pure_function_gets_stays_the_same(tmp_path: Path) -> None:
    changed = "pure fn add(out: Writer) -> None:\n    out.bytes([byte(1)])\n"
    assert "'add' is declared pure but changes its parameter 'out'" in errors(tmp_path, IMPORTS + changed + MAIN)
    own = "pure fn made() -> int64:\n    let out = Writer()\n    out.bytes([byte(1)])\n    return out.len()\n"
    analyze(tmp_path, IMPORTS + own + MAIN)


def test_a_program_needs_no_other_part_of_the_runtime(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, f"{IMPORTS}fn main() -> None:\n    print(Writer().to_bytes())\n")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == RuntimeParts()
