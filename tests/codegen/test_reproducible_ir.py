"""Compiling the same program twice must give byte-identical LLVM IR."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import find_all
from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import ASTType, Parser
from src.specialization.nodes import walk_nodes
from tests.test_examples import _example_cases

ROOT = Path(__file__).resolve().parents[2]

# Each run gets its own hash seed and its own object addresses.
RUNS = (("0", 0), ("1", 5000), ("4242", 5000))

COMPILE = """
import json
import sys
from pathlib import Path

padding = [object() for _ in range(int(sys.argv[1]))]

from src.comptime.runner import Runner
from src.module_compiler import analyze_module_graph, compile_module_graph
from tests.test_examples import _example_graph

irs = {}
runner = Runner(Path(sys.argv[2]), check=False)
for name in sys.argv[3:]:
    graph = _example_graph(Path(name))
    irs[name] = compile_module_graph(graph, analyze_module_graph(graph, runner))
print(json.dumps(irs))
"""

# Every example that compiles, including 01-basics/07c-local-functions-captures-and-generics.sl
# and 03-advanced/16b-generic-protocol-specializations.sl, whose IR used to change between runs.
EXAMPLES = tuple(str(case.values[0]) for case in _example_cases(stage="codegen") if not case.marks)

# Programs taken from native tests whose IR used to change between runs.
PROGRAMS: dict[str, str] = {
    "generic_method_specializations": """\
class Box:
    pub value: int32 = 7

    pub fn echo[T](self, other: T) -> Box:
        return self

fn main() -> None:
    let result: any[Box] = any(Box()).echo[int32](1).echo[int64](int64(2))
    print(result.value)
""",
    "protocol_witness_specializations": """\
protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> T:
        return self.value

fn read_int(value: Producer[Item=int32]) -> int32:
    return value.get()

fn read_string(value: Producer[Item=string]) -> int32:
    let text: string = value.get()
    return int32(len(text))

fn main() -> int32:
    let number: Box[int32] = Box[int32](41)
    let text: Box[string] = Box[string]('ok')
    return read_int(number) + read_string(text) - 41
""",
    "handler_clause_bind": """\
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn guard_value() -> bool & {Choice}:
    return perform Choice.guard()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if guard_value() => print('accepted')
                _ => print('rejected')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard():
            return resume false
    print(result)
""",
    "handler_shared_captures": """\
effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            seen := seen + 1
            return resume selected
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
    "handler_operation_layouts": """\
effect Ask:
    fn note(text: string) -> int32:
        ...

effect Outer:
    fn word() -> string:
        ...

fn describe() -> string & {Ask}:
    let first: int32 = perform Ask.note('abc')
    return `{first}`

fn route() -> string & {Outer}:
    let total: string = handle describe():
        effect Ask.note(text):
            return resume 10 * match len(text):
                3 => int32(len(perform Outer.word()))
                _ => 0
    return total

fn main() -> None:
    let result: string = handle route():
        effect Outer.word():
            let short: string = resume `w`
            let long: string = resume `xyz`
            return `{short}|{long}`
    print(result)
""",
    "handler_mapped_step": """\
effect Choice:
    fn first(value: int32) -> int32:
        ...
    fn second(label: string) -> string:
        ...

fn inner() -> int32 & {Choice}:
    let first: int32 = perform Choice.first(2)
    let second: string = perform Choice.second('label')
    return first + int32(len(second))

fn outer() -> int32 & {Choice}:
    return inner() + 5

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.first(value) => resume value
        effect Choice.second(label) => resume label
    print(result)
""",
    "handler_loop_releases": """\
effect Choice:
    fn first() -> int32:
        ...
    fn next(text: string) -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label: string = 'value'
            let total: int32 = 0
            let left = 0..2
            let right = 0..2
            for first in left:
                let one = perform Choice.next(label)
                print(one)
                total := total + one
            print(99)
            let first_total = total
            for second in right:
                let two = perform Choice.next(label)
                print(two)
                total := total + two
            print(99)
            return resume first_total + (total - first_total)
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next(text):
            print(text)
            abort 9
    print(result)
""",
    "handler_clause_releases": """\
effect Choice:
    fn pick() -> tuple[complex, list[string]]:
        ...
fn choose() -> tuple[complex, list[string]] & {Choice}:
    return perform Choice.pick()
fn main() -> None:
    let text = input()
    let (number, labels) = handle choose():
        effect Choice.pick():
            if true:
                let first = resume (complex(1.0, 2.0), [text])
                let (number, labels) = first
                print(labels)
                return first
            else:
                abort (complex(0.0, 0.0), [text])
    print(number)
    print(labels)
""",
    "assertions": """\
fn main() -> None:
    assert_eq([1, 2], [1, 2])
    assert_eq('a', 'a')
    assert_matches('b', 'b')
""",
    "branch_closure_releases": """\
fn main() -> None:
    let base: int32 = 1
    if base > 0:
        fn first(value: int32) -> int32:
            return value + base
        fn second(value: int32) -> int32:
            return value - base
        fn third(value: int32) -> int32:
            return value * base
        print(first(1) + second(2) + third(3))
    print(base)
""",
}


