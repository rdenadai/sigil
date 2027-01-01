"""Line and branch coverage of `sigil test --cov` (SEP-122)."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.native_linker import invoke

PRICE = """fn price_after_discount(price: int32, free: bool) -> int32:
    if free:
        return 0
    return price

test 'free item':
    assert price_after_discount(80, true) == 0
"""

FULL = PRICE + "\ntest 'paid item':\n    assert price_after_discount(80, false) == 80\n"

Toolchain = tuple[Path, dict[str, str]]


def squeezed(text: str) -> str:
    return "\n".join(" ".join(line.split()) for line in text.splitlines())


def project(tmp_path: Path, files: dict[str, str]) -> Path:
    folder = tmp_path / "shop"
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def run(toolchain: Toolchain, folder: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    # `invoke` runs in the grandparent of its path, so this runs in the project.
    return invoke(toolchain, folder / "sub" / "x", "test", *arguments)


def report(toolchain: Toolchain, folder: Path, *arguments: str) -> tuple[subprocess.CompletedProcess[str], dict]:
    result = run(toolchain, folder, "--cov", "--cov-report=json:cov.json", *arguments)
    assert (folder / "cov.json").is_file(), result.stdout + result.stderr
    return result, json.loads((folder / "cov.json").read_text(encoding="utf-8"))


def files_of(document: dict) -> dict[str, dict]:
    return {entry["path"]: entry for entry in document["files"]}


def missed(entry: dict) -> list[int]:
    return sorted(set(entry["lines"]) - set(entry["hit"]))


def untaken(entry: dict) -> list[str]:
    return [
        f"{decision['line']}:{outcome['label']}"
        for decision in entry["decisions"]
        for outcome in decision["outcomes"]
        if not outcome["hit"]
    ]


@pytest.mark.e2e
def test_the_discount_example(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = project(tmp_path, {"price.sl": PRICE})
    result = run(standalone_linker, folder, "price.sl", "--cov", "--cov-branch", "--cov-report=term-missing")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "price.sl 2/3 66.67% 1/2 50.00% 4, 2:false" in squeezed(result.stdout)
    gated = run(standalone_linker, folder, "price.sl", "--cov", "--cov-fail-under=90")
    assert gated.returncode == 1, gated.stdout + gated.stderr
    assert "line coverage 66.67% is below the minimum of 90%" in gated.stderr
    (folder / "price.sl").write_text(FULL, encoding="utf-8")
    full = run(
        standalone_linker,
        folder,
        "price.sl",
        "--cov",
        "--cov-branch",
        "--cov-fail-under=100",
        "--cov-branch-fail-under=100",
    )
    assert full.returncode == 0, full.stdout + full.stderr
    assert full.stdout.count("100.00%") == 4


BRANCHES = """fn find(value: int64) -> Result[int64, string]:
    if value < 0:
        return Err('negative')
    return Ok(value)

fn forward(value: int64) -> Result[int64, string]:
    let found = try find(value)
    return Ok(found)

fn grade(n: int64, flag: bool, maybe: Option[int64]) -> int64:
    if n > 10 and flag:
        return 1
    else if n == 7 or flag:
        return 2
    let total: int64 = 0
    loop total < n:
        total += 1
    for item in [1, 2]:
        total += int64(item)
    for item in range(n):
        total += item
    let picked = n > 100 ? 1 : 2
    let other = maybe ?? 5
    match n:
        0 => print(picked)
        x if x > 50 => print(other)
        _ => print(total)
    return total

test 'grades':
    assert grade(20, true, 1) == 1
    assert grade(3, false, None) >= 0
    assert forward(1) matches Ok(1)
"""


@pytest.mark.e2e
def test_the_outcomes_of_each_decision(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = project(tmp_path, {"grade.sl": BRANCHES})
    result, document = report(standalone_linker, folder, "--cov-branch", "grade.sl")
    assert result.returncode == 0, result.stdout + result.stderr
    entry = files_of(document)["grade.sl"]
    assert missed(entry) == [3, 14, 25]
    assert untaken(entry) == [
        "2:true",
        "7:propagate",
        "13:true",
        "13:skip",
        "22:true",
        "23:skip",
        "25:arm",
        "26:guard true",
        "26:arm",
    ]
    assert document["complete"] is True
    assert document["totals"]["branches"]["total"] > document["totals"]["branches"]["covered"]


PICK = """fn pick(x: int64) -> int64:
    if x > 0:
        return x
    return 0

