"""Native behaviour of `std.formats.uuid`, compared with Python, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/32-uuids.sl.
"""

from __future__ import annotations

import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = "import std.formats.uuid as uuid\nfrom std.formats.uuid import Uuid, UuidError\n\n"
SHOW = """fn show(found: Result[Uuid, UuidError]) -> None:
    match found:
        Ok(id) => print(`{id} {uuid.version(id)}`)
        Err(error) => print(error.message)

"""
# The examples of RFC 9562, appendix A and B, by version
EXAMPLES = {
    1: "C232AB00-9414-11EC-B3C8-9F6BDECED846",
    3: "5df41881-3aed-3515-88a7-2f4a814cf09e",
    4: "919108f7-52d1-4320-9bac-f847db4148a8",
    5: "2ed6657d-e927-568b-95e1-2665a8aea6a2",
    6: "1EC9414C-232A-6B00-B3C8-9F6BDECED846",
    7: "017F22E2-79B0-7CC3-98C4-DC0C0C07398F",
    8: "2489E9AD-2EE2-8E00-8EC9-32D5F69181C0",
}
# SHA-1 and MD5 add a block when the 16 bytes of the namespace, the name and the length do not fit in 64 bytes.
NAMES = ["", "www.example.com", "olá 🌍", *("a" * size for size in (38, 39, 40, 47, 48, 49, 103, 104, 1000))]


def program(body: str, declarations: str = "") -> str:
    return f"{HEADER}{declarations}fn main() -> None:\n" + "".join(f"    {line}\n" for line in body.splitlines())


