"""Exercise static fields and initialization order in the standalone compiler."""

import json
from pathlib import Path

import pytest

from src.cli.command import main as sigil
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_orders_static_initializers_with_module_statements(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn early() -> int32:
    return Counter.total

let first = early()
print(first)

fn next() -> string:
    print('initialize')
    return `name-{first}`

class Counter:
    pub static total = 5
    pub static const limit: int32 = 10
    pub static name = next()
    pub static maybe: Option[string]

    fn new():
        Counter.total += 1

print(Counter.name)
let old = Counter.total++
let _ = Counter()
print(old)
print(Counter.total)
print(Counter.limit)
print(Counter.maybe is None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "5\ninitialize\nname-5\n5\n7\n10\ntrue\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_shares_static_values_across_modules_and_inheritance(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "state.sl").write_text(
        """module state

export class Leaf:
    pub n: int32 = 1
    pub name: string = 'leaf'

class Box:
    pub leaf: Leaf = Leaf()

export class Store:
    pub static count: int32 = 5
    pub static names: list[string] = ['first']
    pub static saved: Box = Box()

export fn current(value: int32 = Store.count) -> int32:
    return value

export fn replace() -> int32:
    Store.saved := Box()
    return 3

print('state ready')
"""
    )
    (tmp_path / "main.sl").write_text(
        """import state as s
from state import Store

class Child(Store):
    pub own: int32 = 0

fn main():
    Child.count := 8
    s.Store.count++
    s.Store.names.append(`next-{s.current()}`)
    s.Store.names := Store.names
    print(Store.count)
    print(s.Store.names)
    let old = s.Store.saved.leaf
    s.Store.saved.leaf.n += s.replace()
    print(old.n)
    s.Store.saved.leaf.n += s.replace()
    let old_new_count = s.Store.saved.leaf.n++
    print(old_new_count)
    print(Store.saved.leaf.n)
    s.Store.saved.leaf.name := 'updated'
    print(Store.saved.leaf.name)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "state ready\n9\n[first, next-9]\n4\n1\n2\nupdated\n",
        "",
    )


def test_native_analyzer_rejects_early_reads_of_static_arrays(
    native_frontend: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn read() -> int32:
    return State.items.get(0)

let early = read()

class State:
    pub static items: array[int32, 2] = ![3, 4]

fn main():
    print(early)
"""
    )
    assert sigil(["check", "--format=json", str(source)]) == 0
    [diagnostic] = json.loads(capsys.readouterr().out)["diagnostics"]
    assert diagnostic == {
        "stage": "analyzer",
        "severity": "error",
        "code": "E0367",
        "message": "Static field 'State.items' can be used before it is initialized",
        "file": "main.sl",
        "line": 7,
        "column": 16,
        "endLine": 7,
        "endColumn": 21,
        "note": "The statement on line 4 runs first and can reach it",
        "help": "Declare the class above that statement",
    }
