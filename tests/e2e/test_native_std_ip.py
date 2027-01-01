"""Native behaviour of `std.network.ip`, compared with a bit-by-bit reference in Python, plain and under
AddressSanitizer.

Coverage program: docs/examples/02-intermediate/40-ip-addresses.sl.
"""

from __future__ import annotations

import ipaddress
import random
import re
from itertools import islice
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = "import std.network.ip as ip\nfrom std.network.ip import IpAddress, Cidr, IpError\n\n"
Address = tuple[int, int]  # width and value


def program(body: str, declarations: str = "") -> str:
    lines = "".join(f"    {line}\n" for line in [*body.splitlines(), "return Ok(None)"])
    return f"{HEADER}{declarations}fn main() -> Result[None, Error]:\n{lines}"


def text_of(width: int, value: int) -> str:
    """The canonical text, written here: Python renders `::ffff:0:0/96` with dots."""
    if width == 32:
        return ".".join(str((value >> shift) & 255) for shift in (24, 16, 8, 0))
    groups = [(value >> (112 - 16 * slot)) & 0xFFFF for slot in range(8)]
    runs = [(len(m.group()), -m.start()) for m in re.finditer("1{2,}", "".join("1" if g == 0 else "0" for g in groups))]
    if not runs:
        return ":".join(f"{g:x}" for g in groups)
    length, start = max(runs)[0], -max(runs)[1]
    head, tail = groups[:start], groups[start + length :]
    return ":".join(f"{g:x}" for g in head) + "::" + ":".join(f"{g:x}" for g in tail)


def bit(width: int, value: int, place: int) -> int:
    return (value >> (width - 1 - place)) & 1


def shares(width: int, one: int, other: int, prefix: int) -> bool:
    return all(bit(width, one, place) == bit(width, other, place) for place in range(prefix))


def masked(width: int, value: int, prefix: int) -> int:
    return sum(bit(width, value, place) << (width - 1 - place) for place in range(prefix))


def hosts(width: int, base: int, prefix: int, count: int) -> list[int]:
    last = base + 2 ** (width - prefix) - 1
    first = base
    if width - prefix >= 2:
        first, last = base + 1, last - 1 if width == 32 else last
    return list(islice(iter(range(first, min(last, first + count) + 1)), count))


def samples(width: int) -> list[int]:
    chance = random.Random(width)
    top = 2**width - 1
    values = [0, 1, top, top - 1, 2 ** (width - 1), top >> 1]
    values += [chance.getrandbits(width) for _ in range(6)]
    # Zero groups, for `::`, and bits around the two halves of an IPv6 address
    values += [chance.getrandbits(width) & chance.getrandbits(width) & chance.getrandbits(width) for _ in range(6)]
    return values + ([2**64 - 1, 2**64, 2**63, 0xFFFF_7F00_0001] if width == 128 else [])


def reference_parse(text: str) -> Address | None:
    if "%" in text:
        return None
    try:
        found = ipaddress.ip_address(text)
    except ValueError:
        return None
    return found.max_prefixlen, int(found)


def literals() -> list[str]:
    chance = random.Random(104)
    valid = [text_of(width, value) for width in (32, 128) for value in samples(width)]
    valid += [str(ipaddress.IPv6Address(value).exploded).upper() for value in samples(128)[:8]]
    valid += ["::1.2.3.4", "1:2:3:4:5:6:1.2.3.4", "1::1.2.3.4", "1:2:3:4:5:6:7::", "::2:3:4:5:6:7:8", "0:0::0:0"]
    wrong = ["", ":", ":::", "1::2::3", "1:2:3:4:5:6:7:8:9", "1:2:3:4:5:6:7:8::", "1:2:3:4:5:6:7::8", "12345::"]
    wrong += ["1.2.3", "1.2.3.4.5", "256.1.1.1", "01.2.3.4", "1.2.3.00", " 1.2.3.4", "1.2.3.4 ", "1.2.3.4:80"]
    wrong += ["[::1]", "::1%eth0", "::01.2.3.4", "1:2:3:4:5:6:7:1.2.3.4", "1.2.3.4::", ":1::", "1:", "::g", "-1.2.3.4"]
    alphabet = "0123456789abcdefABCDEF::::.... g%[]/-+"
    for _ in range(250):
        text = list(chance.choice(valid))
        for _ in range(chance.randint(1, 2)):
            place = chance.randrange(len(text) + 1)
            action = chance.randrange(3)
            text[place : place + (action != 0)] = [] if action == 1 else [chance.choice(alphabet)]
        wrong.append("".join(text))
    return valid + wrong


def test_parsing_and_formatting_match_the_reference(tmp_path: Path) -> None:
    texts = literals()
    declarations = """fn show(text: string) -> None:
    match ip.parse(text):
        Ok(found) => print(`{found} {found.is_ipv4()}`)
        Err(error) => print('no')

"""
    listed = ", ".join(f"'{text}'" for text in texts)
    body = f"let texts: list[string] = [{listed}]\nfor text in texts:\n    show(text)"
    expected = ""
    for text in texts:
        found = reference_parse(text)
        expected += "no\n" if found is None else f"{text_of(*found)} {'true' if found[0] == 32 else 'false'}\n"
    run_asan(tmp_path, program(body, declarations), expected)


