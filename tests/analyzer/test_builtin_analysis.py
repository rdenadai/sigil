"""Analyzer tests for the built-in functions.

The analyzer registers the builtins with CALLABLE placeholders and
bypasses `_bind_call_arguments` for them so the codegen can dispatch on
the argument type. These tests guard the bypass: wrong arity must still
raise a semantic error.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("builtins.sl", dedent(source).splitlines()).tokenize()
    ast = Parser(tokens).parse()
    return SemanticAnalyzer(ast).analyze()


def test_min_with_one_argument_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = min(3)
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


@pytest.mark.parametrize("literal", ["b''", "b'AB'"])
def test_byte_literal_must_decode_to_one_byte(literal: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                let value: byte = {literal}
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_min_with_three_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = min(3, 4, 5)
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_max_with_no_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = max()
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_abs_with_two_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = abs(3, 4)
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_len_with_no_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let n: int32 = len()
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_print_with_no_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                print()
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("expression", "expected_type"),
    (
        ("len(1)", "len"),
        ("abs(true)", "abs"),
        ("range('x')", "range"),
        ("min(1, true)", "min"),
    ),
)
def test_builtin_rejects_invalid_argument_types(expression: str, expected_type: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                let value = {expression}
            """
        )
    assert any(expected_type in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("step", ["0", "0x0", "0b0", "0o0"])
def test_range_rejects_zero_step(step: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                for value in range(0, 3, {step}):
                    print(value)
            """
        )
    assert any("step" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("step", ["0x2", "0b10", "0o2"])
def test_range_accepts_prefixed_nonzero_step(step: str) -> None:
    analyze(f"let numbers = range(0, 10, {step})")


@pytest.mark.parametrize("expression", ("int32(complex(1.0, 2.0))", "bool(complex(1.0, 2.0))"))
def test_complex_rejects_unsupported_casts(expression: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                let value = {expression}
            """
        )
    assert any("cast" in str(item).lower() for item in error.value.exceptions)


def test_map_iteration_is_rejected_until_codegen_supports_it() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                for key, value in {'a': 1}:
                    print(value)
            """
        )
    assert any("map" in str(item).lower() for item in error.value.exceptions)


def test_string_iteration_binds_single_value_as_char() -> None:
    analyze(
        """
        fn main() -> None:
            for value in 'abc':
                let scalar: char = value
        """
    )


@pytest.mark.parametrize("expression", ("range(int8(3))", "range(byte(3))", "range(0, int8(3))"))
def test_range_rejects_integers_other_than_int32_and_int64(expression: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                for value in {expression}:
                    print(value)
            """
        )
    assert any("int32" in str(item) or "range" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("expression", "element"),
    (
        ("range(len(values))", "int64"),
        ("range(0, len(values), 2)", "int64"),
        ("range(start, len(values))", "int64"),
        ("range(start, 3)", "int32"),
    ),
)
def test_range_with_an_int64_bound_is_an_int64_range(expression: str, element: str) -> None:
    # Coverage: docs/examples/02-intermediate/09-ranges.sl
    tokens = Lexer(
        "builtins.sl",
        dedent(
            f"""
            fn main() -> None:
                let values: list[int32] = [1, 2, 3]
                let start: int32 = 0
                let numbers = {expression}
            """
        ).splitlines(),
    ).tokenize()
    ast = Parser(tokens).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    assert str(analysis["node_types"][id(_find_call_node(ast, "range"))]) == f"range[{element}]"


def test_generic_len_rejects_unconstrained_type_parameter() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn length[T](value: T) -> int32:
                return len(value)
            """
        )
    assert any("len" in str(item) for item in error.value.exceptions)


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_accepts_tuples_strings_and_classes_with_a_len_method() -> None:
    analyze(
        """
        class Shelf:
            pub fn len(self) -> int64:
                return 2

        fn main() -> None:
            let shelf = Shelf()
            let total: int64 = len((1, 'a')) + 'abc'.len() + len(shelf) + len(Shelf())
        """
    )


@pytest.mark.parametrize(
    ("method", "message"),
    (
        ("", "len does not support argument type Shelf"),
        (
            "    pub fn len(self) -> int32:\n        return 2\n",
            "len needs 'Shelf.len' to be a method len(self) -> int64",
        ),
        (
            "    pub fn len(self, extra: int64) -> int64:\n        return extra\n",
            "len needs 'Shelf.len' to be a method len(self) -> int64",
        ),
    ),
)
def test_len_rejects_a_class_without_a_len_method(method: str, message: str) -> None:
    # Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"class Shelf:\n    pub size: int64 = 0\n{method}\nfn main() -> None:\n    print(len(Shelf()))\n")
    errors = [item for item in error.value.exceptions if message in str(item)]
    assert errors and errors[0].code == "E0307"


@pytest.mark.parametrize("expression", ("abs(complex(1.0, 2.0))", "min(complex(1.0, 2.0), complex(2.0, 3.0))"))
def test_complex_rejects_unsupported_numeric_builtins(expression: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> None:
                let value = {expression}
            """
        )
    assert any("complex" in str(item).lower() or "numeric" in str(item).lower() for item in error.value.exceptions)


