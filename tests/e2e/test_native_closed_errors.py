"""SEP-120: `Result[T, Union[E1, E2]]` across functions and modules. Set SIGIL_STANDALONE_E2E to test a binary."""

from pathlib import Path
import json
import subprocess

import pytest

from tests.e2e import closed_error_programs as programs
from tests.e2e.native_harness import E2E_SKIP, HANG_SECONDS, ROOT, compiler_command, run_with_asan

# Coverage: docs/examples/03-advanced/16m-closed-error-sets.sl
pytestmark = E2E_SKIP

EXAMPLE = ROOT / "docs/examples/03-advanced/16m-closed-error-sets.sl"
EXAMPLE_OUTPUT = "abc\nempty\nio\ndenied\n"

RECORDS = """\
record A:
    message: string

record B:
    message: string

record C:
    message: string

fn low(n: int32) -> Result[int32, Union[A, C]]:
    if n == 1:
        return Err(A { message: `a{n}` })
    if n == 2:
        return Err(C { message: `c{n}` })
    return Ok(n)
"""

# The ways in which a set reaches the match of a caller. `{set}` is the set that the match sees.
FORWARDERS = {
    "direct": """
fn high(n: int32) -> Result[int32, {set}]:
    return Ok(try low(n))
""",
    "generic": """
fn relay[E](result: Result[int32, E]) -> Result[int32, E]:
    return Ok(try result)

fn high(n: int32) -> Result[int32, {set}]:
    return Ok(try relay(low(n)))
""",
    "catch": """
fn high(n: int32) -> Result[int32, {set}]:
    try:
        return Ok(try low(n))
    catch Err(error):
        return Err(error)
""",
    "async": """
async fn later(n: int32) -> Result[int32, Union[A, C]]:
    return low(n)

async fn high(n: int32) -> Result[int32, {set}]:
    return Ok(try await later(n))
""",
}


def _caller(path: str, members: str, arms: str) -> str:
    start, call = ("async fn", "await high(n)") if path == "async" else ("fn", "high(n)")
    return (
        RECORDS
        + FORWARDERS[path].replace("{set}", members)
        + f"""
{start} main():
    for n in [0, 1, 2]:
        match {call}:
            Ok(value) => print(value)
            Err(error) => print(match error:
{arms}
            )
"""
    )


def _check(tmp_path: Path, source: str) -> list[dict[str, object]]:
    (tmp_path / "program.sl").write_text(source)
    command = [*compiler_command(), "check", "--format=json", str(tmp_path / "program.sl")]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)
    return json.loads(result.stdout)["diagnostics"]


def _rejected(tmp_path: Path, source: str, code: str) -> str:
    diagnostics = _check(tmp_path, source)
    assert [entry["code"] for entry in diagnostics] == [code], diagnostics
    return json.dumps(diagnostics)


def _replaced(source: str, old: str, new: str) -> str:
    assert source.count(old) == 1, old
    return source.replace(old, new)


@pytest.mark.parametrize("optimize", [False, True])
def test_example(tmp_path: Path, optimize: bool) -> None:
    run_with_asan(tmp_path, EXAMPLE.read_text(), EXAMPLE_OUTPUT, optimize=optimize)


LOAD = "-> Result[string, Union[IoError, ConfigError]]:"
CHECKED = "-> Result[string, Union[ConfigError, PolicyError, IoError]]:"


@pytest.mark.parametrize(
    ("changes", "code", "named"),
    [
        ([(LOAD, "-> Result[string, IoError]:")], "E0300", ""),
        ([("            config: ConfigError => config.message\n", "")], "E0320", "ConfigError"),
        # The arm for IoError goes too, or it would be a second error.
        (
            [
                (CHECKED, "-> Result[string, Union[ConfigError, PolicyError]]:"),
                ("            io: IoError => 'io'\n", ""),
            ],
            "E0300",
            "",
        ),
    ],
)
def test_example_mutations_are_rejected(tmp_path: Path, changes: list[tuple[str, str]], code: str, named: str) -> None:
    source = EXAMPLE.read_text()
    for old, new in changes:
        source = _replaced(source, old, new)
    assert named in _rejected(tmp_path, source, code)


@pytest.mark.parametrize("optimize", [False, True])
@pytest.mark.parametrize("order", ["Union[C, B, A]", "Union[B, A, C]"])
def test_forwarding_across_modules(tmp_path: Path, order: str, optimize: bool) -> None:
    """Payloads are found by type; each operand runs once and each `finally` once, on success and on failure."""
    (tmp_path / "low.sl").write_text(programs.LOWER_MODULE)
    source = programs.FORWARD.replace("Union[C, B, A]", order)
    run_with_asan(tmp_path, source, programs.FORWARD_OUTPUT, optimize=optimize)


@pytest.mark.parametrize("members", ["Union[A, B]", "Union[B, C]", "A"])
def test_forwarding_into_a_set_without_a_member_is_rejected(tmp_path: Path, members: str) -> None:
    (tmp_path / "low.sl").write_text(programs.LOWER_MODULE)
    source = f"""
import low
from low import A, C

record B:
    message: string

fn high() -> Result[int32, {members}]:
    return Ok(try low.low(0))

fn main():
    let _ = high()
"""
    _rejected(tmp_path, source, "E0300")


@pytest.mark.parametrize("optimize", [False, True])
def test_generic_forwarding_into_a_wider_set(tmp_path: Path, optimize: bool) -> None:
    run_with_asan(tmp_path, programs.GENERIC, programs.GENERIC_OUTPUT, optimize=optimize)


@pytest.mark.parametrize("path", FORWARDERS)
def test_a_wildcard_accepts_a_new_member(tmp_path: Path, path: str) -> None:
    arms = "                first: A => first.message\n                _ => `other`"
    run_with_asan(tmp_path, _caller(path, "Union[A, B, C]", arms), "0\na1\nother\n")


@pytest.mark.parametrize("path", FORWARDERS)
def test_a_complete_match_reports_a_new_member(tmp_path: Path, path: str) -> None:
    arms = "                first: A => first.message\n                last: C => last.message"
    assert _check(tmp_path, _caller(path, "Union[A, C]", arms)) == []
    assert "missing member: B" in _rejected(tmp_path, _caller(path, "Union[A, B, C]", arms), "E0320")


def test_a_guarded_arm_does_not_cover_its_member(tmp_path: Path) -> None:
    arms = "                first: A => first.message\n                last: C if last.message == `x` => `x`"
    assert "missing member: C" in _rejected(tmp_path, _caller("direct", "Union[A, C]", arms), "E0320")


def test_an_open_error_is_not_a_member_of_a_closed_set(tmp_path: Path) -> None:
    source = (
        RECORDS
        + """
fn anything() -> Result[int32, Error]:
    return Err(A { message: `a` })

fn high() -> Result[int32, Union[A, B, C]]:
    return Ok(try anything())

fn main():
    let _ = high()
"""
    )
    _rejected(tmp_path, source, "E0300")


def test_a_bare_fallible_call_is_rejected(tmp_path: Path) -> None:
    _rejected(tmp_path, RECORDS + "\nfn main():\n    low(0)\n", "E0437")
