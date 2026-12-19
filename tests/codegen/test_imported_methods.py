"""LLVM declarations for methods of classes imported from another module."""

from pathlib import Path

import pytest
from llvmlite import binding

from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser


@pytest.mark.parametrize(
    ("imports", "constructor"),
    [("import state", "state.Factory()"), ("from state import Factory", "Factory()")],
)
@pytest.mark.parametrize("receiver", ["", "self, "])
def test_imported_generic_method_keeps_its_parameters(
    tmp_path: Path, imports: str, constructor: str, receiver: str
) -> None:
    # docs/examples/03-advanced/12-modules-and-imports.sl: generic methods of imported classes.
    (tmp_path / "state.sl").write_text(f"""export class Factory:
    pub fn get[T]({receiver}value: T) -> T:
        return value
""")
    source = tmp_path / "main.sl"
    source.write_text(f"""{imports}

fn main() -> None:
    let factory = {constructor}
    print(factory.get(42))
""")
    ast = Parser(Lexer(source.name, source.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(source, ast)
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyze_module_graph(graph)))
    llvm_module.verify()
    method = llvm_module.get_function("sigil_module_5_state___Factory.get.int32")
    assert [str(argument.type) for argument in method.arguments][1:] == ["i32"]


@pytest.mark.parametrize(
    "body", ["    print(tags.Tag.make('p'))\n    return 'k'", "    let b = tags.Tag.make('y')\n    return b"]
)
def test_qualified_static_effectful_call_lowers_to_continuations(tmp_path: Path, body: str) -> None:
    # docs/examples/03-advanced/12-modules-and-imports.sl: a static method of an imported class that performs.
    (tmp_path / "tags.sl").write_text("""module tags
effect Num:
    fn get() -> int32:
        ...

export Num
export class Tag:
    static pub fn make(tag: string) -> string & {Num}:
        return `{tag}{perform Num.get()}`
""")
    source = tmp_path / "main.sl"
    source.write_text(f"""import tags
from tags import Num

fn work() -> string & {{Num}}:
{body}

fn main() -> None:
    let s: string = handle work():
        effect Num.get() => resume 6
    print(s)
""")
    ast = Parser(Lexer(source.name, source.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(source, ast)
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyze_module_graph(graph)))
    llvm_module.verify()
    assert any(".effect." in function.name and "work" in function.name for function in llvm_module.functions)
