"""Types of `std.network.ip`.

Coverage program: docs/examples/02-intermediate/40-ip-addresses.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze

HEADER = "import std.network.ip as ip\nfrom std.network.ip import IpAddress, Cidr, IpError, IpReason\n\n"


def program(*lines: str) -> str:
    lines = ("let a = try ip.parse('::1')", "let n = try ip.parse_cidr('::/0')", *lines, "return Ok(None)")
    return HEADER + "fn main() -> Result[None, Error]:\n" + "".join(f"    {line}\n" for line in lines)


@pytest.mark.parametrize(
    "lines",
    [
        ("let b: IpAddress = a.unmap()", "let m: Cidr = try a.network(prefix=64)", "print(m.address() == b)"),
        ("let text: string = a.to_string()", "print(n.contains(a) and n.overlaps(n))", "let p: int32 = n.prefix()"),
        ("for part in try n.subnets(prefix=1):", "    let host: Iterator[IpAddress] = part.hosts()"),
        ("let seen: set[IpAddress] = {a}", "let known: map[Cidr, int32] = {n: 1}"),
        ("let found = take(n.hosts(), 3) |> to_list()", "let values: list[IpAddress] = try found"),
    ],
)
def test_valid_programs(tmp_path: Path, lines: tuple[str, ...]) -> None:
    analyze(tmp_path, program(*lines))


@pytest.mark.parametrize(
    ("line", "code"),
    [
        ("print(a.low)", "E0368"),
        ("print(n.length)", "E0368"),
        ("print(a < a)", "E0300"),
        ("print(n.contains('::1'))", "E0307"),
        ("let m: Cidr = a.network(1)", "E0300"),
        ("print(ip.high_mask(1))", "E0362"),
    ],
)
def test_rejected_programs(tmp_path: Path, line: str, code: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, program(line))
    assert code in [error.code for error in caught.value.exceptions]  # type: ignore[attr-defined]
