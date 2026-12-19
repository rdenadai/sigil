from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_list_i32_through_runtime_abi() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: list[int32] = [1, 2, 3]
        """
    )
    tokens = Lexer("lists.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i8* @"sigil_list_new"' in ir_text
    assert 'call void @"sigil_list_release"' in ir_text
    assert 'bitcast (void (i8*, i8*)* @".sigil.typeops.int32.copy" to i8*)' in ir_text
    assert "i64 3" in ir_text


def _generate(source: str) -> str:
    tokens = Lexer("none_elements.sl", source.splitlines()).tokenize()
    return CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()


# Covers docs/examples/04-expert/26-iterators.sl with None elements.
def test_codegen_stores_none_elements_as_one_byte_placeholder() -> None:
    ir_text = _generate(
        dedent(
            """
            fn tick(value: None) -> int32:
                return 1

            fn ticks(values: list[None]) -> Iterator[None]:
                return iter(values)

            fn main() -> Result[None, PipelineError]:
                let values: list[None] = [None, None]
                values.append(None)
                print(len(values))
                for value in values:
                    print('item')
                for value in ticks(values):
                    print('tick')
                let first = try next(iter(values))
                let counts = try iter(values) |> transform(tick) |> to_list()
                let copies = try iter(values) |> to_list()
                let names: map[string, None] = {'a': None}
                names.set('b', None)
                let unique: set[None] = {None}
                let pair: tuple[int32, None] = (1, None)
                return Ok(None)
            """
        )
    )

    binding.parse_assembly(ir_text).verify()
    assert "alloca [2 x i8]" in ir_text
    assert 'bitcast (void (i8*, i8*)* @".sigil.typeops.none.copy" to i8*)' in ir_text
