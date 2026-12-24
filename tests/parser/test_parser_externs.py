"""Parser coverage for `extern 'C'` imports and exports.

Coverage program: docs/examples/04-expert/28-c-ffi.sl
"""

import pytest

from src.parser import ASTType


def test_extern_without_body_imports_a_c_function(parse) -> None:
    node = parse("extern 'C' fn strlen(text: string) -> int64\n")["body"][0]
    assert node.type == ASTType.EXTERN_DECLARATION
    assert node.value.name == "strlen"
    assert [param.name for param in node.value.params] == ["text"]
    assert node.children == []
    assert node.metadata == {"extern_abi": "C"}


def test_extern_with_body_exports_a_function(parse) -> None:
    node = parse("extern 'C' fn add(a: int32, b: int32) -> int32:\n    return a + b\n")["body"][0]
    assert node.type == ASTType.FUNCTION_DECLARATION
    assert node.metadata == {"extern_abi": "C", "c_export": True}
    assert [child.type for child in node.children] == [ASTType.RETURN_STATEMENT]


def test_trailing_ellipsis_marks_a_variadic_extern(parse) -> None:
    node = parse("extern 'C' fn printf(format: string, ...) -> int32\n")["body"][0]
    assert node.metadata["extern_variadic"] is True
    assert len(node.value.params) == 1


def test_pointer_types_parse_as_ordinary_type_names(parse) -> None:
    node = parse("extern 'C' fn getenv(name: string) -> ptr[byte]\nextern 'C' fn puts(s: cstring) -> int32\n")
    getenv, puts = node["body"]
    assert getenv.value.return_type_node.type == ASTType.GENERIC_TYPE
    assert puts.value.params[0].type_name == "cstring"


def test_extern_stays_an_identifier_without_a_string_literal(parse) -> None:
    body = parse("let extern = 3\nfn extern2(extern: int32) -> int32:\n    return extern\n")["body"]
    assert [node.type for node in body] == [ASTType.VARIABLE_DECLARATION, ASTType.FUNCTION_DECLARATION]


def test_module_export_wraps_an_extern(parse) -> None:
    node = parse("export extern 'C' fn abs(value: int32) -> int32\n")["body"][0]
    assert node.type == ASTType.EXPORT_DECLARATION
    assert node.children[0].type == ASTType.EXTERN_DECLARATION


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("fn main():\n    extern 'C' fn abs(value: int32) -> int32\n", "only allowed at module top level"),
        ("extern 'C' let x = 1\n", "must be followed by 'fn'"),
        ("extern 'C' async fn f() -> int32\n", "must be followed by 'fn'"),
        ("async extern 'C' fn f() -> int32\n", "Unexpected token"),
        ("fn f(a: int32, ...) -> int32:\n    return a\n", "Expected"),
        ("extern 'C' fn f(...) -> int32\n", "Expected"),
    ],
)
def test_invalid_extern_forms_are_rejected(parse, source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse(source)
    assert any(message in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("prefix", ["", "export "])
def test_repr_c_attribute_marks_a_record(parse, prefix: str) -> None:
    node = parse(f"@repr(C)\n{prefix}record Point:\n    x: int32\n")["body"][0]
    record = node.children[0] if prefix else node
    assert record.type == ASTType.RECORD_DECLARATION
    assert record.metadata["repr_c"] is True


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@repr(Rust)\nrecord Point:\n    x: int32\n", "only the attributes @repr(C) and @derive"),
        ("@trace\nrecord Point:\n    x: int32\n", "only the attributes @repr(C) and @derive"),
        ("@repr(C, D)\nrecord Point:\n    x: int32\n", "only the attributes @repr(C) and @derive"),
        ("fn main() -> int32:\n    @repr(C)\n    record Point:\n        x: int32\n    return 0\n", "module top level"),
    ],
)
def test_record_attribute_must_be_repr_c_at_top_level(parse, source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse(source)
    assert any(message in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("extern 'C' as 'mylib_add' fn add(a: int32) -> int32:\n    return a\n", ASTType.FUNCTION_DECLARATION),
        ("extern 'C' as 'abs' fn absolute(value: int32) -> int32\n", ASTType.EXTERN_DECLARATION),
    ],
)
def test_as_gives_an_explicit_c_name(parse, source: str, kind: ASTType) -> None:
    node = parse(source)["body"][0]
    assert node.type == kind
    assert node.metadata["c_name"] == source.split("'")[3]


def test_unsafe_block_joins_its_statements_to_the_enclosing_block(parse) -> None:
    body = parse(
        "fn main() -> int32:\n    let unsafe = 1\n    unsafe:\n        let a = 1\n        if a > 0:\n"
        "            print(a)\n    print(a + unsafe)\n    return 0\n"
    )["body"][0].children
    assert [node.type for node in body] == [
        ASTType.VARIABLE_DECLARATION,
        ASTType.VARIABLE_DECLARATION,
        ASTType.CONDITIONAL_STATEMENT,
        ASTType.CALL_EXPRESSION,
        ASTType.RETURN_STATEMENT,
    ]
    assert [bool(node.metadata.get("unsafe")) for node in body] == [False, True, True, False, False]


def test_unsafe_block_at_module_top_level(parse) -> None:
    body = parse("unsafe:\n    print(1)\nprint(2)\n")["body"]
    assert [node.metadata.get("unsafe", False) for node in body] == [True, False]


@pytest.mark.parametrize(
    ("declaration", "message"),
    [
        ("extern 'C' fn abs(x: int32) -> int32\n", "extern declarations cannot appear inside 'unsafe:'"),
        ("@repr(C)\n    record Point:\n        x: int32\n", "@repr(C) records cannot appear inside 'unsafe:'"),
    ],
)
def test_unsafe_block_cannot_hold_c_declarations(parse, declaration: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse(f"unsafe:\n    {declaration}")
    assert message in str(error.value.exceptions[0])
