"""Generator lowering coverage for docs/examples/04-expert/21b-generators.sl."""

from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def generate(source: str) -> str:
    tokens = Lexer("generators_codegen.sl", dedent(source).splitlines()).tokenize()
    ir_text = CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()
    binding.parse_assembly(ir_text).verify()
    return ir_text


def function_body(ir_text: str, name: str) -> str:
    start = next(line for line in ir_text.splitlines() if line.startswith("define") and f" @{name}(" in line)
    index = ir_text.index(start)
    return ir_text[index : ir_text.index("\n}\n", index)]


COUNTER = """
fn counter(start: int32) -> Iterator[int32]:
    let current: int32 = start
    loop current < start + 3:
        yield current
        current := current + 1

fn main() -> Result[None, PipelineError]:
    for value in counter(10):
        print(value)
    return Ok(None)
"""


def test_generator_call_builds_a_frame_and_an_iterator() -> None:
    ir_text = generate(COUNTER)

    public = function_body(ir_text, '"sigil__counter"')
    assert 'call i8* @"malloc"' in public
    assert '@"sigil_generator_new"(i8* %' in public
    assert '@"sigil__counter.generator"' not in public
    assert 'define void @"sigil__counter.generator.entry"(i8*' in ir_text
    assert 'define void @"sigil__counter.generator.release"(i8*' in ir_text


def test_generator_body_returns_a_result_and_finishes_on_release() -> None:
    body = function_body(generate(COUNTER), '"sigil__counter.generator"')

    assert body.startswith('define {i8, i8, %"sigil.record.sigil_module_3_std_8_language_4_core___PipelineError"} @"sigil__counter.generator"(i8* %".1", i32')
    assert body.count('call i8 @"sigil_generator_yield"') == 1
    assert "generator_released:" in body
    assert 'insertvalue {i8, i8, %"sigil.record.sigil_module_3_std_8_language_4_core___PipelineError"} zeroinitializer, i8 1, 0' in body
    assert 'ret {i8, i8, %"sigil.record.sigil_module_3_std_8_language_4_core___PipelineError"}' in body


def test_generator_entry_reports_a_failed_body() -> None:
    entry = function_body(generate(COUNTER), '"sigil__counter.generator.entry"')

    assert 'call {i8, i8, %"sigil.record.sigil_module_3_std_8_language_4_core___PipelineError"} @"sigil__counter.generator"' in entry
    assert 'call void @"sigil_generator_fail"' in entry


def test_program_without_generators_declares_no_generator_runtime() -> None:
    ir_text = generate("fn main() -> None:\n    print(1)\n")

    assert "sigil_generator" not in ir_text


def test_method_generator_keeps_self_alive() -> None:
    ir_text = generate(
        """
        class Bag:
            items: list[string]

            fn new(items: list[string]):
                self.items = items

            fn values(self) -> Iterator[string]:
                for item in self.items:
                    yield item

        fn main() -> Result[None, PipelineError]:
            for item in Bag(['a']).values():
                print(item)
            return Ok(None)
        """
    )

    assert 'call void @"sigil_class_retain"' in function_body(ir_text, '"Bag.values"')
    assert 'call void @"sigil_class_release"' in function_body(ir_text, '"Bag.values.generator.release"')


def test_local_generator_keeps_its_captures_alive() -> None:
    ir_text = generate(
        """
        fn main() -> Result[None, PipelineError]:
            let base: int32 = 1
            fn offsets() -> Iterator[int32]:
                yield base
            for value in offsets():
                print(value)
            return Ok(None)
        """
    )

    assert 'call void @"sigil_closure_retain"' in function_body(ir_text, '"local.0"')
    assert 'call void @"sigil_closure_release"' in function_body(ir_text, '"local.0.generator.release"')


def test_generic_generator_has_one_body_per_type() -> None:
    ir_text = generate(
        """
        fn repeat[T](value: T, count: int32) -> Iterator[T]:
            for index in range(count):
                yield value

        fn main() -> Result[None, PipelineError]:
            for word in repeat('w', 2):
                print(word)
            for number in repeat(3, 1):
                print(number)
            return Ok(None)
        """
    )

    assert '@"sigil__repeat.string.generator"(' in ir_text
    assert '@"sigil__repeat.int32.generator"(' in ir_text


def test_loop_over_a_list_in_a_generator_uses_a_checked_cursor() -> None:
    ir_text = generate(
        """
        fn each(values: list[int32]) -> Iterator[int64]:
            for index, value in values:
                yield index

        fn main() -> Result[None, PipelineError]:
            for value in [1, 2]:
                print(value)
            for value in each([1, 2]):
                print(value)
            return Ok(None)
        """
    )

    assert "sigil_list_iterator_new" in function_body(ir_text, '"sigil__each.generator"')
    assert "sigil_list_iterator_new" not in function_body(ir_text, '"main"')


def test_yield_from_pulls_a_cursor_over_its_source() -> None:
    ir_text = generate(
        """
        fn inner() -> Iterator[int32]:
            yield 1

        fn outer(values: list[int32]) -> Iterator[int32]:
            yield from values
            yield from inner()

        fn main() -> Result[None, PipelineError]:
            for value in outer([2]):
                print(value)
            return Ok(None)
        """
    )

    body = function_body(ir_text, '"sigil__outer.generator"')
    assert body.count("sigil_list_iterator_new") == 1
    assert body.count('call i8 @"sigil_generator_yield"') == 2
    assert 'call i8* @"sigil__inner"' in body


def test_generic_loop_over_a_list_pulls_each_specialization_type() -> None:
    ir_text = generate(
        """
        fn each[T](values: list[T]) -> Iterator[T]:
            for value in values:
                yield value

        fn main() -> Result[None, PipelineError]:
            for number in each([1, 2]):
                print(number)
            for word in each([`a{1}`]):
                print(word)
            return Ok(None)
        """
    )

    assert "store i32 %" in function_body(ir_text, '"sigil__each.int32.generator"')
    assert "store i32 %" not in function_body(ir_text, '"sigil__each.string.generator"')


def test_yielded_results_take_the_element_type() -> None:
    ir_text = generate(
        """
        fn results() -> Iterator[Result[string, string]]:
            yield Ok('fine')
            yield Err(`bad{1}`)

        fn main() -> Result[None, PipelineError]:
            for result in results():
                match result:
                    Ok(text) => print(text)
                    Err(message) => print(message)
                    _ => print('')
            return Ok(None)
        """
    )

    assert function_body(ir_text, '"sigil__results.generator"').count('call i8 @"sigil_generator_yield"') == 2


def test_static_method_generators_yield_wrapped_and_upcast_values() -> None:
    ir_text = generate(
        """
        class Animal:
            name: string = 'animal'

        class Dog(Animal):
            name: string = 'dog'

        class Source:
            static fn maybe() -> Iterator[Option[int32]]:
                yield 1
                yield None

            static fn mixed() -> Iterator[Union[int32, string]]:
                yield 1
                yield 'two'

            static fn animals() -> Iterator[Animal]:
                yield Dog()
                yield Animal()

            static fn flags() -> Iterator[bool]:
                yield true
                yield 1 < 2

        fn main() -> Result[None, PipelineError]:
            for value in Source.maybe():
                print(value ?? -1)
            for value in Source.mixed():
                print(value is int32)
            for animal in Source.animals():
                print(animal.name)
            for flag in Source.flags():
                print(flag)
            return Ok(None)
        """
    )

    for name in ("maybe", "mixed", "animals", "flags"):
        body = function_body(ir_text, f'"Source.{name}.generator"')
        assert body.count('call i8 @"sigil_generator_yield"') == 2
