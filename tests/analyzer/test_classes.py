from pathlib import Path

import pytest

from conftest import find_all
from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import ASTType, Parser
from tests.analyzer.purity.programs import analyze, errors


def test_documented_classes_example_analyzes() -> None:
    path = Path("docs/examples/02-intermediate/11-classes.sl")
    ast = Parser(Lexer(str(path), path.read_text().splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["body"]


def test_static_method_call_does_not_consume_receiver_parameter() -> None:
    source = """class Math:
    static fn identity(value: int32) -> int32:
        return value

fn main() -> None:
    let value: int32 = Math.identity(1)
"""
    ast = Parser(Lexer("static.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_class_method_preserves_generic_return_type() -> None:
    source = """class Box:
    static fn empty() -> Option[int32]:
        return None

fn main() -> None:
    let value: Option[int32] = Box.empty()
"""
    ast = Parser(Lexer("generic_return.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_sibling_bases_may_declare_same_named_static_methods() -> None:
    # docs/examples/02-intermediate/11-classes.sl: static methods do not share a dispatch slot.
    source = """class Left:
    static fn value() -> int32:
        return 3

class Right:
    static fn value() -> string:
        return 'right'

class Child(Left, Right):
    marker: int32 = 0

fn main() -> None:
    let value: int32 = Child.value()
"""
    ast = Parser(Lexer("c3_static.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_instance_cannot_call_static_method() -> None:
    source = """class Math:
    static fn identity(value: int32) -> int32:
        return value

fn main() -> None:
    let math: Math = Math()
    let value: int32 = math.identity(1)
"""
    ast = Parser(Lexer("static_instance.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "must be called on its class" in str(excinfo.value.exceptions[0])


def test_abstract_class_may_declare_bodyless_method() -> None:
    source = """abstract class Shape:
    fn area(self) -> float64:
        pass

fn area_of(shape: Shape) -> float64:
    return shape.area()
"""
    ast = Parser(Lexer("abstract.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_concrete_class_must_implement_abstract_method() -> None:
    source = """abstract class Shape:
    fn area(self) -> float64:
        ...

class Circle(Shape):
    radius: float64
"""
    ast = Parser(Lexer("missing_abstract.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(SemanticError) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "does not implement abstract method 'area'" in str(excinfo.value)


def test_concrete_class_rejects_bodyless_method() -> None:
    source = """class Shape:
    fn area(self) -> float64:
        pass
"""
    ast = Parser(Lexer("concrete_stub.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()

    assert "only valid in abstract classes" in str(excinfo.value.exceptions[0])


def test_abstract_class_can_be_completed_by_concrete_override() -> None:
    source = """abstract class Shape:
    fn area(self) -> float64:
        return

class Circle(Shape):
    radius: float64

    override fn area(self) -> float64:
        return self.radius
"""
    ast = Parser(Lexer("complete_abstract.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_abstract_subclass_may_defer_obligation_to_concrete_descendant() -> None:
    source = """abstract class Shape:
    fn area(self) -> float64:
        pass

abstract class PartialShape(Shape):
    fn describe(self) -> string:
        return 'partial'

class Circle(PartialShape):
    radius: float64

    override fn area(self) -> float64:
        return self.radius
"""
    ast = Parser(Lexer("abstract_chain.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_abstract_class_cannot_be_constructed() -> None:
    source = """abstract class Shape:
    fn area(self) -> float64:
        pass

fn main() -> None:
    let shape = Shape()
"""
    ast = Parser(Lexer("construct_abstract.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "abstract" in str(excinfo.value.exceptions[0]).lower()


def test_abstract_class_new_cannot_be_called() -> None:
    source = """abstract class Shape:
    fn new() -> Shape:
        return self

    fn area(self) -> float64:
        pass

fn main() -> None:
    let shape = Shape.new()
"""
    ast = Parser(Lexer("abstract_new.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "abstract" in str(excinfo.value.exceptions[0]).lower()


def test_abstract_static_method_is_rejected() -> None:
    source = """abstract class Shape:
    static fn area() -> float64:
        pass
"""
    ast = Parser(Lexer("abstract_static.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "cannot be static" in str(excinfo.value.exceptions[0])


def test_abstract_constructor_stub_is_rejected() -> None:
    source = """abstract class Shape:
    fn new() -> Shape:
        pass
"""
    ast = Parser(Lexer("abstract_constructor.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "Constructor 'new' cannot be abstract" in str(excinfo.value.exceptions[0])


def test_generic_abstract_method_is_allowed() -> None:
    source = """abstract class Mapper:
    fn transform[T](self, value: T) -> T:
        pass
"""
    ast = Parser(Lexer("generic_abstract.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_generic_abstract_method_override_and_assignment_are_valid() -> None:
    source = """abstract class Mapper[T]:
    fn transform[U](self, value: U) -> U:
        pass

class IntMapper(Mapper[int32]):
    override fn transform[U](self, value: U) -> U:
        return value

fn use(mapper: Mapper[int32]) -> int32:
    return mapper.transform[int32](7)

fn main() -> int32:
    let mapper: Mapper[int32] = IntMapper()
    return use(mapper)
"""
    ast = Parser(Lexer("generic_abstract_complete.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_generic_abstract_method_cannot_be_overridden_by_nongeneric_method() -> None:
    source = """abstract class Base:
    fn convert[T](self) -> int32:
        pass

class Invalid(Base):
    override fn convert(self) -> int32:
        return 1
"""
    ast = Parser(Lexer("generic_override_mismatch.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "incompatible signature" in str(excinfo.value.exceptions[0])


def test_collection_field_default_counts_as_a_default() -> None:
    # docs/examples/02-intermediate/11-classes.sl: a list default is a default like a scalar one.
    source = """class Shelf:
    items: list[int32] = []
    names: list[string] = ['a']

fn main() -> None:
    let shelf: Shelf = Shelf()
"""
    ast = Parser(Lexer("shelf.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []
    empty = next(node for node in find_all(ast, ASTType.LIST_LITERAL) if not node.children)
    assert str(result["node_types"][id(empty)]) == "list[int32]"


@pytest.mark.parametrize(
    ("bases", "message"),
    [
        (
            "class A:\n    pub v: int32 = 1\n\nclass C:\n    pub v: string = 'x'\n\nclass D(A, C):\n",
            "Class 'D' inherits field 'v' as int32 from 'A' and as string from 'C'",
        ),
        (
            "class A:\n    pub const LIMIT: int32 = 1\n\nclass C:\n    pub LIMIT: int32 = 2\n\nclass D(A, C):\n",
            "Class 'D' inherits field 'LIMIT' as a constant from 'A' and as a variable from 'C'",
        ),
        (
            "class Box[T]:\n    pub items: list[T] = []\n\nclass A(Box[int32]):\n    pub a: int32 = 1\n\n"
            "class C(Box[string]):\n    pub c: int32 = 1\n\nclass D(A, C):\n",
            "Class 'D' inherits from both Box[int32] and Box[string]",
        ),
    ],
)
def test_bases_that_need_two_layouts_for_one_part_are_rejected(bases: str, message: str) -> None:
    # docs/examples/02-intermediate/15-constructors-and-c3.sl: one object holds the fields of every base.
    source = f"{bases}    pub d: int32 = 2\n\nfn main() -> None:\n    print(D().d)\n"
    ast = Parser(Lexer("bases.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(SemanticError) as raised:
        SemanticAnalyzer(ast).analyze()

    assert (raised.value.code, raised.value.message) == ("E0377", message)


@pytest.mark.parametrize("value", ["Low()", "Generic[string]()"])
@pytest.mark.parametrize("target", ["Root", "Option[Root]", "Union[Root, int32]"])
def test_a_subclass_converts_to_a_distant_base(target: str, value: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl: a value of a subclass is a value of all its bases.
    source = f"""class Root:
    pub r: int32 = 1

class Middle(Root):
    pub m: int32 = 2

class Low(Middle):
    pub l: int32 = 3

class Generic[T](Middle):
    pub items: list[T] = []

fn take(value: {target}) -> None:
    return

fn main() -> None:
    take({value})
"""
    ast = Parser(Lexer("distant.sl", source.splitlines()).tokenize()).parse()

    assert SemanticAnalyzer(ast).analyze()["diagnostics"] == []


# docs/examples/02-intermediate/11-classes.sl
@pytest.mark.parametrize("second", ["pub tag: string", "tag: int32"])
def test_a_class_declares_a_field_once(tmp_path: Path, second: str) -> None:
    fields = f"class Item:\n    pub tag: string\n    {second}\n"
    source = f"{fields}    fn new(self, tag: string) -> None:\n        self.tag = tag\n"
    assert errors(tmp_path, source) == [("E0360", 3, "Field 'tag' already declared")]


def test_a_subclass_declares_the_field_of_its_parent_again(tmp_path: Path) -> None:
    analyze(tmp_path, "class Item:\n    pub tag: int32 = 1\n\nclass Child(Item):\n    pub tag: int32 = 2\n")


FIELD = "    pub tag: string = ''\n"
METHOD = "    fn tag(self) -> string:\n        return 'm'\n"


@pytest.mark.parametrize(
    ("source", "error"),
    [
        (f"class A:\n{FIELD}{METHOD}", ("E0360", 3, "Member 'tag' already declared")),
        (f"class A:\n{METHOD}{FIELD}", ("E0360", 4, "Member 'tag' already declared")),
        (f"class A:\n{METHOD}{METHOD}", ("E0360", 4, "Method 'tag' already declared")),
        (f"class A:\n{FIELD}class B(A):\n    pub n: int32 = 1\nclass C(B):\n{METHOD}", ("E0377", 6, "A")),
        (f"class C(A):\n{FIELD}class A:\n{METHOD}", ("E0377", 2, "A")),
    ],
)
def test_a_field_and_a_method_share_one_name(tmp_path: Path, source: str, error: tuple[str, int, str]) -> None:
    code, line, message = error
    message = message if code == "E0360" else f"Member 'tag' hides a member of '{message}'"
    assert errors(tmp_path, source) == [(code, line, message)]


def test_two_bases_do_not_mix_a_field_and_a_method(tmp_path: Path) -> None:
    source = f"class A:\n{FIELD}class B:\n{METHOD}class C(A, B):\n    pub n: int32 = 1\n"
    assert errors(tmp_path, source) == [("E0377", 6, "'tag' is a field of 'A' and a method of 'B'")]


@pytest.mark.parametrize("field", ["size", "pub size", "pub const size"])
def test_a_field_without_a_type_is_an_error(tmp_path: Path, field: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    assert errors(tmp_path, f"class A:\n    {field}\n") == [("E0373", 2, "Class field 'size' requires a type")]


@pytest.mark.parametrize("body", ["pass", "...", "pass\n    pub size: int32 = 1", "pub pass: int32 = 1"])
def test_pass_declares_no_member(tmp_path: Path, body: str) -> None:
    # docs/examples/02-intermediate/11b-abstract-classes.sl
    analyze(tmp_path, f"class A:\n    {body}\n\nclass B(A):\n    pass\n\nlet made: A = B()\n")


def test_a_subclass_with_only_pass_keeps_the_constructor(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11b-abstract-classes.sl
    base = "class Hat:\n    pub n: int32\n\n    fn new(self, n: int32):\n        self.n = n\n\n"
    analyze(tmp_path, f"{base}class A(Hat):\n    pass\n\nprint(A(1).n)\n")
