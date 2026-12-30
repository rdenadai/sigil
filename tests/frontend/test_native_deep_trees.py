from __future__ import annotations

import resource
import subprocess
from pathlib import Path


def _default_stack() -> None:
    # Only the soft limit: the compiler raises it, and could not pass a lower hard limit.
    _, maximum = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (8 << 20, maximum))


def test_native_builds_a_tree_near_the_depth_limit(native_codegen: Path, tmp_path: Path) -> None:
    expression = "- " * 1990 + "v"
    (tmp_path / "main.sl").write_text(f"fn main() -> None:\n    let v: int64 = 1\n    print({expression})\n")

    result = subprocess.run(
        [native_codegen, "run", "main.sl"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
        preexec_fn=_default_stack,
    )

    assert (result.returncode, result.stdout) == (0, "1\n"), result.stderr
