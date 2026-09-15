from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def generate(source: str) -> str:
    tokens = Lexer("generic_functions_codegen.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_monomorphizes_generic_identity_and_pair() -> None:
    ir_text = generate(
        """
        fn identity[T](value: T) -> T:
            return value

        fn pair[T](left: T, right: T) -> T:
            return left

        fn main() -> None:
            let first: int32 = identity(41)
            let second: int32 = pair(first, 1)
        """
    )

    assert 'define i32 @"identity.int32"(i8*' in ir_text
    assert 'define i32 @"pair.int32"(i8*' in ir_text
    assert 'call i32 @"identity.int32"(i8* null, i32 41)' in ir_text
    assert 'call i32 @"pair.int32"(i8* null, i32 %"first.1", i32 1)' in ir_text


def test_codegen_specializes_nested_generic_calls() -> None:
    ir_text = generate(
        """
        fn identity[T](value: T) -> T:
            return value

        fn wrap[T](value: T) -> T:
            return identity(value)

        fn main() -> None:
            let value: int32 = wrap(41)
        """
    )

    assert 'call i32 @"identity.int32"(i8* null' in ir_text
