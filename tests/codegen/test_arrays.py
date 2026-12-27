from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_immutable_int32_array() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 3] = ![1, 2, 3]
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i8* @"sigil_array_new"' in ir_text
    assert 'call void @"sigil_array_release"' in ir_text


def test_codegen_releases_temporary_array_after_print() -> None:
    source = dedent(
        """
        fn main() -> None:
            print(![1, 2, 3])
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    print_call = ir_text.index('call void @".sigil.print.array[int32, 3]"')
    release_call = ir_text.index('call void @"sigil_array_release"', print_call)
    assert print_call < release_call


def test_codegen_lowers_array_with_computed_elements() -> None:
    source = dedent(
        """
        fn main() -> None:
            let first: int32 = 1
            let values: array[int32, 2] = ![first, first + 1]
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'call i8* @"sigil_array_new"' in ir_text


def test_codegen_preserves_static_array_type_in_fields_and_signatures() -> None:
    source = dedent(
        """
        class Holder:
            values: array[int32, 2]

            fn new(values: array[int32, 2]):
                self.values = values

            fn get(self) -> array[int32, 2]:
                return self.values

        fn main() -> None:
            let holder: Holder = Holder(![1, 2])
            let values: array[int32, 2] = holder.get()
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_lowers_static_array_iteration() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 2] = ![1, 2]
            for value in values:
                let copy: int32 = value
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "for_elem" in ir_text


def test_codegen_lowers_indexed_static_array_iteration() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 2] = ![1, 2]
            for index, value in values:
                let copied_index: int64 = index
                let copied_value: int32 = value
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert '%"index" = alloca i64' in ir_text
    assert '%"value" = alloca i32' in ir_text


def test_codegen_lowers_static_array_len_and_get() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 2] = ![1, 2]
            let size: int64 = values.len()
            let value: int32 = values.get(1)
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'call i8 @".sigil.array.get.int32.2"' in ir_text
    assert '@"sigil_array_get"' not in ir_text


def test_codegen_lowers_builtin_len_for_static_array() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 2] = ![1, 2]
            let size: int64 = len(values)
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "store i64 2" in ir_text


def test_codegen_lowers_static_array_set() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 2] = ![1, 2]
            values.set(1, 3)
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "array_set_continue" in ir_text
    assert "array_set_invalid_index" in ir_text


def test_codegen_lowers_static_array_contains() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 2] = ![1, 2]
            let present: bool = values.contains(2)
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'call i8 @"sigil_array_contains"' in ir_text


def test_codegen_lowers_empty_array_contains_as_false() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32, 0] = ![]
            let absent: bool = values.contains(1)
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'call i8 @"sigil_array_contains"' in ir_text


def test_codegen_lowers_float64_array_contains() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[float64, 2] = ![1.0, 2.0]
            let present: bool = values.contains(2.0)
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'call i8 @"sigil_array_contains"' in ir_text


def test_codegen_lowers_static_array_set_on_class_field() -> None:
    source = dedent(
        """
        class Holder:
            values: array[int32, 2]

            fn new(values: array[int32, 2]):
                self.values = values

        fn main() -> None:
            let holder: Holder = Holder(![1, 2])
            holder.values.set(1, 3)
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "array_set_continue" in ir_text


def test_codegen_uses_declared_array_element_type_on_return() -> None:
    source = dedent(
        """
        fn make() -> array[int64, 2]:
            return ![1, 2]

        fn main() -> None:
            let values: array[int64, 2] = make()
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'define i8* @"sigil__make"' in ir_text


def test_codegen_tracks_managed_array_elements() -> None:
    source = dedent(
        """
        class Counter:
            value: int32 = 0

        fn main() -> None:
            let counter: Counter = Counter()
            let values: array[Counter, 1] = ![counter]
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert ir_text.count('call void @"sigil_class_retain"') >= 1
    assert ir_text.count('call void @"sigil_class_release"') >= 2


def test_codegen_tracks_managed_array_elements_during_iteration() -> None:
    source = dedent(
        """
        class Counter:
            value: int32 = 0

        fn main() -> None:
            let counter: Counter = Counter()
            let values: array[Counter, 1] = ![counter]
            for value in values:
                let copy: Counter = value
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert ir_text.count('call void @"sigil_class_retain"') >= 2
