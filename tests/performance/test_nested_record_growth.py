"""IR growth budgets for records that nest in the fields of others; coverage: docs/examples/03-advanced/15-records.sl."""

import pytest
from llvmlite import binding as llvm  # type: ignore[import-untyped]

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from tests.performance.test_pipeline_performance import lex_source, parse_tokens

FIELDS = {
    "record": "{0}",
    "option": "Option[{0}]",
    "tuple": "tuple[Option[{0}], int32]",
    "result": "Result[{0}, string]",
    "union": "Union[{0}, string]",
}
EMPTY = {"record": "v{0}", "option": "None", "tuple": "(None, 1)", "result": "Err('no')", "union": "'no'"}
HELD = {"record": "v{0}", "option": "v{0}", "tuple": "(v{0}, 1)", "result": "Ok(v{0})", "union": "v{0}"}


def nested_records(depth: int, field: str) -> str:
    source = "record A0:\n    n: int32\n    s: string\n\n"
    values = "    let v0 = A0 { n: 1, s: 'x' }\n"
    for level in range(1, depth + 1):
        kind = FIELDS[field].format(f"A{level - 1}")
        source += f"record A{level}:\n" + "".join(f"    f{index}: {kind}\n" for index in range(3)) + "\n"
        held, empty = HELD[field].format(level - 1), EMPTY[field].format(level - 1)
        values += f"    let v{level} = A{level} {{ f0: {held}, f1: {empty}, f2: {empty} }}\n"
    return source + f"fn main() -> None:\n{values}    let a = v{depth}\n    let b = a\n    print(a == b)\n"


@pytest.mark.performance
@pytest.mark.parametrize("field", FIELDS)
def test_nested_records_grow_with_the_depth_not_with_the_size_of_a_value(field: str) -> None:
    # A value has 3 ** depth parts. Each type has one function for each operation, so a level adds constant code.
    def ir_size(depth: int) -> int:
        analysis = SemanticAnalyzer(parse_tokens(lex_source(nested_records(depth, field)))).analyze()
        return len(CodeGenerator(analysis).generate())

    # Every second or third level is too large for a field and gets a cell, so compare six levels with six.
    small = ir_size(9) - ir_size(3)
    large = ir_size(15) - ir_size(9)
    assert large < 1.1 * small


@pytest.mark.performance
@pytest.mark.parametrize("field", FIELDS)
def test_machine_code_of_nested_records_grows_with_the_depth(field: str) -> None:
    # LLVM copies a value part by part, so this fails when a record holds its large fields inline.
    def code_size(depth: int) -> int:
        analysis = SemanticAnalyzer(parse_tokens(lex_source(nested_records(depth, field)))).analyze()
        module = llvm.parse_assembly(CodeGenerator(analysis).generate())
        return len(llvm.Target.from_default_triple().create_target_machine(reloc="pic").emit_object(module))

    small = code_size(9) - code_size(3)
    large = code_size(15) - code_size(9)
    assert large < 1.25 * small
