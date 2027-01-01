"""Validation items of SEP-122 that cross its parts: rows, settings, fixtures and coverage."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.native_linker import invoke

Toolchain = tuple[Path, dict[str, str]]


def run(toolchain: Toolchain, folder: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    # `invoke` runs in the grandparent of its path, so this runs in the folder.
    return invoke(toolchain, folder / "sub" / "x", "test", *arguments)


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


DRAW = "from std.language.testing import Draw\n\nfn values() -> list[int32] & {Draw}:\n    return [perform Draw.int32(1, 2)]\n\n"


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("program", "message"),
    [
        ("@case([(1, 2, 3)])\ntest 'a'(a: int32, b: int32):\n    assert true\n", "Cannot assign"),
        ("@case((1, 2))\ntest 'a'(a: int32, b: int32):\n    assert true\n", "not 'tuple[int32, int32]'"),
        ("@case(['x'])\ntest 'a'(a: int32):\n    assert true\n", "Cannot assign list[string]"),
        ("@case(a=[1])\ntest 'a'(a: int32):\n    assert true\n", "@case takes no named arguments"),
        (
            "type Positive = int32 where value > 0\n\n@case([-1])\ntest 'a'(a: Positive):\n    assert true\n",
            "-1 is not a valid Positive",
        ),
        (f"{DRAW}@parametrize(values())\ntest 'a'(a: int32):\n    assert true\n", "Unhandled effect 'Draw'"),
    ],
    ids=["arity", "bare tuple", "type", "named", "refinement", "draw"],
)
def test_check_rejects_a_source_that_does_not_fit(
    standalone_linker: Toolchain, tmp_path: Path, program: str, message: str
) -> None:
    write(tmp_path, {"bad_test.sl": program})
    result = invoke(standalone_linker, tmp_path / "sub" / "x", "check", "bad_test.sl")
    assert result.returncode == 1
    assert message in result.stdout + result.stderr
    assert "sigil_table" not in result.stdout + result.stderr


def many(count: int) -> str:
    return (
        "fn rows() -> list[int64]:\n    let found: list[int64] = []\n"
        f"    for n in 0..{count}:\n        found.append(n)\n    return found\n\n"
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("program", "message"),
    [
        ("@parametrize({'a\\nb': 1})\ntest 'a'(n: int32):\n    assert true\n", "cannot be a label"),
        ("@parametrize({'': 1})\ntest 'a'(n: int32):\n    assert true\n", "cannot be a label"),
        (f"{many(10001)}@parametrize(rows())\ntest 'a'(n: int64):\n    assert true\n", "more than 10000 rows or cases"),
        (
            f"{many(6000)}@given\n@case(rows())\n@case(rows())\ntest 'a'(n: int64):\n    assert true\n",
            "a test has more than 10000 explicit cases",
        ),
    ],
    ids=["line break", "empty label", "rows", "cases"],
)
def test_labels_and_limits_of_sources(standalone_linker: Toolchain, tmp_path: Path, program: str, message: str) -> None:
    result = run(standalone_linker, write(tmp_path, {"bad_test.sl": program}), "bad_test.sl")
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stdout


# This test takes the whole discovery limit of one minute.
@pytest.mark.e2e
def test_a_source_that_gives_nothing_ends_at_the_discovery_limit(standalone_linker: Toolchain, tmp_path: Path) -> None:
    program = """fn rows() -> Iterator[int32]:
    let n: int64 = 0
    loop true:
        n := (n + 1) % 10
    yield 1

@parametrize(rows())
test 'a'(n: int32):
    assert true
"""
    write(tmp_path, {"hang_test.sl": program})
    compiler, environment = standalone_linker
    result = subprocess.run(
        [compiler, "test", "hang_test.sl"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=150,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "discovery failed: the sources did not end in 60s" in result.stdout


COUNTED = """fn total(cart: list[int32]) -> int64:
    let amount: int64 = 0
    for item in cart:
        amount += int64(item)
    return amount

fn cart() -> list[int32]:
    print('cart')
    let items: list[int32] = []
    return items

fn cart_cases() -> map[string, tuple[int32, int32, int64]]:
    return {'two prices': (120, 80, 200), 'free item': (0, 80, 80), 'refund': (120, -20, 100)}

@inject(cart)
@parametrize(cart_cases())
test 'cart total'(cart: list[int32], a: int32, b: int32, expected: int64):
    cart.append(a)
    cart.append(b)
    assert total(cart) == expected

@inject(cart)
@case({'free': 0, 'upper bound': 10000})
test 'adding an item'(cart: list[int32], amount: int32):
    cart.append(amount)
    assert total(cart) == int64(amount)

