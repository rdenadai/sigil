"""Types, purity, wrong constants, and linking of `std.date`.

Coverage program: docs/examples/02-intermediate/29-dates.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.main import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY, ModuleGraphError
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.date as date\nimport std.worker as worker\nfrom std.date import Date, DateError\n\n"
MAIN = "\nfn main() -> None:\n    print(1)\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}from std.time import Timestamp\n\nfn main() -> Result[None, Error]:\n"
        "    let part: date.TimeUnit = 'day'\n"
        "    let pattern: date.Pattern = 'DD/MM'\n"
        "    let locale: date.Locale = 'pt'\n"
        "    let now: Date = date.now()\n"
        "    let today: Date = date.today()\n"
        "    let day: Date = date.of(year=2026, month=12, day=24).at(hour=9, minute=30, second=1)\n"
        "    let read: Date = try date.parse(text='24/12', pattern=pattern)\n"
        "    let moment: Timestamp = day.timestamp()\n"
        "    let same: Date = date.from_timestamp(moment)\n"
        "    let other: Date = day.add(count=1, part=part).subtract(1, part).start_of(part).end_of(part)\n"
        "    let between: int64 = day.diff(other, part)\n"
        "    let equal: bool = day.is_same(other, part)\n"
        "    let numbers: list[int64] = [day.year(), day.month(), day.day(), day.hour(), day.minute(), day.second(),\n"
        "        day.millisecond(), day.weekday()]\n"
        "    let text: string = day.format(pattern, locale=locale)\n"
        "    let ago: string = day.from_now(locale=locale)\n"
        "    let far: Date = try day.to_utc().to_local().to_zone('Asia/Tokyo')\n"
        "    let reasons = [date.DateReason.InvalidText, date.DateReason.UnknownZone]\n"
        "    let failed: Result[Date, DateError] = date.parse('')\n"
        "    return Ok(None)\n",
    )


def test_the_calendar_is_pure(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}pure fn text(day: Date) -> string:\n"
        "    let next = day.add(1, 'month').start_of('week').end_of('day').at(9).to_utc()\n"
        "    let count = next.diff(day, 'days') + next.weekday()\n"
        "    return `{next} {next.format('dddd', 'pt')} {count} {next < day} {next.timestamp()} {next.to_json()}`\n" + MAIN,
    )


@pytest.mark.parametrize(
    "call",
    [
        "date.now()",
        "date.today()",
        "date.of(2026, 1, 1)",
        "date.parse('2026-01-01')",
        "day.from_now()",
        "day.to_local()",
        "Date.from_json(day.to_json())",
        "day.to_zone('Asia/Tokyo')",
    ],
)
def test_the_clock_and_the_zones_are_not_pure(tmp_path: Path, call: str) -> None:
    program = f"{IMPORTS}pure fn show(day: Date) -> string:\n    let found = {call}\n    return ''\n{MAIN}"
    assert "'show' is declared pure but calls" in errors(tmp_path, program)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("date.of(2026, 2, 30)", "breaks the contract of 'of': requires day <= 29 or month != 2"),
        ("date.of(2026, 2, 29)", "breaks the contract of 'of': requires day <= 28 or month != 2 or year % 4 == 0"),
        ("date.of(2026, 4, 31)", "breaks the contract of 'of': requires day <= 30"),
        ("date.of(2026, 13, 1)", "breaks the contract of 'of': requires 1 <= month <= 12"),
        ("date.of(0, 1, 1)", "breaks the contract of 'of': requires 1 <= year <= 9999"),
        ("date.now().at(24)", "breaks the contract of 'at': requires 0 <= hour <= 23"),
        ("date.now().add(3, 'dayz')", "'dayz' is not a valid TimeUnit: requires value in ['year', 'years'"),
        ("date.now().start_of('Day')", "'Day' is not a valid TimeUnit"),
        ("date.now().format('YYYY', locale='fr')", "'fr' is not a valid Locale: requires value in ['en', 'pt']"),
    ],
)
def test_a_wrong_constant_does_not_compile(tmp_path: Path, call: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    let found = {call}\n")


def test_a_leap_day_and_the_short_names_compile(tmp_path: Path) -> None:
    analyze(
        tmp_path, f"{IMPORTS}fn main() -> None:\n    let found = date.of(2000, 2, 29).add(1, 'day').end_of('days')\n"
    )


def test_a_date_does_not_go_to_a_worker(tmp_path: Path) -> None:
    program = (
        f"{IMPORTS}fn show(day: Date) -> string:\n    return day.format('DD')\n\n"
        "fn main() -> None:\n    let started = worker.spawn(show, date.now())\n"
    )
    assert "Type 'Date' is not sendable between workers" in errors(tmp_path, program)


@pytest.mark.parametrize("name", ["zones", "patterns"])
def test_a_part_of_the_module_is_not_a_module(tmp_path: Path, name: str) -> None:
    with pytest.raises(ModuleGraphError) as caught:
        analyze(tmp_path, f"import std.date.{name} as part\n{MAIN}")
    assert f"unknown standard module 'std.date.{name}'; available: std.collections, " in str(
        caught.value
    )


def test_std_date_links_no_event_loop(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path, "import std.date as date\n\nfn main() -> None:\n    print(date.now().year() > 1)\n"
    )
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert {name for name, value in options.items() if value} == {"environment"}
