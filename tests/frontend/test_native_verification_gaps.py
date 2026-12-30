"""Programs that the native analyzer and verifier once refused or judged in another way than the reference."""

import json
from pathlib import Path
from shutil import which
import subprocess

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
