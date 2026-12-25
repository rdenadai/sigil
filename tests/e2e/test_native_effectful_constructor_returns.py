"""A constructor that performs an effect and returns before its end: the constructors after it still run.

Each class runs a second time without its effects, where `return` leaves an ordinary call.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_program
from tests.e2e.test_native_effectful_diamonds import without_effects


# Coverage: docs/examples/02-intermediate/15-constructors-and-c3.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `@(...)` performs the effect, which prints the text and gives its length.
PROGRAM = """
effect Ask:
    fn ask(text: string) -> int64:
        ...
{classes}
fn told(text: string) -> int64:
    print(text)
    return text.len()

fn build(n: string, v: Union[int64, string]) -> int64 & {{Ask}}:
    let b = B(n, v)
    print(`{{b.log}}`)
    return b.log.len()

fn main() -> None:
    let values: list[Union[int64, string]] = ['s', 0, 1, 2]
    for n in ['a', 'bb', 'ccc']:
        for v in values:
            let found: int64 = handle build(n, v):
                effect Ask.ask(text) => resume told(text)
            print(found)
"""
OWN = """
class B:
    pub log: string = ''
    fn new(n: string, v: Union[int64, string]) -> None & {Ask}:
        self.log := `n{n}{@(n)}`
        if v is string:
            print('text')
            return
        else if v == 1:
            let extra = `{n}{v}`
            self.log := `{self.log} {@(extra)}`
            if n == 'bb':
                return
        self.log := `{self.log} {v + 1} {@('end')}`
        if n == 'a':
            return
        self.log := `{self.log} last`
"""
LOOPS = """
class B:
    pub log: string = ''
    fn new(n: string, v: Union[int64, string]) -> None & {Ask}:
        for i in 0..3:
            let held = `{n}{i}`
            loop:
                if @(held) > 3 and i == 1:
                    self.log := `{self.log} out {held}`
                    return
                break
            for word in [n, held]:
                if v is int64 and v == 2:
                    return
                self.log := `{self.log} {word}`
        self.log := `{self.log} {@('all')}`
"""
CLEANUP = """
class B:
    pub log: string = ''
    fn new(n: string, v: Union[int64, string]) -> None & {Ask}:
        let held = `h{n}`
        try:
            if v is string:
                return
            self.log := `{held} {@(held)}`
            if v == 0:
                return
            self.log := `{self.log} body`
        finally:
            self.log := `{self.log} finally`
        if @('after') == 5 and n == 'bb':
            return
        self.log := `{self.log} end`
"""
PARENTS = """
class R:
    pub log: string = ''
    fn new(n: string) -> None & {Ask}:
        self.log := `r{n}`
        if n == 'a':
            return
        self.log := `{self.log} {@('R')}`

class M(R):
    fn new(m: string) -> None & {Ask}:
        super(`{m}m`)
        if @('M') == 1 and m == 'bb':
            return
        self.log := `{self.log} m`

class O(R):
    fn new(o: Union[int64, string]) -> None & {Ask}:
        super(o is string ? 'a' : 'o')
        if o is string:
            return
        self.log := `{self.log} o{o + 1} {@('O')}`

class B(M, O):
    fn new(n: string, v: Union[int64, string]) -> None & {Ask}:
        super(m=n, o=v, n=n)
        self.log := `{self.log} {@('B')}`
        if n == 'a':
            return
        self.log := `{self.log} b`
"""
# `return self` is the same, and a function in the body returns its own value.
WRITTEN = """
class A:
    pub log: string = ''
    fn new(n: string) -> Self & {Ask}:
        fn twice(x: int64) -> int64:
            if x > 1:
                return x * 2
            return x
        self.log := `a{n}{@(n)} {twice(n.len())}`
        if n == 'bb':
            return self
        self.log := `{self.log} end`
        return self

class B(A):
    fn new(n: string, v: Union[int64, string]) -> Self & {Ask}:
        super(n)
        if n == 'ccc' and v is string:
            return self
        else if n == 'a':
            return
        self.log := `{self.log} {@('B')}`
        return self
"""
QUIET = PARENTS.replace(" {@('O')}", "").replace(" {@('R')}", "").replace(" {@('B')}", "")
CLASSES = {"own": OWN, "loops": LOOPS, "cleanup": CLEANUP, "parents": PARENTS, "written": WRITTEN, "one-effect": QUIET}


@pytest.mark.parametrize("name", CLASSES)
def test_a_return_ends_one_constructor(tmp_path: Path, name: str) -> None:
    source = PROGRAM.format(classes=CLASSES[name])
    (tmp_path / "plain").mkdir()
    wanted = run_program(tmp_path / "plain", without_effects(source), capture_native_output=True)
    assert wanted.returncode == 0, wanted.stderr
    built, checked = binaries(tmp_path, source.replace("@", "perform Ask.ask"))
    found = subprocess.run([built], capture_output=True, text=True, timeout=30, check=False)
    assert (found.returncode, found.stdout) == (0, wanted.stdout), found.stderr
    assert run_asan_binary(checked).stdout == wanted.stdout


def test_a_return_runs_nothing_more_of_its_constructor(tmp_path: Path) -> None:
    source = PROGRAM.format(classes=PARENTS).replace("@", "perform Ask.ask")
    _, checked = binaries(
        tmp_path, source.replace("['a', 'bb', 'ccc']", "['a', 'bb']").replace("['s', 0, 1, 2]", "['s', 1]")
    )
    # `R` returns when it gets an `a`, and `O` for a text. `M` returns for `bb`, and `B` for `a`.
    assert run_asan_binary(checked).stdout.split("\n") == [
        *("M", "B", "ra m 1", "6"),
        *("R", "O", "M", "B", "ro 1 o2 1 m 1", "13"),
        *("M", "B", "ra 1 b", "6"),
        *("R", "O", "M", "B", "ro 1 o2 1 1 b", "13"),
        "",
    ]


def test_each_resume_returns_on_its_own(tmp_path: Path) -> None:
    source = """effect Pick:
    fn pick() -> bool:
        ...

class B:
    pub log: string = ''
    fn new(n: string) -> None & {Pick}:
        self.log := `n{n}`
        if perform Pick.pick():
            return
        self.log := `{self.log} end`

fn build() -> string & {Pick}:
    let b = B('x')
    return b.log

fn main() -> None:
    let found: string = handle build():
        effect Pick.pick():
            let first: string = resume true
            let second: string = resume false
            abort `{first}, {second}`
    print(found)
"""
    _, checked = binaries(tmp_path, source)
    assert run_asan_binary(checked).stdout == "nx, nx end\n"
