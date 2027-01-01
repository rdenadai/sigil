"""Native behaviour of `std.chrono.date` against the calendar and the zones of Python, and under AddressSanitizer.

Every program gets `TZ`, and none prints the present time. Coverage program: docs/examples/02-intermediate/29-dates.sl.
"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
from bisect import bisect_right
from calendar import isleap, monthrange
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tests.e2e.native_harness import E2E_SKIP, HANG_SECONDS, binaries, compile_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = "import std.chrono.date as date\nfrom std.chrono.date import Locale, TimeUnit\n\n"
MODULUS = 1000000007
LENGTHS = {
    (leap, month): monthrange(2024 if leap else 2023, month)[1] for leap in (False, True) for month in range(1, 13)
}


def output(program: Path, lines: str = "", **environment: str) -> str:
    result = subprocess.run(
        [str(program)],
        input=lines,
        capture_output=True,
        text=True,
        check=False,
        timeout=HANG_SECONDS,
        env={**os.environ, "TZ": "UTC", **environment},
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def build(tmp_path: Path, source: str, *options: str) -> Path:
    program = tmp_path / "program.sl"
    program.write_text(source)
    result = compile_program(program, tmp_path / "build", *options)
    assert result.returncode == 0, result.stderr
    return tmp_path / "build/program"


def in_main(body: str) -> str:
    return f"{HEADER}fn main() -> Result[None, Error]:\n" + "".join(
        f"    {line}\n" for line in [*body.strip().splitlines(), "return Ok(None)"]
    )


# One number for each year, so that a difference shows its year.
EVERY_DAY = """
let day = try date.parse('0001-01-01T12:34:56Z')
let sum: int64 = 0
loop true:
    for number in [day.year(), day.month(), day.day(), day.weekday()]:
        sum := (sum * 31 + number) % 1000000007
    if day.month() == 12 and day.day() == 31:
        print(sum)
        if day.year() == 9999:
            break
    day := day.add(1, TimeUnit.Day)
"""


@pytest.fixture(scope="module")
def calendar(tmp_path_factory: pytest.TempPathFactory) -> list[int]:
    """What both programs print. They are one, because an optimized build takes as long as these loops."""
    moves = EVERY_MOVE.replace("let day =", "day :=").replace("let sum: int64 =", "sum :=")
    source = in_main(EVERY_DAY + moves)
    return [int(line) for line in output(build(tmp_path_factory.mktemp("calendar"), source, "--optimize")).split()]


def test_every_day_of_the_calendar(calendar: list[int]) -> None:
    expected = []
    total = 0
    for number in range(1, date.max.toordinal() + 1):
        day = date.fromordinal(number)
        for value in (day.year, day.month, day.day, day.isoweekday()):
            total = (total * 31 + value) % MODULUS
        if day.month == 12 and day.day == 31:
            expected.append(total)
    found = calendar[:9999]
    assert next((year for year, pair in enumerate(zip(found, expected), 1) if pair[0] != pair[1]), None) is None
    assert len(found) == len(expected) == 9999


# The calendar repeats after 400 years, and these are all days of such a time.
EVERY_MOVE = """
let day = try date.parse('1800-01-01T12:34:56Z')
let sum: int64 = 0
loop day.year() < 2200:
    for part in [TimeUnit.Week, TimeUnit.Month, TimeUnit.Year]:
        for other in [day.start_of(part), day.end_of(part)]:
            sum := (sum * 31 + other.year() * 1000 + other.month() * 40 + other.day()) % 1000000007
    for months in [int64(1), -1, 13, -25, 4800]:
        let other = day.add(months, TimeUnit.Month)
        sum := (sum * 31 + other.year() * 1000 + other.month() * 40 + other.day()) % 1000000007
    if day.month() == 12 and day.day() == 31:
        print(sum)
    day := day.add(1, TimeUnit.Day)
