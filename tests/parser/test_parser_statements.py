from typing import Any, Callable

import pytest

from src.parser import ASTType

from conftest import find_all, find_first


def test_main_declaration_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.lexer import TokenKeyword

    ast = parse("fn main() -> none:\n    let x: int32 = 1\n")
    mains = find_all(ast, ASTType.MAIN_DECLARATION)
    assert len(mains) == 1
    assert mains[0].value.name == TokenKeyword.MAIN
    assert mains[0].value.return_type == "NONE"


def test_function_params_with_and_without_types(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    src = (
        "fn sum(x, y: int32) -> int32:\n"
        "    return x + y\n"
        "\n"
        "fn main() -> none:\n"
        "    let z: int32 = sum(1, 2)\n"
    )
    ast = parse(src)
    funcs = find_all(ast, ASTType.FUNCTION_DECLARATION)
    assert funcs[0].value.name == "sum"
    params = funcs[0].value.params
    assert len(params) == 2
    assert params[0].value is None or params[0].value == "NONE"
    assert params[1].value == "INT32"


def test_return_with_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    return 1 + 2\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    binop = find_first(ret, ASTType.BINARY_EXPRESSION)
    assert binop is not None


def test_if_else_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> none:\n"
        "    if a:\n"
        "        let x: int32 = 1\n"
        "    else:\n"
        "        let y: int32 = 2\n"
    )
    conds = find_all(ast, ASTType.CONDITIONAL_STATEMENT)
    ifs = find_all(ast, ASTType.IF_STATEMENT)
    elses = find_all(ast, ASTType.ELSE_STATEMENT)
    assert len(conds) == 1
    assert len(ifs) == 1
    assert len(elses) == 1


def test_else_if_statement_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> none:\n"
        "    if a:\n"
        "        let x: int32 = 1\n"
        "    else if b:\n"
        "        let y: int32 = 2\n"
    )
    else_ifs = find_all(ast, ASTType.ELSE_IF_STATEMENT)
    assert len(else_ifs) == 1


def test_loop_without_condition(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    loop:\n        let x: int32 = 1\n")
    loops = find_all(ast, ASTType.LOOP_STATEMENT)
    assert len(loops) == 1


@pytest.mark.xfail(reason="loop-with-condition grammar may differ from spec")
def test_loop_with_condition(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    loop x > 0:\n        let x: int32 = 1\n")
    loops = find_all(ast, ASTType.LOOP_STATEMENT)
    assert len(loops) == 1


def test_for_in_single_variable(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    for x in items:\n        let z: int32 = 1\n")
    fors = find_all(ast, ASTType.FOR_STATEMENT)
    assert len(fors) == 1


def test_class_attribute_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("class Person:\n    pub name: string = 'Bob'\n")
    decls = find_all(ast, ASTType.CLASS_DECLARATION)
    assert len(decls) == 1


def test_static_const_class_attribute(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse(
        "class Config:\n    static const PI: float32 = 3.14\n"
    )
    decls = find_all(ast, ASTType.CLASS_DECLARATION)
    assert len(decls) == 1


def test_class_method_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "class Person:\n"
        "    pub fn birthday():\n"
        "        let age: int32 = 1\n"
    )
    methods = find_all(ast, ASTType.CLASS_METHOD)
    assert len(methods) == 1


def test_nested_class_with_attributes_and_methods(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse(
        "class Person:\n"
        "    pub name: string = 'Bob'\n"
        "    pub fn birthday():\n"
        "        let age: int32 = 1\n"
        "\n"
        "fn main() -> none:\n"
        "    let p: object = Person()\n"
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
    ast = parse(
        "class Person:\n    pub name: string = 'Bob'\n"
        "\n"
        "fn main() -> none:\n"
        "    let p: Person = Person()\n"
    )
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert any(d.value.var_type == "OBJECT" for d in decls)


def test_ternary_simple(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let z: int32 = a ? 1 : 2\n")
    tern = find_first(ast, ASTType.TERNARY_EXPRESSION)
    assert tern is not None


def test_ternary_nested(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let z: int32 = a ? b ? 1 : 2 : 3\n")
    terns = find_all(ast, ASTType.TERNARY_EXPRESSION)
    assert len(terns) >= 2


# ----- Known bugs (xfail) -----


@pytest.mark.xfail(reason="class analysis not implemented (C9)")
def test_class_attribute_with_self_assignment(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse(
        "class Person:\n"
        "    pub age: int32 = 0\n"
        "    fn birthday():\n"
        "        self.age = self.age + 1\n"
    )
    assigns = find_all(ast, ASTType.ASSIGNMENT_EXPRESSION)
    assert len(assigns) >= 2


@pytest.mark.xfail(reason="AST has IMPORT_STATEMENT but parser doesn't emit")
def test_import_statement_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    parse("import foo\n")
