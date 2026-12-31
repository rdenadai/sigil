"""Compare public syntax information before either analyzer can rewrite the tree."""

from dataclasses import fields, is_dataclass
import json
from pathlib import Path
from typing import Any

import pytest

from src.frontend.process import NativeFrontend
from src.lexer import Lexer
from src.parser import Parser, ParserError
from tests.frontend.native_check import run_check


pytestmark = pytest.mark.e2e


def syntax(value: Any) -> Any:
    """Include every dataclass field, even Token.end_column which equality ignores."""
    if is_dataclass(value) and not isinstance(value, type):
        return type(value), {f.name: syntax(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, (tuple, list)):
        return type(value), [syntax(item) for item in value]
    if isinstance(value, dict):
        return {key: syntax(item) for key, item in value.items()}
    return type(value), value


def diagnostic(error: BaseException) -> tuple:
    if isinstance(error, SyntaxError):
        return "lexer", type(error), error.msg, error.lineno, error.offset
    assert isinstance(error, ParserError)
    return "parser", error.code, error.message, error.line, error.column, error.end_line, error.end_column, error.help


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("import module\nfn main():\n    module.bad()\n", id="module-recovery"),
        pytest.param("let b = a is int32 is int32", id="chain-type"),
        pytest.param("if a is int32 == true:\n    print(1)", id="chain-type-if"),
        pytest.param("let b = a is not Option[int32] == true", id="chain-type-generic"),
        pytest.param("let b = a == 1 is int32", id="chain-type-after-equality"),
        pytest.param("let b = 0 < a < 2 is not int32", id="chain-type-after-ordered"),
        pytest.param("let b = a is None is int32", id="chain-type-after-identity"),
        pytest.param("let b = a not in b is int32", id="chain-type-after-membership"),
        pytest.param("let c'a' = 1", id="name-char-literal"),
        pytest.param("let b'a' = 1", id="name-byte-literal"),
        pytest.param("let 1i = 1", id="name-complex-literal"),
        pytest.param("let 1abc = 1", id="name-custom-literal"),
        pytest.param("let 'string' = 1", id="name-string-literal"),
        pytest.param("let char = 1", id="name-char-type"),
        pytest.param("let byte = 1", id="name-byte-type"),
        pytest.param("let complex = 1", id="name-complex-type"),
        pytest.param("let string = 1", id="name-string-type"),
        pytest.param("let v = 0 var", id="reserved-tail-var"),
        pytest.param("let v = 0 affine", id="reserved-tail-affine"),
        pytest.param("let v = 0 macro", id="reserved-tail-macro"),
        "let x = a ? b",
        "let x = choose(f(g())())",
        "let x = choose(f(g(a), b)",
        "let x = a ? b :",
        "let f = lambda x: int32 => x f(1)",
        "for",
        "print(match p:\n1 => 2)\nprint(3)",
        "$condition",
        "let x = 1, 2",
        "let x = 1]",
        "return x 2",
        "let v = a 2",
        "print 'olá'",
        "foo:",
        "let x = 1 let y = 2",
        "let v = m! [1]",
        "  print(1)",
        "print(apply(lambda x: int32 =>\n    let y = x\n    y + 1\n))",
        "let x = m![[1], [2, 3]]",
        "let x = m![[1], 2]",
        "let x = m![...items]",
        "type X[T] = list[T]",
        pytest.param("fn f(x: {n: int32, ...R, y: string}) -> None:\n    return", id="row-after-tail"),
        pytest.param("fn f(x: {n: T=int32}) -> None:\n    return", id="row-named-field"),
        "let x: Union = 2",
        "enum E:\n    pass",
        "enum E:\n    A {}",
        "lemma fn foo() -> int32:\n    return 0",
        pytest.param("fn f(x: int32):\n    requires x > 0\n    let = 1\n", id="only-clauses-function"),
        pytest.param("loop true:\n    invariant true\n    let = 1\nprint(1)\n", id="only-clauses-loop"),
        "lemma fn foo[T]() -> None:\n    return",
        "fn main():\n    lemma fn foo() -> None:\n        return",
    ],
)
def test_parser_diagnostics_keep_spans_and_help(native_check_binary: Path, tmp_path: Path, source: str) -> None:
    lines = source.splitlines()
    tokens = Lexer("main.sl", lines).tokenize()
    with pytest.raises(ExceptionGroup) as caught:
        Parser(tokens.copy(), lines).parse()
    expected = [diagnostic(e) for e in caught.value.exceptions]
    parsed = NativeFrontend(native_check_binary).parse("main.sl", source.encode(), tokens=True)
    assert syntax(parsed.tokens) == syntax(tokens)
    assert [diagnostic(e) for e in parsed.errors] == expected
    with pytest.raises(ExceptionGroup) as actual:
        NativeFrontend.require_ast("main.sl", parsed)
    assert actual.value.message == caught.value.message
    (tmp_path / "main.sl").write_text(source)
    reply = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    diagnostics = json.loads(reply.stdout)["diagnostics"]
    keys = ("stage", "code", "message", "line", "column", "endLine", "endColumn", "help")
    assert [tuple(d[key] for key in keys) for d in diagnostics] == expected


