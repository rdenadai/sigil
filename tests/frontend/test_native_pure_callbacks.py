"""Check native callable placement when the receiving type promises purity."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_pure_callable_accepts_a_proven_named_function(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn add_one(value: int64) -> int64:
    return value + 1

pure fn apply(change: Callable[int64, int64] & {}, value: int64) -> int64:
    return change(value)

fn main():
    let retained: Callable[int64, int64] & {} = add_one
    print(apply(retained, 40))
    print(apply(add_one, 41))
    print(apply(lambda value => value + 1, 42))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "41\n42\n43\n", "")


def test_native_pure_callable_rejects_a_function_that_reads_module_state(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """let counter: int64 = 1

fn add_counter(value: int64) -> int64:
    return value + counter

fn apply(change: Callable[int64, int64] & {}, value: int64) -> int64:
    return change(value)

fn main():
    counter := 2
    print(apply(add_counter, 41))
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    issues = json.loads(run.stdout)["diagnostics"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["code"], issue["line"], issue["column"]) == ("E0393", 11, 17)
    assert "reads the module variable 'counter'" in issue["message"]


@pytest.mark.e2e
def test_native_pure_protocol_proves_the_class_implementation(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Adjust:
    pure fn change(self, value: int64) -> int64

class Offset:
    pub fn change(self, value: int64) -> int64:
        return value + 1

pure fn apply(adjust: Adjust, value: int64) -> int64:
    return adjust.change(value)

fn main():
    print(apply(Offset(), 41))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "42\n", "")


def test_native_pure_protocol_rejects_an_impure_subclass_override(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """let counter: int64 = 1

protocol Adjust:
    pure fn change(self, value: int64) -> int64

class Offset:
    pub fn change(self, value: int64) -> int64:
        return value + 1

class Stateful(Offset):
    pub override fn change(self, value: int64) -> int64:
        return value + counter

fn apply(adjust: Adjust, value: int64) -> int64:
    return adjust.change(value)

fn main():
    counter := 2
    let base: Offset = Stateful()
    print(apply(base, 41))
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    issues = json.loads(run.stdout)["diagnostics"]
    assert len(issues) == 1
    assert issues[0]["code"] == "E0393"
    assert "'Stateful.change' is not pure" in issues[0]["message"]


@pytest.mark.e2e
def test_native_pure_function_can_read_a_collection_field(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Bag:
    pub numbers: list[int64] = [2, 3]

pure fn total(bag: Bag) -> int64:
    let sum: int64 = 0
    for number in bag.numbers:
        sum += number
    return sum

fn main():
    print(total(Bag()))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "5\n", "")


def test_native_pure_function_rejects_mutating_a_borrowed_field(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Bag:
    pub numbers: list[int64] = []

pure fn corrupt(bag: Bag) -> None:
    bag.numbers.append(3)

fn main():
    corrupt(Bag())
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    issues = json.loads(run.stdout)["diagnostics"]
    assert issues and issues[0]["stage"] == "analyzer"


@pytest.mark.e2e
def test_native_pure_function_sorts_a_fresh_list(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """pure fn ordered(values: list[int64]) -> list[int64]:
    let copy = [...values]
    copy.sort()
    return copy

fn main():
    let data: list[int64] = [3, 1, 2]
    print(ordered(data))
    print(data)
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "[1, 2, 3]\n[3, 1, 2]\n", "")


