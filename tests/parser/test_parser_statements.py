from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.lexer import TokenAnnotationTypes
from src.parser import ASTType


def test_main_declaration_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x: int32 = 1\n")
    mains = find_all(ast, ASTType.MAIN_DECLARATION)
    assert len(mains) == 1
    assert mains[0].value.name == "main"
    assert mains[0].value.return_type == "NONE"


def test_function_params_with_and_without_types(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    src = "fn sum(x, y: int32) -> int32:\n    return x + y\n\nfn main() -> None:\n    let z: int32 = sum(1, 2)\n"
    ast = parse(src)
    funcs = find_all(ast, ASTType.FUNCTION_DECLARATION)
    assert funcs[0].value.name == "sum"
    params = funcs[0].value.params
    assert len(params) == 2
    assert params[0].value is None or params[0].value == "NONE"
    assert params[1].value == "INT32"


def test_return_with_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    return 1 + 2\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    binop = find_first(ret, ASTType.BINARY_EXPRESSION)
    assert binop is not None


def test_if_else_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    if a:\n        let x: int32 = 1\n    else:\n        let y: int32 = 2\n")
    conds = find_all(ast, ASTType.CONDITIONAL_STATEMENT)
    ifs = find_all(ast, ASTType.IF_STATEMENT)
    elses = find_all(ast, ASTType.ELSE_STATEMENT)
    assert len(conds) == 1
    assert len(ifs) == 1
    assert len(elses) == 1


def test_else_if_statement_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    if a:\n        let x: int32 = 1\n    else if b:\n        let y: int32 = 2\n")
    else_ifs = find_all(ast, ASTType.ELSE_IF_STATEMENT)
    assert len(else_ifs) == 1


def test_loop_without_condition(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    loop:\n        let x: int32 = 1\n")
    loops = find_all(ast, ASTType.LOOP_STATEMENT)
    assert len(loops) == 1


def test_loop_with_condition(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    loop x > 0:\n        let x: int32 = 1\n")
    loops = find_all(ast, ASTType.LOOP_STATEMENT)
    assert len(loops) == 1
    assert loops[0].value is not None


def test_for_in_single_variable(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    for x in items:\n        let z: int32 = 1\n")
    fors = find_all(ast, ASTType.FOR_STATEMENT)
    assert len(fors) == 1


def test_class_attribute_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("class Person:\n    pub name: string = 'Bob'\n")
    decls = find_all(ast, ASTType.CLASS_DECLARATION)
    assert len(decls) == 1


def test_static_const_class_attribute(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("class Config:\n    static const PI: float32 = 3.14\n")
    decls = find_all(ast, ASTType.CLASS_DECLARATION)
    assert len(decls) == 1


def test_class_method_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("class Person:\n    pub fn birthday():\n        let age: int32 = 1\n")
    methods = find_all(ast, ASTType.CLASS_METHOD)
    assert len(methods) == 1


def test_class_member_visibility_is_explicit(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "class Account:\n"
        "    balance: int32 = 0\n"
        "    pub owner: string\n"
        "    fn deposit():\n"
        "        return None\n"
        "    pub fn current_balance() -> int32:\n"
        "        return balance\n"
    )
    attributes = find_all(ast, ASTType.CLASS_ATTRIBUTE)
    methods = find_all(ast, ASTType.CLASS_METHOD)

    assert {attribute.value.name: attribute.value.is_pub for attribute in attributes} == {
        "balance": False,
        "owner": True,
    }
    assert {method.value.fn.name: method.value.is_pub for method in methods} == {
        "deposit": False,
        "current_balance": True,
    }


def test_static_class_method_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "class Authentication:\n    static fn generate_token(user_id: int32) -> string:\n        return 'token'\n"
    )
    methods = find_all(ast, ASTType.CLASS_METHOD)
    assert len(methods) == 1
    assert methods[0].value.is_static is True
    assert methods[0].value.fn.name == "generate_token"
    assert methods[0].value.fn.params[0].name == "user_id"


def test_nested_class_with_attributes_and_methods(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse(
        "class Person:\n"
        "    pub name: string = 'Bob'\n"
        "    pub fn birthday():\n"
        "        let age: int32 = 1\n"
        "\n"
        "fn main() -> None:\n"
        "    let p: Object = Person()\n"
    )
    decls = find_all(ast, ASTType.CLASS_DECLARATION)
    assert len(decls) == 1


def test_empty_class(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("class Empty:\n    pub x: int32 = 0\n")
    decls = find_all(ast, ASTType.CLASS_DECLARATION)
    assert len(decls) == 1


def test_typed_custom_class_variable(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("class Person:\n    pub name: string = 'Bob'\n\nfn main() -> None:\n    let p: Person = Person()\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert any(d.value.var_type == "OBJECT" for d in decls)


def test_ternary_simple(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let z: int32 = a ? 1 : 2\n")
    tern = find_first(ast, ASTType.TERNARY_EXPRESSION)
    assert tern is not None


def test_ternary_nested(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let z: int32 = a ? b ? 1 : 2 : 3\n")
    terns = find_all(ast, ASTType.TERNARY_EXPRESSION)
    assert len(terns) >= 2


def test_class_attribute_with_self_assignment(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("class Person:\n    pub age: int32 = 0\n    fn birthday():\n        self.age = self.age + 1\n")
    assigns = find_all(ast, ASTType.ASSIGNMENT_EXPRESSION)
    assert len(assigns) == 1
    assert assigns[0].children[0].type == ASTType.CLASS_MEMBER_ACCESS
    assert assigns[0].children[0].value == "self"
    assert assigns[0].children[0].children[0].value == "age"


def test_import_statement_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("import foo\n")
    imports = find_all(ast, ASTType.IMPORT_STATEMENT)
    assert len(imports) == 1
    assert imports[0].value == "foo"


def test_import_alias_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("import app.math as math\n")

    imported = find_first(ast, ASTType.IMPORT_STATEMENT)
    assert imported is not None
    assert imported.value == "app.math"
    assert imported.metadata["alias"] == "math"


def test_from_import_as_statement_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("from math.trig import sqrt as root, sin\n")
    imports = find_all(ast, ASTType.IMPORT_STATEMENT)
    assert len(imports) == 1
    assert imports[0].value == "math.trig"
    assert imports[0].children[0].value == ("sqrt", "root")
    assert imports[0].children[1].value == ("sin", "sin")


def test_module_declaration_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("module app.math\n")

    declaration = ast["body"][0]
    assert declaration.type.value == "ModuleDeclaration"
    assert declaration.value == "app.math"


@pytest.mark.parametrize("source", ["import ..outside\n", "from app. import value\n"])
def test_module_paths_reject_traversal_and_empty_segments(source: str, parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse(source)


def test_export_wraps_a_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("export fn add(left: int32, right: int32) -> int32:\n    return left + right\n")

    export = ast["body"][0]
    assert export.type.value == "ExportDeclaration"
    assert export.value == "declaration"
    assert export.children[0].type == ASTType.FUNCTION_DECLARATION
    assert export.children[0].value.name == "add"


def test_export_name_list_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("export add, VERSION\n")

    export = ast["body"][0]
    assert export.type.value == "ExportDeclaration"
    assert export.value == "names"
    assert [name.value for name in export.children] == ["add", "VERSION"]


def test_decorator_attaches_to_function(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("@trace\nfn process() -> None:\n    return None\n")
    decorator = find_first(ast, ASTType.DECORATOR)
    assert decorator is not None
    assert decorator.value.type == ASTType.IDENTIFIER
    assert decorator.value.value == "trace"
    assert decorator.children[0].type == ASTType.FUNCTION_DECLARATION


def test_decorator_preserves_factory_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("@trace('admin')\nfn process() -> None:\n    return None\n")
    decorator = find_first(ast, ASTType.DECORATOR)

    assert decorator is not None
    assert decorator.value.type == ASTType.CALL_EXPRESSION
    assert decorator.value.value == "trace"
    assert decorator.value.children[0].value == "admin"


def test_stacked_decorators_keep_source_order(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("@outer(1)\n@inner\nfn process() -> None:\n    return None\n")
    outer = find_first(ast, ASTType.DECORATOR)

    assert outer is not None
    assert outer.value.type == ASTType.CALL_EXPRESSION
    assert outer.value.value == "outer"
    inner = outer.children[0]
    assert inner.type == ASTType.DECORATOR
    assert inner.value.type == ASTType.IDENTIFIER
    assert inner.value.value == "inner"
    assert inner.children[0].type == ASTType.FUNCTION_DECLARATION


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@trace\nfn main() -> None:\n    return None\n", "Decorators cannot be applied to main"),
        ("@trace\nlet value: int32 = 1\n", "Decorators may only precede function or class declarations"),
    ],
)
def test_decorator_rejects_unsupported_targets(
    parse: Callable[[str], dict[str, Any]], source: str, message: str
) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse(source)

    assert any(message in str(exception) for exception in error.value.exceptions)


# ----- Regression: uninitialized declarations must not share ASTNodes -----


_ANNOTATIONS: list[tuple[str, ASTType, Any]] = [
    ("int32", ASTType.INTEGER_LITERAL, "0"),
    ("int64", ASTType.INTEGER_LITERAL, "0"),
    ("int8", ASTType.INTEGER_LITERAL, "0"),
    ("float32", ASTType.FLOAT_LITERAL, "0.0"),
    ("float64", ASTType.FLOAT_LITERAL, "0.0"),
    ("bool", ASTType.BOOLEAN_LITERAL, "false"),
    ("byte", ASTType.BYTE_LITERAL, "\\0"),
    ("string", ASTType.STRING_LITERAL, ""),
    ("complex", ASTType.COMPLEX_LITERAL, "0i"),
    ("Ellipsis", ASTType.ELLIPSIS_LITERAL, "..."),
    ("Object", ASTType.OBJECT_LITERAL, None),
    ("Callable", ASTType.CALLABLE_LITERAL, None),
    ("None", ASTType.NONE_LITERAL, None),
]


def test_two_uninitialized_int32_declarations_have_distinct_default_nodes(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let a: int32\n    let b: int32\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 2
    assert decls[0].children[0] is not decls[1].children[0]


def test_three_uninitialized_int32_declarations_have_distinct_default_nodes(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let a: int32\n    let b: int32\n    let c: int32\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 3
    assert decls[0].children[0] is not decls[1].children[0]
    assert decls[1].children[0] is not decls[2].children[0]
    assert decls[0].children[0] is not decls[2].children[0]


def test_uninitialized_let_and_const_with_same_annotation_are_distinct(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let a: int32\n    const b: int32\n")
    let_decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    const_decls = find_all(ast, ASTType.CONSTANT_DECLARATION)
    assert len(let_decls) == 1
    assert len(const_decls) == 1
    assert let_decls[0].children[0] is not const_decls[0].children[0]


@pytest.mark.parametrize(
    "annotation, expected_type, expected_value",
    _ANNOTATIONS,
    ids=[a for a, _, _ in _ANNOTATIONS],
)
def test_uninitialized_declaration_default_value_shape_per_annotation(
    parse: Callable[[str], dict[str, Any]],
    annotation: str,
    expected_type: ASTType,
    expected_value: Any,
) -> None:
    ast = parse(f"fn main() -> None:\n    let x: {annotation}\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    default = decls[0].children[0]
    assert default.type == expected_type
    assert default.value == expected_value


@pytest.mark.parametrize("annotation", [a for a, _, _ in _ANNOTATIONS])
def test_uninitialized_declaration_distinct_instances_per_annotation(
    parse: Callable[[str], dict[str, Any]],
    annotation: str,
) -> None:
    ast = parse(f"fn main() -> None:\n    let a: {annotation}\n    let b: {annotation}\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 2
    assert decls[0].children[0] is not decls[1].children[0]


def test_uninitialized_declaration_with_no_annotation_uses_none_literal(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let x\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].children[0].type == ASTType.NONE_LITERAL


def test_initialized_declaration_does_not_use_types_select(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let x: int32 = 5\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].children[0].type == ASTType.INTEGER_LITERAL
    assert decls[0].children[0].value == "5"


def test_initialized_declaration_without_annotation_uses_value_not_default(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let x = 7\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].children[0].value == "7"


def test_const_with_explicit_initializer_does_not_share_with_let(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let a: int32 = 5\n    const b: int32 = 5\n")
    let_decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    const_decls = find_all(ast, ASTType.CONSTANT_DECLARATION)
    assert len(let_decls) == 1
    assert len(const_decls) == 1
    assert let_decls[0].children[0] is not const_decls[0].children[0]
    assert let_decls[0].children[0].value == "5"
    assert const_decls[0].children[0].value == "5"


def test_repeated_parse_calls_produce_independent_default_nodes(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    src = "fn main() -> None:\n    let a: int32\n    let b: int32\n"
    ast_1 = parse(src)
    ast_2 = parse(src)
    decls_1 = find_all(ast_1, ASTType.VARIABLE_DECLARATION)
    decls_2 = find_all(ast_2, ASTType.VARIABLE_DECLARATION)
    assert decls_1[0].children[0] is not decls_1[1].children[0]
    assert decls_2[0].children[0] is not decls_2[1].children[0]
    assert decls_1[0].children[0] is not decls_2[0].children[0]


def test_parser_instance_does_not_share_with_another_instance(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    from src.lexer import Lexer
    from src.parser import Parser

    src = "fn main() -> None:\n    let a: int32\n    let b: int32\n"
    tokens_a = Lexer(filename="a.sl", lines=src.splitlines()).tokenize()
    tokens_b = Lexer(filename="b.sl", lines=src.splitlines()).tokenize()

    ast_a = Parser(tokens_a).parse()
    ast_b = Parser(tokens_b).parse()

    decls_a = find_all(ast_a, ASTType.VARIABLE_DECLARATION)
    decls_b = find_all(ast_b, ASTType.VARIABLE_DECLARATION)
    assert decls_a[0].children[0] is not decls_a[1].children[0]
    assert decls_b[0].children[0] is not decls_b[1].children[0]
    assert decls_a[0].children[0] is not decls_b[0].children[0]


def test_default_node_value_mutation_does_not_propagate(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let a: int32\n    let b: int32\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    decls[0].children[0].value = "99"
    assert decls[1].children[0].value == "0"


def test_default_node_type_mutation_does_not_propagate(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let a: int32\n    let b: int32\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    decls[0].children[0].type = ASTType.STRING_LITERAL
    assert decls[1].children[0].type == ASTType.INTEGER_LITERAL


def test_default_node_token_mutation_does_not_propagate(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    class _Sentinel:
        pass

    sentinel = _Sentinel()
    ast = parse("fn main() -> None:\n    let a: int32\n    let b: int32\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    decls[0].children[0].token = sentinel
    assert decls[1].children[0].token is not sentinel


# ----- Custom type names -----


def test_custom_type_keeps_name(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x: Person\n")
    decl = find_all(ast, ASTType.VARIABLE_DECLARATION)[0]
    assert decl.value.var_type == TokenAnnotationTypes.OBJECT
    assert decl.value.type_name == "Person"


def test_builtin_type_has_no_custom_name(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x: int32 = 1\n")
    decl = find_all(ast, ASTType.VARIABLE_DECLARATION)[0]
    assert decl.value.type_name is None


def test_custom_type_in_param_keeps_name(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn hire(p: Person) -> None:\n    return\n")
    func = find_all(ast, ASTType.FUNCTION_DECLARATION)[0]
    assert func.value.params[0].value == TokenAnnotationTypes.OBJECT
    assert func.value.params[0].type_name == "Person"


def test_custom_type_in_function_return_keeps_name(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn make() -> Person:\n    return\n")
    func = find_all(ast, ASTType.FUNCTION_DECLARATION)[0]
    assert func.value.return_type == TokenAnnotationTypes.OBJECT
    assert func.value.return_type_name == "Person"


def test_custom_type_in_class_attribute_keeps_name(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("class Team:\n    pub lead: Person\n")
    attr = find_all(ast, ASTType.CLASS_ATTRIBUTE)[0]
    assert attr.value.attr_type == TokenAnnotationTypes.OBJECT
    assert attr.value.type_name == "Person"


def test_missing_annotation_after_colon_raises(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    let x: = 1\n")
    assert any(isinstance(e, ParserError) and "Expected type annotation" in str(e) for e in excinfo.value.exceptions)


def test_missing_annotation_after_colon_in_param(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn f(x:) -> None:\n    return\n")
    assert any(isinstance(e, ParserError) and "Expected type annotation" in str(e) for e in excinfo.value.exceptions)


def test_missing_annotation_after_colon_in_return(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn f() -> :\n    return\n")
    assert any(isinstance(e, ParserError) and "Expected type annotation" in str(e) for e in excinfo.value.exceptions)


def test_missing_annotation_after_colon_in_class_attr(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("class C:\n    pub x:\n")
    assert any(isinstance(e, ParserError) and "Expected type annotation" in str(e) for e in excinfo.value.exceptions)


def test_lambda_custom_param_and_return(parse: Callable[[str], dict[str, Any]]) -> None:
    """Lambda with both a custom type annotation on params and on the
    return type preserves both names in the AST."""
    ast = parse("fn main() -> None:\n    let f = lambda x: Person -> Person => x\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert lam.value.params[0].type_name == "Person"
    assert lam.value.return_type == TokenAnnotationTypes.OBJECT
    assert lam.value.return_type_name == "Person"


def test_lambda_static_array_return_type_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let f = lambda x: int8 -> array[int8, 2] => ![x, x]\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)

    assert lam is not None
    assert lam.value.return_type_node is not None


def test_placeholder_rejected_as_type_annotation(parse: Callable[[str], dict[str, Any]]) -> None:
    """`let x: _ = 1` raises a parser error naming the placeholder, not
    a raw KeyError. The message is distinct from the missing-annotation
    branch because `_` was actually consumed as a token first."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    let x: _ = 1\n")
    leaves = [e for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert any("Placeholder '_'" in str(e) for e in leaves)


# ----- Reserved keywords cannot be names -----


FUTURE_RESERVED_NAMES = [
    "try",
    "catch",
    "finally",
    "throw",
    "raise",
    "async",
    "await",
    "yield",
    "handle",
    "perform",
    "resume",
    "defer",
    "errdefer",
    "macro",
    "comptime",
    "abstract",
    "record",
    "protocol",
    "effect",
    "region",
    "alloc",
    "to_heap",
    "to_region",
    "linear",
    "affine",
    "until",
    "abort",
    "type",
    "literal",
    "live",
    "reloadable",
    "migrate",
    "var",
    "quote",
    "case",
    "any",
    "all",
    "Self",
]


@pytest.mark.parametrize("keyword", FUTURE_RESERVED_NAMES)
def test_reserved_keyword_rejected_as_let_name(parse: Callable[[str], dict[str, Any]], keyword: str) -> None:
    """`let raise = 1` and `let comptime = 1` fail at parse time because
    the lexer emits `RAISE`/`COMPTIME` as a keyword token, not as an
    IDENTIFIER the parser can bind."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse(f"fn main() -> None:\n    let {keyword} = 1\n")
    leaves = [e for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert leaves


@pytest.mark.parametrize("keyword", FUTURE_RESERVED_NAMES)
def test_reserved_keyword_rejected_as_function_name(parse: Callable[[str], dict[str, Any]], keyword: str) -> None:
    """`fn raise() ...` and `fn comptime() ...` fail at parse time."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse(f"fn {keyword}() -> None:\n    return\n")
    leaves = [e for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert leaves


@pytest.mark.parametrize("keyword", FUTURE_RESERVED_NAMES)
def test_reserved_keyword_rejected_as_class_name(parse: Callable[[str], dict[str, Any]], keyword: str) -> None:
    """`class raise:` and `class comptime:` fail at parse time."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse(f"class {keyword}:\n    pub x: int32 = 1\n")
    leaves = [e for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert leaves


@pytest.mark.parametrize("keyword", FUTURE_RESERVED_NAMES)
def test_reserved_keyword_rejected_as_parameter_name(parse: Callable[[str], dict[str, Any]], keyword: str) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse(f"fn f({keyword}: int32) -> None:\n    return\n")
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)


@pytest.mark.parametrize("keyword", FUTURE_RESERVED_NAMES)
def test_reserved_keyword_rejected_as_class_attribute_without_a_type(
    parse: Callable[[str], dict[str, Any]], keyword: str
) -> None:
    """With a type it is a field: tests/e2e/test_native_reserved_field_names.py."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse(f"class Box:\n    {keyword} = 1\n")
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)


@pytest.mark.parametrize("keyword", FUTURE_RESERVED_NAMES)
def test_reserved_keyword_rejected_as_import_name(parse: Callable[[str], dict[str, Any]], keyword: str) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse(f"from module import {keyword}\n")
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)
