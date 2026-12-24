"""A program is the same with its lemmas and without them.

Coverage program: docs/examples/04-expert/32c-lemmas.sl.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser

PROOFS = """\
export lemma fn small(n: int32) -> None:
    requires n >= 0
    ensures n >= 0
    decreases n
    if n > 0:
        small(n - 1)

export pure fn more(n: int32) -> int32:
    requires n >= 0
    ensures result > n
    small(n)
    return n + 1
"""

MAIN = """\
from proofs import small, more
import proofs

lemma fn own(n: int32) -> None:
    ensures n == n
    small(3)

class Box:
    pub n: int32 = 1
    pub fn get(self) -> int32:
        own(self.n)
        return self.n

fn same[T](value: T) -> T:
    small(1)
    return value

fn numbers() -> Iterator[int32]:
    small(1)
    yield 1
    small(2)

async fn later() -> int32:
    small(3)
    return 3

fn nothing() -> None:
    small(2)
    return

fn tried(n: int32) -> Result[int32, string]:
    try:
        small(n)
        print(n)
    finally:
        small(n)
        print('end')
    return Ok(n)

effect Choice:
    fn pick(most: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked = perform Choice.pick(3)
    small(2)
    return picked * 10

fn both() -> int32:
    return handle choose():
        effect Choice.pick(most):
            small(most)
            let first = resume 1
            proofs.small(first)
            let second = resume most
            small(2)
            return first + second

fn main() -> None:
    print(both())
    for i in 0..3:
        invariant i >= 0
        small(i)
        print(more(i))
    if Box().get() > 0:
        proofs.small(2)
        print(same(3))
        print(same('a'))
    else:
        small(2)
        nothing()
"""


def _without_lemmas(source: str) -> str:
    """Leave an empty line for each line of a lemma or of a call of one, so all other lines keep their numbers."""
    kept, inside = [], False
    for line in source.splitlines():
        if line and not line.startswith(" "):
            inside = "lemma fn" in line
        is_call = re.match(r"\s+(proofs\.)?(small|own)\(", line)
        kept.append("" if inside or is_call else line.replace("import small, more", "import more"))
    return "\n".join(kept) + "\n"


def _code(folder: Path, source: str, proofs: str, *, tests: bool) -> str:
    folder.mkdir()
    (folder / "proofs.sl").write_text(proofs)
    path = folder / "main.sl"
    path.write_text(source)
    lines = source.splitlines()
    graph = load_module_graph(path, Parser(Lexer("main.sl", lines).tokenize(), lines).parse(), 1_000_000)
    code = compile_module_graph(graph, analyze_module_graph(graph), test_mode=tests)
    return code.replace(str(folder), "")


@pytest.mark.parametrize("tests", [False, True])
def test_the_code_is_the_same_without_the_lemmas(tmp_path: Path, tests: bool) -> None:
    source = MAIN + "\ntest 'one':\n    small(1)\n    assert more(1) == 2\n" if tests else MAIN
    code = _code(tmp_path / "with", source, PROOFS, tests=tests)
    assert "small" not in code
    assert code == _code(tmp_path / "without", _without_lemmas(source), _without_lemmas(PROOFS), tests=tests)
