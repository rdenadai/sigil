from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str) -> str:
    ast = Parser(Lexer("abstract_codegen.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    return CodeGenerator(analysis).generate()


def test_abstract_class_does_not_emit_abstract_method_body() -> None:
    ir_text = _generate("""abstract class Shape:
    fn area(self) -> float64:
        pass
""")

    assert 'define double @"Shape.area"' not in ir_text
    assert '@"sigil.vtable.Shape" = internal constant' not in ir_text


def test_concrete_subclass_emits_override_for_inherited_slot() -> None:
    ir_text = _generate("""abstract class Shape:
    fn area(self) -> float64:
        pass

class Circle(Shape):
    radius: float64

    override fn area(self) -> float64:
        return self.radius
""")

    assert 'define double @"Circle.area"' in ir_text
    assert '@"sigil.vtable.Circle" = internal constant' in ir_text


def test_abstract_typed_dispatch_has_slot_signature_without_body() -> None:
    ir_text = _generate("""abstract class Shape:
    fn area(self) -> float64:
        pass

fn area_of(shape: Shape) -> float64:
    return shape.area()
""")

    assert 'declare double @"Shape.area"' in ir_text
    assert 'define double @"Shape.area"' not in ir_text


def test_concrete_subclass_can_inherit_concrete_method_from_abstract_base() -> None:
    ir_text = _generate("""abstract class Shape:
    fn area(self) -> float64:
        pass

    fn describe(self) -> string:
        return 'shape'

class Circle(Shape):
    radius: float64

    override fn area(self) -> float64:
        return self.radius
""")

    assert 'define double @"Circle.area"' in ir_text
    assert 'define i8* @"Shape.describe"' in ir_text
    assert 'i8* bitcast (i8* (%"sigil.class.Shape"*)* @"Shape.describe" to i8*)' in ir_text


def test_abstract_class_constructor_does_not_emit_constructible_factory() -> None:
    ir_text = _generate("""abstract class Shape:
    value: int32 = 0

    fn new(value: int32) -> Shape:
        self.value := value
        return self

    fn area(self) -> float64:
        pass
""")

    assert 'define %"sigil.class.Shape"* @"Shape.__construct"' not in ir_text


def test_generic_abstract_method_dispatches_through_specialized_vtable_slot() -> None:
    ir_text = _generate("""abstract class Mapper[T]:
    fn transform[U](self, value: U) -> U:
        pass

class IntMapper(Mapper[int32]):
    override fn transform[U](self, value: U) -> U:
        return value

fn use(mapper: Mapper[int32]) -> int32:
    return mapper.transform[int32](7)
""")

    assert 'define i32 @"IntMapper.transform.int32"' in ir_text
    assert 'call i32 %"virtual_method"' in ir_text


def test_same_named_generic_methods_use_only_their_class_specializations() -> None:
    ir_text = _generate("""class First:
    fn convert[T](self, value: T) -> T:
        return value

class Second:
    fn convert[T, U](self, value: T, other: U) -> T:
        return value

fn use_first(value: First) -> int32:
    return value.convert[int32](1)

fn use_second(value: Second) -> int32:
    return value.convert[int32, string](1, 'unused')
""")

    assert 'define i32 @"First.convert.int32"' in ir_text
    assert 'define i32 @"Second.convert.int32.string"' in ir_text


def test_abstract_methods_without_self_keep_every_parameter() -> None:
    """Coverage program: docs/examples/02-intermediate/11b-abstract-classes.sl."""
    ir_text = _generate("""abstract class Shape:
    fn scaled(factor: float64) -> float64:
        pass

    fn pick[T](left: T, right: T) -> T:
        pass

class Square(Shape):
    override fn scaled(factor: float64) -> float64:
        return factor * 2.0

    override fn pick[T](left: T, right: T) -> T:
        return left

fn scale(shape: Shape) -> float64:
    return shape.scaled(3.0)

fn pick(shape: Shape) -> int32:
    return shape.pick(1, 2)
""")

    binding.parse_assembly(ir_text).verify()


def test_protocol_witness_of_abstract_class_dispatches_through_vtable() -> None:
    """Coverage program: docs/examples/02-intermediate/11b-abstract-classes.sl."""
    ir_text = _generate("""protocol Source:
    fn fetch(self) -> int32:
        ...

abstract class Base:
    fn fetch(self) -> int32:
        pass

class Concrete(Base):
    override fn fetch(self) -> int32:
        return 7

fn use(s: Source) -> int32:
    return s.fetch()

fn main() -> None:
    let b: Base = Concrete()
    print(use(b))
""")

    binding.parse_assembly(ir_text).verify()
    adapter = ir_text.split('define i32 @"sigil.protocol.Source.Base.fetch"', 1)[1].split("}", 1)[0]
    assert "sigil_vtable_lookup" in adapter
    assert '@"Base.fetch"' not in adapter


def test_calls_share_named_keys_and_keep_indexed_fast_path() -> None:
    """Coverage program: docs/examples/02-intermediate/11-classes.sl."""
    text = _generate("""class Base:
    fn read(self) -> int32:
        return 1

class Extra:
    n: int32 = 0

class Both(Base, Extra):
    override fn read(self) -> int32:
        return 2

fn twice(item: Base) -> int32:
    return item.read() + item.read()

fn main() -> None:
    print(twice(Both()))
""")
    binding.parse_assembly(text).verify()
    assert text.count(' = private constant [5 x i8] c"read') == 1
    assert "vtable_indexed" in text and "vtable_named" in text
    assert "sigil_vtable_lookup" in text
