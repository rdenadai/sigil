"""Tests with parameters: generated cases, small counterexamples, and every way a case can end.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from src.properties.runner import ATTEMPT_SECONDS, CASE_SECONDS
from tests.e2e.native_harness import (
    NATIVE_ONLY,
    ASAN_OPTIONS,
    E2E_SKIP,
    ROOT,
    asan_binary,
    compile_program,
    require_asan,
    run_program,
)
from tests.e2e.native_harness import _record_asan_run as record_asan_run
from tests.e2e.properties.programs import counterexample, results, run

pytestmark = [pytest.mark.e2e, E2E_SKIP]

BUGS = """from std.language.testing import Draw, list_of, one_of, frequency

fn reversed(items: list[int64]) -> list[int64]:
    let out: list[int64] = []
    for item in items:
        out.append(item)
    out.reverse()
    return out

test 'reverse twice'(items: list[int64]):
    assert reversed(reversed(items)) == items

test 'reverse once'(items: list[int64]):
    assert reversed(items) == items

# Drops one of two equal neighbors, as a sort that builds a set would.
fn wrong_sort(items: list[int32]) -> list[int32]:
    let out: list[int32] = []
    items.sort()
    for item in items:
        if out.len() == 0 or out.get(out.len() - 1) != item:
            out.append(item)
    return out

test 'sort keeps every element'(items: list[int32]):
    let count = items.len()
    assert wrong_sort(items).len() == count

test 'overflow'(number: int32):
    assert number + 1 > number

# The middle is one too far when the list has an even length.
test 'off by one'(items: list[bool]):
    if items.len() > 0:
        let middle = (items.len() + 1) // 2
        print(items.get(middle))

fn parse(text: string) -> int64:
    let number: int64 = 0
    for letter in text:
        number := number * 10 + int64(letter) - 48
    return number

test 'a parser reads what is written'(number: int64 from perform Draw.int64(-100000, 100000)):
    assert parse(`{number}`) == number

