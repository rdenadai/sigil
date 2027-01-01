"""Exercise lifted operations, owned members, and junction control flow."""

import json
from pathlib import Path

import pytest

from src.frontend.process import NativeFrontend
from tests.frontend.test_native_objects import build_and_run


def test_native_junction_rejects_mutating_frozen_collection_members(native_frontend: None, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main():
    let groups = any([1, 2], [3, 4])
    groups.append(5)
""",
        encoding="utf-8",
    )
    frontend = NativeFrontend.configured()
    assert frontend is not None
    checked = frontend.run("check", ["--format=json", str(source)], b"", str(source))
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["code"], item["message"]) for item in diagnostics] == [
        ("E0366", "Cannot mutate frozen collection members of a junction"),
    ]


@pytest.mark.e2e
def test_native_junction_filters_and_indexes_members(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn positive(values: any[int32]) -> bool:
    return values > 0

fn main():
    let candidates: any[int32] = any(1, -2, 3)
    let requirements: all[int32] = all(1, -2, 3)
    print(positive(candidates))
    if candidates > 0:
        print(candidates)
    if requirements > 0:
        print('unreachable')
    else:
        print(requirements)
    print(candidates)
    let pairs = any((1, 'x', true), (2, 'y', false))
    print(pairs[1])
    let empty: any[int32] = any()
    print(empty)
    print(positive(empty))
    print(any(1 + 2i, 3 + 4i) + 2i)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "true\nany(1, 3)\nall(-2)\nany(1, -2, 3)\nany((2, 'y', false))\nany()\nfalse\nany(1+4i, 3+6i)\n",
        "",
    )


@pytest.mark.e2e
def test_native_junction_evaluates_call_arguments_once(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn increment(item: int32) -> int32:
    return item + 1

fn add(left: int32, right: int32) -> int32:
    return left + right

fn message(prefix: string, count: int32) -> string:
    return `{prefix}{count}`

fn label() -> string:
    print('label once')
    return 'n='

fn main():
    print(increment(any(1, 2)))
    print(add(any(1, 2), all(10, 20)))
    print(increment(any(all(1, 2), 3)))
    print(message(count=any(3, 4), prefix=label()))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "any(2, 3)\nany(11, 21, 12, 22)\nany(all(2, 3), 4)\nlabel once\nany('n=3', 'n=4')\n",
        "",
    )


@pytest.mark.e2e
def test_native_junction_index_reports_source_location(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main():
    let candidates = any(1, 2)
    print(candidates[2])
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        "",
        "Runtime error: junction index 2 out of range for length 2\n  --> main.sl:3:21\n",
    )


@pytest.mark.e2e
def test_native_spread_slots_include_the_receiver_only_for_dispatch(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub fn add(self, left: int32, right: int32) -> int32:
        return left + right

fn empty() -> tuple[]:
    print('empty')
    return ()

fn main() -> None:
    let receiver = Counter()
    let numbers = (any(2, 4), 3)
    print(receiver.add(...empty(), ...numbers))
    let advance: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1
    let choices = (any(1, 2),)
    print(advance(...choices, ...empty()))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "empty\nany(5, 7)\nempty\nany(2, 3)\n", "")


@pytest.mark.e2e
def test_indexed_junction_calls_and_local_capture_distribution(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn double(value: int32) -> int32:
    return value * 2

fn main():
    let offset: list[int32] = [3]
    fn add(value: int32) -> int32:
        return value + offset.get(0)
    let actions: any[Callable[int32, int32]] = any(double)
    print(actions[0](7))
    print(add(any(1, 2)))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "any(14)\nany(4, 5)\n", "")


@pytest.mark.e2e
def test_junction_keeps_protocol_snapshot_writable_and_isolated(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Part:
    pub count: int32 = 2

protocol HasPart:
    part: Part

class Box:
    pub part: Part = Part()

fn main():
    let original: HasPart = Box()
    let items: any[HasPart] = any(original)
    items.part.count += 1
    print(items.part.count)
    print(original.part.count)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "any(3)\n2\n", "")


@pytest.mark.e2e
def test_protocol_junction_conversion_owns_fresh_values(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol HasCount:
    count: int32

class Batch:
    pub count: int32 = 3

fn count(value: HasCount) -> int32:
    return value.count

fn main():
    let source = any(Batch())
    let projected: any[HasCount] = source
    projected.count := 7
    print(count(source))
    print(projected.count)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "any(3)\nany(7)\n", "")


@pytest.mark.e2e
def test_callable_junction_preserves_product_order_for_named_arguments(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn pair(left: int32, right: int32 = 5) -> int32:
    return 10 * left + right

fn main():
    let actions = any(pair)
    print(actions(1))
    print(actions(right=any(3, 4), left=any(1, 2)))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "any(15)\nany(13, 23, 14, 24)\n", "")


@pytest.mark.e2e
def test_distributed_defaults_run_once_after_named_arguments(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn mark(n: int32) -> int32:
    print(n)
    return n

class Pair:
    pub fn combine(self, a: int32, b: int32, c: int32 = mark(3)) -> int32:
        return a * 100 + b * 10 + c

fn main():
    let items = any(Pair(), Pair())
    print(items.combine(b=mark(2), a=mark(1)))
    let empty: any[Pair] = any()
    print(empty.combine(b=mark(5), a=mark(4)))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "2\n1\n3\nany(123, 123)\n5\n4\n3\nany()\n",
        "",
    )


@pytest.mark.e2e
def test_junction_constructors_preserve_source_product_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Pair:
    pub total: int32 = 0

    fn new(self, a: int32, b: int32) -> None:
        self.total := 10 * a + b

fn main():
    print(Pair(b=any(3, 4), a=any(1, 2)).total)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "any(13, 23, 14, 24)\n", "")


@pytest.mark.e2e
def test_native_comptime_junction_conditions(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Step = int32 where value == any(1, 2, 4)

pure fn check(x: int64) -> bool:
    return x == any(4, 6)

pure fn check_all(x: int32) -> bool:
    return all(1, 2, 3) + 1 <= x

pure fn selected(i: int32) -> bool:
    return any(2, 7)[i] == 7

const YES = comptime check(6)
const NO = comptime check_all(3)
const PICK = comptime selected(1)

fn main() -> None:
    let good: Step = 4
    print(YES)
    print(NO)
    print(PICK)
    print(good)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\nfalse\ntrue\n4\n", "")


def test_native_refinement_default_checks_all_conditions(native_frontend: None, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """type Port = int32 where value > 0
type Small = Port where value < 1024

fn main() -> None:
    print(Small.default())
""",
        encoding="utf-8",
    )
    frontend = NativeFrontend.configured()
    assert frontend is not None
    checked = frontend.run("check", ["--format=json", str(source)], b"", str(source))
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["code"], item["message"], item["note"]) for item in diagnostics] == [
        (
            "E0362",
            "The type 'Small' has no 'default'",
            "The default of int32 breaks its condition: Port requires value > 0",
        ),
    ]


@pytest.mark.parametrize(
    "call",
    ["read(numbers)", "read(any(1, 2))", "receivers.read(1)", "receiver.read(numbers)", "Reader(numbers).number"],
)
def test_effects_cannot_suspend_distributed_invocations(native_frontend: None, tmp_path: Path, call: str) -> None:
    source = tmp_path / "main.sl"
    text = """effect Ask:
    fn next(k: int32) -> int32:
        ...
class Reader:
    pub number: int32
    fn new(number: int32) -> Self & {Ask}:
        self.number = perform Ask.next(number)
    fn read(self, k: int32) -> int32 & {Ask}:
        return perform Ask.next(k)
fn read(k: int32) -> int32 & {Ask}:
    return perform Ask.next(k)
fn plain(k: int32, by: int32 = perform Ask.next(1)) -> int32:
    return k + by
fn body(numbers: any[int32], receivers: any[Reader], receiver: Reader) -> None & {Ask}:
    print(plain(numbers))
    print(CALL)
""".replace("CALL", call)
    source.write_text(text, encoding="utf-8")
    frontend = NativeFrontend.configured()
    assert frontend is not None
    checked = frontend.run("check", ["--format=json", str(source)], b"", str(source))
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    name = "Reader" if call.startswith("Reader") else "read"
    assert [(item["code"], item["line"], item["column"], item["message"]) for item in diagnostics] == [
        (
            "E0431",
            16,
            text.splitlines()[-1].index(name) + 1,
            "A junction cannot call a function with effects for each member: it performs Ask",
        ),
    ]
