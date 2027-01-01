"""`sigil test --jobs`: cases run at the same time and report in declaration order."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_linker import invoke

# Each test waits for the file of the other one, so they pass only when both run at once.
MEETING = """import std.chrono.time as time
import std.files.io as io

async fn meet(mine: string, theirs: string) -> bool:
    let written = await io.write_text(mine, 'here')
    for attempt in 0..200:
        let found = match await io.read_text(theirs):
            Ok(_) => true
            Err(_) => false
        if found:
            return true
        await time.sleep(time.milliseconds(50.0))
    return false

test 'first':
    assert await meet('{folder}/one', '{folder}/two')

test 'second':
    assert await meet('{folder}/two', '{folder}/one')
"""


@pytest.mark.e2e
@pytest.mark.parametrize("jobs", ["2", "0"])
def test_jobs_run_cases_at_the_same_time(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, jobs: str
) -> None:
    source = tmp_path / "meet_test.sl"
    source.write_text(MEETING.replace("{folder}", str(tmp_path)), encoding="utf-8")
    result = invoke(standalone_linker, source, "test", f"--jobs={jobs}", str(source))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "test first ... ok\ntest second ... ok\n\n2 passed, 0 failed\n" in result.stdout


@pytest.mark.e2e
def test_jobs_report_in_declaration_order(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "order_test.sl"
    source.write_text(
        """test 'slow':
    let total: int64 = 0
    for item in 0..int64(200000000):
        total += item % 7
    assert total > 0

test 'fails':
    assert 1 == 2

test 'property'(n: int32):
    assert int64(n) - int64(n) == 0

test 'other property'(n: int32):
    assert int64(n) + int64(n) == 2 * int64(n)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--jobs", "4", "--seed=7", "--format=json", str(source))
    assert result.returncode == 1, result.stderr
    outcomes = json.loads(result.stdout)["results"]
    assert [(item["name"], item["status"]) for item in outcomes] == [
        ("slow", "pass"),
        ("fails", "fail"),
        ("property", "pass"),
        ("other property", "pass"),
    ]


@pytest.mark.e2e
def test_jobs_with_fail_fast_start_nothing_more(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "fast_test.sl"
    source.write_text(
        """import std.chrono.time as time

test 'fails':
    assert false

test 'running':
    await time.sleep(time.milliseconds(500.0))

test 'never starts':
    assert true
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--jobs=2", "--fail-fast", str(source))
    assert result.returncode == 1, result.stderr
    assert "test fails ... FAILED\ntest running ... ok\n" in result.stdout
    assert "never starts" not in result.stdout
    assert "1 passed, 1 failed" in result.stdout


@pytest.mark.e2e
def test_concurrent_properties_save_each_counterexample(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "saved_test.sl"
    names = ["one", "two", "three", "four"]
    source.write_text("".join(f"test '{name}'(n: int32):\n    assert n != n\n\n" for name in names), encoding="utf-8")
    result = invoke(standalone_linker, source, "test", "--jobs=4", str(source))
    assert result.returncode == 1, result.stderr
    assert "0 passed, 4 failed" in result.stdout
    saved = json.loads((tmp_path / "build/saved_test.test.failures.json").read_text(encoding="utf-8"))
    assert sorted(saved) == sorted(names)


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--jobs=2", "--no-capture"], "--no-capture cannot be combined with --jobs"),
        (["--jobs=-1"], "argument --jobs: expected a whole number from 0"),
    ],
)
def test_jobs_rejects_bad_options(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, arguments: list[str], message: str
) -> None:
    source = tmp_path / "one_test.sl"
    source.write_text("test 'one':\n    assert true\n", encoding="utf-8")
    result = invoke(standalone_linker, source, "test", *arguments, str(source))
    assert result.returncode != 0
    assert message in result.stderr
