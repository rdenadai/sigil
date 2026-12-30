"""A generic override keeps its purity proof across a base conversion."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
@pytest.mark.parametrize("argument", ["Good", "Bad"])
def test_override_is_checked_before_erasing_type_arguments(native_codegen: Path, tmp_path: Path, argument: str) -> None:
    # The bootstrap analyzer checks the type argument on construction but
    # then tries an unknown ?.show at the base call, even for Box[Good].
    source = tmp_path / "main.sl"
    source.write_text(
        f"""protocol Show:
    fn show(self) -> int32
class Good:
    pub fn show(self) -> int32:
        return 1
class Bad:
    pub fn show(self) -> int32:
        print(1)
        return 1
class Base:
    pub pure fn f(self) -> int32:
        return 1
class Box[T: Show](Base):
    pub item: T
    pub fn new(self, item: T):
        self.item = item
    pub override pure fn f(self) -> int32:
        return self.item.show()
fn main() -> None:
    let b: Base = Box({argument}())
    print(b.f())
""",
        encoding="utf-8",
    )
    check = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=True
    )
    diagnostics = json.loads(check.stdout)["diagnostics"]
    if argument == "Good":
        assert diagnostics == []
        run = build_and_run(native_codegen, tmp_path)
        assert (run.returncode, run.stdout, run.stderr) == (0, "1\n", "")
    else:
        assert [(item["code"], item["line"], item["column"]) for item in diagnostics] == [("E0393", 20, 19)]
        assert "Bad.show" in diagnostics[0]["message"]
        build = subprocess.run(
            [native_codegen, "build", "--build-dir", tmp_path / "out", source],
            text=True,
            capture_output=True,
            check=False,
        )
        assert build.returncode != 0
        assert "E0393" in build.stderr
