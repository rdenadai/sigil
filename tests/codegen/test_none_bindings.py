from textwrap import dedent

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def generate(source: str) -> str:
    ast = Parser(Lexer("none.sl", dedent(source).splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    llvm_ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(llvm_ir).verify()
    return llvm_ir


TAKE = """
fn take(value: None) -> int32:
    return 5
"""


@pytest.mark.parametrize(
    "body",
    [
        "let x: None = None\n    x := print(2)\n    print(take(x))",
        "const x: None = print(1)\n    print(take(x))",
        "let (a, b) = (1, print(2))\n    print(a + take(b))",
        "let x: None = None\n    let f = lambda -> int32 => take(x)\n    print(f())",
        "let x: None = None\n    fn show() -> int32:\n        return take(x)\n    print(show())",
    ],
    ids=["local", "const", "tuple-element", "lambda-capture", "local-function-capture"],
)
def test_none_binding_lowers_to_placeholder_slot(body: str) -> None:
    generate(f"{TAKE}\nfn main() -> None:\n    {body}\n")


def test_none_module_globals_hold_placeholder() -> None:
    llvm_ir = generate(
        """
        let G: None = print(1)
        let (A, B) = (3, print(2))

        fn take(value: None) -> int32:
            return 5

        fn main() -> None:
            G := None
            print(take(G) + A + take(B))
        """
    )

    assert "global i8" in llvm_ir


@pytest.mark.parametrize("call", ["assert_eq(1, 1)", "nothing()", "print(1)"])
def test_inferred_binding_of_none_call_holds_none(call: str) -> None:
    generate(
        f"""
fn nothing() -> None:
    return None

fn take(value: None) -> int32:
    return 5

fn main() -> None:
    let v = {call}
    print(take(v))
"""
    )


def test_inferred_none_literal_still_starts_an_option() -> None:
    generate(
        """
fn main() -> None:
    let v = None
    v := 4
"""
    )
