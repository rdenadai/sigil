"""`linear` and `affine` declarations and the `@finishes` attribute: docs/examples/04-expert/23-linear-types.sl."""

from collections.abc import Callable
from typing import Any

import pytest

from src.parser import ASTType
from conftest import find_first

Parse = Callable[[str], dict[str, Any]]


def _main(statement: str) -> str:
    return f"fn main() -> None:\n    {statement}\n    print(1)\n"


@pytest.mark.parametrize(
    ("statement", "kind", "word"),
    [
        ("linear let file = open('a')", ASTType.VARIABLE_DECLARATION, "linear"),
        ("affine let file: File = open('a')", ASTType.VARIABLE_DECLARATION, "affine"),
        ("linear const file = open('a')", ASTType.CONSTANT_DECLARATION, "linear"),
        ("let file = open('a')", ASTType.VARIABLE_DECLARATION, None),
    ],
)
def test_the_word_marks_the_declaration(parse: Parse, statement: str, kind: ASTType, word: str | None) -> None:
    declaration = find_first(parse(_main(statement)), kind)
    assert declaration is not None
    assert declaration.metadata.get("ownership") == word


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("linear file = open('a')", "'linear' goes only before 'let' or 'const'"),
        ("let linear = 1", "'linear' goes only before 'let' or 'const'"),
        ("linear let file: File", "'linear' needs a value"),
        ("affine let _ = open('a')", "'affine' needs a name, and '_' is not one"),
        ("linear let (a, b) = open_two()", "'linear' declares one name, not a pattern"),
        ("let file: linear File = open('a')", "Expected type annotation"),
    ],
)
def test_misplaced_words(parse: Parse, statement: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        parse(_main(statement))
    assert message in str(raised.value.exceptions[0])


@pytest.mark.parametrize(
    "header",
    [
        "fn end(first: int32, file: File) -> None:\n    pass",
        "async fn end(file: File) -> None:\n    pass",
        "export fn end(file: File) -> None:\n    pass",
        "extern 'C' fn end(file: ptr[byte]) -> None",
    ],
)
def test_a_function_names_the_parameter_it_finishes(parse: Parse, header: str) -> None:
    ast = parse(f"@finishes(file)\n{header}\n")
    function = find_first(ast, ASTType.FUNCTION_DECLARATION) or find_first(ast, ASTType.EXTERN_DECLARATION)
    assert function is not None
    assert function.metadata["finishes"] == "file"
    assert find_first(ast, ASTType.DECORATOR) is None


@pytest.mark.parametrize(
    ("owner", "kind"),
    [
        ("class File:\n    @finishes\n    pub fn close(self) -> None:\n        pass\n", ASTType.CLASS_METHOD),
        ("class File:\n    @finishes\n\n    pub async fn close(self) -> None:\n        pass\n", ASTType.CLASS_METHOD),
        ("protocol Closer:\n    @finishes\n    fn close(self) -> None\n", ASTType.PROTOCOL_METHOD),
    ],
)
def test_a_method_finishes_its_object(parse: Parse, owner: str, kind: ASTType) -> None:
    method = find_first(parse(owner), kind)
    assert method is not None
    assert method.metadata["finishes"] == "self"


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@finishes\nfn end(file: File) -> None:\n    pass\n", "@finishes names one parameter"),
        ("@finishes('file')\nfn end(file: File) -> None:\n    pass\n", "@finishes names one parameter"),
        ("@finishes(a, b)\nfn end(a: File, b: File) -> None:\n    pass\n", "@finishes names one parameter"),
        ("@finishes(other)\nfn end(file: File) -> None:\n    pass\n", "'end' has no parameter 'other'"),
        ("@finishes(file)\n@log\nfn end(file: File) -> None:\n    pass\n", "takes no other decorator"),
        ("@log\n@finishes(file)\nfn end(file: File) -> None:\n    pass\n", "takes no other decorator"),
        ("@finishes(a)\n@finishes(b)\nfn end(a: F, b: F) -> None:\n    pass\n", "takes no other decorator"),
        ("@finishes\nclass File:\n    size: int32\n", "@finishes goes only before a function or a method"),
        ("@finishes\nrecord File:\n    size: int32\n", "@finishes goes only before a function or a method"),
        ("@finishes(x)\nlet x = 1\n", "@finishes goes only before a function or a method"),
        ("class A:\n    @finishes\n    size: int32\n", "@finishes goes only before a function or a method"),
        ("protocol A:\n    @finishes\n    size: int32\n", "@finishes goes only before a function or a method"),
        ("protocol A(B):\n    @finishes\n    ...\n", "@finishes goes only before a function or a method"),
        ("protocol A:\n    @finishes\n    static fn end() -> None\n", "'end' is not called on one"),
        ("class A:\n    @finishes\n    fn new():\n        pass\n", "'new' is not called on one"),
        ("class A:\n    @finishes\n    static fn end() -> None:\n        pass\n", "'end' is not called on one"),
        ("class A:\n    @finishes(self)\n    fn end() -> None:\n        pass\n", "@finishes takes no name"),
        ("class A:\n    @log\n    fn end() -> None:\n        pass\n", "A method takes no decorator, only @finishes"),
    ],
)
def test_misplaced_finishes(parse: Parse, source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        parse(source)
    assert message in str(raised.value.exceptions[0])
