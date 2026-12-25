"""Parameters of refinement types: only valid values, also while the runner makes a case simpler.

Coverage program: docs/examples/04-expert/31-refinement-types.sl.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP, ROOT, asan_binary, require_asan
from tests.e2e.native_harness import _record_asan_run as record_asan_run
from tests.e2e.properties.programs import counterexample, results, run

pytestmark = [pytest.mark.e2e, E2E_SKIP]

TYPES = """from limits import Port, Prime, is_prime

type UserPort = Port where value >= 1024
type Even = int64 where value % 2 == 0 and value > 10
type Odd = int8 where value % 2 == 1
type Word = string where 3 <= len(value) < 12 and value != 'abc'
type Narrow = float64 where 0.5 < value < 0.51
type Rate = float32 where value > 0.0
type Low = byte where value < byte(9)
type Letter = char where c'a' <= value <= c'z'
type Pair = tuple[Port, Word] where ordered(value)
type Trio = tuple[int8, ...] where len(value) == 3

pure fn ordered(pair: tuple[Port, Word]) -> bool:
    let (number, word) = pair
    return number > int32(len(word))

"""
LIMITS = """module limits

export type Port = int32 where 1 <= value <= 65535
export type Prime = int32 where is_prime(value)

export pure fn is_prime(number: int32) -> bool:
    if number < 2:
        return false
    let divisor = 2
    loop divisor <= number // divisor:
        if number % divisor == 0:
            return false
        divisor += 1
    return true
"""
VALID = """test 'alone'(port: Port, user: UserPort, even: Even, odd: Odd, word: Word, narrow: Narrow, rate: Rate, low: Low, letter: Letter, pair: Pair, trio: Trio, prime: Prime):
    assert 1 <= port <= 65535 and 1024 <= user <= 65535
    assert even % 2 == 0 and even > 10 and odd % 2 == 1
    assert 3 <= len(word) < 12 and word != 'abc'
    assert 0.5 < narrow < 0.51 and rate > 0.0
    assert low < byte(9) and c'a' <= letter <= c'z'
    assert ordered(pair) and len(trio) == 3 and is_prime(prime)

test 'inside'(ports: list[Port], users: map[Word, UserPort], words: list[list[list[Word]]], primes: set[Prime], maybe: Option[Even], either: Union[Port, string], both: array[Port, 2], result: Result[Pair, Port]):
    for port in ports:
        assert 1 <= port <= 65535
    for word in users.keys():
        assert 3 <= len(word) < 12 and users.get(word, 1024) >= 1024
    for outer in words:
        for inner in outer:
            for word in inner:
                assert 3 <= len(word) < 12
    for prime in primes:
        assert is_prime(prime)
    assert (maybe ?? 12) > 10
    assert match either:
        port: Port => port > 0
        _ => true
    assert match result:
        Ok(pair) => ordered(pair)
        Err(port) => port > 0
"""


def write_limits(tmp_path: Path) -> None:
    (tmp_path / "limits.sl").write_text(LIMITS)


def test_every_value_satisfies_its_condition(tmp_path: Path) -> None:
    write_limits(tmp_path)
    found = results(tmp_path, TYPES + VALID, "--cases", "300")
    assert {name: result["status"] for name, result in found.items()} == {"alone": "pass", "inside": "pass"}


def test_the_example_has_a_test_with_valid_values(tmp_path: Path) -> None:
    source = (ROOT / "docs/examples/04-expert/31-refinement-types.sl").read_text()
    assert [result["status"] for result in results(tmp_path, source).values()] == ["pass"]


def test_refused_values_are_released(tmp_path: Path) -> None:
    require_asan()
    write_limits(tmp_path)
    assert run(tmp_path, TYPES + VALID, "--cases", "1").returncode == 0
    binary = asan_binary(tmp_path, tmp_path / "build/program.test.ll")
    for test in range(2):
        ran = subprocess.run(
            [binary, str(test), "run", "0", "", str(tmp_path / "status"), "7", "0", "100"],
            env={**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert ran.returncode == 0, ran.stderr
    record_asan_run()


FAILING = """record Span:
    low: int32
    high: int32

type Ordered = Span where value.low <= value.high

fn spans() -> Ordered & {Draw}:
    let low = perform Draw.int32(0, 9)
    return Ordered(Span { low: low, high: low + 1 })

test 'a record'(span: Ordered from spans()):
    assert span.low < 5

test 'every type'(user: UserPort, even: Even, odd: Odd, word: Word, narrow: Narrow, low: Low, letter: Letter, pair: Pair, trio: Trio, prime: Prime, either: Union[Port, string]):
    assert false

test 'even'(number: Even):
    assert number < 101

test 'user'(port: UserPort):
    assert port < 5000

test 'ports'(ports: list[Port]):
    assert ports.len() < 2 or ports.get(1) < 80

test 'words'(words: list[Word]):
    assert words.len() < 2
