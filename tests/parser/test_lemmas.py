"""`lemma fn` declares a proof, and `lemma` stays a name everywhere else.

Coverage program: docs/examples/04-expert/32c-lemmas.sl.
"""

import pytest

from src.parser.schema import ASTType, ParserError


def test_a_lemma_is_a_pure_function(parse):
    ast = parse("lemma fn same(n: int32) -> None:\n    ensures n == n\n    return\n")
    function = ast["body"][0]
    assert function.type == ASTType.FUNCTION_DECLARATION
    assert function.value.is_lemma and function.value.is_pure
    assert [clause.value for clause in function.metadata["contract"]] == ["ensures"]


def test_the_return_type_can_be_left_out(parse):
    assert parse("lemma fn same(n: int32):\n    ensures n == n\n    return\n")["body"][0].value.is_lemma


def test_a_lemma_can_be_exported_and_strict(parse):
    ast = parse("@verify(strict)\nexport lemma fn same(n: int32):\n    ensures n == n\n    return\n")
    lemma = ast["body"][0].children[0]
    assert lemma.value.is_lemma and lemma.metadata["verify_strict"]


def test_lemma_is_a_name_everywhere_else(parse):
    ast = parse("fn lemma(lemma: int32) -> int32:\n    return lemma + 1\nlet lemma: int32 = 2\n")
    assert not ast["body"][0].value.is_lemma


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("lemma fn same[T](n: T):\n    ensures 1 == 1\n    return\n", "no type parameters|takes no type"),
        ("lemma fn same(n: int32) -> int32:\n    ensures n == n\n    return 1\n", "returns nothing"),
        ("lemma fn same(n: int32) -> list[int32]:\n    ensures n == n\n    return [1]\n", "returns nothing"),
        ("lemma fn same(n: int32):\n    requires n > 0\n    return\n", "has no `ensures`"),
        ("lemma fn same(n: int32):\n    return\n", "has no `ensures`"),
        ("@cached\nlemma fn same(n: int32):\n    ensures n == n\n    return\n", "takes no decorator"),
        ("fn f():\n    lemma fn same(n: int32):\n        ensures n == n\n        return\n", "at the top of a file"),
        ("lemma fn main():\n    ensures 1 == 1\n    return\n", "`main` cannot be a lemma"),
    ],
)
def test_what_a_lemma_cannot_be(parse, source, message):
    with pytest.raises(ExceptionGroup) as raised:
        parse(source)
    error = raised.value.exceptions[0]
    assert isinstance(error, ParserError)
    assert error.code == "E0436"
    assert raised.group_contains(ParserError, match=message)
