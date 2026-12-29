"""The `requires` of constructors that perform an effect and are parents.

Each hierarchy runs a second time without its effects, where the parents are ordinary calls: both do the same.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, compile_program, run_asan_binary


# Coverage: docs/examples/04-expert/30-contracts.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `@` performs the effect, which gives 5.
ROOT = """
class A:
    pub n: int64
    fn new(n: int64) -> None & {Ask}:
        requires n > 0
        requires n < 50, 'too large'
        self.n = @ + n
"""
PLAIN = ROOT.replace(" & {Ask}", "").replace("@ + ", "")
MIDDLE = """
class M(A):
    fn new(n: int64) -> None & {Ask}:
        requires n != 12
        super(n - 10)
        self.n := self.n + @
"""
OTHER = """
class O:
    pub o: int64
    fn new(o: int64) -> None & {Ask}:
        requires o < 50
        self.o = o + @
"""


def last(bases: str, *body: str) -> str:
    lines = "".join(f"        {line}\n" for line in body)
    return f"\nclass B({bases}):\n    fn new(n: int64) -> None & {{Ask}}:\n{lines}"


HIERARCHIES = {
    "parent": ROOT + last("A", "super(n)"),
    "own": ROOT + last("A", "requires n < 40", "super(n + @)"),
    "plain": PLAIN + last("A", "requires n < 40", "super(n)", "self.n := self.n + @"),
    "plain-argument": PLAIN + last("A", "super(n + @)"),
    "chain": ROOT + MIDDLE + last("M", "super(n + @)"),
    "chain-of-a-plain-one": PLAIN + MIDDLE + last("M", "super(n)"),
    "middle-without": ROOT + MIDDLE.replace("        requires n != 12\n", "") + last("M", "super(n)"),
    "two": ROOT + OTHER + last("A, O", "super(n=n, o=n + @)"),
    "two-plain-first": PLAIN + OTHER + last("A, O", "super(n=n, o=n)"),
    "generic": """
class A[T]:
    pub n: int64
    pub text: string
    fn new(first: T, n: int64, text: string = 'ab') -> None & {Ask}:
        requires n > 0
        requires text.len() + n < 50, 'too long'
        self.text = text
        self.n = @ + n
"""
    + last("A[string]", "super('x', n, text=`b{n}`)"),
    "no-super": """
class A:
    pub n: int64 = 0
    fn new(k: int64 = 1) -> None & {Ask}:
        requires k == 0
        self.n := @ + k
"""
    + last("A", "requires n > 0", "self.n := self.n + @"),
    "no-super-and-no-own": """
class A:
    pub n: int64 = 0
    fn new(k: int64 = 1) -> None & {Ask}:
        requires k == 0
        self.n := @ + k
"""
    + last("A", "self.n := self.n + @"),
}
PROGRAM = """
effect Ask:
    fn ask() -> int64:
        ...
{classes}
fn build(n: int64) -> int64 & {{Ask}}:
    return B(n).n

fn main() -> None:
    let n = int64(input())
    let found: int64 = handle build(n):
        effect Ask.ask() => resume 5
    print(found)
"""


def without_effects(source: str) -> str:
    """Leave every line and column in its place."""
    source = source.replace("effect Ask:\n    fn ask() -> int64:\n        ...\n", "\n\n\n")
    source = re.sub(r"handle (.*):\n.*resume 5\n", r"\1\n\n", source)
    return source.replace(" & {Ask}", "").replace("@", "int64(5)")


@pytest.mark.parametrize("name", HIERARCHIES)
def test_the_parents_check_their_contracts(tmp_path: Path, name: str) -> None:
    source = PROGRAM.format(classes=HIERARCHIES[name])
    plain = tmp_path / "plain" / "program.sl"
    plain.parent.mkdir()
    plain.write_text(without_effects(source))
    assert (compiled := compile_program(plain, tmp_path / "plain/build")).returncode == 0, compiled.stderr
    built, checked = binaries(tmp_path, source.replace("@", "perform Ask.ask()"))
    outcomes = set()
    for value in ("3", "-9", "12", "17", "45", "60"):
        wanted, found = (
            subprocess.run([path], input=value, capture_output=True, text=True, timeout=30, check=False)
            for path in (tmp_path / "plain/build/program", built)
        )
        assert (found.returncode, found.stdout) == (wanted.returncode, wanted.stdout), value
        # The columns after an effect differ, and no `super` stands there.
        assert found.stderr == wanted.stderr, value
        assert run_asan_binary(checked, input_data=value).stdout == wanted.stdout
        outcomes.add(wanted.returncode)
    assert -6 in outcomes  # Some contract was broken.


def test_a_handler_that_leaves_drops_the_object(tmp_path: Path) -> None:
    source = PROGRAM.format(classes=HIERARCHIES["generic"]).replace("@", "perform Ask.ask()")
    _, checked = binaries(tmp_path, source.replace("=> resume 5", "=> abort -1"))
    assert run_asan_binary(checked, input_data="3").stdout == "-1\n"


def test_a_guarded_effect_in_a_parent_constructor(tmp_path: Path) -> None:
    source = PROGRAM.format(
        classes=ROOT
        + OTHER.replace(
            "        self.o = o + @\n",
            "        self.o = o\n        match o:\n            n if n > 3 => self.o := n + @\n"
            "            _ => self.o := 2\n",
        )
        + last("A, O", "super(n=n, o=n)")
    )
    # The Python bootstrap cannot lower this guard in a parent constructor.
    # The standalone compiler supports it, so verify both fields and contract
    # diagnostics against the equivalent program with an ordinary value.
    if not os.environ.get("SIGIL_STANDALONE_E2E"):
        program = tmp_path / "program.sl"
        program.write_text(source.replace("@", "perform Ask.ask()"))
        result = compile_program(program, tmp_path / "build")
        assert result.returncode == 1
        assert (
            "The constructor of 'O' at program.sl:15:5, or one that it runs, performs an effect in a form that is not"
            " supported yet"
        ) in result.stderr
        return

    for field in ("n", "o"):
        selected = source.replace("B(n).n", f"B(n).{field}")
        binaries_by_mode = {}
        for mode, text in (
            ("plain", without_effects(selected)),
            ("effect", selected.replace("@", "perform Ask.ask()")),
        ):
            program = tmp_path / field / mode / "program.sl"
            program.parent.mkdir(parents=True)
            program.write_text(text)
            compiled = compile_program(program, program.parent / "build")
            assert compiled.returncode == 0, compiled.stderr
            binaries_by_mode[mode] = program.parent / "build/program"
        for n in (3, -9, 12, 17, 45, 60):
            plain, found = (
                subprocess.run(
                    [binaries_by_mode[mode]], input=str(n), capture_output=True, text=True, timeout=30, check=False
                )
                for mode in ("plain", "effect")
            )
            assert (found.returncode, found.stdout, found.stderr) == (plain.returncode, plain.stdout, plain.stderr)
            if 0 < n < 50:
                expected = 2 if field == "o" and n <= 3 else n + 5
                assert (found.returncode, found.stdout, found.stderr) == (0, f"{expected}\n", "")
            else:
                assert found.returncode == -6
                assert "contract violated: requires" in found.stderr
