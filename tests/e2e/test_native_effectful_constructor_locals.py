"""The locals of constructors that a subclass joins into one sequence of steps, where some perform an effect.

Each program runs a second time without its effects, where every constructor has a scope of its own: both do the same.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_program
from tests.e2e.test_native_effectful_diamonds import without_effects


# Coverage: docs/examples/02-intermediate/15-constructors-and-c3.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `@(...)` performs the effect, which prints the text and gives its length. The class `B` has a parameter `n` and a
# local `k`, which are also the names of the locals of its parents.
PROGRAM = """
effect Ask:
    fn ask(text: string) -> int64:
        ...

class M:
    pub m: int64
    fn new(m: int64) -> None & {Ask}:
<M>

class O:
    pub o: int64
    fn new(o: int64) -> None & {Ask}:
<O>

class B(M, O):
    fn new(n: int64) -> None & {Ask}:
        super(m=n, o=n + 1)
        let k = @(`B{n}`)
        self.m := self.m + k + n

fn told(text: string) -> int64:
    print(text)
    return text.len()

fn build(n: int64) -> int64 & {Ask}:
    let b = B(n)
    print(`{b.m} {b.o}`)
    return b.m

fn main() -> None:
    let found: int64 = handle build(123):
        effect Ask.ask(text) => resume told(text)
    print(found)
"""
# `p` is the parameter and the field of the parent.
BODIES = {
    "local": "let n = @(`{p}`)\nself.p = n + p",
    "constant": "const n: int64 = @(`{p}`)\nself.p = n + p",
    "pure": "let n = p * 2\nself.p = n + @('x')",
    "same-as-local": "let k = @(`{p}`)\nself.p = k + p",
    "assigned-again": "let n = @(`{p}`)\nn := n + 1\nn += 2\nself.p = n + p",
    "text": "let n = `x{p}`\nself.p = @(n)\nprint(n)",
    "block": "self.p = 1\nif p > 1:\n    let n = @(`{p}`)\n    self.p := n + p",
    "hidden": "let n = @('x')\nif p > 1:\n    let n = `y{p}`\n    print(n)\nself.p = n",
    "loop": "self.p = 1\nfor n in range(3):\n    self.p := self.p + @(`{n}`)",
    "tuple": "let (n, k) = (@(`{p}`), p)\nself.p = n * k",
    "match": "self.p = 0\nmatch @('x'):\n    n if n < 3 => self.p := n + p\n    _ => print('no')",
    "lambda": "let n = @('x')\nlet f = lambda k: int64 -> int64 => k * n + p\nself.p = f(p)",
    "function": "let n = @('x')\nfn f(p: int64, k: int64) -> int64:\n    return p * n + k\nself.p = f(2, p)",
}


def program(name: str) -> str:
    source = PROGRAM
    for field in ("m", "o"):
        lines = re.sub(r"\bp\b", field, BODIES[name]).splitlines()
        source = source.replace(f"<{field.upper()}>", "\n".join(f"        {line}" for line in lines))
    return source


@pytest.mark.parametrize("name", BODIES)
def test_each_constructor_has_locals_of_its_own(tmp_path: Path, name: str) -> None:
    source = program(name)
    (tmp_path / "plain").mkdir()
    wanted = run_program(tmp_path / "plain", without_effects(source), capture_native_output=True)
    assert wanted.returncode == 0, wanted.stderr
    built, checked = binaries(tmp_path, source.replace("@", "perform Ask.ask"))
    found = subprocess.run([built], capture_output=True, text=True, timeout=30, check=False)
    assert (found.returncode, found.stdout) == (0, wanted.stdout), found.stderr
    assert run_asan_binary(checked).stdout == wanted.stdout
