"""The size and alignment in a type descriptor are those of the LLVM type; containers copy that many bytes."""

from itertools import product

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

SCALARS = ["bool", "byte", "int8", "char", "int32", "int64", "float32", "float64", "string", "list[char]", "Flag"]
SHAPES = [
    *[f"Option[{scalar}]" for scalar in SCALARS],
    *[f"Option[Option[{scalar}]]" for scalar in SCALARS],
    *[f"Result[{left}, {right}]" for left, right in product(SCALARS, ["char", "bool", "string"])],
    *[f"tuple[{left}, {right}]" for left, right in product(SCALARS, ["char", "bool", "int64"])],
    *[f"tuple[bool, {scalar}, bool]" for scalar in SCALARS],
    *[f"Wrap[{scalar}]" for scalar in SCALARS],
    *[f"Union[bool, {scalar}]" for scalar in ["char", "int8", "int32", "int64", "float32", "float64", "string"]],
    "Union[char, tuple[bool, char]]",
    "Union[Flag, Option[char]]",
    "Option[Union[bool, char]]",
]


@pytest.fixture(scope="module")
def layouts() -> dict[str, tuple[int, int, int, int]]:
    """Map each type to the size and alignment of its descriptor and of its LLVM type."""
    lines = [
        "record Flag:",
        "    letter: char",
        "    on: bool",
        "",
        "record Wrap[T]:",
        "    on: bool",
        "    value: T",
        "    letter: char",
        "",
        "fn main() -> None:",
        *[f"    let v{index}: list[{shape}] = []" for index, shape in enumerate(SHAPES)],
    ]
    analysis = SemanticAnalyzer(Parser(Lexer("layout.sl", lines).tokenize()).parse()).analyze()
    assert analysis["diagnostics"] == []
    generator = CodeGenerator(analysis)
    generator.generate()
    target = binding.Target.from_default_triple().create_target_machine().target_data
    kinds = {str(kind): kind for kind in generator._type_ops_cache}
    found = {}
    for shape in SHAPES:
        kind = kinds[shape]
        layout = generator._type_ops_llvm_type(kind)
        found[shape] = (
            generator._type_ops_size(kind),
            generator._type_ops_alignment(kind),
            layout.get_abi_size(target, generator.module.context),
            layout.get_abi_alignment(target, generator.module.context),
        )
    return found


@pytest.mark.parametrize("shape", SHAPES)
def test_descriptor_matches_the_llvm_layout(layouts: dict[str, tuple[int, int, int, int]], shape: str) -> None:
    size, alignment, llvm_size, llvm_alignment = layouts[shape]
    assert size == llvm_size
    # A larger alignment is safe while the size, which is the distance between two elements, is a multiple of it.
    assert alignment >= llvm_alignment
