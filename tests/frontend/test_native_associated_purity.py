"""A purity obligation on an associated type keeps its receiver's identity."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
@pytest.mark.parametrize("receiver", ["left", "right"])
@pytest.mark.parametrize("forward", [False, True])
def test_associated_text_does_not_mix_parameters(
    native_codegen: Path, tmp_path: Path, receiver: str, forward: bool
) -> None:
    # Both parameters have an Item. The bootstrap analyzer conflates the
    # two slots and rejects even the pure integer specialization as '?'.
    # Forwarding keeps the obligation open until the concrete argument
    # arrives. Report it at that call, not in the generic wrapper.
    wrapper = "pure fn via[U: Source](u: U) -> string:\n    return show(Num(), u)\n" if forward else ""
    call = "via(Src())" if forward else "show(Num(), Src())"
    source = tmp_path / "main.sl"
    source.write_text(
        f"""let seen: list[int64] = []
class Loud:
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'effect'
class Src:
    pub fn first(self) -> Loud:
        return Loud()
class Num:
    pub fn first(self) -> int32:
        return 1
protocol Source:
    type Item
    fn first(self) -> Item
pure fn show[A: Source, B: Source](left: A, right: B) -> string:
    return `{{{receiver}.first()}}`
{wrapper}fn main() -> None:
    print({call})
""",
        encoding="utf-8",
    )
    check = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=True
    )
    diagnostics = json.loads(check.stdout)["diagnostics"]
    if receiver == "left":
        assert diagnostics == []
        run = build_and_run(native_codegen, tmp_path)
        assert (run.returncode, run.stdout, run.stderr) == (0, "1\n", "")
    else:
        assert [item["code"] for item in diagnostics] == ["E0393"]
        assert diagnostics[0]["line"] == (20 if forward else 18)
        assert "Loud.to_string" in diagnostics[0]["message"]
        build = subprocess.run(
            [native_codegen, "build", "--build-dir", tmp_path / "out", source],
            text=True,
            capture_output=True,
            check=False,
        )
        assert build.returncode != 0
        assert "E0393" in build.stderr