def _find_call_node(root, name: str):
    """Walk an AST subtree and return the first node whose value is `name`.

    Mirrors the helper in tests/conftest.py but recurses into dict-shaped
    nodes as well as ASTNode objects.
    """
    from src.parser.schema import ASTType

    stack = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            node_type = node.get("type")
            if node_type == ASTType.CALL_EXPRESSION and node.get("value") == name:
                return node
            stack.extend(node.get("children", []) or [])
            body = node.get("body")
            if isinstance(body, list):
                stack.extend(body)
            continue
        if node.type == ASTType.CALL_EXPRESSION and node.value == name:
            return node
        stack.extend(getattr(node, "children", []) or [])
        body = getattr(node, "body", None)
        if isinstance(body, list):
            stack.extend(body)
    raise StopIteration(f"No call to {name} found")


def test_abs_inferred_type_matches_first_argument() -> None:
    """abs returns the first argument's type. Verify the metadata is set."""
    from src.analyzer.types import INT64

    tokens = Lexer(
        "builtins.sl",
        dedent(
            """
            fn main() -> None:
                let x: int64 = 0
                let v = abs(x)
            """
        ).splitlines(),
    ).tokenize()
    ast = Parser(tokens).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    node_types = analysis["node_types"]
    abs_node = _find_call_node(ast, "abs")
    assert node_types[id(abs_node)] == INT64


def test_len_inferred_type_is_int64() -> None:
    """len always returns int64 regardless of argument type."""
    from src.analyzer.types import INT64

    tokens = Lexer(
        "builtins.sl",
        dedent(
            """
            fn main() -> None:
                let xs: list[int32] = [1, 2, 3]
                let n = len(xs)
            """
        ).splitlines(),
    ).tokenize()
    ast = Parser(tokens).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    node_types = analysis["node_types"]
    len_node = _find_call_node(ast, "len")
    assert node_types[id(len_node)] == INT64


def test_min_inferred_type_matches_first_argument() -> None:
    from src.analyzer.types import FLOAT32

    tokens = Lexer(
        "builtins.sl",
        dedent(
            """
            fn main() -> None:
                let a: float32 = 1.5
                let b: float32 = 0.5
                let v = min(a, b)
            """
        ).splitlines(),
    ).tokenize()
    ast = Parser(tokens).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    node_types = analysis["node_types"]
    min_node = _find_call_node(ast, "min")
    assert node_types[id(min_node)] == FLOAT32


@pytest.mark.parametrize("call", ["min(a=1, b=2)", "max(1, b=2)", "abs(x=2)", "len(x=[1])", "print(value=1)"])
def test_builtin_rejects_a_named_argument(call: str) -> None:
    # Coverage program: docs/examples/01-basics/08-builtins-and-casts.sl
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"fn main() -> None:\n    {call}\n")
    assert [item.message for item in error.value.exceptions] == [f"'{call.split('(')[0]}' takes no named arguments"]


@pytest.mark.parametrize(
    "statement",
    [
        "len",
        "print",
        "spawn",
        "let g = len",
        "let g: Callable[string, int64] = len",
        "f := len",
        "let items = [len]",
        "let pair = (1, len)",
        "let table = {'a': len}",
        "let both = any(1, len)",
        "let g = lambda => len",
        "let g = true ? 1 : len",
        "print(len)",
        "print(`{len}`)",
        "print(apply(len))",
        "print([1] |> transform(abs) |> to_list)",
        "len |> print",
        "print(1 == len)",
        "match len:\n        _ => print(1)",
        "return len",
    ],
)
def test_a_builtin_is_not_a_value(statement: str) -> None:
    # Coverage program: docs/examples/01-basics/08-builtins-and-casts.sl
    source = f"""fn apply(f: Callable[string, int64]) -> int64:
    return f('ab')
fn run(f: Callable[string, int64]) -> Callable[string, int64]:
    {statement}
    return f
"""
    name = next(name for name in ("spawn", "abs", "len", "print") if name in statement)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    [found] = error.value.exceptions
    assert (found.message, found.code) == (f"'{name}' can only be called: it is not a value", "E0371")
    assert found.line == 4


def test_a_builtin_name_can_be_a_stage_or_a_variable() -> None:
    analyze(
        """
        fn main() -> None:
            [1, 2] |> len |> print
            let f = lambda text: string => len(text)
            print(f('ab'))
            let len = 3
            print(len)
        """
    )
