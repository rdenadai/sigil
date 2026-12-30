"""A name that an `unsafe:` block declares stays visible after it."""

from pathlib import Path
import subprocess


def test_lint_sees_uses_after_an_unsafe_block(native_check_binary: Path, tmp_path: Path) -> None:
    source = "fn main() -> None:\n    unsafe:\n        let value = 1\n    print(value)\n"
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    done = subprocess.run(
        [native_check_binary, "lint", "main.sl"], cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
