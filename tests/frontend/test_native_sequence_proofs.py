"""The outer length of a fresh list is independent of its rows and invalid after an escape."""

from pathlib import Path
from shutil import which
import subprocess

import pytest


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("mutation", "receiver"),
    [
        ("let alias = rows\n    let _ = alias.remove(1)", "rows"),
        ("shrink(rows)", "rows"),
        ("let alias = rows\n    if trigger:\n        shrink(alias)", "rows"),
        ("rows := [[8]]", "rows"),
        ("let obj = Holder()", "obj.rows"),
    ],
    ids=["alias", "call", "conditional-escape", "rebind", "field"],
)
def test_native_sequence_proof_loses_length_on_mutation(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, mutation: str, receiver: str
) -> None:
    solver = which("z3")
    if solver is None:
        pytest.skip("requires z3")
    compiler, environment = standalone_linker
    (Path(environment["PATH"]) / "z3").symlink_to(solver)
    source = tmp_path / "rows.sl"
    source.write_text(
        f"""class Holder:
    pub rows: list[list[int32]] = [[0]]

fn shrink(rows: list[list[int32]]) -> None:
    let _ = rows.remove(1)

fn replace(rows: list[list[int32]]) -> None:
    rows.set(0, rows.get(1))

pure fn pair(value: int32) -> list[int32]:
    return [value, 1]

fn run(trigger: bool) -> None:
    let rows = [[1], [2]]
    let saved = rows.get(0)
    replace(rows)
    print(saved.get(0))
    print(pair(7).get(0))
    print(rows.get(0).get(0))
    {mutation}
    print({receiver}.get(1).get(0))

fn main() -> None:
    run(true)
""",
        encoding="utf-8",
    )
    outputs = []
    for flags in ([], ["--verify=remove"]):
        build = subprocess.run(
            [compiler, "build", *flags, f"--build-dir={tmp_path}", source.name],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert build.returncode == 0, build.stderr
        if flags:
            # The reference proves no read of these functions, which are not pure.
            assert "removed 0 check(s)" in build.stdout + build.stderr
        run = subprocess.run([tmp_path / "rows"], capture_output=True, text=True, timeout=10, check=False)
        assert run.returncode != 0
        assert run.stdout == "1\n7\n2\n"
        assert "list.get" in run.stderr
        outputs.append((run.returncode, run.stdout, run.stderr))
    assert outputs[0] == outputs[1]
