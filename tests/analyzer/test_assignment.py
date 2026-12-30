from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer, TokenAnnotationTypes
from src.parser import Parser


@pytest.mark.parametrize("target", ["compute", "Counter"])
def test_assignment_requires_a_variable(parse, target: str) -> None:
    ast = parse(f"""fn compute() -> int32:
    return 1
class Counter:
    value: int32 = 0
fn main() -> None:
    {target} := 2
""")

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()

    assert any(f"Cannot assign to non-variable '{target}'" in str(item) for item in error.value.exceptions)


def test_grouped_scalar_assignment_matches_bare_assignment(parse):
    ast = parse("""fn main() -> None:
    let wide: int64 = 0
    let narrow: int32 = 7
    (wide) := narrow
""")
    SemanticAnalyzer(ast).analyze()


def test_class_field_accepts_a_narrower_union(parse):
    ast = parse("""class Box:
    field: Union[bool, int32, string]
    fn new(field: Union[bool, int32, string]):
        let small: Union[int32, string] = 1
        self.field = small
    fn update(self, value: Union[int32, string]) -> None:
        self.field := value
fn main() -> None:
    let small: Union[int32, string] = 'x'
    let box = Box(true)
    box.field := small
""")
    SemanticAnalyzer(ast).analyze()


def test_record_union_map_key_rejects_unhashable_member(parse):
    ast = parse("""record Key:
    field: Union[bool, list[int32]]
fn main() -> None:
    let values: map[Key, int32] = {}
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("not hashable" in str(item) for item in error.value.exceptions)


def test_record_result_map_key_rejects_unhashable_member(parse):
    ast = parse("""record Key:
    field: Result[bool, list[int32]]
fn main() -> None:
    let values: map[Key, int32] = {}
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("not hashable" in str(item) for item in error.value.exceptions)


def test_destructured_tuple_variable_rejects_stale_callable_default(parse):
    ast = parse("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    f := right
    let pair = (f,)
    const (snapshot,) = pair
    print(snapshot())
""")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_failed_match_guard_does_not_publish_stale_local_constant(parse):
    ast = parse("""fn main() -> None:
    let size = 3
    let unused = match 1:
        1 if size++ < 0 => size--
        _ => 0
    let (n,) = (size,)
    let values: array[int32, n] = ![1, 1, 1]
""")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_failed_match_guard_invalidates_constants_in_next_arm(parse):
    ast = parse("""fn main() -> None:
    let size: int32 = 127
    let small: int8 = 0
    let result = match 1:
        1 if size++ < 0 => 0
        _ => (small := size)
""")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_known_variable_value_does_not_narrow_an_assignment(parse):
    ast = parse("""fn main() -> None:
    let size: int32 = 0
    let small: int8 = 0
    let result = match (1, 2):
        (head, ...tail) if (size := 1) == 0 => 0
        _ => (small := size)
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Cannot assign int32 to int8" in str(item) for item in error.value.exceptions)


def test_match_preserves_constant_shared_by_all_outcomes(parse):
    ast = parse("""fn main() -> None:
    let size: int32 = 0
    let result = match (1, 2):
        (head, ...tail) if (size := 1) == 0 => 0
        _ => 0
    let (n,) = (size,)
    let values: array[int32, n] = ![42]
""")
    SemanticAnalyzer(ast).analyze()


def test_nested_function_restores_enclosing_integer_facts(parse):
    ast = parse("""let global_size = 3
fn first() -> None:
    global_size := 1
    let size = 3
    fn nested() -> int32:
        let snapshot = size
        return snapshot++
    let (length,) = (size,)
    let values: array[int32, length] = ![1, 2, 3]
fn second() -> None:
    let (length,) = (global_size,)
    let values: array[int32, length] = ![1, 2, 3]
""")
    SemanticAnalyzer(ast).analyze()


def test_exact_tuple_record_pattern_can_be_final(parse):
    ast = parse("""record Point:
    x: int32
fn main() -> None:
    let result = match (Point { x: 1 },):
        (Point { x },) => x
""")
    SemanticAnalyzer(ast).analyze()


def test_destructured_callable_alias_rejects_stale_default(parse):
    ast = parse("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    f := right
    const (snapshot,) = (f,)
    print(snapshot())
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("expects 1 arguments" in str(item) for item in error.value.exceptions)


# def test_simple_analyzer_var_declaration():
#     code = dedent(
#         """\
#         fn main() -> None:
#             let a: int32 = 3
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     analyzer.analyze()

#     scope = analyzer.scopes[0]
#     assert scope.lookup("a").name == "a"
#     assert scope.lookup("a").type == TokenAnnotationTypes.INT32
#     assert scope.lookup("a").value == "3"
#     assert scope.lookup("a").is_mutable is True
#     assert scope.lookup("a").is_initialized is True


# def test_simple_analyzer_const_declaration():
#     code = dedent(
#         """\
#         fn main() -> None:
#             const a: int32 = 3
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     analyzer.analyze()

#     scope = analyzer.scopes[0]
#     assert scope.lookup("a").name == "a"
#     assert scope.lookup("a").type == TokenAnnotationTypes.INT32
#     assert scope.lookup("a").value == "3"
#     assert scope.lookup("a").is_mutable is False
#     assert scope.lookup("a").is_initialized is True


# @pytest.mark.parametrize(
#     "code, error_message",
#     [
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: int8 = 300
#             """
#             ),
#             "SemanticError: Value 300 out of range for int8 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: int32 = 3000000000
#             """
#             ),
#             "SemanticError: Value 3000000000 out of range for int32 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: int64 = 10000000000000000000
#             """
#             ),
#             "SemanticError: Value 10000000000000000000 out of range for int64 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: int32 = 3.5
#             """
#             ),
#             "TypeMismatchError: Cannot assign float32 to int32 at line 2, column 8",
#         ),
#     ],
# )
# def test_simple_analyzer_var_declaration_check_types(code, error_message):
#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == error_message


# @pytest.mark.parametrize(
#     "code, error_message",
#     [
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: int32 = 3.5
#             """
#             ),
#             "TypeMismatchError: Cannot assign float32 to int32 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: int8 = 3.5
#             """
#             ),
#             "TypeMismatchError: Cannot assign float32 to int8 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: float64 = 1.8e309
#             """
#             ),
#             "SemanticError: Value 1.8e309 out of range for float64 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: float32 = 3
#             """
#             ),
#             "TypeMismatchError: Cannot assign int32 to float32 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> None:
#                 let a: float32 = 3.5e39
#             """
#             ),
#             "SemanticError: Value 3.5e39 out of range for float32 at line 2, column 8",
#         ),
#     ],
# )
# def test_simple_analyzer_var_declaration_float_types(code, error_message):
#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == error_message


# def test_simple_analyzer_var_declaration_more_then_one():
#     code = dedent(
#         """\
#         fn main() -> None:
#             let a: int32 = 3
#             let b: float64 = 3.5
#             const c: int8 = 100
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     analyzer.analyze()

#     scope = analyzer.scopes[0]
#     assert scope.lookup("a").name == "a"
#     assert scope.lookup("a").type == TokenAnnotationTypes.INT32
#     assert scope.lookup("a").value == "3"
#     assert scope.lookup("a").is_mutable is True
#     assert scope.lookup("a").is_initialized is True

#     assert scope.lookup("b").name == "b"
#     assert scope.lookup("b").type == TokenAnnotationTypes.FLOAT64
#     assert scope.lookup("b").value == "3.5"
#     assert scope.lookup("b").is_mutable is True
#     assert scope.lookup("b").is_initialized is True

#     assert scope.lookup("c").name == "c"
#     assert scope.lookup("c").type == TokenAnnotationTypes.INT8
#     assert scope.lookup("c").value == "100"
#     assert scope.lookup("c").is_mutable is False
#     assert scope.lookup("c").is_initialized is True


# def test_simple_analyzer_var_declaration_sample_var_more_than_one_error():
#     code = dedent(
#         """\
#         fn main() -> None:
#             let a: int32 = 3
#             let a: float64 = 3.5
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == "SemanticError: Variable 'a' already declared in this scope at line 3, column 8"


# def test_simple_analyzer_const_declaration_assign_after_declaration_error():
#     code = dedent(
#         """\
#         fn main() -> None:
#             const a: int32 = 3
#             a = 5
#         """
#     )

#     lexer = Lexer(
#         filename="simple_analyzer_const_declaration_assign_after_declaration_error.sigil", lines=code.splitlines()
#     )
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == "SemanticError: Cannot assign to constant variable 'a' at line 3, column 4"


def test_simple_analyzer_assignment_to_undefined_variable_error():
    code = dedent(
        """\
        fn main() -> None:
            a = 5
        """
    )

    lexer = Lexer(filename="simple_analyzer_assignment_to_undefined_variable_error.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == "SemanticError: Undefined variable 'a' at line 2, column 5"


def test_simple_analyzer_assignment_add_int_operation():
    code = dedent(
        """\
        fn main() -> None:
            let a: int32 = 3
            a := a + 2
        """
    )

    lexer = Lexer(filename="simple_analyzer_assignment_add_int_operation.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "INT32"
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True
    assert scope


def test_analyzer_multi_var_declaration_and_add_operation():
    code = dedent(
        """\
        fn main() -> None:
            let a: int32 = 3
            let b: int32 = 5
            a := a + b
        """
    )

    lexer = Lexer(filename="analyzer_multi_var_declaration_and_add_operation.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "INT32"
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == "INT32"
    assert scope.lookup("b").value == "5"
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_analyzer_multi_float_var_declaration_and_add_operation():
    code = dedent(
        """\
        fn main() -> None:
            let a: float32 = 3.5
            let b: float32 = 5.5
            a := a + b
        """
    )

    lexer = Lexer(filename="analyzer_multi_float_var_declaration_and_add_operation.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "FLOAT32"
    assert scope.lookup("a").value == "3.5"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == "FLOAT32"
    assert scope.lookup("b").value == "5.5"
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_analyzer_var_declaration_and_add_int_float_operation_requires_cast():
    code = dedent(
        """\
        fn main() -> None:
            let a: float32 = 3.5
            let b: int32 = 5
            a := a + b
        """
    )

    lexer = Lexer(
        filename="analyzer_var_declaration_and_add_int_float_operation_success.sigil", lines=code.splitlines()
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast=ast).analyze()


def test_analyzer_var_declaration_and_add_int_float_operation_requires_cast_2():
    code = dedent(
        """\
        fn main() -> None:
            let a: int32 = 5
            let b: float32 = 3.5
            b = a + b
        """
    )

    lexer = Lexer(
        filename="analyzer_var_declaration_and_add_int_float_operation_success_2.sigil", lines=code.splitlines()
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast=ast).analyze()


@pytest.mark.parametrize(
    "code, error_message",
    [
        (
            dedent(
                """\
        fn main() -> None:
            let a: int8 = 3
            let b: string = 'Hello'
            a := a + b
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between int8 and string at line 4, column 12",
        ),
        (
            dedent(
                """\
        fn main() -> None:
            let a: int32 = 256
            let b: string = 'World'
            a := a + b
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between int32 and string at line 4, column 12",
        ),
        (
            dedent(
                """\
        fn main() -> None:
            let a: int64 = 3000000000
            let b: string = 'Sigil'
            a := a + b
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between int64 and string at line 4, column 12",
        ),
    ],
)
def test_analyzer_multi_var_declaration_concat_int_types_with_string_failure(code, error_message):
    lexer = Lexer(
        filename="analyzer_multi_var_declaration_concat_int_types_with_string_failure.sigil",
        lines=code.splitlines(),
    )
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
            let a: float32 = 1_000.5
            let b: string = 'Hello'
            a = a - b
        """
            ),
            "TypeMismatchError: Cannot perform operation '-' between float32 and string at line 4, column 11",
        ),
        (
            dedent(
                """\
        fn main() -> None:
            let a: float64 = 1.8e30
            let b: string = 'World'
            a = a - b
        """
            ),
            "TypeMismatchError: Cannot perform operation '-' between float64 and string at line 4, column 11",
        ),
    ],
)
def test_analyzer_multi_var_declaration_concat_float_types_with_string_failure(code, error_message):
    lexer = Lexer(
        filename="analyzer_multi_var_declaration_concat_float_types_with_string_failure.sigil",
        lines=code.splitlines(),
    )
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
            let a: int32 = 3
            let b: float32 = 3.5
            let c = None
            a := a + b + c
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between int32 and float32 at line 5, column 12",
        ),
        (
            dedent("""\
        fn main() -> None:
            let a: float32 = 3.5
            let b: int32 = 3
            let c = None
            a := (a + b) + c
        """),
            "TypeMismatchError: Cannot perform operation '+' between float32 and int32 at line 5, column 13",
        ),
    ],
)
def test_analyzer_multi_var_declaration_add_numeric_types_with_none_failure(code, error_message):
    lexer = Lexer(
        filename="analyzer_multi_var_declaration_add_numeric_types_with_none_failure.sigil",
        lines=code.splitlines(),
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == error_message


def test_analyzer_multi_complex_number_operations():
    code = dedent(
        """\
        fn main() -> None:
            let a: complex = 3 + 2i
            let b: complex = 5 + 4i
            a := a + b
        """
    )

    lexer = Lexer(filename="analyzer_multi_complex_number_operations.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("a").value == ["3", "+", "2i"]
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("b").value == ["5", "+", "4i"]
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_analyzer_multi_complex_number_operations_subtraction():
    code = dedent(
        """\
        fn main() -> None:
            let a: complex = 3 - 2i
            let b: complex = 5 - 4i
            a := a - b
        """
    )

    lexer = Lexer(filename="analyzer_multi_complex_number_operations_subtraction.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("a").value == ["3", "-", "2i"]
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("b").value == ["5", "-", "4i"]
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_discards_repeat_in_one_scope_and_bind_no_name(parse) -> None:
    # docs/examples/04-expert/21a-async-tasks.sl: `let _ = ...` discards a value.
    analysis = SemanticAnalyzer(
        parse("""let _ = 1
let _ = 'a'
fn main() -> None:
    let _ = 2
    let _: string = 'b'
    const _ = 3
""")
    ).analyze()
    assert "_" not in analysis["symbols"]

    with pytest.raises(ExceptionGroup) as raised:
        SemanticAnalyzer(parse("fn main() -> None:\n    let _ = 1\n    print(_)\n")).analyze()
    assert "Undefined variable '_'" in str(raised.value.exceptions[0])


@pytest.mark.parametrize(
    ("target", "kind"),
    [("number", "float32"), ("count", "int32"), ("maybe", "Option[float64]"), ("cell.value", "float32")],
)
@pytest.mark.parametrize("operator", ["+=", "-=", "*=", "/="])
def test_a_compound_assignment_cannot_store_a_complex_result(parse, target: str, kind: str, operator: str) -> None:
    # docs/examples/01-basics/04-operators.sl
    source = f"""class Cell:
    pub value: float32 = 1.0
fn main() -> None:
    let number: float32 = 1.0
    let count = 1
    let maybe: Option[float64] = 1.0
    let cell = Cell()
    let c = 1 + 2i
    {target} {operator} c
"""
    with pytest.raises(ExceptionGroup) as raised:
        SemanticAnalyzer(parse(source)).analyze()
    [error] = raised.value.exceptions
    assert (error.code, error.message) == ("E0300", f"Cannot assign complex to {kind}")


@pytest.mark.parametrize("operator", ["++", "--"])
def test_lambda_cannot_change_a_captured_binding(parse, operator: str) -> None:
    ast = parse(f"""fn main() -> None:
    let n = 1
    let bump = lambda x: int32 -> int32 => n{operator} + x
    print(bump(1))
""")
    with pytest.raises(ExceptionGroup) as raised:
        SemanticAnalyzer(ast).analyze()
    (error,) = raised.value.exceptions
    assert error.code == "E0366"
    assert error.message == "Cannot assign to captured variable 'n'"