"""


def test_every_day_moves_by_months_and_to_the_ends_of_its_parts(calendar: list[int]) -> None:
    def code(year: int, month: int, day: int) -> int:
        return year * 1000 + month * 40 + day

    expected = []
    total = 0
    for number in range(date(1800, 1, 1).toordinal(), date(2200, 1, 1).toordinal()):
        day = date.fromordinal(number)
        year, month = day.year, day.month
        monday = number - day.weekday()
        first, last = date.fromordinal(monday), date.fromordinal(monday + 6)
        codes = [code(first.year, first.month, first.day), code(last.year, last.month, last.day)]
        codes += [code(year, month, 1), code(year, month, LENGTHS[isleap(year), month])]
        codes += [code(year, 1, 1), code(year, 12, 31)]
        for months in (1, -1, 13, -25, 4800):
            to_year, index = divmod(year * 12 + month - 1 + months, 12)
            codes.append(code(to_year, index + 1, min(day.day, LENGTHS[isleap(to_year), index + 1])))
        for value in codes:
            total = (total * 31 + value) % MODULUS
        if month == 12 and day.day == 31:
            expected.append(total)
    assert calendar[9999:] == expected


# Reads moments. The digits of each one also are a time of the clock, which can exist twice or never.
CLOCKS = """
loop true:
    let line = input()
    if line == '':
        break
    let here = (try date.parse(line)).to_local()
    let clock = try date.parse(line.replace('Z', ''))
    let hour = `{here.start_of(TimeUnit.Hour)} {here.end_of(TimeUnit.Hour)}`
    let day = `{here.start_of(TimeUnit.Day)} {here.end_of(TimeUnit.Day)}`
    print(`{here} {clock} {hour} {day} {here.add(1, TimeUnit.Day)} {here.add(24, TimeUnit.Hour)} {here.add(-1, TimeUnit.Month)}`)
