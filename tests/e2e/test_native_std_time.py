"""Native behaviour of `std.chrono.time`, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/25-time.sl.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_asan, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = "import std.chrono.time as time\nfrom std.chrono.time import Duration, Instant, Timestamp\n\n"
SMALLEST, LARGEST = -(2**63), 2**63 - 1


def program(body: str, main: str = "fn main() -> None:") -> str:
    return f"{HEADER}{main}\n" + "".join(f"    {line}\n" for line in body.strip().splitlines())


TEXTS = {
    "0": "0ns",
    "1": "1ns",
    "-999": "-999ns",
    "1000": "1us",
    "-1500": "-1.5us",
    "999999": "999.999us",
    "1050000": "1.05ms",
    "-250000000": "-250ms",
    "1000000000": "1s",
    "-1000000001": "-1.000000001s",
    "90000000000": "90s",
    str(SMALLEST): "-9223372036.854775808s",
    str(LARGEST): "9223372036.854775807s",
}


def test_text_has_every_digit_in_one_unit(tmp_path: Path) -> None:
    body = "\n".join(f"print(time.nanoseconds({count}))" for count in TEXTS)
    run_asan(tmp_path, program(body), "".join(f"{text}\n" for text in TEXTS.values()))


CONVERSIONS = {
    "time.hours(-0.5).minutes()": "-30",
    "time.minutes(1.5).seconds()": "90",
    "time.seconds(0.25).milliseconds()": "250",
    "time.milliseconds(1.5).microseconds()": "1500",
    "time.microseconds(2).nanoseconds()": "2000",
    "time.nanoseconds(1800000000000).hours()": "0.5",
    # The product 8000000001 * 1e9 is no float64, and 0.1 is no exact number of nanoseconds in one.
    "time.seconds(8000000001).nanoseconds()": "8000000001000000000",
    "time.seconds(0.1).nanoseconds()": "100000000",
    "time.seconds(-1.1).nanoseconds()": "-1100000000",
    "time.nanoseconds(0) == Duration.default()": "true",
}


def test_each_unit_converts_to_the_others(tmp_path: Path) -> None:
    body = "\n".join(f"print({expression})" for expression in CONVERSIONS)
    result = run_program(tmp_path, program(body))
    assert result.stdout.splitlines() == list(CONVERSIONS.values()), result.stderr


def test_durations_and_moments_take_part_in_the_core_protocols(tmp_path: Path) -> None:
    body = """
let names = {time.seconds(1): 'one', time.seconds(2): 'two'}
print(names.get(time.milliseconds(2000), 'none'))
let lengths = [time.seconds(1), -time.seconds(1), time.milliseconds(5), Duration.default()]
lengths.sort()
print(lengths)
print(time.seconds(1) + time.milliseconds(1) - time.seconds(3))
print(time.milliseconds(300).times(-4))
print(clone(lengths))
let epoch = time.at(Duration.default())
let later = epoch.plus(time.seconds(5))
print(epoch.since(later))
print(later > epoch and later == time.at(time.seconds(5)))
print({later: 1}.get(epoch.plus(time.seconds(5)), 0))
let start = time.monotonic()
print(start.plus(time.seconds(2)).since(start))
print(start.plus(-time.seconds(2)) < start)
"""
    expected = "two\n[-1s, 0ns, 5ms, 1s]\n-1.999s\n-1.2s\n[-1s, 0ns, 5ms, 1s]\n-5s\ntrue\n1\n2s\ntrue\n"
    run_asan(tmp_path, program(body), expected)


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        (f"time.nanoseconds({LARGEST}) + time.nanoseconds(1)", "integer overflow"),
        (f"time.nanoseconds({SMALLEST}) - time.nanoseconds(1)", "integer overflow"),
        (f"-time.nanoseconds({SMALLEST})", "integer overflow"),
        (f"time.nanoseconds({LARGEST}).times(2)", "integer overflow"),
        ("time.hours(3000000)", "integer overflow"),
        ("time.seconds(1e300)", "the float value does not fit the integer type"),
        ("time.seconds(zero() / zero())", "the float value does not fit the integer type"),
        (f"time.at(time.nanoseconds({LARGEST})).plus(time.seconds(1)).since_epoch()", "integer overflow"),
    ],
)
def test_a_duration_out_of_range_stops_the_program(tmp_path: Path, expression: str, message: str) -> None:
    source = f"{HEADER}fn zero() -> float64:\n    return 0.0\n\nfn main() -> None:\n    print({expression})\n"
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert message.lower() in result.stderr.lower()


def test_the_clocks_agree_with_the_system(tmp_path: Path) -> None:
    before = time.time()
    body = """
