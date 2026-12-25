"""`sigil test` fails a test that leaves objects that nothing can reach.

Coverage program: docs/examples/02-intermediate/11e-weak-references.sl.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, compile_program, require_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """from std.language.testing import allow_cycles
from std.language.weak import Weak

class Node:
    pub name: string
    pub next: Option[Node] = None
    pub items: list[Node] = []

    fn new(name: string):
        self.name = name

class Tail:
    pub above: Weak[Node] = Weak[Node]()

    pub fn text(self) -> string:
        return 'tail'

class Owner(Node):
    pub tail: Tail = Tail()

let kept = Node('kept')
let kept_numbers: list[Iterator[int32]] = []

fn pair() -> Node:
    let a = Node('a')
    let b = Node('b')
    a.next := b
    b.next := a
    return a

test 'a chain is freed':
    let a = Node('a')
    a.next := Node('b')
    a.items.append(Node('c'))

test 'a cycle and what it holds':
    let a = pair()
    let owner = Owner('owner')
    a.items.append(owner)
    print('done')

test 'allowed':
    allow_cycles()
    let _ = pair()

test 'a module variable reaches it':
    kept.items.append(pair())
    let shared = kept.items
    let other = Node('other')
    other.items := shared

test 'beside one that is in use':
    kept.next := pair()
    let a = Node('a')
    a.items.append(a)

test 'one case leaves them'(size: int32):
    let a = Node('a')
    if size > 5:
        a.next := a

test 'its own failure':
    let a = pair()
    assert_eq(a.name, 'b')

fn numbers(node: Node) -> Iterator[int32]:
    try:
        yield 1
        print(node.name)
        yield 2
    finally:
        print('closed')

fn take(source: Iterator[int32]) -> Result[None, Error]:
    for number in source:
        print(number)
        break
    return Ok(None)

test 'a paused generator holds it':
    let source = numbers(pair())
    let _ = take(source)
    kept_numbers.append(source)

test 'a Weak to one that is left':
    let a = Node('a')
    a.next := a
    let weak = Weak(a)
    print(weak.get() is None)

async fn name_of(node: Node) -> string:
    return node.name

test 'left by a Task':
    let task = spawn(name_of(pair()))
    print(await task)

class Reader:
    pub source: Option[Iterator[int32]] = None
    pub same: Option[Reader] = None

test 'one of them holds a paused generator':
    let source = numbers(pair())
    let _ = take(source)
    let reader = Reader()
    reader.source := source
    reader.same := reader
"""
HELP = (
    "help: objects that refer to each other are never freed; "
    "use `Weak` of std.language.weak for one direction, or call `allow_cycles()` of std.language.testing\n"
)
# The objects that each test leaves, or None when it passes. The Weak of a Tail keeps nothing alive, so it is not here.
LEFT = {
    0: None,
    1: "4 objects are left that nothing can reach: 2 Node, 1 Owner, 1 Tail\n",
    2: None,
    3: None,
    4: "1 object is left that nothing can reach: 1 Node\n",
    7: None,
    8: "1 object is left that nothing can reach: 1 Node\n",
    9: "2 objects are left that nothing can reach: 2 Node\n",
    # The search does not run the rest of the generator, so it does not see what that would release.
    10: "1 object is left that nothing can reach: 1 Reader\n",
}


def test_a_test_fails_when_it_leaves_objects_that_nothing_can_reach(tmp_path: Path) -> None:
    program = tmp_path / "left_test.sl"
    program.write_text(PROGRAM)
    result = compile_program(program, tmp_path / "build", "--test", "--seed", "1")
    lines = result.stdout.splitlines()
    assert [line.rsplit(" ", 1)[1] for line in lines if line.startswith("test ")] == [
        "FAILED" if index in (5, 6) or LEFT.get(index) else "ok" for index in range(11)
    ], result.stdout + result.stderr
    assert "counterexample: size = 6\n" in result.stdout
    own = result.stdout.split("---- its own failure", 1)[1].split("\n----", 1)[0]
    assert "assertion failed" in own and "left that nothing" not in own

    require_asan()
    binary = asan_binary(tmp_path, tmp_path / "build" / "left_test.test.ll")
    # The search runs in a process that writes nothing else than its report, so a log keeps its errors.
    log = tmp_path / "asan-log"
    environment = {**os.environ, "ASAN_OPTIONS": f"detect_leaks=0:log_path={log}"}
    for index, left in LEFT.items():
        ended = subprocess.run([binary, str(index)], capture_output=True, text=True, timeout=60, env=environment)
        assert (ended.returncode, ended.stderr) == ((1, left + HELP) if left else (0, "")), index
        assert "closed" not in ended.stdout
    assert list(tmp_path.glob("asan-log*")) == []


def test_a_program_without_tests_does_not_know_its_objects(tmp_path: Path) -> None:
    program = tmp_path / "plain.sl"
    program.write_text(PROGRAM + "\nfn main():\n    allow_cycles()\n    print(pair().name)\n")
    result = compile_program(program, tmp_path / "build", "--run")
    assert (result.returncode, result.stdout) == (0, "a\n"), result.stderr
    assert "sigil_test_object" not in (tmp_path / "build" / "plain.ll").read_text()


def test_a_case_does_not_find_what_an_allowed_one_left(tmp_path: Path) -> None:
    program = tmp_path / "cases_test.sl"
    program.write_text("""from std.language.testing import allow_cycles

class Node:
    pub next: Option[Node] = None

test 'some allow it'(size: int32):
    let a = Node()
    if size > 5:
        allow_cycles()
        a.next := a

test 'one does not'(size: int32):
    let a = Node()
    a.next := a
    if size > 5:
        allow_cycles()
""")
    result = compile_program(program, tmp_path / "build", "--test", "--seed", "1")
    assert "test some allow it ... ok (100 cases)" in result.stdout, result.stdout
    assert "1 object is left that nothing can reach: 1 Node\n" in result.stdout