"""


def test_a_counterexample_is_small_and_valid(tmp_path: Path) -> None:
    write_limits(tmp_path)
    found = results(tmp_path, "from std.language.testing import Draw\n" + TYPES + FAILING, "--cases", "300")
    assert counterexample(found["every type"]) == {
        "user": "1024",
        "even": "12",
        "odd": "1",
        "word": "'aaa'",
        "narrow": "0.5000000000000001",
        "low": "Low(byte(0))",
        "letter": "c'a'",
        "pair": "Pair((4, 'aaa'))",
        "trio": "Trio((0, 0, 0))",
        "prime": "2",
        "either": "Port(1)",
    }
    assert counterexample(found["a record"]) == {"span": "Ordered(Span { low: 5, high: 6 })"}
    assert counterexample(found["even"]) == {"number": "102"}
    assert counterexample(found["user"]) == {"port": "5000"}
    assert counterexample(found["ports"]) == {"ports": "[1, 80]"}
    assert counterexample(found["words"]) == {"words": "['aaa', 'aaa']"}


def test_a_saved_case_that_is_not_valid_anymore_is_forgotten(tmp_path: Path) -> None:
    source = (
        "type Small = int32 where value > 500 and value != 7\ntest 'rare'(number: Small):\n    assert number < 9000\n"
    )
    assert counterexample(results(tmp_path, source)["rare"]) == {"number": "9000"}
    saved = results(tmp_path, source, "--cases", "1", seed=None)["rare"]["property"]
    assert (saved["saved"], saved["counterexample"]) == (True, {"number": "9000"})
    narrower = source.replace("value != 7", "value * 1 < 9000")
    assert results(tmp_path, narrower, seed=None)["rare"]["status"] == "pass"
    assert not list((tmp_path / "build").glob("*.failures.json"))


NO_VALUES = """type Never = int32 where value * 0 == 1
type Empty = int32 where value > 5 and value < 3
type Slow = int32 where slow(value)
type Broken = int32 where 100 // (value * 0) > 1

pure fn slow(number: int32) -> bool:
    let count = 0
    loop count < 3000000:
        count += 1 + number * 0
    return count < 0

test 'never'(numbers: list[Never]):
    assert true

test 'empty'(number: Empty):
    assert true

test 'slow'(number: Slow):
    assert true

test 'broken'(number: Broken):
    assert true

test 'a type that nobody makes'(numbers: Option[Port] from None):
    assert true

type Port = int32 where value > 0
"""


def test_a_condition_without_values_ends_with_a_report(tmp_path: Path) -> None:
    found = results(tmp_path, NO_VALUES)
    texts = {
        "never": "Runtime error: no valid value of Never after 10000 attempts: requires value * 0 == 1\n",
        "empty": "Runtime error: Empty has no valid value: requires value > 5 and value < 3\n",
    }
    for name, text in texts.items():
        assert found[name]["stderr"] == text
    assert found["slow"]["stderr"].startswith("Runtime error: no valid value of Slow after ")
    for name in ("never", "empty", "slow"):
        assert (found[name]["exit"], found[name]["message"]) == (1, "could not generate valid values")
        assert found[name]["property"]["flaky"] is False
        assert found[name]["property"]["counterexample"] is None
    # A condition that stops the program is wrong itself, as in a conversion.
    assert "inside contract: Broken requires 100 // (value * 0) > 1\n" in found["broken"]["stderr"]
    lines = run(tmp_path, NO_VALUES, "--filter", "empty").stdout.splitlines()
    start = lines.index("could not generate valid values for case 1")
    assert lines[start + 1] == "give the parameter a generator, as in `port: Port from ports()`"


CONTRACTS = """fn half(number: int32) -> int32:
    requires number % 2 == 0, 'the number is even'
    requires number < 1000
    ensures result != 40
    return number // 2

test 'the caller'(number: int32):
    if number > 10:
        half(number)

test 'the function'(number: int32):
    if number > 0 and number % 2 == 0 and number < 1000:
        half(number)

record Span:
    low: int32
    high: int32
    invariant low <= high

test 'a literal'(low: int32, high: int32):
    let span = Span { low: low, high: high }
    assert span.low <= span.high
"""


def test_a_broken_contract_is_a_failure_with_its_own_kind(tmp_path: Path) -> None:
    found = results(tmp_path, CONTRACTS, "--cases", "500")
    # The clause with 1000 fails too, for another reason: the runner keeps to the one that it found.
    assert counterexample(found["the caller"]) in ({"number": "11"}, {"number": "1000"})
    assert "blame: caller" in found["the caller"]["stderr"]
    assert counterexample(found["the function"]) == {"number": "80"}
    assert "contract violated: ensures result != 40" in found["the function"]["stderr"]
    assert counterexample(found["a literal"]) == {"low": "1", "high": "0"}
    assert "blame: record literal" in found["a literal"]["stderr"]