def test_prefixes_match_the_reference(tmp_path: Path) -> None:
    body, expected = "", ""
    for width in (32, 128):
        values = samples(width)
        chance = random.Random(width + 1)
        for prefix in range(width + 1):
            value = chance.choice(values)
            # Differs in one bit next to the prefix, on either side of it
            other = value ^ (1 << (width - 1 - min(max(prefix + chance.choice((-1, 0)), 0), width - 1)))
            base, near = masked(width, value, prefix), chance.choice((0, prefix, width, max(prefix - 1, 0)))
            body += f"check('{text_of(width, value)}', '{text_of(width, other)}', {prefix}, {near})\n"
            inside = shares(width, base, other, prefix)
            overlap = shares(width, base, masked(width, other, near), min(prefix, near))
            expected += f"{text_of(width, base)}/{prefix} {str(inside).lower()} {str(overlap).lower()} "
            expected += f"{str(overlap).lower()}\n"
    declarations = """fn check(one: string, other: string, prefix: int32, near: int32) -> Result[None, IpError]:
    let network = try (try ip.parse(one)).network(prefix)
    let address = try ip.parse(other)
    let second = try address.network(near)
    let again = try ip.parse_cidr(network.to_string())
    assert again == network
    print(`{network} {network.contains(address)} {network.overlaps(second)} {second.overlaps(network)}`)
    return Ok(None)

"""
    body = "\n".join(f"try {line}" for line in body.splitlines())
    run_asan(tmp_path, program(body, declarations), expected)


