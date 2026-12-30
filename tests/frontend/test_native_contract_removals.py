"""Native proof removal must preserve traps, including on loop exit and erased argument failure."""

from pathlib import Path
from shutil import which
import subprocess

import pytest


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("body", "failure"),
    [
        ("positive(n)\n    assert n > 0", "n > 0"),
        ("positive(10 // n)\n    assert n != 0", "n != 0"),
        ("false_claim(n)\n    assert n > 0", "n > 0"),
        ("ensures result > 0\n    if n > 0:\n        return 1", "ensures result > 0"),
        ("let i = 0\n    loop i < 3:\n        invariant i <= 3\n        i += 2", "invariant i <= 3"),
    ],
)
def test_partial_proofs_preserve_failing_checks(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, body: str, failure: str
) -> None:
    solver = which("z3")
    if solver is None:
        pytest.skip("requires z3")
    compiler, environment = standalone_linker
    (Path(environment["PATH"]) / "z3").symlink_to(solver)
    source = tmp_path / "proofs.sl"
    source.write_text(
        f"""lemma fn positive(x: int32) -> None:
    requires x > 0
    ensures x > 0
    return

lemma fn false_claim(x: int32) -> None:
    ensures x > 0
    return

pure fn checked(n: int32) -> int32:
    {body}
    return n

fn main() -> None:
    print(checked(0))
""",
        encoding="utf-8",
    )
    built = subprocess.run(
        [compiler, "build", "--verify=remove", f"--build-dir={tmp_path}", source.name],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    if "loop" not in body:
        assert "E0427" not in built.stderr + built.stdout
    result = subprocess.run([tmp_path / "proofs"], capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode != 0
    assert failure in result.stderr
