"""Compiling the same program twice must give byte-identical LLVM IR."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Each run gets its own hash seed and its own object addresses.
RUNS = (("0", 0), ("1", 5000), ("4242", 5000))

COMPILE = """
import json
import sys
from pathlib import Path

padding = [object() for _ in range(int(sys.argv[1]))]

from src.lexer.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.parser.parser import Parser

irs = {}
for name in sys.argv[2:]:
    path = Path(name)
    ast = Parser(Lexer(filename=name, lines=path.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(path, ast)
    irs[name] = compile_module_graph(graph, analyze_module_graph(graph))
print(json.dumps(irs))
"""

# Programs from docs/examples whose IR used to change between runs.
EXAMPLES = (
    "docs/examples/01-basics/07c-local-functions-captures-and-generics.sl",
    "docs/examples/03-advanced/16b-generic-protocol-specializations.sl",
)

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
    return len(text)

fn main() -> int32:
    let number: Box[int32] = Box[int32](41)
    let text: Box[string] = Box[string]('ok')
    return read_int(number) + read_string(text) - 41
""",
}


def _compile_in_separate_runs(paths: list[str]) -> list[dict[str, str]]:
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", COMPILE, str(padding), *paths],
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
def compiled(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[str]]:
    """Map each case to the IR of every run."""
    directory = tmp_path_factory.mktemp("reproducible")
    paths = {name: name for name in EXAMPLES}
    for name, source in PROGRAMS.items():
        paths[name] = str(directory / f"{name}.sl")
        Path(paths[name]).write_text(source)
    runs = _compile_in_separate_runs(list(paths.values()))
    return {name: [run[path] for run in runs] for name, path in paths.items()}


@pytest.mark.parametrize("name", [*EXAMPLES, *PROGRAMS])
def test_ir_is_the_same_on_every_run(compiled: dict[str, list[str]], name: str) -> None:
    first, *others = compiled[name]
    assert all(other == first for other in others)