"""
ZONES = [
    "America/Sao_Paulo",
    "America/New_York",
    "Australia/Lord_Howe",
    "Europe/Dublin",
    "Pacific/Apia",
    "Asia/Kolkata",
]
HOUR, DAY = 3600, 86400


class Clock:
    """What a zone of Python says about seconds since 1970."""

    def __init__(self, name: str) -> None:
        self.zone = ZoneInfo(name)
        self.changes = []
        days = range(
            int(datetime(1850, 1, 1, tzinfo=UTC).timestamp()), int(datetime(2100, 1, 1, tzinfo=UTC).timestamp()), DAY
        )
        for low, high in pairwise(days):
            if self.offset(low) != self.offset(high):
                while high - low > 1:
                    middle = (low + high) // 2
                    low, high = (middle, high) if self.offset(middle) == self.offset(low) else (low, middle)
                self.changes.append(high)

    def offset(self, moment: int) -> int:
        found = datetime.fromtimestamp(moment, self.zone).utcoffset()
        assert found is not None
        return int(found.total_seconds())

    def show(self, moment: int) -> int:
        """The clock at a moment, as the seconds that it would be in UTC."""
        return moment + self.offset(moment)

    def moment(self, clock: int) -> int:
        """Python also takes the first of two, and moves a time that does not exist forward."""
        naive = datetime.fromtimestamp(clock, UTC).replace(tzinfo=None)
        return int(naive.replace(tzinfo=self.zone).timestamp())

    def first(self, clock: int) -> int:
        """The first moment when the clock shows this time or a later one."""
        found = self.moment(clock)
        return found if self.show(found) == clock else self.changes[bisect_right(self.changes, found) - 1]

    def hour(self, moment: int) -> tuple[int, int]:
        """The bounds of the hour. One that happens twice is two hours."""
        start = self.show(moment) // HOUR * HOUR
        low = moment - (self.show(moment) - start)
        high = low + HOUR
        if self.offset(low) != self.offset(moment):
            low = self.first(start)
        if self.offset(high - 1) != self.offset(moment):
            high = self.first(start + HOUR)
        return low, high - 1

    def month_before(self, clock: int) -> int:
        now = datetime.fromtimestamp(clock, UTC)
        year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
        return int(now.replace(year=year, month=month, day=min(now.day, monthrange(year, month)[1])).timestamp())

    def line(self, moment: int) -> str:
        clock = self.show(moment)
        midnight = clock // DAY * DAY
        shown = [moment, self.moment(moment), *self.hour(moment), self.first(midnight), self.first(midnight + DAY) - 1]
        shown += [self.moment(clock + DAY), moment + DAY, self.moment(self.month_before(clock))]
        ends = {3, 5}
        return " ".join(
            datetime.fromtimestamp(value, self.zone).isoformat()
            if index not in ends
            else (text := datetime.fromtimestamp(value, self.zone).isoformat())[:19] + ".999999999" + text[19:]
            for index, value in enumerate(shown)
        )


@pytest.fixture(scope="module")
def clocks(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    """The program in a plain build and with AddressSanitizer."""
    return binaries(tmp_path_factory.mktemp("clocks"), in_main(CLOCKS))


@pytest.mark.parametrize("name", ZONES)
def test_every_clock_change_of_a_zone(clocks: list[Path], name: str) -> None:
    clock = Clock(name)
    assert len(clock.changes) > 4
    moments = set()
    for change in clock.changes:
        moments |= {change - DAY, change - HOUR, change - 1, change, change + 1, change + 1800, change + DAY}
        for offset in (clock.offset(change - 1), clock.offset(change)):
            moments |= {change + offset + distance for distance in (-DAY, -5400, -1800, -1, 0, 900, 1800, 5400, DAY)}
    ordered = sorted(moments)
    lines = "".join(f"{datetime.fromtimestamp(moment, UTC):%Y-%m-%dT%H:%M:%S}Z\n" for moment in ordered)
    found = output(clocks[0], lines + "\n", TZ=name).splitlines()
    assert found == [clock.line(moment) for moment in ordered]


RULES = [
    "America/Sao_Paulo",
    ":Asia/Kolkata",
    "EST5EDT,M3.2.0,M11.1.0",
    "NZST-12NZDT,M9.5.0,M4.1.0/3",
    "<-03>3",
    "<-02>2<-01>,M3.5.0/-1,M10.5.0/0",
    "XXX3YYY,J60/2,J300/2",
    "XXX3YYY,59,299/2:30:15",
    "AAA-5:45",
    "UTC",
    "",
]


@pytest.mark.parametrize("setting", RULES)
def test_the_variable_tz_means_what_it_means_to_the_c_library(clocks: list[Path], setting: str) -> None:
    moments = [1704067200 + 4 * HOUR * step + 1234 for step in range(2 * 366 * 6)]
    lines = "".join(f"{datetime.fromtimestamp(moment, UTC):%Y-%m-%dT%H:%M:%S}Z\n" for moment in moments)
    script = (
        "import sys, time\n"
        "for moment in map(int, sys.stdin):\n"
        "    print(time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(moment)))\n"
    )
    environment = {**os.environ, "TZ": setting}
    numbers = "".join(f"{moment}\n" for moment in moments)
    oracle = subprocess.run(
        [sys.executable, "-c", script], input=numbers, env=environment, capture_output=True, text=True, check=True
    )
    found = output(clocks[0], lines + "\n", TZ=setting).splitlines()
    assert [line[:19] for line in found] == oracle.stdout.splitlines()


def block(size: int, changes: list[tuple[int, int]], kinds: list[int]) -> bytes:
    """One block of a TZif file, with no leap seconds and one letter for the name."""
    header = struct.pack(">4sc15x6l", b"TZif", b"1" if size == 4 else b"2", 0, 0, 0, len(changes), len(kinds), 2)
    if size == 4 and not changes:
        header = header[:4] + b"\0" + header[5:]
    times = b"".join(moment.to_bytes(size, "big", signed=True) for moment, _ in changes)
    offsets = b"".join(struct.pack(">lBB", offset, 0, 0) for offset in kinds)
    return header + times + bytes(kind for _, kind in changes) + offsets + b"A\0"


ZONE_FILE = (
    block(4, [], [0])[:4] + b"3" + block(4, [], [0])[5:]
    + block(8, [(-5000000000, 1), (1700000000, 0)], [HOUR, 2 * HOUR])
    + b"\n<+01>-1\n"
)  # fmt: skip


def at(program: Path, moment: int, **environment: str) -> str:
    text = f"{datetime.fromtimestamp(moment, UTC):%Y-%m-%dT%H:%M:%S}Z\n\n"
    return output(program, text, **environment).split()[0]


def test_files_of_each_version_and_broken_ones(clocks: list[Path], tmp_path: Path) -> None:
    program = clocks[1]
    path = tmp_path / "zone"
    path.write_bytes(ZONE_FILE)
    # The first block, for old programs, says UTC, and is not used.
    assert at(program, 1600000000, TZ=str(path)) == "2020-09-13T14:26:40+02:00"
    assert at(program, 1700000000, TZ=str(path)) == "2023-11-14T23:13:20+01:00"
    old = block(4, [(1000, 1)], [0, -HOUR])
    path.write_bytes(old[:4] + b"\0" + old[5:])
    assert at(program, 1600000000, TZ=str(path)) == "2020-09-13T11:26:40-01:00"

    broken = [ZONE_FILE[:length] for length in range(0, len(ZONE_FILE) - 9, 7)]
    broken += [b"", b"TZif", b"x" * 300, bytes(3) + ZONE_FILE]
    for number in range(20, 44):  # Sizes that the file does not have
        broken += [ZONE_FILE[:number] + value + ZONE_FILE[number + 1 :] for value in (b"\x7f", b"\xff")]
    for number, content in enumerate(broken):
        path.write_bytes(content)
        assert at(program, 1600000000, TZ=str(path)).startswith("2020-09-13T1"), (number, content)
    path.write_bytes(ZONE_FILE.replace(struct.pack(">l", 2 * HOUR), b"\x7f\xff\xff\xff"))
    assert at(program, 1600000000, TZ=str(path)) == "2020-09-13T12:26:40Z"


NO_FILES = """
print(date.of(2026, 12, 24))
print((try date.parse('2026-12-24T10:00:00-03:00')).to_utc())
for name in ['Asia/Tokyo', 'UTC', '', '../../etc/passwd', '/etc/localtime', 'Asia', 'a\\u{0}b']:
    match date.of(2026, 1, 1).to_zone(name):
        Ok(found) => print(found)
        Err(error) => print(`{error.reason}: {error.message}`)
