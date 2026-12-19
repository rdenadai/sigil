"""Parser coverage for the effects corpus.

Every case here traces to docs/examples/04-expert/20-effects.sl or
docs/examples/04-expert/20b-effects-result-catch.sl.
"""

from collections.abc import Callable
from typing import Any

import pytest

from src.parser import ASTType


def test_effect_declaration_and_perform(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("""effect IO:
    fn read(prompt: string) -> string:
        ...

fn greet() -> string & {IO}:
    return perform IO.read('name?')
""")

    effect, function = ast["body"]
    assert effect.type == ASTType.EFFECT_DECLARATION
    assert effect.value == "IO"
    assert effect.children[0].value.name == "read"
    assert function.value.effects == ("IO",)
    performed = function.children[0].children[0]
    assert performed.type == ASTType.PERFORM_EXPRESSION
    assert performed.value == ("IO", "read")


def test_effect_operation_accepts_none_parameter(parse: Callable[[str], dict[str, Any]]) -> None:
    # docs/examples/04-expert/20-effects.sl: operation parameters use normal types.
    ast = parse("""effect Choice:
    fn tick(value: None) -> None:
        ...
""")
    assert ast["body"][0].children[0].value.params[0].name == "value"


@pytest.mark.parametrize(
    "source",
    [
        "protocol Factory:\n    fn build(self) -> (Callable[int32] & {Choice}):\n        ...\n",
        "fn main() -> None:\n    let f = lambda -> (Callable[int32] & {Choice}) => callback\n",
    ],
)
def test_grouped_effectful_callable_returns_parse(parse: Callable[[str], dict[str, Any]], source: str) -> None:
    # docs/examples/04-expert/20-effects.sl: Callable effects belong to returned values.
    parse(source)


def test_zero_parameter_effect_lambda_without_return_annotation(parse: Callable[[str], dict[str, Any]]) -> None:
    # docs/examples/04-expert/20-effects.sl: lambda effect annotation.
    ast = parse("fn main() -> None:\n    let f = lambda & {Choice} => perform Choice.pick()\n")
    expression = ast["body"][0].children[0].children[0]
    assert expression.value.params == []
    assert expression.value.effects == ("Choice",)


@pytest.mark.parametrize("declaration", ["effect IO", "protocol IO"])
def test_invalid_signature_stub_has_source_location(parse: Callable[[str], dict[str, Any]], declaration: str) -> None:
    # docs/examples/04-expert/20-effects.sl: invalid signature diagnostics point to source.
    with pytest.raises(ExceptionGroup) as error:
        parse(f"{declaration}:\n    fn read() -> int32:\n        return 0\n")
    assert (error.value.exceptions[0].line, error.value.exceptions[0].column) == (3, 9)


def test_effect_operation_requires_explicit_return(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup, match="Parsing errors occurred") as error:
        parse("""effect IO:
    fn write(text: string):
        ...
""")
    assert any("Expected '->'" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("marker", ["...", "pass"])
def test_effect_operation_requires_explicit_stub(parse: Callable[[str], dict[str, Any]], marker: str) -> None:
    ast = parse(f"effect IO:\n    fn read() -> string:\n        {marker}\n")
    assert ast["body"][0].children[0].children == []


@pytest.mark.parametrize(
    "operation",
    [
        "fn read() -> string",
        "fn read() -> string:",
        "fn read() -> string:\n        return 'value'",
        "fn read() -> string:\n        ...\n        pass",
    ],
)
def test_effect_operation_rejects_missing_or_executable_stub(
    parse: Callable[[str], dict[str, Any]], operation: str
) -> None:
    with pytest.raises(ExceptionGroup, match="Parsing errors occurred"):
        parse(f"effect IO:\n    {operation}\n")


def test_handler_resumes_and_aborts(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("""fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            return first
    handle fail():
        effect IO.read(prompt) => abort 'fallback'
""")

    main = ast["body"][0]
    handler = main.children[0].children[0]
    assert handler.type == ASTType.HANDLE_EXPRESSION
    assert handler.children[0].type == ASTType.CALL_EXPRESSION
    clause = handler.children[1]
    assert clause.type == ASTType.HANDLER_CLAUSE
    assert clause.value == ("Choice", "pick", ())
    assert clause.children[0].children[0].type == ASTType.RESUME_EXPRESSION
    assert main.children[1].children[1].children[0].type == ASTType.ABORT_EXPRESSION


def test_handler_clause_requires_indented_body(parse: Callable[[str], dict[str, Any]]) -> None:
    # docs/examples/04-expert/20-effects.sl: handler clauses require a body.
    with pytest.raises(ExceptionGroup, match="Parsing errors occurred"):
        parse("""fn main() -> None:
    handle choose():
        effect Choice.pick():
""")


def test_effectful_callable_annotation_is_not_function_effect(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("""fn read(callback: Callable[string, string] & {IO}) -> (Callable[string, string] & {IO}):
    return callback
""")
    function = ast["body"][0].value
    assert function.effects == ()
    assert function.params[0].declared_type.metadata["effects"] == ("IO",)
    assert function.return_type_node.metadata["effects"] == ("IO",)


def test_methods_protocols_and_lambdas_keep_effect_sets(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("""protocol Reader:
    fn read(self) -> string & {IO}:
        ...

class File:
    fn read(self) -> string & {IO}:
        return 'ok'

fn main() -> None:
    let callback = lambda -> string & {IO} => 'ok'
""")

    assert ast["body"][0].children[0].value.fn.effects == ("IO",)
    assert ast["body"][1].children[0].value.fn.effects == ("IO",)
    assert ast["body"][2].children[0].children[0].value.effects == ("IO",)


def test_perform_in_template_interpolation(parse: Callable[[str], dict[str, Any]]) -> None:
    # docs/examples/04-expert/20-effects.sl: an interpolation accepts any expression, including `perform`.
    ast = parse("fn main() -> None:\n    let text = `a{perform Choice.pick()}b`\n")
    template = ast["body"][0].children[0].children[0]
    assert template.type == ASTType.STRING_TEMPLATE
    assert [part.type for part in template.children] == [
        ASTType.STRING_LITERAL,
        ASTType.PERFORM_EXPRESSION,
        ASTType.STRING_LITERAL,
    ]


def test_resume_in_template_interpolation(parse: Callable[[str], dict[str, Any]]) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause may interpolate the value of a `resume`.
    ast = parse("fn main() -> None:\n    let text = `a{resume 1}b`\n")
    template = ast["body"][0].children[0].children[0]
    assert [part.type for part in template.children] == [
        ASTType.STRING_LITERAL,
        ASTType.RESUME_EXPRESSION,
        ASTType.STRING_LITERAL,
    ]