@pytest.mark.e2e
def test_recursive_enum_parts_keep_their_pure_obligations(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """enum E[T]:
    N { value: int64 } -> E[int64]
    M { keys: list[T], v: T } -> E[map[T, int64]]
    L { items: list[E[T]] } -> E[list[T]]
pure fn build[T](e: E[T]) -> T:
    return match e:
        N { value } => value
        M { keys, v } => {v: 1}
        L { items } => all_of(items)
pure fn all_of[T](items: list[E[T]]) -> list[T]:
    let built: list[T] = []
    for item in items:
        built.append(build(item))
    return built
print(build(E.L { items: [E.N { value: 1 }] }))
print(build(E.L { items: [E.M { keys: ['a'], v: 'b' }] }))
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert json.loads(run.stdout)["diagnostics"] == []


@pytest.mark.parametrize("arguments", ["1", "x=1", "y=2, x=1"])
def test_native_purity_checks_only_omitted_defaults_through_an_alias(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], arguments: str
) -> None:
    from src.cli.command import main
    from tests.frontend.native_check import run_check

    entry = tmp_path / "main.sl"
    entry.write_text(
        f"""fn noisy(x: int32) -> int32:
    print(x)
    return x
fn f(x: int32, y: int32 = noisy(1)) -> int32:
    return x + y
pure fn p() -> int32:
    let g = f
    return g({arguments})
""",
        encoding="utf-8",
    )
    assert main(["check", "--format=json", str(entry)]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    if arguments.startswith("y="):
        assert expected == []
    else:
        [error] = expected
        assert error["code"] == "E0390"
        assert "default of 'y'" in error["message"]
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == expected


@pytest.mark.parametrize(
    "body",
    [
        """let (a, b) = (G, G)
fn main():
    a.append(2)
""",
        """fn apply(f: Callable[list[int32], None], xs: list[int32]):
    f(xs)
fn main():
    apply(push, G)
""",
        """protocol Sink:
    fn take(self, xs: list[int32]) -> None
fn drain(s: Sink):
    s.take(G)
""",
    ],
)
def test_module_mutation_is_attributed_to_the_alias_or_escape(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], body: str
) -> None:
    from src.cli.command import main
    from tests.frontend.native_check import run_check

    entry = tmp_path / "main.sl"
    entry.write_text(
        """let G: list[int32] = [1]
fn push(xs: list[int32]) -> None:
    xs.append(1)
pure fn p() -> int64:
    return G.len()
"""
        + body,
        encoding="utf-8",
    )
    assert main(["check", "--format=json", str(entry)]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    (error,) = expected
    assert (error["code"], error["line"]) == ("E0392", 5)
    assert error["note"] == f"It changes at line {len(entry.read_text().splitlines())}"
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == expected


@pytest.mark.parametrize(
    ("other_use", "accepted"),
    [
        ("", True),
        ("fn change():\n    let alias = WORDS\n    alias.append('late')\n", False),
        ("export WORDS\n", True),
    ],
)
def test_native_purity_allows_exported_lists_until_they_are_mutated(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], other_use: str, accepted: bool
) -> None:
    from src.cli.command import main
    from tests.frontend.native_check import run_check

    entry = tmp_path / "main.sl"
    entry.write_text(
        "const WORDS = ['one', 'two']\n"
        "pure fn accepts(word: string) -> bool:\n"
        "    return WORDS.contains(word) and WORDS.len() == 2\n" + other_use,
        encoding="utf-8",
    )
    assert main(["check", "--format=json", str(entry)]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert (not expected) is accepted, expected
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert diagnostics == expected


@pytest.mark.parametrize("noisy", [False, True])
def test_check_proves_callback_before_comptime_folding(native_codegen: Path, tmp_path: Path, noisy: bool) -> None:
    # The bootstrap check loses track of the shadowing lambda after folding
    # and reports E0393 even when both executable paths return 4.
    source = tmp_path / "main.sl"
    body = "loud(n)" if noisy else "n + 1"
    source.write_text(
        f"""fn loud(n: int64) -> int64:
    print(n)
    return n
fn ap(g: Callable[int64, int64] & {{}}, n: int64) -> int64:
    return g(n)
fn f() -> int64:
    const n: int64 = 3
    return comptime ap(lambda n: int64 => {body}, n)
""",
        encoding="utf-8",
    )
    check = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=True
    )
    diagnostics = json.loads(check.stdout)["diagnostics"]
    if noisy:
        assert [(d["code"], d["line"], d["column"]) for d in diagnostics] == [("E0405", 8, 12)]
        assert "calls 'loud', which prints" in diagnostics[0]["message"]
    else:
        assert diagnostics == []