"""


def test_a_computer_without_zone_files(tmp_path: Path) -> None:
    lines = [
        "2026-12-24T00:00:00Z",
        "2026-12-24T13:00:00Z",
        "UnknownZone: this computer has no time zone 'Asia/Tokyo'",
        "2026-01-01T00:00:00Z",
        "UnknownZone: this computer has no time zone ''",
        "UnknownZone: this computer has no time zone '../../etc/passwd'",
        "UnknownZone: this computer has no time zone '/etc/localtime'",
        "UnknownZone: this computer has no time zone 'Asia'",
        "UnknownZone: this computer has no time zone 'a\0b'",
    ]
    for program in binaries(tmp_path, in_main(NO_FILES)):
        assert output(program, TZ="America/Sao_Paulo", TZDIR=str(tmp_path / "none")).splitlines() == lines
    found = output(tmp_path / "build/program").splitlines()
    assert found[2] == "2026-01-01T09:00:00+09:00"
    assert found[3:] == lines[3:]


# A `Date` in the zone of the program is 2026-01-05, a Monday, at 07:08:09.05 in the morning.
EXPRESSIONS = {
    "day.format('YYYY YY MMMM MMM MM M DD D dddd ddd')": "2026 26 January Jan 01 1 05 5 Monday Mon",
    "day.format('HH H hh h A mm m ss s SSS Z')": "07 7 07 7 AM 08 8 09 9 050 -03:00",
    "day.format('MMMM MMM dddd ddd', Locale.Pt)": "janeiro jan segunda-feira seg",
    "day.format('D [de] MMMM [de] YYYY, [às] H[h]mm', locale=Locale.Pt)": "5 de janeiro de 2026, às 7h08",
    "day.format('DDMMYYYY[][YY]')": "05012026YY",
    "day.format('')": "",
    "day.at(0).format('hh:mm A')": "12:00 AM",
    "day.at(12, 5).format('h:mm A')": "12:05 PM",
    "day.at(23).format('h A')": "11 PM",
    "day.at(9, 30, 15)": "2026-01-05T09:30:15-03:00",
    "day": "2026-01-05T07:08:09.050-03:00",
    "day.add(1, TimeUnit.Millisecond)": "2026-01-05T07:08:09.051-03:00",
    "day.subtract(51, TimeUnit.Millisecond)": "2026-01-05T07:08:08.999-03:00",
    "day.add(2, TimeUnit.Week).subtract(1, TimeUnit.Hour)": "2026-01-19T06:08:09.050-03:00",
    "day.add(-7, TimeUnit.Year).year()": "2019",
    "day.start_of(TimeUnit.Second)": "2026-01-05T07:08:09-03:00",
    "day.end_of(TimeUnit.Millisecond)": "2026-01-05T07:08:09.050999999-03:00",
    "day.start_of(TimeUnit.Minute)": "2026-01-05T07:08:00-03:00",
    "day.end_of(TimeUnit.Year)": "2026-12-31T23:59:59.999999999-03:00",
    "day.weekday() + 10 * day.millisecond()": "501",
    "day.timestamp().since_epoch().nanoseconds()": "1767607689050000000",
    "date.from_timestamp(day.timestamp()) == day": "true",
    "date.of(2026, 1, 31).add(1, TimeUnit.Month).add(1, TimeUnit.Month)": "2026-03-28T00:00:00-03:00",
    "date.of(2024, 2, 29).add(1, TimeUnit.Year)": "2025-02-28T00:00:00-03:00",
    "date.of(1, 1, 1).to_utc()": "0001-01-01T03:06:28Z",
    "date.of(9999, 12, 31).at(20).end_of(TimeUnit.Hour)": "9999-12-31T20:59:59.999999999-03:00",
    "day.to_utc() == day": "true",
    "day.to_utc() < day.add(1, TimeUnit.Second)": "true",
    "{day: 'kept'}.get(day.to_utc(), 'lost')": "kept",
    "day.is_same(day.at(20), TimeUnit.Day)": "true",
    "day.to_utc().is_same(day.at(22).to_utc(), TimeUnit.Day)": "false",
    "day.is_same(day.add(1, TimeUnit.Week), TimeUnit.Month)": "true",
    "day.diff(day.subtract(36, TimeUnit.Hour), TimeUnit.Day)": "1",
    "day.subtract(36, TimeUnit.Hour).diff(day, TimeUnit.Day)": "-1",
    "day.diff(day, TimeUnit.Year)": "0",
    "date.of(2026, 3, 31).diff(date.of(2026, 2, 28), TimeUnit.Month)": "1",
    "date.of(2026, 2, 28).diff(date.of(2026, 1, 31), TimeUnit.Month)": "1",
    "date.of(2026, 12, 16).diff(date.of(1990, 12, 17), TimeUnit.Year)": "35",
    "date.of(2026, 1, 15).diff(date.of(2026, 1, 1), TimeUnit.Week)": "2",
    "day.diff(day.subtract(1501, TimeUnit.Millisecond), TimeUnit.Second)": "1",
    "date.now().add(9, TimeUnit.Second).from_now()": "just now",
    "date.now().subtract(12, TimeUnit.Second).from_now(Locale.Pt).starts_with('há 1')": "true",
    "date.now().from_now(Locale.Pt)": "agora mesmo",
    "date.now().add(3, TimeUnit.Day).from_now()": "in 3 days",
    "date.now().subtract(2, TimeUnit.Hour).from_now()": "2 hours ago",
    "date.now().add(1, TimeUnit.Month).from_now()": "in 1 month",
    "date.now().subtract(1, TimeUnit.Year).from_now(Locale.Pt)": "há 1 ano",
    "date.now().add(5, TimeUnit.Month).from_now(Locale.Pt)": "em 5 meses",
    "date.now().add(14, TimeUnit.Day).from_now()": "in 2 weeks",
    "date.now().add(110, TimeUnit.Minute).from_now()": "in 2 hours",
    "date.now().add(3590, TimeUnit.Second).from_now()": "in 1 hour",
    "date.now().subtract(100, TimeUnit.Second).from_now()": "2 minutes ago",
    "date.today() == date.now().start_of(TimeUnit.Day)": "true",
    "day.format('D, DD,, M  MM::H-HH h hh m mm s ss SSS A Z [é [ ] é')": "5, 05,, 1  01::7-07 7 07 8 08 9 09 050 AM -03:00 é [  é",
}


def test_the_methods(tmp_path: Path) -> None:
    day = "let day = date.of(2026, 1, 5).at(7, 8, 9).add(50, TimeUnit.Millisecond)\n"
    source = in_main(day + "\n".join(f"print({expression})" for expression in EXPRESSIONS))
    for program in binaries(tmp_path, source):
        found = output(program, TZ="America/Sao_Paulo").splitlines()
        assert dict(zip(EXPRESSIONS, found, strict=True)) == EXPRESSIONS


TEXTS = {
    ("2026-12-24", ""): "2026-12-24T00:00:00-03:00",
    ("2026-12-24T21:30", ""): "2026-12-24T21:30:00-03:00",
    ("2026-12-24 21:30:00.250", ""): "2026-12-24T21:30:00.250-03:00",
    ("2026-12-24T21:30Z", ""): "2026-12-24T21:30:00Z",
    ("2026-12-24T21:30:00.000000001+05:30", ""): "2026-12-24T21:30:00.000000001+05:30",
    ("", ""): "expected 4 digits but got the end",
    ("2026-1-24", ""): "expected 2 digits but got '1-24'",
    ("2026-12-24T", ""): "expected 2 digits but got the end",
    ("2026-12-24T21", ""): "expected ':' but got the end",
    ("2026-12-24T21:30.5", ""): "expected a time zone but got '.5'",
    ("2026-12-24T21:30:00.", ""): "expected a number but got the end",
    ("2026-12-24T21:30:00 ", ""): "expected a time zone but got ' '",
    ("2026-12-24x", ""): "expected 'T' but got 'x'",
    ("2026-12-24T21:30+3", ""): "expected 2 digits but got '3'",
    ("2026-12-24T21:30+24:00", ""): "the hour of the time zone is 24, and goes from 0 to 23",
    ("2026-12-24T24:00", ""): "the hour is 24, and goes from 0 to 23",
    ("0000-12-24", ""): "the year is 0, and goes from 1 to 9999",
    ("2026-13-24", ""): "the month is 13, and goes from 1 to 12",
    ("2026-02-29", ""): "February 2026 has 28 days",
    ("2026-02-00", ""): "February 2026 has 28 days",
    ("31/02/2026", "DD/MM/YYYY"): "February 2026 has 28 days",
    ("24/12/2026", "DD/MM/YYYY"): "2026-12-24T00:00:00-03:00",
    ("24/12/2026 é", "DD/MM/YYYY"): "expected the end but got ' é'",
    ("1.2.26", "D.M.YY"): "2026-02-01T00:00:00-03:00",
    ("1.2.69", "D.M.YY"): "1969-02-01T00:00:00-03:00",
    ("Thu, 24 Dec 2026 21:30:07.250 +02:00", "ddd, D MMM YYYY HH:mm:ss.SSS Z"): "2026-12-24T21:30:07.250+02:00",
    ("Friday 24 December 2026", "dddd D MMMM YYYY"): "this day is a Thursday",
    ("24 de março de 2026", "D [de] MMMM [de] YYYY"): "2026-03-24T00:00:00-03:00",
    ("24 Foo 2026", "D MMM YYYY"): "expected a month but got 'Foo 2026'",
    ("2026-01-02 12:05 AM", "YYYY-MM-DD hh:mm A"): "2026-01-02T00:05:00-03:00",
    ("2026-01-02 12:05 PM", "YYYY-MM-DD hh:mm A"): "2026-01-02T12:05:00-03:00",
    ("2026-01-02 11 PM", "YYYY-MM-DD h A"): "2026-01-02T23:00:00-03:00",
    ("2026-01-02 13 PM", "YYYY-MM-DD h A"): "the hour is 13, and goes from 1 to 12",
    ("2026-01-02 11 XM", "YYYY-MM-DD h A"): "expected AM or PM but got 'XM'",
    ("2026", "YYYY"): "2026-01-01T00:00:00-03:00",
    ("2026-02", "YYYY-MM"): "2026-02-01T00:00:00-03:00",
}  # fmt: skip


def test_texts_that_are_dates_and_texts_that_are_not(tmp_path: Path) -> None:
    calls = "\n".join(f"show(date.parse('{text}', '{pattern}'))" for text, pattern in TEXTS)
    source = (
        f"{HEADER}fn show(found: Result[date.Date, date.DateError]) -> None:\n"
        "    match found:\n        Ok(day) => print(day)\n"
        "        Err(error) => print(`{error.reason}: {error.message}`)\n\n"
    ) + in_main(calls).removeprefix(HEADER)
    expected = [
        answer if answer[:4].isdigit() else f"InvalidText: cannot read '{text}' as {pattern or 'ISO 8601'}: {answer}"
        for (text, pattern), answer in TEXTS.items()
    ]
    for program in binaries(tmp_path, source):
        assert output(program, TZ="America/Sao_Paulo").splitlines() == expected


def test_what_a_text_does_not_say_is_of_today(tmp_path: Path) -> None:
    body = """
