"""The IR of matrices: element access in place, and nothing at all in a program without them.

Coverage program: docs/examples/02-intermediate/24-matrices.sl.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from llvmlite import binding

from src.runtime_sources import MATRIX_RUNTIME_SOURCES, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze

RUNTIME = Path(__file__).resolve().parents[2] / "src" / "runtime"
LOOP = (
    "fn total(m: Matrix) -> float64:\n    let sum: float64 = 0.0\n"
    "    for i in 0..10:\n        m.set([i, 0], 1.0)\n        sum := sum + m.get([i, 1])\n    return sum\n\n"
    "fn main() -> None:\n    print(total(m![[1, 2], [3, 4]]))\n"
)


def compile_program(tmp_path: Path, source: str) -> tuple[str, dict[str, bool]]:
    graph, analyses = analyze(tmp_path, source)
    ir_text = compile_module_graph(graph, analyses)
    binding.parse_assembly(ir_text, context=binding.create_context()).verify()
    return ir_text, runtime_link_options(analyses, ENTRY_MODULE_KEY, ir_text)


def function(ir_text: str, name: str) -> str:
    return re.search(rf'^define [^\n]*{name}"?\(.*?^\}}', ir_text, re.S | re.M).group()  # type: ignore[union-attr]


def test_a_written_index_list_is_never_built(tmp_path: Path) -> None:
    ir_text, options = compile_program(tmp_path, LOOP)
    calls = set(re.findall(r'call [^@\n]*@"?([\w.]+)', function(ir_text, "total")))
    # No other call is about an element: these stop the program, for a wrong index and for a step of zero.
    assert {name for name in calls if name.startswith("sigil_")} == {
        "sigil_matrix_retain",
        "sigil_matrix_release",
        "sigil_matrix_at",
        "sigil_matrix_access_error",
        "sigil_trap_report",
    }
    assert options.matrices


def test_an_index_list_from_a_variable_uses_the_runtime(tmp_path: Path) -> None:
    ir_text, _ = compile_program(
        tmp_path,
        "fn read(m: Matrix, at: list[int64]) -> float64:\n    return m.get(at)\n\nfn main() -> None:\n    print(read(m![1], [0]))\n",
    )
    assert "sigil_matrix_element" in function(ir_text, "read")


def test_a_literal_of_numbers_is_one_constant(tmp_path: Path) -> None:
    ir_text, _ = compile_program(
        tmp_path, "fn main() -> None:\n    let m: Matrix[int32] = m![[1, -2], [3, 4]]\n    print(m)\n"
    )
    assert "constant [4 x i32] [i32 1, i32 -2, i32 3, i32 4]" in ir_text
    assert "constant [2 x i64] [i64 2, i64 2]" in ir_text


@pytest.mark.parametrize("imports", ["", "import std.numbers.matrix as matrix\n\n"])
def test_a_program_without_a_matrix_has_none_of_it(tmp_path: Path, imports: str) -> None:
    ir_text, options = compile_program(tmp_path, imports + "fn main() -> None:\n    let m = [[1, 2]]\n    print(m)\n")
    assert "sigil_matrix" not in ir_text
    assert not options.matrices


def test_every_source_is_linked() -> None:
    assert sorted(MATRIX_RUNTIME_SOURCES) == sorted(f"matrix/{path.name}" for path in (RUNTIME / "matrix").glob("*.c"))