@parametrize(divisor={'two': 2, 'ten': 10})
@given
@case([-1, 0, 1])
test 'floor division reconstructs the input'(divisor: int32, n: int32):
    print('division')
    assert int64(n // divisor) * int64(divisor) + int64(n % divisor) == int64(n)
"""


@pytest.mark.e2e
def test_each_row_case_and_trial_runs_once(standalone_linker: Toolchain, tmp_path: Path) -> None:
    result = run(standalone_linker, write(tmp_path, {"count_test.sl": COUNTED}), "--no-capture", "count_test.sl")
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert lines.count("cart") == 105
    assert lines.count("division") == 206


def counterexample(standalone_linker: Toolchain, folder: Path, *arguments: str) -> dict:
    result = run(standalone_linker, folder, "--format=json", *arguments, "draw_test.sl")
    return json.loads(result.stdout)["results"][0]["property"]


@pytest.mark.e2e
def test_given_and_cases_keep_the_draws_of_from(standalone_linker: Toolchain, tmp_path: Path) -> None:
    generator = "from std.language.testing import Draw\n\nfn die() -> int32 & {Draw}:\n    return perform Draw.int32(0, 1000)\n\n"
    body = "    assert a + b < 900\n"
    headers = [
        "test 'dice'(a: int32 from die(), b: int32 from die()):\n",
        "@given(b=die(), a=die())\ntest 'dice'(a: int32, b: int32):\n",
        "@case([(1, 1)])\n@given(a=die(), b=die())\ntest 'dice'(a: int32, b: int32):\n",
    ]
    found = []
    for position, header in enumerate(headers):
        folder = write(tmp_path / str(position), {"draw_test.sl": f"{generator}{header}{body}"})
        report = counterexample(standalone_linker, folder, "--seed=11", "--max-shrinks=0")
        found.append((report["cases"], report["counterexample"]))
    assert found[0] == found[1] == found[2]


@pytest.mark.e2e
def test_a_reordered_inner_map_discards_the_saved_failure(standalone_linker: Toolchain, tmp_path: Path) -> None:
    program = "@parametrize(m=[{'a': 1, 'b': 2}])\ntest 'order'(m: map[string, int32], n: int32):\n    assert n < 50\n"
    folder = write(tmp_path, {"draw_test.sl": program})
    assert counterexample(standalone_linker, folder, "--seed=1")["saved"] is False
    assert counterexample(standalone_linker, folder)["saved"] is True
    write(tmp_path, {"draw_test.sl": program.replace("'a': 1, 'b': 2", "'b': 2, 'a': 1")})
    assert counterexample(standalone_linker, folder)["saved"] is False


@pytest.mark.e2e
def test_a_cycle_of_shared_providers_is_reported_by_check_and_test(
    standalone_linker: Toolchain, tmp_path: Path
) -> None:
    write(
        tmp_path,
        {
            "conftest.sl": (
                "@inject(second)\nexport fn first(second: int32) -> int32:\n    return second\n\n"
                "@inject(first)\nexport fn second(first: int32) -> int32:\n    return first\n"
            ),
            "cycle_test.sl": "@inject(first)\ntest 'a'(first: int32):\n    assert true\n",
        },
    )
    for command in ("check", "test"):
        result = invoke(standalone_linker, tmp_path / "sub" / "x", command, "cycle_test.sl")
        assert result.returncode == 1, result.stdout + result.stderr
        assert "first -> second -> first" in result.stdout + result.stderr


MEASURED = """import std.chrono.time as time

fn pick[T](flag: bool, a: T, b: T) -> T:
    if flag:
        return a
    return b

async fn later(n: int32) -> int32:
    await time.sleep(time.milliseconds(1.0))
    return n

fn listed() -> list[int32]:
    return [1]

@parametrize(listed())
test 'rows'(n: int32):
    assert n == 1

test 'generic':
    assert pick(true, 1, 2) == 1
    assert pick(false, 'a', 'b') == 'b'

test 'task':
    let work = spawn(later(3))
    assert (await work) == 3
"""


@pytest.mark.e2e
def test_coverage_of_generics_tasks_and_workers_in_every_format(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = write(tmp_path, {"measured.sl": MEASURED})
    result = run(
        standalone_linker,
        folder,
        "measured.sl",
        "--cov",
        "--cov-branch",
        "--jobs=3",
        "--cov-report=term-missing",
        "--cov-report=json:cov.json",
        "--cov-report=lcov:cov.info",
        "--cov-report=html:html",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # `listed` runs only to list the rows, so it is not hit.
    entry = json.loads((folder / "cov.json").read_text(encoding="utf-8"))["files"][0]
    assert sorted(set(entry["lines"]) - set(entry["hit"])) == [13]
    lcov = (folder / "cov.info").read_text(encoding="utf-8")
    assert "DA:13,0\n" in lcov and "LF:6\n" in lcov and "LH:5\n" in lcov
    assert "BRF:2\n" in lcov and "BRH:2\n" in lcov
    assert "measured.sl 5/6 83.33% 2/2 100.00% 13" in " ".join(result.stdout.split())
    page = (folder / "html" / "index.html").read_text(encoding="utf-8")
    assert "5/6" in page and "2/2" in page


@pytest.mark.e2e
def test_an_empty_metric_fails_its_minimum(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = write(tmp_path, {"empty.sl": "test 'a':\n    assert true\n"})
    result = run(standalone_linker, folder, "empty.sl", "--cov", "--cov-fail-under=0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "line coverage N/A is below the minimum of 0%" in result.stderr


@pytest.mark.e2e
def test_a_profile_overrides_with_zero_false_and_a_new_list(standalone_linker: Toolchain, tmp_path: Path) -> None:
    manifest = """[package]
name = "shop"

[test]
fail_fast = true

[test.property]
max_shrinks = 100

[test.coverage]
enabled = true
reports = ["term", "lcov:base.info"]

[test.profile.plain]
fail_fast = false

[test.profile.plain.property]
max_shrinks = 0
replay = false

[test.profile.plain.coverage]
reports = ["json:plain.json"]
"""
    program = "test 'number'(n: int32):\n    assert n < 50\n\ntest 'other':\n    assert true\n"
    folder = write(tmp_path, {"sigil.toml": manifest, "number_test.sl": program})
    for _ in range(2):
        result = run(standalone_linker, folder, "--profile=plain", "--format=json", "number_test.sl")
        results = json.loads(result.stdout)["results"]
        assert [item["status"] for item in results] == ["fail", "pass"], result.stdout
        assert results[0]["property"]["shrinks"] == 0 and results[0]["property"]["saved"] is False
    assert (folder / "plain.json").is_file()
    assert not (folder / "base.info").exists()


@pytest.mark.e2e
def test_lost_hits_leave_the_report_incomplete(standalone_linker: Toolchain, tmp_path: Path) -> None:
    program = """import std.system.env as env

extern 'C' fn unlink(filename: string) -> int32

fn one() -> int32:
    return 1

test 'removes the hits':
    assert one() == 1
    unsafe:
        let _ = unlink(env.get('SIGIL_COVERAGE_MAP') ?? '')
"""
    folder = write(tmp_path, {"lost.sl": program})
    result = run(standalone_linker, folder, "lost.sl", "--cov", "--cov-fail-under=0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "the recorded hits were lost" in result.stdout + result.stderr


@pytest.mark.e2e
def test_a_process_killed_during_a_release_is_not_run_again(standalone_linker: Toolchain, tmp_path: Path) -> None:
    program = """extern 'C' fn getpid() -> int32
extern 'C' fn kill(process: int32, number: int32) -> int32

fn held() -> Resource[int32]:
    yield 1
    unsafe:
        let _ = kill(getpid(), 9)

@inject(held)
test 'killed'(held: int32, n: int32):
    assert held == 1
"""
    folder = write(tmp_path, {"kill_test.sl": program})
    result = run(standalone_linker, folder, "--format=json", "kill_test.sl")
    outcome = json.loads(result.stdout)["results"][0]
    assert outcome["cleanup"] == "incomplete", result.stdout
    assert outcome["property"]["shrinks"] == 0 and outcome["property"]["saved"] is False


@pytest.mark.e2e
def test_a_shared_file_is_not_followed_through_a_link_or_into_a_sibling(
    standalone_linker: Toolchain, tmp_path: Path
) -> None:
    shared = "export fn answer() -> int32:\n    return 1\n"
    uses = "@inject(answer)\ntest 'a'(answer: int32):\n    assert answer == 1\n"
    write(tmp_path, {"linked/real.sl": shared, "linked/a_test.sl": uses, "other/conftest.sl": shared})
    write(tmp_path, {"alone/a_test.sl": uses, "sigil.toml": '[package]\nname = "t"\n'})
    (tmp_path / "linked" / "conftest.sl").symlink_to(tmp_path / "linked" / "real.sl")
    linked = run(standalone_linker, tmp_path, "linked/a_test.sl")
    assert linked.returncode == 1 and "is not a regular file" in linked.stdout + linked.stderr
    alone = run(standalone_linker, tmp_path, "alone/a_test.sl")
    assert alone.returncode == 1 and "answer" in alone.stdout + alone.stderr


@pytest.mark.e2e
def test_the_command_to_reproduce_keeps_the_case_budget(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = write(tmp_path, {"n_test.sl": "test 'number'(n: int32):\n    assert n != n\n"})
    limited = run(standalone_linker, folder, "--seed=7", "--cases=5", "n_test.sl")
    assert "reproduce: sigil test n_test.sl --filter=number --seed 7 --cases 5\n" in limited.stdout, limited.stdout
    plain = run(standalone_linker, folder, "--seed=7", "n_test.sl")
    assert "reproduce: sigil test n_test.sl --filter=number --seed 7\n" in plain.stdout, plain.stdout