print((try date.parse('10:20', 'HH:mm')) == date.today().at(10, 20))
print((try date.parse('03/02', 'DD/MM')) == date.of(date.today().year(), 2, 3))
print((try date.parse('1', 'D')) == date.today().start_of(TimeUnit.Month))
"""
    assert output(build(tmp_path, in_main(body))) == "true\n" * 3


WRONG = {
    "date.of(9999, 12, 31).add(count, TimeUnit.Day)": "the years of a date go from 1 to 9999",
    "date.of(1, 1, 1).to_utc().subtract(4 * count, TimeUnit.Hour)": "the years of a date go from 1 to 9999",
    "date.of(2300, 1, 1).timestamp()": "the years of a Timestamp go from 1677 to 2262",
    "date.of(2026, 2 * count, 30)": "February has 28 or 29 days",
    "date.of(2026, 1, 1).format(date.Pattern(['QQ'].get(count - 1)))": "has_only_known_letters(value)",
}


def test_wrong_values_of_a_running_program_stop_it(tmp_path: Path) -> None:
    lines = [f"if place == {place}:\n    print({expression})" for place, expression in enumerate(WRONG)]
    body = "let place = int64(input())\nlet count = int64(input())\n" + "\n".join(lines)
    program = build(tmp_path, in_main(body))
    for place, message in enumerate(WRONG.values()):
        result = subprocess.run(
            [str(program)], input=f"{place}\n1\n", capture_output=True, text=True, check=False, timeout=HANG_SECONDS
        )
        assert result.returncode != 0
        assert message in result.stderr


def test_a_date_in_a_document_is_its_text(tmp_path: Path) -> None:
    source = """import std.chrono.date as date