def run_with(tmp_path: Path, source: str, code: str) -> subprocess.CompletedProcess[str]:
    """Run a program where a C function of the system has another answer."""
    built = run_program(tmp_path, source, capture_native_output=True)
    assert built.returncode == 0, built.stderr
    (tmp_path / "system.c").write_text(code)
    library = tmp_path / "system.so"
    subprocess.run(["cc", "-shared", "-fPIC", tmp_path / "system.c", "-o", library], check=True, timeout=60)
    return subprocess.run(
        [tmp_path / "build/program"],
        env={**os.environ, "LD_PRELOAD": str(library)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_a_name_gives_the_one_that_python_gives(tmp_path: Path) -> None:
    namespaces = {"DNS": uuid.NAMESPACE_DNS, "X500": uuid.NAMESPACE_X500, "MAX": uuid.UUID(int=2**128 - 1)}
    body, expected = "", ""
    for constant, namespace in namespaces.items():
        for name in NAMES:
            body += f"print(uuid.v5(uuid.{constant}, '{name}'))\nprint(uuid.v3(uuid.{constant}, '{name}'))\n"
            expected += f"{uuid.uuid5(namespace, name)}\n{uuid.uuid3(namespace, name)}\n"
    assert str(uuid.uuid5(uuid.NAMESPACE_DNS, "www.example.com")) == EXAMPLES[5]
    assert str(uuid.uuid3(uuid.NAMESPACE_DNS, "www.example.com")) == EXAMPLES[3]
    run_asan(tmp_path, program(body), expected)


def test_the_constants(tmp_path: Path) -> None:
    # The compiler does not evaluate the condition for the literals of the standard library.
    names = ["DNS", "URL", "OID", "X500", "NIL", "MAX"]
    values = [uuid.NAMESPACE_DNS, uuid.NAMESPACE_URL, uuid.NAMESPACE_OID, uuid.NAMESPACE_X500]
    values += [uuid.UUID(int=0), uuid.UUID(int=2**128 - 1)]
    body = "\n".join(f"show(uuid.parse(uuid.{name}))" for name in names)
    versions = [1, 1, 1, 1, 0, 0]
    expected = "".join(f"{value} {version}\n" for value, version in zip(values, versions, strict=True))
    result = run_program(tmp_path, program(body, SHOW))
    assert result.stdout == expected, result.stderr


def test_parse_accepts_what_other_programs_write(tmp_path: Path) -> None:
    texts, expected = [], ""
    for version, example in EXAMPLES.items():
        for form in (example, example.upper(), f"{{{example}}}", f"urn:uuid:{example}", example.replace("-", "")):
            texts.append(form)
            expected += f"{example.lower()} {version}\n"
    # The variant decides whether the number of the version says something.
    for text, version in (
        ("919108f7-52d1-9320-9bac-f847db4148a8", 0),
        ("919108f7-52d1-a320-9bac-f847db4148a8", 0),
        ("919108f7-52d1-0320-9bac-f847db4148a8", 0),
        ("919108f7-52d1-4320-7bac-f847db4148a8", 0),
        ("919108f7-52d1-4320-cbac-f847db4148a8", 0),
        ("919108f7-52d1-4320-bbac-f847db4148a8", 4),
    ):
        texts.append(text)
        expected += f"{text} {version}\n"
    run_asan(tmp_path, program("\n".join(f"show(uuid.parse('{text}'))" for text in texts), SHOW), expected)


def test_parse_says_what_is_wrong(tmp_path: Path) -> None:
    length = "parse: expected 32 digits, or 36 characters with `-`"
    cases = {
        "": length,
        "{": "parse: expected '}' at the end",
        "{}": length,
        "urn:uuid:": length,
        "550e8400-e29b-41d4-a716-44665544000": length,
        " 550e8400-e29b-41d4-a716-446655440000": length,
        "{550e8400-e29b-41d4-a716-446655440000": "parse: expected '}' at the end",
        "550e8400-e29b-41d4-a716-446655440000}": length,
        "550e8400-e29b-41d4-a716-44665544000g": "parse: expected a digit at position 35",
        "550e8400e-29b-41d4-a716-446655440000": "parse: expected '-' at position 8",
        "urn:uuid:-50e8400-e29b-41d4-a716-446655440000": "parse: expected a digit at position 9",
        "550e8400-e29b-41d4-a716-4466554400é": "parse: expected a digit at position 34",
        "@50e8400e29b41d4a716446655440000": "parse: expected a digit at position 0",
        "`50e8400e29b41d4a716446655440000": "parse: expected a digit at position 0",
        "/50e8400e29b41d4a716446655440000": "parse: expected a digit at position 0",
        ":50e8400e29b41d4a716446655440000": "parse: expected a digit at position 0",
    }
    body = "\n".join(f"show(uuid.parse('{text}'))" for text in cases)
    run_asan(tmp_path, program(body, SHOW), "".join(f"{message}\n" for message in cases.values()))


def test_the_bytes_have_the_order_of_the_text(tmp_path: Path) -> None:
    example = uuid.UUID(EXAMPLES[7])
    source = f"""{HEADER}import std.formats.encoding as encoding

{SHOW}fn main() -> None:
    let id: Uuid = Uuid('{example}')
    print(encoding.hex(uuid.to_bytes(id)))
    show(uuid.from_bytes(uuid.to_bytes(id)))
    show(uuid.from_bytes(uuid.to_bytes(uuid.MAX)))
    show(uuid.from_bytes([]))
    show(uuid.from_bytes([...uuid.to_bytes(id), byte(1)]))
"""
    expected = f"{example.hex}\n{example} 7\n{uuid.UUID(int=2**128 - 1)} 0\n"
    wrong = "from_bytes: expected 16 bytes but got"
    run_asan(tmp_path, source, f"{expected}{wrong} 0\n{wrong} 17\n")


def test_random_ones_are_different(tmp_path: Path) -> None:
    result = run_program(tmp_path, program("for _ in 0..1000:\n    print(uuid.v4())"))
    made = [uuid.UUID(line) for line in result.stdout.splitlines()]
    assert len(set(made)) == 1000
    assert all(one.version == 4 and one.variant == uuid.RFC_4122 for one in made)
    # Each of the 122 random bits is 0 in some and 1 in others.
    anywhere, everywhere = 0, 2**128 - 1
    for one in made:
        anywhere |= one.int
        everywhere &= one.int
    assert (anywhere ^ everywhere).bit_count() == 122


def test_a_million_of_one_thread_are_in_order(tmp_path: Path) -> None:
    body = """let last = uuid.v7()
print(last)
let wrong: int64 = 0
for _ in 0..1000000:
    let next = uuid.v7()
    if next <= last:
        wrong += 1
    last := next
print(wrong)
print(last)"""
    before = time.time_ns() // 1_000_000
    result = run_program(tmp_path, program(body), capture_native_output=True, optimize=True)
    after = time.time_ns() // 1_000_000
    assert result.returncode == 0, result.stderr
    first, wrong, last = result.stdout.splitlines()
    assert wrong == "0"
    assert before <= uuid.UUID(first).int >> 80 <= uuid.UUID(last).int >> 80 <= after
    assert {uuid.UUID(first).version, uuid.UUID(last).version} == {7}


def test_they_grow_when_the_clock_goes_back(tmp_path: Path) -> None:
    # Each answer of the clock is one hour before the last one.
    code = """#include <time.h>
int clock_gettime(clockid_t clock, struct timespec *now) {
    static long calls;
    (void)clock;
    now->tv_sec = 1700000000 - 3600 * calls++;
    now->tv_nsec = 0;
    return 0;
}
"""
    result = run_with(tmp_path, program("for _ in 0..1000:\n    print(uuid.v7())"), code)
    made = result.stdout.splitlines()
    assert len(made) == 1000, result.stderr
    assert made == sorted(set(made))
    assert {uuid.UUID(one).int >> 80 for one in made} == {1_700_000_000_000}


@pytest.mark.parametrize("name", ["v4", "v7"])
def test_a_system_without_random_bits_ends_the_program(tmp_path: Path, name: str) -> None:
    code = """#include <errno.h>
#include <sys/types.h>
ssize_t getrandom(void *bytes, size_t size, unsigned flags) {
    (void)bytes, (void)size, (void)flags;
    errno = ENOSYS;
    return -1;
}
"""
    (tmp_path / "with").mkdir()
    result = run_with(tmp_path / "with", program(f"print('start')\nprint(uuid.{name}())"), code)
    assert result.returncode == 1
    assert result.stdout == "start\n"
    assert result.stderr == "Runtime error: uuid: Function not implemented\n"


def test_one_goes_where_a_string_goes(tmp_path: Path) -> None:
    source = f"""{HEADER}import std.formats.json as json
import std.concurrent.worker as worker

record User:
    id: Uuid
    name: string

fn names(user: User) -> list[Uuid]:
    let made: list[Uuid] = [user.id]
    for _ in 0..100:
        made.append(uuid.v7())
    return made

async fn main() -> Result[None, Error]:
    let ana = User {{ id: uuid.v7(), name: 'Ana' }}
    let users: map[Uuid, User] = {{ana.id: ana}}
    print(users.get(ana.id, ana).name)
    let text = try json.dump({{'id': ana.id}})
    print(text.len())
    print(text.contains(ana.id))
    let made = try await worker.join(try worker.spawn(names, ana))
    made.append(uuid.v7())
    print(made.get(0) == ana.id)
    let different = {{ana.id}}
    for id in made:
        different.add(id)
    print(different.len())
    return Ok(None)
"""
    run_asan(tmp_path, source, "Ana\n45\ntrue\ntrue\n102\n")


def test_the_compiler_makes_and_checks_them(tmp_path: Path) -> None:
    expected = uuid.uuid5(uuid.NAMESPACE_DNS, "a")
    body = f"const id = comptime uuid.v5(uuid.DNS, 'a')\nlet same: Uuid = '{expected}'\nprint(id)\nprint(id == same)"
    result = run_program(tmp_path, program(body))
    assert result.stdout == f"{expected}\ntrue\n", result.stderr

    result = run_program(tmp_path, program(f"let id: Uuid = '{str(expected).upper()}'\nprint(id) # comptime"))
    assert "E0401" in result.stderr and "is not a valid Uuid" in result.stderr

    result = run_program(tmp_path, program("print(comptime uuid.v4())"))
    assert "E0406" in result.stderr
