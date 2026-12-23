from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.types import RangeType
from src.lexer import Lexer, TokenAnnotationTypes
from src.parser import Parser
from src.parser.schema import ASTType


def test_simple_analyzer_var_declaration():
    code = dedent(
        """\
        fn main() -> None:
            let a: int32 = 3
        """
    )

    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.INT32
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True


def test_simple_analyzer_const_declaration():
    code = dedent(
        """\
        fn main() -> None:
            const a: int32 = 3
        """
    )

    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.INT32
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is False
    assert scope.lookup("a").is_initialized is True


def test_simple_analyzer_const_declaration_no_initialization():
    code = dedent(
        """\
        fn main() -> None:
            const a: int32
        """
    )

    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.INT32
    assert scope.lookup("a").value == "0"
    assert scope.lookup("a").is_mutable is False
    assert scope.lookup("a").is_initialized is True


def test_simple_analyzer_const_declaration_no_type():
    code = dedent(
        """\
        fn main() -> None:
            const a = 3
        """
    )

    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.INT32
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is False
    assert scope.lookup("a").is_initialized is True


@pytest.mark.parametrize(
    "code, error_message",
    [
        (
            dedent(
                """\
            fn main() -> None:
                let a: int8 = 300
            """
            ),
            "SemanticError: Value 300 out of range for int8 at line 2, column 9",
        ),
        (
            dedent(
                """\
            fn main() -> None:
                let a: int32 = 3000000000
            """
            ),
            "SemanticError: Value 3000000000 out of range for int32 at line 2, column 9",
        ),
        (
            dedent(
                """\
            fn main() -> None:
                let a: int64 = 10000000000000000000
            """
            ),
            "SemanticError: Value 10000000000000000000 out of range for int64 at line 2, column 20",
        ),
        (
            dedent(
                """\
            fn main() -> None:
                let a: int32 = 3.5
            """
            ),
            "TypeMismatchError: Cannot assign float32 to int32 at line 2, column 9",
        ),
    ],
)
def test_simple_analyzer_var_declaration_check_types(code, error_message):
    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == error_message


@pytest.mark.parametrize(
    "code, error_message",
    [
        (
            dedent(
                """\
            fn main() -> None:
                let a: int32 = 3.5
            """
            ),
            "TypeMismatchError: Cannot assign float32 to int32 at line 2, column 9",
        ),
        (
            dedent(
                """\
            fn main() -> None:
                let a: int8 = 3.5
            """
            ),
            "TypeMismatchError: Cannot assign float32 to int8 at line 2, column 9",
        ),
        (
            dedent(
                """\
            fn main() -> None:
                let a: float64 = 1.8e309
            """
            ),
            "SemanticError: Value 1.8e309 out of range for float64 at line 2, column 22",
        ),
        (
            dedent(
                """\
            fn main() -> None:
                let a: float32 = 3.5e39
            """
            ),
            "SemanticError: Value 3.5e39 out of range for float32 at line 2, column 22",
        ),
    ],
)
def test_simple_analyzer_var_declaration_float_types(code, error_message):
    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == error_message


def test_simple_analyzer_var_declaration_more_then_one():
    code = dedent(
        """\
        fn main() -> None:
            let a: int32 = 3
            let b: float64 = 3.5
            const c: int8 = 100
        """
    )

    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.INT32
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == TokenAnnotationTypes.FLOAT64
    assert scope.lookup("b").value == "3.5"
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True

    assert scope.lookup("c").name == "c"
    assert scope.lookup("c").type == TokenAnnotationTypes.INT8
    assert scope.lookup("c").value == "100"
    assert scope.lookup("c").is_mutable is False
    assert scope.lookup("c").is_initialized is True


def test_simple_analyzer_var_declaration_sample_var_more_than_one_error():
    code = dedent(
        """\
        fn main() -> None:
            let a: int32 = 3
            let a: float64 = 3.5
        """
    )

    lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == "SemanticError: Variable 'a' already declared in this scope at line 3, column 9"


def test_simple_analyzer_const_declaration_assign_after_declaration_error():
    code = dedent(
        """\
        fn main() -> None:
            const a: int32 = 3
            a = 5
        """
    )

    lexer = Lexer(
        filename="simple_analyzer_const_declaration_assign_after_declaration_error.sigil", lines=code.splitlines()
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == "SemanticError: Cannot assign to constant variable 'a' at line 3, column 5"


def test_range_in_for_types_loop_var_as_int32() -> None:
    """`for i in 0..10` types `i` as int32 (or promoted int) and the range itself."""
    src = "fn main() -> None:\n    for i in 0..10:\n        print(i)\n"
    ast = Parser(Lexer(filename="t.sl", lines=src.splitlines()).tokenize()).parse()
    result = SemanticAnalyzer(ast).analyze()

    loop = next(node for node in result["body"][0].children if node.type == ASTType.FOR_STATEMENT)
    assert isinstance(result["node_types"][id(loop.children[1])], RangeType)
    assert result["node_types"][id(loop.children[0])] == result["node_types"][id(loop.children[1])].element


def test_range_with_non_integer_bound_errors() -> None:
    """Range bounds must be integers; `0..'a'` is a type error."""
    src = "fn main() -> None:\n    for i in 0..'a':\n        print(i)\n"
    ast = Parser(Lexer(filename="t.sl", lines=src.splitlines()).tokenize()).parse()
    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert any(isinstance(error, TypeMismatchError) for error in excinfo.value.exceptions)


def test_range_first_class_assignment() -> None:
    """`let r = 0..10` is accepted (first-class expression), r is a range."""
    src = "fn main() -> None:\n    let r = 0..10\n"
    ast = Parser(Lexer(filename="t.sl", lines=src.splitlines()).tokenize()).parse()
    result = SemanticAnalyzer(ast).analyze()
    declaration = result["body"][0].children[0]

    assert isinstance(result["node_types"][id(declaration)], RangeType)


@pytest.mark.parametrize("literal", ["2147483648", "5000000000", "-5000000000"])
def test_binding_without_annotation_takes_the_type_of_a_wide_literal(parse, literal: str) -> None:
    """Coverage program: docs/examples/01-basics/03-primitive-types.sl."""
    SemanticAnalyzer(parse(f"fn main() -> None:\n    let a = {literal}\n    let b: int64 = a\n")).analyze()
    with pytest.raises(ExceptionGroup, match="errors occurred"):
        SemanticAnalyzer(
            parse(f"fn main() -> None:\n    let a = {literal}\n    let b: int32 = a\n    print(b)\n")
        ).analyze()


@pytest.mark.parametrize(
    ("declaration", "valid"),
    [
        ("let source: int64 = 5\n    let target: int32 = source", False),
        ("const source: int64 = 5\n    let target: int32 = source", True),
        ("let target: int32 = 2 + 3", True),
        ("let target: int8 = -3", True),
        ("let target: int8 = 100 + 100", False),
    ],
)
def test_only_fixed_integers_narrow_to_the_declared_type(parse, declaration: str, valid: bool) -> None:
    """Coverage program: docs/examples/01-basics/03-primitive-types.sl."""
    analyzer = SemanticAnalyzer(parse(f"fn main() -> None:\n    {declaration}\n"))
    if valid:
        analyzer.analyze()
    else:
        with pytest.raises((ExceptionGroup, SemanticError)):
            analyzer.analyze()