test 'one':
    assert pick(1) == 1

test 'broken':
    assert pick(2) == 3

test 'zero':
    assert pick(0) == 0
"""

HANG = """test 'hangs':
    let i: int64 = 0
    loop i >= 0:
        i := (i + 1) % 100
"""


@pytest.mark.e2e
def test_a_failed_assertion_keeps_the_report_complete(standalone_linker: Toolchain, tmp_path: Path) -> None:
    result, document = report(standalone_linker, project(tmp_path, {"pick.sl": PICK}), "pick.sl")
    assert result.returncode == 1, result.stdout + result.stderr
    assert document["complete"] is True
    assert missed(files_of(document)["pick.sl"]) == []


@pytest.mark.e2e
def test_an_incomplete_run_keeps_the_hits_and_fails_the_gate(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = project(tmp_path, {"pick.sl": PICK, "hang.sl": HANG})
    stopped, document = report(standalone_linker, folder, "pick.sl", "--fail-fast", "--cov-fail-under=1")
    assert stopped.returncode == 1
    assert document["complete"] is False
    assert document["incomplete"] == "the run stopped before all the tests"
    assert missed(files_of(document)["pick.sl"]) == [4]
    (folder / "sigil.toml").write_text('[package]\nname = "t"\n\n[test]\ntimeout = 500\n', encoding="utf-8")
    late, document = report(standalone_linker, folder, "hang.sl")
    assert late.returncode == 1
    assert document["incomplete"] == "'hangs' did not end on its own"


PROJECT = """[package]
name = "shop"

[test.coverage]
enabled = true
branch = true
source = ["shop", "spare"]
exclude = ["shop/generated"]
reports = ["term-missing", "lcov:out/shop.info"]

[test.profile.strict.coverage]
fail_under = 99.5
branch_fail_under = 100

[test.profile.off.coverage]
enabled = false
"""

SHOP = {
    "sigil.toml": PROJECT,
    "shop/cart.sl": """export fn total(price: int64, count: int64) -> int64:
    if count > 1000:
        return 0
    return price * count

export fn catalog() -> list[int64]:
    return [1, 2, 3]
""",
    "spare/idle.sl": "export fn idle(x: int64) -> int64:\n    return x\n",
    "shop/generated/table.sl": "export fn table() -> int64:\n    return 1\n",
    "tests/conftest.sl": "from shop.cart import catalog\n\nexport fn prices() -> list[int64]:\n    return catalog()\n",
    "tests/cart_test.sl": """from shop.cart import total, catalog

@inject(prices)
test 'fixture'(prices: list[int64]):
    assert prices.len() == 3

@parametrize(catalog())
test 'rows'(count: int64):
    assert total(2, count) == count * 2

test 'generated'(price: int32):
    assert total(int64(price), 1) == int64(price)
