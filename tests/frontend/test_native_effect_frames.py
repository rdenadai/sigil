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
    "earlier operands": (
        """
fn add(a: int32, b: int32) -> int32:
    return a + b

fn show(a: string, b: int32, c: list[string]) -> int32:
    print(a)
    print(c)
    return b

fn ask(label: string) -> int32 & {Choice}:
    return perform Choice.pick(label)

fn build(n: int32) -> int32 & {Choice}:
    let t: string = `t {n}`
    let v: int32 = add(n * 2, perform Choice.pick(t))
    let w: int32 = show(`n {n}`, add(ask('r'), perform Choice.pick('q')), [t, t])
    return v + w
""",
        None,
    ),
    "short circuit and text": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let names: list[string] = [`a{n}`, `b{perform Choice.pick('l')}`]
    if len(names) > 0 and perform Choice.pick('if') * 1000 != n:
        print(`{n} {perform Choice.pick('text')}`)
    print(names)
    return n
""",
        None,
    ),
    "method arguments and lambda": (
        """
class Box:
    total: int32 = 5
    items: list[string] = []

    fn mix(self, a: int32, b: string) -> int32:
        self.items.append(b)
        return self.total + a

fn build(n: int32) -> int32 & {Choice}:
    let box = Box()
    let v: int32 = box.mix(perform Choice.pick('a'), 'z')
    let twice: Callable[int32, int32] = lambda x => x * 2 + v
    let w: int32 = box.mix(n + 1, `{twice(perform Choice.pick('b'))}`)
    print(box.items)
    return v + w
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


@pytest.mark.e2e
@pytest.mark.parametrize("limit", [0, 1, 3])
def test_native_frames_release_held_operands(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    source = (
        PICK
        + f"""
fn join(a: string, b: list[string], c: int32) -> int32:
    print(a)
    print(b)
    return c

fn build(n: int32) -> int32 & {{Choice}}:
    let found: int32 = join(`first {{n}}`, [`second {{n}}`], perform Choice.pick('a') + perform Choice.pick('b'))
    return join(`third {{n}}`, ['x'], perform Choice.pick('c')) + found

fn main() -> None:
    let used: int32 = 0
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            used := used + 1
            if used > {limit}:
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