let last = time.monotonic()
let forward = true
for _ in 0..1000:
    let next = time.monotonic()
    forward := forward and next >= last
    last := next
print(forward)
print(last.elapsed() >= Duration.default() and last.elapsed() < time.minutes(1))
print(time.now().since_epoch().seconds())
"""
    result = run_program(tmp_path, program(body))
    assert result.returncode == 0, result.stderr
    forward, short, seconds = result.stdout.splitlines()
    assert (forward, short) == ("true", "true")
    assert before - 1 <= float(seconds) <= time.time() + 1


def test_sleep_waits_at_least_the_duration(tmp_path: Path) -> None:
    require_libuv()
    body = """
let start = time.monotonic()
await time.sleep(time.milliseconds(20.001))
print(start.elapsed() >= time.milliseconds(20.001))
await time.sleep(Duration.default())
await time.sleep(-time.hours(1))
print(start.elapsed() < time.minutes(1))
let long = spawn(time.sleep(time.hours(1)))
cancel(long)
print('done')
"""
    run_asan(tmp_path, program(body, "async fn main() -> None:"), "true\ntrue\ndone\n")


def test_a_worker_measures_and_waits_on_its_own(tmp_path: Path) -> None:
    require_libuv()
    source = """
import std.chrono.time as time
import std.concurrent.worker as worker

async fn measured(count: int64) -> bool:
    let start = time.monotonic()
    await time.sleep(time.nanoseconds(count))
    return start.elapsed() >= time.nanoseconds(count)

async fn main() -> Result[None, worker.WorkerError]:
    let first = try worker.spawn(measured, time.milliseconds(5).nanoseconds())
    let second = try worker.spawn(measured, 1)
    print(try await worker.join(first))
    print(try await worker.join(second))
    return Ok(None)
"""
    run_asan(tmp_path, source, "true\ntrue\n")


def test_durations_work_at_compile_time_and_clocks_do_not(tmp_path: Path) -> None:
    body = "print(comptime time.seconds(1.5).milliseconds())\nprint(comptime `{time.minutes(2)}`)"
    assert run_program(tmp_path, program(body)).stdout == "1500\n120s\n"
    for clock in ("time.now().since_epoch()", "time.monotonic().elapsed()"):
        result = run_program(tmp_path, program(f"print(comptime {clock}.nanoseconds())"))
        assert "E0406" in result.stderr, result.stderr


def test_tasks_measure_while_others_wait(tmp_path: Path) -> None:
    require_libuv()
    source = (
        HEADER
        + """
class Probe:
    pub started: Instant

    fn new(started: Instant):
        self.started = started

    pub async fn wait(self, pause: Duration) -> Duration:
        await time.sleep(pause)
        return self.started.elapsed()

async fn main() -> None:
    let start = time.monotonic()
    let first = spawn(Probe(time.monotonic()).wait(time.milliseconds(400)))
    let second = spawn(Probe(time.monotonic()).wait(time.milliseconds(400)))
    let both = (await first) + (await second)
    print(both >= time.milliseconds(800))
    print(start.elapsed() < time.milliseconds(800))
"""
    )
    run_asan(tmp_path, source, "true\ntrue\n")