""",
}


@pytest.mark.e2e
def test_project_settings_merge_fixtures_rows_and_jobs(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = project(tmp_path, SHOP)
    result = run(standalone_linker, folder, "tests/cart_test.sl", "--jobs=3")
    assert result.returncode == 0, result.stdout + result.stderr
    output = squeezed(result.stdout)
    assert "shop/cart.sl 3/4 75.00% 1/2 50.00% 3, 2:true" in output
    assert "spare/idle.sl 0/1 0.00% 0/0 N/A 2" in output
    assert "generated" not in output.split("Missing")[1]
    assert "conftest" not in output and "cart_test.sl " not in output.split("Missing")[1]
    lcov = (folder / "out" / "shop.info").read_text(encoding="utf-8")
    assert lcov.startswith("TN:sigil_coverage\nSF:shop/cart.sl\n")
    assert "DA:3,0\n" in lcov and "DA:4,1\n" in lcov
    assert run(standalone_linker, folder, "tests/cart_test.sl", "--profile=strict").returncode == 1
    for arguments in (("--profile=off",), ("--no-cov",)):
        quiet = run(standalone_linker, folder, "tests/cart_test.sl", *arguments)
        assert quiet.returncode == 0 and "Lines" not in quiet.stdout, quiet.stdout + quiet.stderr
    chosen = run(standalone_linker, folder, "tests/cart_test.sl", "--cov=spare", "--cov-report=term")
    assert "shop/cart.sl" not in squeezed(chosen.stdout).split("Branches")[1]
    assert "spare/idle.sl" in chosen.stdout


@pytest.mark.e2e
def test_html_and_protected_destinations(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = project(tmp_path, {"price.sl": PRICE, "keep/notes.txt": "mine", "keep.info": "mine"})
    for _ in range(2):
        written = run(standalone_linker, folder, "price.sl", "--cov", "--cov-report=html")
        assert written.returncode == 0, written.stdout + written.stderr
    pages = folder / "build" / "coverage"
    assert "price.sl" in (pages / "index.html").read_text(encoding="utf-8")
    assert "return price" in (pages / "file0.html").read_text(encoding="utf-8")
    (folder / "link").symlink_to(tmp_path)
    for destination, problem in [
        ("html:keep", "the folder has files that sigil test did not write"),
        ("lcov:keep.info", "it exists and is not a coverage report"),
        ("json:link/c.json", "is a symbolic link"),
    ]:
        refused = run(standalone_linker, folder, "price.sl", "--cov", f"--cov-report={destination}")
        assert refused.returncode == 1 and problem in refused.stderr, refused.stdout + refused.stderr
        assert "running" not in refused.stdout
    assert (folder / "keep" / "notes.txt").read_text(encoding="utf-8") == "mine"
    assert (folder / "keep.info").read_text(encoding="utf-8") == "mine"
    assert not (tmp_path / "c.json").exists()


@pytest.mark.e2e
def test_probes_exist_only_with_coverage_and_work_with_asan(standalone_linker: Toolchain, tmp_path: Path) -> None:
    folder = project(tmp_path, {"price.sl": FULL})
    for arguments, probed in [((), False), (("--cov",), True), (("--no-cov",), False)]:
        kept = tmp_path / f"build{len(arguments)}{probed}"
        result = run(standalone_linker, folder, "price.sl", "--keep-intermediates", f"--build-dir={kept}", *arguments)
        assert result.returncode == 0, result.stdout + result.stderr
        ir = "".join(path.read_text(encoding="utf-8") for path in kept.rglob("*.ll"))
        assert "define" in ir
        assert ("sigil_coverage" in ir) is probed
    compiler, environment = standalone_linker
    if Path(environment.get("SIGIL_SANITIZED_RUNTIME_ARCHIVE", f"{compiler}.runtime.asan.a")).is_file():
        checked = run(standalone_linker, folder, "price.sl", "--cov", "--sanitize=address")
        assert checked.returncode == 0, checked.stdout + checked.stderr
        assert "100.00%" in checked.stdout


SINGLE_OUTCOME = """fn total(limit: int64, choices: any[int64]) -> int64:
    let n: int64 = 0
    loop true:
        if n >= limit:
            break
        n += 1
    if false:
        n += 1
    let picked = true ? 1 : 2
    if choices > 0 and choices < 10:
        n += int64(picked)
    return n

test 'total':
    assert total(2, any(1, 20)) == 3
"""


@pytest.mark.e2e
def test_decisions_with_one_possible_outcome_are_not_listed(standalone_linker: Toolchain, tmp_path: Path) -> None:
    result, document = report(
        standalone_linker, project(tmp_path, {"total.sl": SINGLE_OUTCOME}), "--cov-branch", "total.sl"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    entry = files_of(document)["total.sl"]
    assert missed(entry) == [8]
    assert [(decision["line"], decision["kind"]) for decision in entry["decisions"]] == [
        (4, "condition"),
        (10, "condition"),
    ]
    assert untaken(entry) == ["10:false"]
