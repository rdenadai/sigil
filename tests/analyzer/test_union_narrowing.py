"""Narrowing of local names after type tests, for docs/examples/03-advanced/15f-union-patterns.sl."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

HEADER = "fn f(v: Union[int32, string, bool], flag: bool) -> int64:\n"


def analyze(body: str, header: str = HEADER):
    source = header + body
    ast = Parser(Lexer("narrow.sl", source.splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def messages(body: str, header: str = HEADER) -> list[str]:
    with pytest.raises(ExceptionGroup) as error:
        analyze(body, header)
    return [str(item) for item in error.value.exceptions]


def indent(text: str) -> str:
    return "".join(f"    {line}\n" for line in dedent(text).splitlines())


@pytest.mark.parametrize(
    "body",
    [
        # the guard of a match arm
        """
        return match flag:
            true if v is string => len(v)
            true if v is not bool => (v is string ? len(v) : v + 1)
            _ => 0
        """,
        # if, else if, else
        """
        if v is string:
            return len(v)
        else if v is int32:
            return v + 1
        else:
            return v ? 1 : 0
        """,
        # negative type in the else-if condition itself
        """
        if v is string:
            return 0
        else if v is not int32 and v:
            return 1
        return 2
        """,
        # code after an if whose block always exits
        """
        if v is not string:
            return 0
        return len(v)
        """,
        """
        if v is string or v is bool:
            return 0
        let n: int32 = v + 1
        return 1
        """,
        # and, or, not, ternary, parentheses
        """
        let a = v is string and len(v) > 0
        let b = v is not string or len(v) > 0
        let c = not (v is not string) and len(v) > 0
        return v is string ? len(v) : 0
        """,
        # assert
        """
        assert v is string
        return len(v)
        """,
        # loop condition and the code after a loop without break
        """
        let w = v
        loop w is int32:
            print(w + 1)
            w := 'done'
        let s: Union[string, bool] = w
        return 0
        """,
        # break, continue, and abort count as exits
        """
        for i in 0..3:
            if v is string:
                continue
            if v is bool:
                break
            print(v + 1)
        return 0
        """,
        # a closure created in the region keeps the narrowed type
        """
        if v is int32:
            let next = lambda step: int32 -> int32 => v + step
            print(next(1))
        return 0
        """,
        # the value of an assignment still sees the narrowed name
        """
        let w = v
        if w is int32:
            w := w + 1
        return 0
        """,
        # match bindings narrow too
        """
        let pair = (v, 1)
        return match pair:
            (item, n) => item is string ? len(item) : 0
        """,
    ],
)
def test_narrowing_regions(body: str) -> None:
    analyze(indent(body))


@pytest.mark.parametrize(
    ("body", "text"),
    [
        # narrowing ends at an assignment
        (
            """
            let w = v
            if w is int32:
                w := 'text'
                return w + 1
            return 0
            """,
            "'+' between Union[bool, int32, string] and int32",
        ),
        # a loop that assigns the name drops narrowing in the whole loop
        (
            """
            let w = v
            if w is int32:
                loop flag:
                    print(w + 1)
                    w := 'text'
            return 0
            """,
            "'+' between Union[bool, int32, string] and int32",
        ),
        # and after it
        (
            """
            let w = v
            if w is int32:
                for i in 0..2:
                    w := 'text'
                print(w + 1)
            return 0
            """,
            "'+' between Union[bool, int32, string] and int32",
        ),
        # a compound assignment reads the declared type
        (
            """
            let w = v
            if w is int32:
                w += 1
            return 0
            """,
            "Union[bool, int32, string]",
        ),
        # the positive type does not leak past an if that can fall through
        (
            """
            if v is string:
                print(len(v))
            return len(v)
            """,
            "len",
        ),
        # a loop with a break does not narrow the code after it
        (
            """
            let w = v
            loop w is int32:
                break
            return len(w)
            """,
            "len",
        ),
        # the right of `and` is not narrowed by `or`
        (
            """
            return v is string or len(v) > 0 ? 1 : 0
            """,
            "len",
        ),
    ],
)
def test_narrowing_ends(body: str, text: str) -> None:
    found = messages(indent(body))
    assert any(text in message for message in found), found


def test_fields_and_calls_are_tested_but_not_narrowed() -> None:
    header = (
        "record Holder:\n    value: Union[int32, string]\n\n"
        "fn make() -> (Union[int32, string]):\n    return 1\n\n"
        "fn f(holder: Holder) -> int64:\n"
    )
    analyze(indent("let a = holder.value is string\nlet b = make() is int32\nreturn 0\n"), header)
    found = messages(indent("if holder.value is string:\n    return len(holder.value)\nreturn 0\n"), header)
    assert any("len" in message for message in found), found


def test_a_type_test_and_a_none_test_narrow_an_option_of_a_union() -> None:
    header = "fn f(o: Option[Union[int64, string]]) -> int64:\n"
    analyze(indent("if o is string:\n    return len(o)\nreturn 0\n"), header)
    analyze(indent("if o is not int64:\n    let rest: Option[string] = o\nreturn 0\n"), header)
    analyze(indent("if o is not None:\n    let rest: Union[int64, string] = o\nreturn 0\n"), header)


def test_a_new_binding_in_the_region_shadows_the_narrowed_name() -> None:
    analyze(indent("if v is int32:\n    let v = 'text'\n    return len(v)\nreturn 0\n"))