import std.formats.json as json
import std.formats.toml as toml
from std.chrono.date import Date, TimeUnit
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Order:
    created: Date
    paid: Option[Date]
    visits: list[Date] = []
    days: map[string, Date] = {}

fn show(text: string) -> None:
    match json.parse_as[Order](text):
        Ok(order) => print(try_dump(order))
        Err(error) => print(error.message)

fn try_dump(order: Order) -> string:
    return match json.dump(order):
        Ok(text) => text
        Err(error) => error.message

fn main() -> Result[None, Error]:
    show('{"created": "2026-12-24T21:30:00.250-03:00", "visits": ["2026-01-02T00:00:00Z"]}')
    show('{"created": "2026-12-24 21:30Z", "paid": "0001-01-01T00:00:00Z", "days": {"a": "9999-12-31T00:00:00Z"}}')
    show('{"created": 5}')
    show('{"created": null}')
    show('{}')
    show('{"created": "24/12/2026"}')
    show('{"created": "2026-12-24", "visits": ["2026-12-24", "2026-02-30"]}')
    print(try_dump(try toml.parse_as[Order]('created = 2026-12-24T21:30:00Z\\nvisits = [2026-01-02T00:00:00Z]')))
    print((try json.parse_as[Date]('"2026-12-24"')) == date.of(2026, 12, 24))
    let first = date.of(2026, 12, 24).to_utc().start_of(TimeUnit.Year)
    print(try json.dump([first]))
    return Ok(None)
"""
    expected = """{"created":"2026-12-24T21:30:00.250-03:00","paid":null,"visits":["2026-01-02T00:00:00Z"],"days":{}}
{"created":"2026-12-24T21:30:00Z","paid":"0001-01-01T00:00:00Z","visits":[],"days":{"a":"9999-12-31T00:00:00Z"}}
created: expected a text but got 5
created: expected a text but got null
created: the field is missing
created: cannot read '24/12/2026' as ISO 8601: expected 4 digits but got '24/12/2026'
visits[1]: cannot read '2026-02-30' as ISO 8601: February 2026 has 28 days
{"created":"2026-12-24T21:30:00Z","paid":null,"visits":["2026-01-02T00:00:00Z"],"days":{}}
true
["2026-01-01T00:00:00Z"]
"""
    for program in binaries(tmp_path, source):
        assert output(program) == expected