@pytest.mark.parametrize("source", ["\tlet x = 1", "let x = 'unterminated", "let x = 1\n\tprint(x)\n\tprint(y)"])
def test_lexer_rejections_keep_locations(native_check_binary: Path, source: str) -> None:
    native = NativeFrontend(native_check_binary)
    with pytest.raises(ExceptionGroup) as reference:
        Lexer("main.sl", source.splitlines()).tokenize()
    expected = [diagnostic(e) for e in reference.value.exceptions]
    with pytest.raises(ExceptionGroup) as actual:
        native.lex("main.sl", source.encode())
    assert actual.value.message == reference.value.message
    assert [diagnostic(e) for e in actual.value.exceptions] == expected
    assert [diagnostic(e) for e in native.parse("main.sl", source.encode()).errors] == expected


@pytest.mark.parametrize(
    "source",
    [
        "fn main():\r\n    let text = `π = {3.14}`\r\n",
        r"let mark = c'\u{00E9}'" + "\n" + r"let slash = c'\\'",
        "fn main():\n    for Point { x, y } in points:\n        print(x)",
        pytest.param("let b = (a is int32) == true", id="chain-type-group"),
        pytest.param("let b = a is int32 and b is not string", id="chain-type-logical"),
        pytest.param("let b = (a == 1) is bool", id="chain-type-left-group"),
        pytest.param("let b = a is CONSTANTS[0] and a is not None", id="chain-type-identity-fallback"),
        "record RefinementError:\n    name: string",
        pytest.param("fn main():\n    import missing\n    export value\n", id="module-scope"),
        "record Matrix:\n    name: string",
        "record X:\n    name: string",
        pytest.param("fn f(x: {a: {n: int32,}, b: T[Item=string], ...R,}) -> None:\n    return", id="row-nesting"),
        "let name: string = 'string'\nlet sample: string = `string{name}string`",
        "let point: complex = 2i\nlet mark: char = c'a'\nlet b: byte = b'b'",
        "fn f(n: int32) -> int32:\n    requires n >= 0\n    return n",
        "let sample = m![[1, 2], [3, 4]]",
        "let x = apply(f, items[i + 1])",
        "let x = choose(f(g(a, x=1), b)[0] + 2, fallback=other())",
        "let x = choose(f(g()).member(), extra)",
        "let x = choose(f(g()) ? 1 : 0)",
    ],
)
def test_lexer_and_parser_keep_source_positions(native_check_binary: Path, source: str) -> None:
    native = NativeFrontend(native_check_binary)
    lines = source.splitlines()
    tokens = Lexer("main.sl", lines).tokenize()
    expected = Parser(tokens.copy(), lines).parse()
    assert syntax(native.lex("main.sl", source.encode())) == syntax(tokens)
    for include in (True, False):
        parsed = native.parse("main.sl", source.encode(), tokens=include)
        assert parsed.errors == []
        assert syntax(parsed.tokens) == syntax(tokens if include else [])
        assert syntax(parsed.ast) == syntax(expected)
