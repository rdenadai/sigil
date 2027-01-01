"""A chain of pure functions that call each other twice needs one proof of each function."""

from pathlib import Path
import subprocess


def test_check_of_a_chain_of_calls_finishes(native_check_binary: Path, tmp_path: Path) -> None:
    source = "pure fn f0(x: int32) -> int32:\n    return x\n"
    for index in range(1, 30):
        source += f"pure fn f{index}(x: int32) -> int32:\n    return f{index - 1}(x) ^ f{index - 1}(x + 1)\n"
    (tmp_path / "chain.sl").write_text(source, encoding="utf-8")
    subprocess.run([native_check_binary, "check", "chain.sl"], cwd=tmp_path, check=True, timeout=30)
