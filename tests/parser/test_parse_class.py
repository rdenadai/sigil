from textwrap import dedent

import pytest

from src.lexer import (
    Lexer,
)
from src.parser import (
    ASTType,
    Parser,
)


def test_parse_simple_class_example():
    code = dedent(
        """
        class Point:
            pub x: float64
            pub y: float64

            fn new(x: float64, y: float64) -> Point:
                self.x = x
                self.y = y

            fn move(dx: float64, dy: float64) -> None:
                self.x = self.x + dx
                self.y = self.y + dy
        
            fn display() -> None:
                print(`Point({self.x}, {self.y})`)
        
        fn main() -> None:
            let p: Point = Point(3.0, 4.0)
            p.move(1.0, 2.0)
            p.display()
        """
    )

    lexer = Lexer(filename="simple_class_example.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    ast = parser.parse()

    # Structural assertions (H7+H8 fixes re-tokenize interpolation with member
    # access; exact column/token positions are not part of the contract here).
    from conftest import find_first

    cls = find_first(ast, ASTType.CLASS_DECLARATION)
    assert cls is not None and cls.value == "Point"
    methods = [c for c in cls.children if hasattr(c, "type") and c.type == ASTType.CLASS_METHOD]
    method_names = sorted(str(getattr(m.value, "fn", m.value).name) for m in methods)
    assert method_names == ["display", "move", "new"]
    display = next(m for m in methods if getattr(m.value, "fn", m.value).name == "display")
    call = find_first(display, ASTType.CALL_EXPRESSION)
    assert call is not None and call.value == "print"
    template = find_first(call, ASTType.STRING_TEMPLATE)
    assert template is not None
    top_level_members = [c for c in template.children if hasattr(c, "type") and c.type == ASTType.CLASS_MEMBER_ACCESS]
    member_pairs = {(m.value, m.children[-1].value) for m in top_level_members}
    assert ("self", "x") in member_pairs
    assert ("self", "y") in member_pairs
    main = find_first(ast, ASTType.MAIN_DECLARATION)
    assert main is not None


def test_instance_method_accepts_self_receiver():
    code = dedent(
        """
        class Person:
            pub name: string

            fn greeting(self) -> string:
                return `Hello {self.name}`
        """
    )

    tokens = Lexer(filename="class_self.sigil", lines=code.splitlines()).tokenize()
    ast = Parser(tokens).parse()

    class_node = ast["body"][0]
    method = next(child for child in class_node.children if child.type == ASTType.CLASS_METHOD)
    assert method.value.fn.params[0].name == "self"


def test_regular_function_rejects_self_receiver():
    code = "fn greeting(self) -> string:\n    return 'hello'\n"
    tokens = Lexer(filename="regular_self.sigil", lines=code.splitlines()).tokenize()

    with pytest.raises(ExceptionGroup):
        Parser(tokens).parse()


def test_static_method_rejects_self_receiver():
    code = dedent(
        """
        class Math:
            static fn add(self, value: int32) -> int32:
                return value
        """
    )
    tokens = Lexer(filename="static_self.sigil", lines=code.splitlines()).tokenize()

    with pytest.raises(ExceptionGroup):
        Parser(tokens).parse()


def test_class_attribute_accepts_generic_annotation():
    code = "class Box:\n    pub value: Option[int32] = None\n"

    ast = Parser(Lexer(filename="generic_class.sigil", lines=code.splitlines()).tokenize()).parse()

    attribute = ast["body"][0].children[0]
    assert attribute.value.declared_type.type == ASTType.GENERIC_TYPE


def test_super_member_call_parses_in_class_method():
    code = dedent(
        """
        class Child(Parent):
            fn describe(self) -> string:
                return super.describe()
        """
    )
    tokens = Lexer(filename="class_super.sigil", lines=code.splitlines()).tokenize()

    ast = Parser(tokens).parse()

    method = next(child for child in ast["body"][0].children if child.type == ASTType.CLASS_METHOD)
    from conftest import find_first

    call = find_first(method, ASTType.CALL_EXPRESSION)
    assert call is not None and call.value == "describe"


def test_direct_super_constructor_call_parses_in_class_method():
    """Parse a direct named-argument super constructor call."""
    code = dedent(
        """
        class Child(Parent):
            fn new(value: int32):
                super(value=value)
        """
    )

    ast = Parser(Lexer(filename="class_super_constructor.sigil", lines=code.splitlines()).tokenize()).parse()

    method = next(child for child in ast["body"][0].children if child.type == ASTType.CLASS_METHOD)
    from conftest import find_first

    call = find_first(method, ASTType.CALL_EXPRESSION)
    assert call is not None and call.value == "super"


def test_super_member_call_parses_inside_template():
    code = dedent(
        """
        class Child(Parent):
            fn describe(self) -> string:
                return `{super.describe()} child`
        """
    )
    tokens = Lexer(filename="class_super_template.sigil", lines=code.splitlines()).tokenize()

    ast = Parser(tokens).parse()

    from conftest import find_first

    method = next(child for child in ast["body"][0].children if child.type == ASTType.CLASS_METHOD)
    call = find_first(method, ASTType.CALL_EXPRESSION)
    assert call is not None and call.value == "describe"


@pytest.mark.parametrize(
    "modifiers",
    ["override static", "static override", "pub static", "static pub", "override pub", "pub override"],
)
def test_member_modifiers_parse_in_any_order(modifiers: str):
    code = f"class Base:\n    {modifiers} fn make() -> int32:\n        return 1\n"

    ast = Parser(Lexer(filename="modifiers.sigil", lines=code.splitlines()).tokenize()).parse()

    method = ast["body"][0].children[0].value
    words = set(modifiers.split())
    assert (method.is_override, method.is_static, method.is_pub) == (
        "override" in words,
        "static" in words,
        "pub" in words,
    )


@pytest.mark.parametrize(
    ("member", "message"),
    [
        ("pub pub fn make() -> int32:\n        return 1", "Duplicate modifier 'pub'"),
        ("const fn make() -> int32:\n        return 1", "'const' cannot modify a method"),
        ("override size: int32 = 1", "'override' cannot modify an attribute"),
    ],
)
def test_member_modifier_misuse_is_rejected(member: str, message: str):
    code = f"class Base:\n    {member}\n"
    tokens = Lexer(filename="modifiers.sigil", lines=code.splitlines()).tokenize()

    with pytest.raises(ExceptionGroup) as caught:
        Parser(tokens).parse()

    assert any(message in str(error) for error in caught.value.exceptions)


@pytest.mark.parametrize(
    "code",
    [
        "class Grid:\n    fn set(self, at: int32) -> None:\n        return\n",
        "class Grid:\n    pub static fn set(at: int32) -> None:\n        return\n",
        "protocol Grid:\n    fn set(self, at: int32) -> None:\n        ...\n",
        "fn change(grid: Option[Grid]) -> None:\n    grid?.set(1)\n",
        "class Dice:\n    pub fn float(self) -> float64:\n        return 0.5\n",
        "class Tables:\n    pub fn migrate(self) -> None:\n        self.migrate()\n",
        "class Dice:\n    pub fn bool(self) -> bool:\n        return self.float() > 0.5\n",
        "protocol Dice:\n    fn float(self) -> float64\n",
        "class Route:\n    pub fn match(self) -> bool:\n        return self.match()\n",
        "protocol Route:\n    fn handle(self) -> string\n",
        "fn show(route: Route) -> int32:\n    return match route.match():\n        true => 1\n        _ => 2\n",
    ],
)
def test_a_method_can_have_the_name_of_a_reserved_word(code: str):
    # docs/examples/02-intermediate/23-persistent-collections.sl, 26-random.sl, and 30-regular-expressions.sl
    Parser(Lexer(filename="grid.sigil", lines=code.splitlines()).tokenize()).parse()


@pytest.mark.parametrize("name", ["set", "bool", "float", "match", "handle"])
def test_a_function_cannot_have_the_name_of_a_reserved_word(name: str):
    code = f"fn {name}(at: int32) -> None:\n    return\n"

    with pytest.raises(ExceptionGroup):
        Parser(Lexer(filename="grid.sigil", lines=code.splitlines()).tokenize()).parse()