test 'a text has no quote'(text: string):
    assert not text.contains('\\'')

record Point:
    x: int32
    label: string

fn points() -> Point & {Draw}:
    return Point { x: perform Draw.int32(-100, 100), label: `p{perform Draw.choice(3)}` }

test 'records'(point: Point from points(), others: list[Point] from list_of(points)):
    assert point.x < 50 or others.len() < 2
"""


def test_known_bugs_give_small_counterexamples(tmp_path: Path) -> None:
    found = results(tmp_path, BUGS, "--cases", "300")
    assert found["reverse twice"]["property"] == {
        "seed": 42,
        "cases": 300,
        "shrinks": 0,
        "counterexample": None,
        "flaky": False,
        "saved": False,
        "solved": False,
    }
    expected = {
        "reverse once": {"items": "[0, 1]"},
        "sort keeps every element": {"items": "[0, 0]"},
        "overflow": {"number": "2147483647"},
        "off by one": {"items": "[false]"},
        "a parser reads what is written": {"number": "-1"},
        "a text has no quote": {"text": "'\\''"},
        "records": {
            "point": "Point { x: 50, label: 'p0' }",
            "others": "[Point { x: 0, label: 'p0' }, Point { x: 0, label: 'p0' }]",
        },
    }
    assert {name: counterexample(found[name]) for name in expected} == expected
    assert "index 1 out of range for length 1" in found["off by one"]["stderr"]
    assert found["overflow"]["message"] == "killed by signal SIGILL"


def test_the_report_shows_the_case_and_how_to_run_it_again(tmp_path: Path) -> None:
    source = "test 'it''s small'(a: int32, b: string):\n    print('seen')\n    assert a < 7 and true\n".replace(
        "''s", "s"
    )
    result = run(tmp_path, source)
    assert result.returncode == 1, result.stderr
    program = tmp_path / "program.sl"
    shown = program.relative_to(ROOT) if program.is_relative_to(ROOT) else program
    lines = result.stdout.splitlines()
    assert lines[0] == f"running 1 test from {program} with seed 42"
    start = next(index for index, line in enumerate(lines) if line.startswith("property failed after"))
    assert lines[start + 1 : start + 10] == [
        "counterexample: a = 7",
        "                b = ''",
        f"reproduce: sigil test {shown} --filter='its small' --seed 42",
        "--- stdout ---",
        "seen",
        "--- stderr ---",
        "assertion failed: assert a < 7 and true",
        f"  --> {shown}:3:5",
        "killed by signal SIGABRT",
    ]


GOLDEN = """test 'values'(n: int64, s: string, f: float64, l: list[int8]):
    print(n)
    print(s.len())
    print(f)
    print(l)
"""


def test_a_seed_gives_the_same_cases_on_every_machine(tmp_path: Path) -> None:
    ran = run(tmp_path, GOLDEN, "--cases", "4", "--no-capture")
    assert ran.returncode == 0, ran.stderr
    values = [line for line in ran.stdout.splitlines() if not line.startswith(("running", "test ", "1 passed"))]
    assert "\n".join(values).strip() == GOLDEN_VALUES
    # The same seed again, and another one.
    assert run(tmp_path, GOLDEN, "--cases", "4", "--no-capture").stdout == ran.stdout
    assert run(tmp_path, GOLDEN, "--cases", "4", "--no-capture", seed=43).stdout != ran.stdout


GOLDEN_VALUES = """\
9892048
0
-194
[]
-1225545393
1
8589934592
[]
6
2
11.200433678256548
[]
8
3
4.137989888660098e-308
[]"""

ENDINGS = """import std.system.process as process

test 'exits'(number: int32):
    if number > 3:
        process.exit(0)

test 'overflows the stack'(number: int32):
    assert deep(number) >= 0

fn deep(number: int32) -> int32:
    return number > 100 ? deep(number) + 1 : 0

let calls = 0

test 'depends on earlier cases'(number: int32):
    calls := calls + 1
    assert calls < 5

test 'prints a lot'(number: int32):
    for i in 0..200:
        print('assertion failed: nothing')
        print('  --> somewhere.sl:1:1')
    assert number != 5

test 'plain':
    print('one line')
"""


def test_every_way_to_end_a_case_is_reported(tmp_path: Path) -> None:
    found = results(tmp_path, ENDINGS)
    assert counterexample(found["exits"]) == {"number": "4"}
    assert (found["exits"]["exit"], found["exits"]["message"]) == (
        0,
        "the program ended with exit status 0 in the middle of a case",
    )
    assert counterexample(found["overflows the stack"]) == {"number": "101"}
    assert found["overflows the stack"]["message"] == "killed by signal SIGSEGV"
    flaky = found["depends on earlier cases"]
    assert flaky["status"] == "fail"
    assert flaky["property"] == {
        "seed": 42,
        "cases": 5,
        "shrinks": 0,
        "counterexample": None,
        "flaky": True,
        "saved": False,
        "solved": False,
    }
    # Output that looks like the protocol of the runner changes nothing.
    assert counterexample(found["prints a lot"]) == {"number": "5"}
    # A test without parameters has the same result object as ever.
    assert found["plain"] == {
        "file": found["plain"]["file"],
        "name": "plain",
        "status": "pass",
        "exit": 0,
        "stdout": "one line\n",
        "stderr": "",
        "message": None,
    }


def test_an_endless_case_is_found_and_shrunk(tmp_path: Path) -> None:
    source = "test 'endless'(number: int32):\n    loop number > 10:\n        continue\n"
    shipped = (CASE_SECONDS, ATTEMPT_SECONDS)
    assert shipped == (10, 1)
    # The limits that users get cost 45 s of waiting. They run only when the machine was too slow for the short ones.
    for limits in ((1, 0.25), shipped):
        found = results(tmp_path, source, limits=limits)["endless"]
        if found["property"]["counterexample"] == {"number": "11"}:
            break
    assert counterexample(found) == {"number": "11"}
    assert (found["exit"], found["message"]) == (None, f"timed out: the case takes more than {limits[0]}s")


def test_a_saved_counterexample_runs_first(tmp_path: Path) -> None:
    source = "test 'rare'(number: int64):\n    assert number < 123456789\n"
    first = results(tmp_path, source)["rare"]["property"]
    assert first["counterexample"] == {"number": "123456789"}
    # Without a seed, the next run starts with the case that failed. The seed that found it would not do that.
    again = run(tmp_path, source, "--cases", "1", seed=None)
    assert "property failed on the counterexample saved by an earlier run" in again.stdout
    assert "counterexample: number = 123456789" in again.stdout
    [reproduce] = [line for line in again.stdout.splitlines() if line.startswith("reproduce: ")]
    assert reproduce.endswith("--filter=rare")
    assert results(tmp_path, source, seed=None)["rare"]["property"]["saved"] is True
    # A fixed bug is forgotten.
    fixed = source.replace("number < 123456789", "true")
    saved = next((tmp_path / "build").glob("*.failures.json"))
    assert run(tmp_path, fixed, seed=None).returncode == 0
    assert not saved.exists()


def test_max_shrinks_limits_the_search(tmp_path: Path) -> None:
    source = "test 'big'(items: list[int64]):\n    assert items.len() < 5\n"
    unshrunk = results(tmp_path, source, "--max-shrinks", "0")["big"]["property"]
    assert unshrunk["shrinks"] == 0
    assert unshrunk["counterexample"] != {"items": "[0, 0, 0, 0, 0]"}


EVERYTHING = """import std.files.io as io
import std.chrono.time as time
from std.language.testing import Draw, list_of, one_of, frequency

class Counter:
    total: int32

    fn new(total: int32) -> Counter:
        self.total = total
        return self

record Box[T]:
    value: T
    note: Option[string]

fn small() -> int32 & {Draw}:
    return perform Draw.int32(3, 9)

fn negative() -> int32 & {Draw}:
    return perform Draw.int32(-9, -3)

fn counters() -> Counter & {Draw}:
    return Counter(small())

fn boxes() -> Box[string] & {Draw}:
    let note: Option[string] = None
    if perform Draw.bool():
        note := 'n'
    return Box { value: `{perform Draw.int64(5, 9000000000)}`, note: note }

test 'builtin'(a: bool, b: byte, c: char, d: int8, e: float32, f: set[string], g: map[string, list[int32]], h: array[string, 2], i: tuple[bool, char, string], j: tuple[int32, ...], k: Option[Option[string]], l: Result[None, string], m: Union[int8, string, tuple[bool, float64], float32]):
    assert f.len() < 3 or g.len() < 2

test 'shows'(a: byte, c: char, d: int8, h: array[string, 2], i: tuple[bool, char, string], j: tuple[int32, ...], k: Option[Option[string]], l: Result[None, string], m: Union[int8, string], g: map[string, set[int32]]):
    assert false

test 'explicit'(a: Counter from counters(), b: Box[string] from boxes(), c: int32 from one_of([small, negative]), d: int32 from frequency([0, 5], [small, negative]), e: float64 from perform Draw.float64(0.5, 2.5), f: list[Counter] from list_of(counters)):
    assert a.total >= 3 and a.total <= 9
    assert c >= -9 and c <= 9 and (c >= 3 or c <= -3)
    assert d <= -3
    assert e >= 0.5 and e <= 2.5
    assert f.len() < 3

test 'async'(items: list[int32]):
    let doubled: int64 = 0
    for item in items:
        doubled += await twice(item)
    assert doubled < 1000000

async fn twice(number: int32) -> int64:
    await time.sleep(time.milliseconds(0))
    return int64(number) * 2

effect Clock:
    fn now() -> int32:
        ...

fn elapsed(start: int32) -> int32 & {Clock}:
    return perform Clock.now() - start

test 'effects'(start: int32 from small()):
    let seconds: int32 = handle elapsed(start):
        effect Clock.now() => resume 25
    assert seconds == 25 - start
"""


def test_every_type_and_kind_of_test_works(tmp_path: Path) -> None:
    found = results(tmp_path, EVERYTHING)
    assert found["effects"]["status"] == "pass"
    assert counterexample(found["shows"]) == {
        "a": "byte(0)",
        "c": "c'a'",
        "d": "0",
        "h": "!['', '']",
        "i": "(false, c'a', '')",
        "j": "(0,)",
        "k": "None",
        "l": "Ok(None)",
        "m": "int8(0)",
        "g": "{}",
    }
    assert {name: value for name, value in counterexample(found["builtin"]).items() if name in "fg"} == {
        "f": "{'', 'a', 'b'}",
        "g": "{'': [], 'a': []}",
    }
    assert counterexample(found["explicit"]) == {
        "a": "Counter",
        "b": "Box { value: '5', note: None }",
        "c": "3",
        "d": "-3",
        "e": "1.0",
        "f": "[Counter, Counter, Counter]",
    }
    assert counterexample(found["async"]) == {"items": "[500000]"}


LITERALS = """\
from std.language.testing import Draw
type Port = int32 where value > 0
fn port() -> Port:
    return 3
fn dice() -> int8 & {Draw}:
    return int8(perform Draw.int32(1, 6))
test 'values'(a: int8 from 3, b: list[Port] from [port()], c: Port from 5, d: list[int8] from [dice()], e: float32 from 0.5, f: float64 from 1, g: int64 from -4):
    assert false
test 'options and unions'(a: Option[int8] from 3, b: Union[list[int8], string] from [4], c: Option[string] from None, d: Union[Port, string] from 'x', e: Option[Port] from 4, f: Option[string] from 's', h: Union[list[int8], string] from [dice()], i: map[string, int64] from {'a': 1}, j: Option[list[int8]] from [dice()], k: set[int32] from {}, l: list[int32] from [], m: tuple[int8, Port] from (1, 2)):
    assert false
"""


def test_a_literal_after_from_takes_the_type_of_the_parameter(tmp_path: Path) -> None:
    found = results(tmp_path, LITERALS)
    assert " ".join(counterexample(found["values"]).values()) == "3 [3] 5 [1] 0.5 1.0 -4"
    assert " ".join(counterexample(found["options and unions"]).values()) == (
        "3 [4] None 'x' 4 's' [1] {'a': 1} [1] {} [] (1, 2)"
    )


def test_generated_values_are_released(tmp_path: Path) -> None:
    require_asan()
    # Only cases that pass, in a loop, so that every value a case made must be gone at the end.
    source = EVERYTHING.replace("assert false", "assert true").replace("< 1000000", "< 90000000000000")
    source = source.replace("assert f.len() < 3 or g.len() < 2", "assert true").replace(
        "assert f.len() < 3", "pass_by(f)"
    )
    source += "\nfn pass_by(items: list[Counter]) -> None:\n    print(items.len())\n"
    assert run(tmp_path, source, "--cases", "1").returncode == 0
    binary = asan_binary(tmp_path, tmp_path / "build/program.test.ll")
    for test in range(5):
        ran = subprocess.run(
            [binary, str(test), "run", "0", "", str(tmp_path / "status"), "7", "0", "150"],
            env={**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert ran.returncode == 0, ran.stderr
    record_asan_run()


def test_a_program_can_handle_draw_itself(tmp_path: Path) -> None:
    source = """from std.language.testing import Draw, list_of

fn dice() -> int32 & {Draw}:
    return perform Draw.int32(1, 6)

fn main() -> None:
    let rolls: list[int32] = handle list_of(dice):
        effect Draw.int32(low, high) => resume high
        effect Draw.int64(low, high) => resume high
        effect Draw.float64(low, high) => resume high
        effect Draw.bool() => resume true
        effect Draw.size() => resume 3
        effect Draw.choice(count) => resume 0
    print(rolls)

test 'dice'(roll: int32 from dice()):
    assert roll >= 1 and roll <= 6
"""
    ran = run_program(tmp_path, source, capture_native_output=True)
    assert (ran.returncode, ran.stdout) == (0, "[6, 6, 6]\n"), ran.stderr
    assert results(tmp_path, source)["dice"]["status"] == "pass"


# These use `assert value matches pattern`, which the Python reference does not have.
NATIVE_PROPERTIES = {"collections_test", "std_test"}


@pytest.mark.parametrize(
    "file",
    [
        pytest.param(path, id=path.stem, marks=[NATIVE_ONLY] if path.stem in NATIVE_PROPERTIES else [])
        for path in sorted((ROOT / "tests/properties").glob("*_test.sl"))
    ],
)
def test_the_builtin_types_and_std_modules_keep_their_properties(tmp_path: Path, file: Path) -> None:
    ran = compile_program(file, tmp_path / "build", "--test", "--cases", "300", "--seed", "1")
    assert ran.returncode == 0, ran.stdout + ran.stderr


def test_a_counterexample_shows_the_large_fields_of_a_record(tmp_path: Path) -> None:
    source = """from std.language.testing import Draw

record Leaf:
    name: string
    size: Option[int32]
    note: Result[int32, string]

record Row:
    a: Leaf
    b: Leaf
    c: Leaf

record Page:
    row: Row
    more: Option[Row]

fn pages() -> Page & {Draw}:
    let leaf = Leaf { name: 'n', size: perform Draw.int32(0, 100), note: Err('e') }
    let row = Row { a: leaf, b: leaf, c: leaf }
    return Page { row: row, more: row }

test 'large'(page: Page from pages()):
    assert page.row.b.size is None
"""
    leaf = "Leaf { name: 'n', size: 0, note: Err('e') }"
    row = f"Row {{ a: {leaf}, b: {leaf}, c: {leaf} }}"
    assert counterexample(results(tmp_path, source)["large"]) == {"page": f"Page {{ row: {row}, more: {row} }}"}
