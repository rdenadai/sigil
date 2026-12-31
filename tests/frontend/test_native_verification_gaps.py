"""Programs that the native analyzer and verifier once refused or judged in another way than the reference."""

import json
from pathlib import Path
from shutil import which
import subprocess
import sys

import pytest

VALID = {
    "clone_generic_record": """record Box[T]:
    value: T

class Cat:
    pub age: int32 = 1

pure fn f(b: Box[Cat]) -> bool:
    let c = b.clone()
    return true
""",
    "generic_arithmetic_in_ensures": """fn twice[T: Addable & Equatable](a: T) -> T:
    ensures result == a + a
    return a + a
""",
    "class_arithmetic_in_ensures": """class M:
    pub fn add(self, other: M) -> M:
        return self
    pub fn equals(self, other: M) -> bool:
        return false

fn twice(a: M) -> M:
    ensures result == a + a
    return a + a
""",
    "field_of_narrowed_record": """record Span:
    first: int32

pure fn f(o: Option[Span]) -> int32:
    if o is Span:
        return o.first
    return 0
""",
}


def check(binary: Path, folder: Path, text: str, *flags: str) -> list[dict[str, object]]:
    (folder / "program.sl").write_text(text, encoding="utf-8")
    result = subprocess.run(
        [binary, "check", "program.sl", "--format=json", *flags],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    return json.loads(result.stdout)["diagnostics"]


@pytest.mark.parametrize("name", VALID)
def test_native_check_accepts(native_check_binary: Path, tmp_path: Path, name: str) -> None:
    assert check(native_check_binary, tmp_path, VALID[name]) == []


def test_native_contract_reports_impure_operator(native_check_binary: Path, tmp_path: Path) -> None:
    text = VALID["class_arithmetic_in_ensures"].replace("        return self\n", "        print(1)\n        return self\n")
    (diagnostic,) = check(native_check_binary, tmp_path, text)
    assert diagnostic["code"] == "E0390"


@pytest.mark.skipif(which("z3") is None, reason="needs z3")
def test_native_build_saves_solver_answers_for_both_compilers(native_check_binary: Path, tmp_path: Path) -> None:
    source = "pure fn f(x: int32) -> int32:\n    return x + 1\n\nfn main() -> int32:\n    return 0\n"
    (tmp_path / "program.sl").write_text(source, encoding="utf-8")
    subprocess.run(
        [native_check_binary, "build", "--verify", "program.sl"],
        cwd=tmp_path,
        capture_output=True,
        timeout=600,
        check=True,
    )
    saved = tmp_path / "build" / ".program.proofs.json"
    contents = json.loads(saved.read_text(encoding="utf-8"))
    assert contents["format"] == 1
    assert contents["answers"]

    from src.verification.cache import AnswerCache

    assert AnswerCache(saved, "z3", writes=False)._saved == contents["answers"]


def findings(diagnostics: list[dict[str, object]]) -> list[tuple[object, ...]]:
    return [tuple(item[key] for key in ("code", "line", "column", "message", "note", "help")) for item in diagnostics]


PARITY = {
    "condition_of_a_type_is_reported_at_the_conversion": """type Small = int32 where value + 1 > 0

pure fn f(n: int32) -> int32:
    ensures result > 0
    let s = Small(n)
    return s
""",
    "invariant_is_reported_at_the_literal": """record Box:
    n: int32
    invariant n + 1 > 0

pure fn f(n: int32) -> int32:
    ensures result > 0
    let b = Box { n: n }
    return b.n
""",
    "lemma_names_the_type_of_a_recursive_condition": """record Box:
    n: int32
    invariant good(n)
lemma fn about(box: Box) -> None:
    ensures box.n > 0
    return
lemma fn claim(n: int32) -> None:
    ensures n > 0
    about(Box { n: n })
pure fn good(n: int32) -> bool:
    ensures result == (n > 0)
    claim(n)
    return true
""",
    "definition_of_a_recursive_function": """pure fn total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures 0 <= result <= int64(n) * 1000
    decreases n
    return n == 0 ? 0 : int64(n) + total(n - 1)

pure fn wrong(n: int32) -> int64:
    requires 1 <= n <= 1000
    ensures total(n) == total(n - 1)
    return 0
""",
}


@pytest.mark.skipif(which("z3") is None, reason="needs z3")
@pytest.mark.parametrize("name", PARITY)
def test_native_verification_matches_the_reference(native_check_binary: Path, tmp_path: Path, name: str) -> None:
    native = check(native_check_binary, tmp_path, PARITY[name], "--verify")
    reference = subprocess.run(
        [sys.executable, "-m", "src.main", str(tmp_path / "program.sl"), "--check", "--verify", "--format=json"],
        cwd=Path(__file__).parents[2],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert findings(native) == findings(json.loads(reference.stdout)["diagnostics"])


def inlined_calls(count: int) -> str:
    calls = "".join(f"pure fn f{i}(n: int32) -> int32:\n    return f{i + 1}(n)\n\n" for i in range(count))
    return calls + f"pure fn f{count}(n: int32) -> int32:\n    return n\n"


def deep_calls(count: int, width: int) -> str:
    negated = "not " * width
    calls = "".join(f"pure fn f{i}(n: bool) -> bool:\n    return {negated}f{i + 1}(n)\n\n" for i in range(count))
    last = f"pure fn f{count}(n: bool) -> bool:\n    return n\n\n"
    return calls + last + "pure fn top(n: bool) -> bool:\n    ensures result == n\n    return f0(n)\n"


def chained_conditions(count: int) -> str:
    others = "".join(f"    else if n == {i}:\n        return n\n" for i in range(1, count))
    header = "pure fn f(n: int32) -> int32:\n    ensures result == n\n    if n == 0:\n        return n\n"
    return header + others + "    return n\n"


# Each of them is deeper than one stack of a task holds.
DEEP = {
    "inlined_calls": inlined_calls(400),
    "deep_calls": deep_calls(6, 1500),
    "chained_conditions": chained_conditions(1900),
}


@pytest.mark.skipif(which("z3") is None, reason="needs z3")
@pytest.mark.parametrize("name", DEEP)
def test_native_verification_follows_deep_code(native_check_binary: Path, tmp_path: Path, name: str) -> None:
    assert check(native_check_binary, tmp_path, DEEP[name], "--verify") == []