def _compile_in_separate_runs(paths: list[str], folder: Path) -> list[dict[str, str]]:
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", COMPILE, str(padding), str(folder), *paths],
            cwd=ROOT,
            env={**os.environ, "PYTHONHASHSEED": seed},
            stdout=subprocess.PIPE,
            text=True,
        )
        for seed, padding in RUNS
    ]
    outputs = [process.communicate(timeout=300)[0] for process in processes]
    assert all(process.returncode == 0 for process in processes)
    return [json.loads(output) for output in outputs]


@pytest.fixture(scope="module")
def compiled(tmp_path_factory: pytest.TempPathFactory, comptime_folder: Path) -> dict[str, list[str]]:
    """Map each case to the IR of every run."""
    directory = tmp_path_factory.mktemp("reproducible")
    paths = {name: name for name in EXAMPLES}
    for name, source in PROGRAMS.items():
        paths[name] = str(directory / f"{name}.sl")
        Path(paths[name]).write_text(source)
    runs = _compile_in_separate_runs(list(paths.values()), comptime_folder)
    return {name: [run[path] for run in runs] for name, path in paths.items()}


@pytest.mark.parametrize("name", [*EXAMPLES, *PROGRAMS])
def test_ir_is_the_same_on_every_run(compiled: dict[str, list[str]], name: str) -> None:
    first, *others = compiled[name]
    assert all(other == first for other in others)


def test_hoisted_junction_receiver_names_do_not_depend_on_memory() -> None:
    # Covers docs/examples/03-advanced/18-junctions.sl: a field chain before a call on a junction.
    source = """\
record Box:
    items: list[int32]

fn main() -> None:
    let boxes: any[Box] = any(Box { items: [1] }, Box { items: [3] })
    print(boxes.items.get(0))
"""
    results = [
        SemanticAnalyzer(Parser(Lexer("junctions.sl", source.splitlines()).tokenize()).parse()).analyze()
        for _ in range(2)
    ]
    names = [
        [
            str(node.value)
            for node in find_all(result, ASTType.CLASS_MEMBER_ACCESS)
            if "junction_receiver" in str(node.value)
        ]
        for result in results
    ]
    assert names[0] and names[0] == names[1]


@pytest.mark.parametrize(
    "example",
    [
        "docs/examples/02-intermediate/10-pipe-operator.sl",
        "docs/examples/02-intermediate/19-temperature-series.sl",
        "docs/examples/03-advanced/15f-union-patterns.sl",
        "docs/examples/04-expert/27-lazy-pipeline.sl",
    ],
)
def test_typed_node_ids_stay_owned_by_live_nodes(example: str) -> None:
    """Type tables are keyed by id(): a node typed and then freed could pass its id to a new node."""
    path = ROOT / example
    analysis = SemanticAnalyzer(Parser(Lexer(example, path.read_text().splitlines()).tokenize()).parse()).analyze()
    generator = CodeGenerator(analysis)
    generator.generate()

    live = {id(node) for node in walk_nodes(analysis)} | set(analysis.typed_nodes)
    live |= {id(node) for node in generator._synthetic_nodes}
    assert set(analysis["node_types"]) <= live
    assert set(generator._synthetic_node_types) <= live
