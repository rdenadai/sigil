"""`pure fn` and the empty effect clause `& {}`, for docs/examples/04-expert/29-pure-functions.sl."""

from __future__ import annotations

import pytest

from src.parser import ASTType, ParserError


def functions(parse, source: str) -> list:
    return [node.value for node in parse(source)["body"] if node.type == ASTType.FUNCTION_DECLARATION]


@pytest.mark.parametrize(
    "header",
    [
        "pure fn f(x: int32) -> int32:",
        "pure function f(x: int32) -> int32:",
        "pure async fn f(x: int32) -> int32:",
        "fn f(x: int32) -> int32 & {}:",
        "pure fn f(x: int32) -> int32 & {}:",
    ],
)
def test_both_spellings_declare_a_pure_function(parse, header: str) -> None:
    [function] = functions(parse, f"{header}\n    return x\n")
    assert (function.is_pure, function.effects) == (True, ())


def test_a_function_without_a_clause_or_with_effects_is_not_pure(parse) -> None:
    plain, effectful = functions(parse, "fn f() -> None:\n    pass\nfn g() -> None & {Ask}:\n    pass\n")
    assert (plain.is_pure, effectful.is_pure, effectful.effects) == (False, False, ("Ask",))


def test_methods_protocol_methods_lambdas_and_exports_can_be_pure(parse) -> None:
    body = parse(
        "class A:\n    pub static pure fn make() -> int32:\n        return 1\n"
        "protocol P:\n    pure fn name(self) -> string\n    fn size(self) -> int32 & {}\n"
        "export pure fn e() -> int32:\n    return 1\n"
        "let f = lambda x: int32 -> int32 & {} => x\n"
    )["body"]
    method = body[0].children[0].value
    assert method.fn.is_pure and method.is_static and method.is_pub
    assert [member.value.fn.is_pure for member in body[1].children] == [True, True]
    assert body[2].children[0].value.is_pure
    assert body[3].children[0].value.is_pure


def test_a_callable_type_keeps_an_empty_clause_apart_from_none(parse) -> None:
    [function] = functions(
        parse, "fn f(a: Callable[int32, int32] & {}, b: Callable[int32, int32]) -> None:\n    pass\n"
    )
    assert ["pure" in parameter.declared_type.metadata for parameter in function.params] == [True, False]


def test_an_unparenthesized_clause_belongs_to_the_function_and_not_to_its_result(parse) -> None:
    own, result = functions(
        parse,
        "fn f() -> Callable[int32, int32] & {}:\n    return g\n"
        "fn h() -> (Callable[int32, int32] & {}):\n    return g\n",
    )
    assert (own.is_pure, "pure" in own.return_type_node.metadata) == (True, False)
    assert (result.is_pure, "pure" in result.return_type_node.metadata) == (False, True)


def test_pure_stays_an_ordinary_name(parse) -> None:
    body = parse("let pure = 1\nfn main() -> None:\n    let x = pure\n    pure(x)\n    print(pure)\n")["body"]
    assert body[0].value.name == "pure"
    assert len(body[1].children) == 3


def test_pure_before_another_statement_is_an_error(parse) -> None:
    with pytest.raises((ParserError, ExceptionGroup)):
        parse("pure let x = 1\n")