def test_hosts_and_subnets_at_the_edges(tmp_path: Path) -> None:
    cases: list[tuple[int, int, int, int]] = []  # width, base, prefix, child
    for width in (32, 128):
        top = 2**width - 1
        for free in range(5):
            prefix = width - free
            for value in (0, top, samples(width)[7]):
                cases.append((width, masked(width, value, prefix), prefix, width - free // 2))
        # Large networks, of which only the beginning is pulled
        cases += [(width, 0, 0, 0), (width, 0, 0, 1), (width, 0, 0, 2), (width, 0, 0, width)]
    cases += [(128, 0, 0, 63), (128, 0, 0, 64), (128, 0, 0, 65), (128, 2**64 - 4, 126, 128)]
    cases += [(128, masked(128, 2**128 - 1, 62), 62, 64), (128, 0, 63, 65), (128, 0, 8, 10)]
    body, expected = "", ""
    for width, base, prefix, child in cases:
        body += f"try check('{text_of(width, base)}/{prefix}', {child})\n"
        for host in hosts(width, base, prefix, 20):
            expected += f"{text_of(width, host)}\n"
        step = 2 ** (width - child)
        for part in islice(iter(range(base, base + 2 ** (width - prefix), step)), 6):
            expected += f"{text_of(width, part)}/{child}\n"
    declarations = """fn check(text: string, child: int32) -> Result[None, Error]:
    let network = try ip.parse_cidr(text)
    for host in take(network.hosts(), 20):
        print(host)
    for part in take(try network.subnets(child), 6):
        print(part)
    return Ok(None)

"""
    run_asan(tmp_path, program(body, declarations), expected)


def test_classification_unmap_and_equality(tmp_path: Path) -> None:
    ranges = {
        32: [("unspecified", "0.0.0.0/32"), ("loopback", "127.0.0.0/8"), ("private", "10.0.0.0/8")]
        + [("private", "172.16.0.0/12"), ("private", "192.168.0.0/16"), ("link_local", "169.254.0.0/16")]
        + [("multicast", "224.0.0.0/4")],
        128: [("unspecified", "::/128"), ("loopback", "::1/128"), ("private", "fc00::/7")]
        + [("link_local", "fe80::/10"), ("multicast", "ff00::/8")],
    }
    kinds = ["unspecified", "loopback", "private", "link_local", "multicast"]
    body, expected = "", ""
    for width, known in ranges.items():
        values = set(samples(width))
        for _, text in known:
            network = ipaddress.ip_network(text)
            first, last = int(network[0]), int(network[-1])
            values |= {v for v in (first - 1, first, last, last + 1) if 0 <= v < 2**width}
        for value in sorted(values):
            body += f"try show('{text_of(width, value)}')\n"
            flags = []
            for kind in kinds:
                inside = any(
                    name == kind and ipaddress.ip_address(value) in ipaddress.ip_network(text)
                    for name, text in known
                    if width == 32
                ) or any(
                    name == kind and ipaddress.IPv6Address(value) in ipaddress.ip_network(text)
                    for name, text in known
                    if width == 128
                )
                flags.append("1" if inside else "0")
            mapped = width == 128 and value >> 32 == 0xFFFF
            expected += f"{''.join(flags)} {text_of(32, value & 0xFFFFFFFF) if mapped else text_of(width, value)}\n"
    for address in ("::ffff:127.0.0.1", "::fffe:127.0.0.1", "::1:ffff:127.0.0.1"):
        body += f"try show('{address}')\n"
        value = int(ipaddress.IPv6Address(address))
        expected += f"00000 {'127.0.0.1' if value >> 32 == 0xFFFF else text_of(128, value)}\n"
    declarations = """fn flags(a: IpAddress) -> string:
    let found = [a.is_unspecified(), a.is_loopback(), a.is_private(), a.is_link_local(), a.is_multicast()]
    let digits = ''
    for flag in found:
        digits := `{digits}{flag ? 1 : 0}`
    return digits

fn show(text: string) -> Result[None, IpError]:
    let a = try ip.parse(text)
    print(`{flags(a)} {a.unmap()}`)
    return Ok(None)

"""
    body += "let one = try ip.parse('1.2.3.4')\nlet mapped = try ip.parse('::ffff:1.2.3.4')\n"
    body += "print(one == mapped)\nprint(one == mapped.unmap())\nprint(mapped.is_ipv6() and not mapped.is_ipv4())\n"
    body += "let seen: set[IpAddress] = {one, mapped, mapped.unmap()}\nprint(len(seen))\n"
    body += "let networks: set[Cidr] = {try one.network(8), try one.network(8), try one.network(9)}\n"
    body += "print(len(networks))\nprint((try mapped.network(0)).contains(one))\n"
    body += "print((try mapped.network(0)).overlaps(try one.network(0)))"
    expected += "false\ntrue\ntrue\n2\n2\nfalse\nfalse\n"
    run_asan(tmp_path, program(body, declarations), expected)


ADDRESS_ERRORS = {
    "": 0,
    " 1.2.3.4": 0,
    "1.2.3.4 ": 6,
    "256.0.0.1": 0,
    "1.2.3.04": 6,
    "1.2.3": 5,
    "1.2.3.4.5": 7,
    "1.é.3.4": 2,
    "é": 0,
    "1::2::3": 4,
    "1:2:3:4:5:6:7:8:9": 16,
    "1::12345": 3,
    "1::g": 3,
    "1:": 2,
    ":1": 0,
    "::1%eth0": 2,
    "::1.2.3.256": 8,
}
PREFIX_ERRORS = {
    "1.2.3.0": 7,
    "1.2.3.0/": 8,
    "1.2.3.0/+8": 8,
    "1.2.3.0/-1": 8,
    "1.2.3.0/08": 8,
    "1.2.3.0/8/8": 9,
    "1.2.3.0/33": 8,
    "::/129": 3,
    "::/99999999999999999999": 3,
    "::/ 1": 3,
}


def test_errors_say_why_and_where(tmp_path: Path) -> None:
    declarations = """fn show[T](found: Result[T, IpError]) -> None:
    match found:
        Ok(_) => print('ok')
        Err(error) => print(`{error.reason} {error.offset}`)

"""
    calls = [(f"ip.parse('{text}')", f"InvalidAddress {place}") for text, place in ADDRESS_ERRORS.items()]
    calls += [(f"ip.parse_cidr('{text}')", f"InvalidPrefix {place}") for text, place in PREFIX_ERRORS.items()]
    calls += [
        ("ip.parse_cidr('1.2.3/99')", "InvalidAddress 5"),
        ("ip.parse_cidr('1.2.3.4/024')", "InvalidPrefix 8"),
        ("ip.parse_cidr('192.0.2.42/24')", "HostBitsSet None"),
        ("ip.parse_cidr('::1/0')", "HostBitsSet None"),
        ("ip.parse_cidr('2001:db8::1/64')", "HostBitsSet None"),
    ]
    body = "let v4 = try ip.parse('1.2.3.4')\nlet v6 = try ip.parse('::')\n"
    body += "".join(f"show({call})\n" for call, _ in calls)
    numeric = ["v4.network(-1)", "v4.network(33)", "v6.network(129)"]
    numeric += [f"(try v4.network(24)).subnets({prefix})" for prefix in (23, 33, -1)] + [
        "(try v6.network(0)).subnets(129)"
    ]
    body += "".join(f"show({call})\n" for call in numeric)
    body += "show(v4.network(32))\nshow(v6.network(128))"
    expected = "".join(f"{wanted}\n" for _, wanted in calls) + "InvalidPrefix None\n" * len(numeric) + "ok\nok\n"
    run_asan(tmp_path, program(body, declarations), expected)


@pytest.mark.parametrize("optimize", [False, True])
def test_the_start_of_every_address_in_both_builds(tmp_path: Path, optimize: bool) -> None:
    body = "for host in take((try ip.parse_cidr('::/0')).hosts(), 1000):\n    last := host\nprint(last)"
    body = f"let last = try ip.parse('::')\n{body}"
    result = run_program(tmp_path, program(body), optimize=optimize)
    assert result.stdout == "::3e8\n", result.stderr


@pytest.mark.parametrize("call", ["ip.IpAddress(true, 0, 0x100000000)", "ip.Cidr(try ip.parse('1.2.3.4'), 24)"])
def test_a_constructor_refuses_what_parse_would_not_give(tmp_path: Path, call: str) -> None:
    result = run_program(tmp_path, program(f"print({call})"))
    assert result.returncode != 0 and result.stdout == "", result.stdout
