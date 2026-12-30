"""Check the general multi-shot lowering, which keeps the locals of a computation in a heap frame."""

from pathlib import Path
import subprocess
import sys

import pytest

from tests.e2e.native_harness import ROOT, run_with_asan

PICK = """effect Choice:
    fn pick(label: string) -> int32:
        ...
"""

TWICE = """
fn main() -> None:
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            let a: int32 = resume 1
            let b: int32 = resume 2
            print(label)
            return a * 100 + b
    print(found)
"""

CASES = {
    "guard": (
        """
fn build(n: int32) -> int32 & {Choice}:
    if n == 0:
        return 0
    let name: string = `n {n}`
    let v: int32 = perform Choice.pick(name)
    print(name)
    return v + n
""",
        "n 3\nn 3\nn 3\n405\n",
    ),
    "branch and ternary": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let kept: list[string] = ['x']
    let t: int32 = 0
    if n > 0:
        let v: int32 = perform Choice.pick(`if {n}`)
        kept.append(`{v}`)
    t := n > 0 ? perform Choice.pick(`ternary {n}`) : 0
    print(kept)
    return t + n
""",
        None,
    ),
    "for loop": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let seen: list[string] = []
    let total: int32 = 0
    for name in ['a', 'b']:
        let v: int32 = perform Choice.pick(`{name}{n}`)
        seen.append(name)
        total := total + v
    for i in 0..n:
        if i == 2:
            break
        total := total + i
    print(seen)
    return total
""",
        None,
    ),
    "method and finally": (
        """
class Acc:
    total: int32 = 0

    fn step(self, label: string) -> int32 & {Choice}:
        self.total := self.total + perform Choice.pick(label)
        return self.total

fn build(n: int32) -> int32 & {Choice}:
    let acc = Acc()
    let text: string = `acc {n}`
    try:
        let _ = acc.step(text)
        let last: int32 = acc.step(text)
        return last
    finally:
        print(`closed {text}`)
""",
        None,
    ),
}


def reference_output(tmp_path: Path, source: str) -> str:
    """Run a program with the reference compiler."""
    program = tmp_path / "reference.sl"
    program.write_text(source)
    command = [sys.executable, "-m", "src.main", str(program), "--run", "--build-dir", str(tmp_path / "reference")]
    finished = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True, timeout=120)
    return finished.stdout


@pytest.mark.e2e
@pytest.mark.parametrize("name", CASES)
def test_native_frames_resume_twice_like_the_reference(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    body, expected = CASES[name]
    source = PICK + body + TWICE
    expected = expected or reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


@pytest.mark.e2e
@pytest.mark.parametrize("limit", [0, 1, 2])
def test_native_frames_release_discarded_and_resumed_states(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    source = (
        PICK
        + f"""
fn inner(name: string) -> int32 & {{Choice}}:
    let held: list[string] = [name]
    try:
        let v: int32 = perform Choice.pick(`inner {{name}}`)
        held.append(`{{v}}`)
        return v + 1
    finally:
        print(`inner closed {{held}}`)

fn build(n: int32) -> int32 & {{Choice}}:
    let label: string = `outer {{n}}`
    try:
        let first: int32 = inner(label)
        let second: int32 = inner(label)
        return first * 10 + second
    finally:
        print(`outer closed {{label}}`)

fn main() -> None:
    let limit: int32 = {limit}
    let used: int32 = 0
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            used := used + 1
            if used > limit:
                return 7
            let a: int32 = resume 1
            let b: int32 = resume 2
            return a + b
    print(found)
"""
    )
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


def test_native_frames_reject_an_indirect_effectful_call(native_codegen: Path, tmp_path: Path) -> None:
    program = tmp_path / "indirect.sl"
    program.write_text(
        PICK
        + """
fn ask() -> int32 & {Choice}:
    return perform Choice.pick('ask')

fn build(n: int32) -> int32 & {Choice}:
    let chosen = ask
    if n == 0:
        return 0
    return chosen()
"""
        + TWICE
    )
    command = [str(native_codegen), "build", "--build-dir", str(tmp_path / "build"), str(program)]
    finished = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=120)
    assert finished.returncode != 0
    assert "Native codegen has no lowering" in finished.stdout + finished.stderr
