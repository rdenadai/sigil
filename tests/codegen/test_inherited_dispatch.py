from pathlib import Path
from textwrap import dedent

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser


def test_codegen_resolves_inherited_method_through_mro() -> None:
    source = dedent(
        """
        class Base:
            fn get(self) -> int32:
                return 1

        class Child(Base):
            value: int32 = 0

        fn main() -> None:
            let child: Child = Child()
            let value: int32 = child.get()
        """
    )
    tokens = Lexer("inherited.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i32 %"virtual_method"' in ir_text


@pytest.mark.parametrize("receiver", ["", "self, "])
def test_codegen_inherits_imported_generic_method_with_all_parameters(tmp_path: Path, receiver: str) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl: a local class extends an imported class.
    (tmp_path / "state.sl").write_text(f"""export class Base:
    pub fn get[T]({receiver}left: T, right: T) -> T:
        return left
""")
    source = tmp_path / "main.sl"
    source.write_text("""from state import Base

class Child(Base):
    pub tag: int32 = 1

fn main() -> None:
    let child = Child()
    print(child.get(42, 7))
""")
    ast = Parser(Lexer(source.name, source.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(source, ast)
    binding.parse_assembly(compile_module_graph(graph, analyze_module_graph(graph))).verify()
