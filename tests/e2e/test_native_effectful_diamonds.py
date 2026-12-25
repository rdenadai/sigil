"""Classes with several parents, where some of the constructors perform an effect.

Each hierarchy runs a second time without its effects, where the parents are ordinary calls: both do the same steps in
the same order and with the same values.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_program


# Coverage: docs/examples/02-intermediate/15-constructors-and-c3.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `@(...)` performs the effect, which prints the text and gives its length.
DIAMOND = """
class R:
    pub r: string
    fn new(r: string) -> None & {Ask}:
        self.r = `r{r}{@(r)}`

class M(R):
    pub m: string
    fn new(m: string) -> None & {Ask}:
        super(`{m}m`)
        self.m = `m{m}{@(m)}`

class O(R):
    pub o: string
    fn new(o: string) -> None & {Ask}:
        super(`{o}o`)
        self.o = `o{o}{@(o)}`

class B(M, O):
    fn new(n: string) -> None & {Ask}:
        super(m=n, o=`{n}{n}`, r='unused')
        self.r := `{self.r}{@('B')}`
"""
LINE = DIAMOND.replace("class O(R)", "class O").replace("        super(`{o}o`)\n", "")
DEFAULT = DIAMOND.replace("r: string)", "r: string = `d{1}`)")
PROGRAM = """
effect Ask:
    fn ask(text: string) -> int64:
        ...
{classes}
fn told(text: string) -> int64:
    print(text)
    return text.len()

fn build(n: string) -> int64 & {{Ask}}:
    let b = B(n)
    print(`{{b.r}} {{b.m}} {{b.o}}`)
    return b.r.len()

fn main() -> None:
    let found: int64 = handle build('x'):
        effect Ask.ask(text) => resume told(text)
    print(found)
"""


def quiet(source: str, *names: str, declared: bool = True) -> str:
    """Take the effect out of the bodies of these classes, and out of their signatures when not `declared`."""
    for name in names:
        low = name.lower()
        source = source.replace(f"{{@({low})}}", "")
        if not declared:
            source = re.sub(rf"(class {name}\b[^&]*) & {{Ask}}", r"\1", source)
    return source


HIERARCHIES = {
    "all": DIAMOND,
    **{f"quiet-{''.join(names)}": quiet(DIAMOND, *names) for names in ("R", "M", "O", "RM", "RO", "MO", "RMO")},
    **{f"plain-{names}": quiet(DIAMOND, *names, declared=False) for names in ("R", "RM", "RO", "RMO")},
    "line": LINE,
    "line-quiet-parents": quiet(LINE, "R", "M"),
    "first-omits": DEFAULT.replace("super(`{m}m`)", "super()").replace("super(`{o}o`)", "super()"),
    "second-omits": quiet(DEFAULT.replace("super(`{o}o`)", "super()"), "M", "O"),
    # `O` gives `r` and not `d`, so the default runs although `M` gives a `d`.
    "default-performs": DIAMOND.replace("(r: string)", "(r: string, d: int64 = @('d'))")
    .replace("`r{r}{@(r)}`", "`r{r}{d}{@(r)}`")
    .replace("super(`{m}m`)", "super(`{m}m`, 9)"),
    "contract": quiet(DIAMOND, "M", "O").replace(
        "        super(`{o}o`)", "        requires o == 'xx'\n        super(`{o}o`)"
    ),
    "generic": quiet(DIAMOND, "M", "O")
    .replace("class R:", "class R[T]:")
    .replace("(r: string)", "(r: string, many: list[T] = [])")
    .replace("(R)", "(R[int32])"),
    "below": quiet(DIAMOND, "M", "O").replace("class B(M, O)", "class D(M, O)")
    + """
class B(D):
    fn new(n: string) -> None & {Ask}:
        super(`{n}!`)
        self.o := `{self.o}{@('below')}`
""",
}


def without_effects(source: str) -> str:
    source = source.replace("effect Ask:\n    fn ask(text: string) -> int64:\n        ...\n", "")
    source = re.sub(r"handle (.*):\n.*\n", r"\1\n", source)
    return source.replace(" & {Ask}", "").replace("@", "told")


@pytest.mark.parametrize("name", HIERARCHIES)
def test_the_parents_run_as_without_effects(tmp_path: Path, name: str) -> None:
    source = PROGRAM.format(classes=HIERARCHIES[name])
    (tmp_path / "plain").mkdir()
    wanted = run_program(tmp_path / "plain", without_effects(source), capture_native_output=True)
    assert wanted.returncode == 0, wanted.stderr
    built, checked = binaries(tmp_path, source.replace("@", "perform Ask.ask"))
    found = subprocess.run([built], capture_output=True, text=True, timeout=30, check=False)
    assert (found.returncode, found.stdout) == (0, wanted.stdout), found.stderr
    assert run_asan_binary(checked).stdout == wanted.stdout


@pytest.mark.parametrize("name", ["all", "quiet-R", "quiet-RO", "quiet-RMO"])
def test_a_handler_that_leaves_drops_the_object(tmp_path: Path, name: str) -> None:
    """The first effect is in another constructor each time."""
    source = PROGRAM.format(classes=HIERARCHIES[name]).replace("@", "perform Ask.ask")
    _, checked = binaries(tmp_path, source.replace("=> resume told(text)", "=> abort -1"))
    assert run_asan_binary(checked).stdout == "-1\n"
