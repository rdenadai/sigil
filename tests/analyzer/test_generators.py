"""Generator analyzer coverage for docs/examples/04-expert/21b-generators.sl."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import ASTNode, ASTType, Parser
from conftest import find_all, find_first


def analyze(source: str):
    ast = Parser(Lexer("generators.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def errors(source: str) -> list[tuple[str | None, str]]:
    with pytest.raises(ExceptionGroup) as raised:
        analyze(source)
    return [(error.code, error.message) for error in raised.value.exceptions]


def test_generator_records_element_type_and_runtime_use() -> None:
    result = analyze(
        """
        fn counter(start: int32) -> Iterator[int32]:
            let current: int32 = start
            loop current < start + 3:
                yield current
                current := current + 1
        """
    )

    assert str(result["body"][0].metadata["generator_element"]) == "int32"
    assert result["uses_generators"] is True


def test_program_without_generators_needs_no_generator_runtime() -> None:
    assert analyze("fn main() -> None:\n    print(1)\n")["uses_generators"] is False


def test_bare_return_finishes_a_generator() -> None:
    analyze(
        """
        fn first(limit: int32) -> Iterator[int32]:
            if limit < 1:
                return
            yield limit
        """
    )


def test_generator_cannot_return_a_value() -> None:
    assert errors("fn g() -> Iterator[int32]:\n    yield 1\n    return 2\n") == [
        ("E0327", "A generator cannot return a value")
    ]


def test_yield_value_must_match_the_element_type() -> None:
    assert errors("fn g() -> Iterator[int32]:\n    yield 'x'\n") == [
        ("E0300", "Cannot yield string from a generator of Iterator[int32]")
    ]


def test_yield_widens_like_an_assignment() -> None:
    analyze("fn g(value: int32) -> Iterator[int64]:\n    yield value\n    yield 3\n")


def test_yield_requires_an_iterator_return_type() -> None:
    assert errors("fn g() -> list[int32]:\n    yield 1\n") == [
        ("E0326", "A function containing yield must return Iterator[T], not list[int32]")
    ]


def test_generator_of_none_is_rejected() -> None:
    assert errors("fn g() -> Iterator[None]:\n    yield None\n") == [
        ("E0326", "A generator cannot produce None values")
    ]


def test_yield_in_main_is_rejected() -> None:
    assert errors("fn main() -> None:\n    yield 1\n")[0][0] == "E0326"


def test_yield_outside_a_function_is_rejected() -> None:
    assert errors("yield 1\n") == [("E0326", "yield is only allowed in a function body")]


def test_yield_inside_finally_is_rejected() -> None:
    source = """
        fn g() -> Iterator[int32]:
            try:
                yield 1
            finally:
                yield 2
        """
    assert errors(source) == [("E0326", "yield is not allowed inside finally")]


def test_return_inside_finally_in_a_generator_is_rejected() -> None:
    source = """
        fn g() -> Iterator[int32]:
            try:
                yield 1
            finally:
                return
        """
    assert errors(source) == [(None, "return is not allowed inside finally")]


def test_try_body_may_yield() -> None:
    analyze(
        """
        fn g() -> Iterator[int32]:
            try:
                yield 1
            finally:
                print('done')
        """
    )


EFFECT = """
effect Ask:
    fn value() -> int32:
        ...

fn ask() -> int32 & {Ask}:
    return perform Ask.value()
"""


def test_handle_that_discharges_its_effects_is_allowed() -> None:
    analyze(
        EFFECT
        + """
fn g() -> Iterator[int32]:
    let value: int32 = handle ask():
        effect Ask.value() => resume 7
    yield value
"""
    )


def test_handle_clause_in_a_generator_may_return_a_value() -> None:
    analyze(
        EFFECT
        + """
fn g() -> Iterator[int32]:
    let value: int32 = handle ask():
        effect Ask.value():
            let first = resume 1
            let second = resume 2
            return first + second
    yield value
"""
    )


def test_yield_inside_a_handle_clause_is_rejected() -> None:
    source = (
        EFFECT
        + """
fn g() -> Iterator[int32]:
    let value: int32 = handle ask():
        effect Ask.value():
            yield 1
            resume 7
    yield value
"""
    )
    assert errors(source) == [("E0328", "yield is not allowed inside a handle in a generator")]


def test_unhandled_effect_in_a_generator_is_rejected() -> None:
    assert errors(EFFECT + "\nfn g() -> Iterator[int32]:\n    yield ask()\n") == [(None, "Unhandled effect 'Ask'")]


def test_generator_cannot_declare_effects() -> None:
    assert errors(EFFECT + "\nfn g() -> Iterator[int32] & {Ask}:\n    yield ask()\n") == [
        ("E0328", "A generator cannot declare effects")
    ]


def test_generator_cannot_block() -> None:
    assert errors("fn g() -> Iterator[string]:\n    yield input()\n") == [
        ("E0328", "A generator cannot call a function with effects {Blocking}")
    ]


def test_generators_in_local_functions_methods_and_generic_functions() -> None:
    result = analyze(
        """
        class Bag:
            items: list[int32]

            fn new(items: list[int32]):
                self.items = items

            fn values(self) -> Iterator[int32]:
                for item in self.items:
                    yield item

        fn repeat[T](value: T, count: int32) -> Iterator[T]:
            for _ in range(count):
                yield value

        fn main() -> Result[None, PipelineError]:
            fn twice(value: int32) -> Iterator[int32]:
                yield value
                yield value
            for value in twice(3):
                print(value)
            for word in repeat('a', 2):
                print(word)
            for item in Bag([1]).values():
                print(item)
            return Ok(None)
        """
    )

    declarations = [*find_all(result, ASTType.FUNCTION_DECLARATION), *find_all(result, ASTType.CLASS_METHOD)]
    generators = [node for node in declarations if "generator_element" in node.metadata]
    assert len(generators) == 3


def test_iterator_errors_end_the_generator() -> None:
    analyze(
        """
        fn evens(values: list[int32]) -> Iterator[int32]:
            let cursor = iter(values)
            let first = try next(cursor)
            for value in cursor:
                yield value
        """
    )


def test_try_on_another_error_type_is_rejected() -> None:
    source = """
        fn parse(text: string) -> Result[int32, string]:
            return Ok(1)

        fn g() -> Iterator[int32]:
            yield try parse('1')
        """
    assert errors(source) == [("E0300", "try expression error type is incompatible with enclosing Result")]


def test_loop_over_a_mutable_source_uses_a_checked_cursor() -> None:
    result = analyze(
        """
        fn g(values: list[int32], text: string) -> Iterator[int32]:
            for value in values:
                yield value
            for letter in text:
                yield 1
        """
    )

    loops = find_all(result, ASTType.FOR_STATEMENT)
    assert [loop.metadata.get("generator_cursor", False) for loop in loops] == [True, False]


def test_only_loops_that_yield_outside_finally_use_a_checked_cursor() -> None:
    result = analyze(
        """
        fn g(values: list[int32]) -> Iterator[int32]:
            try:
                for value in values:
                    if value > 0:
                        yield value
                for value in values:
                    let show = lambda item: int32 -> int32 => item
                    print(show(value))
            finally:
                for value in values:
                    print(value)
        """
    )

    loops: list[ASTNode] = []
    pending = list(result["body"])
    while pending:
        node = pending.pop(0)
        if node.type == ASTType.FOR_STATEMENT:
            loops.append(node)
        values = node.value if isinstance(node.value, list) else [node.value]
        pending.extend(child for child in (*node.children, *values) if isinstance(child, ASTNode))
    assert sorted((loop.token.line, loop.metadata.get("generator_cursor", False)) for loop in loops) == [
        (4, True),
        (7, False),
        (11, False),
    ]


def test_yield_from_checks_the_source_elements() -> None:
    result = analyze(
        """
        fn inner() -> Iterator[int32]:
            yield 1

        fn outer(values: list[int32]) -> Iterator[int32]:
            yield from values
            yield from inner()
            yield from range(1, 3)
            yield from range(1, 3) |> take(1)
        """
    )

    delegation = find_first(result, ASTType.YIELD_FROM_STATEMENT)
    assert delegation is not None
    assert str(delegation.metadata["yield_from_element"]) == "int32"
    assert errors("fn g() -> Iterator[int32]:\n    yield from 3\n") == [
        ("E0300", "yield from requires an Iterator or a source accepted by iter(), not int32")
    ]
    assert errors("fn g() -> Iterator[int32]:\n    yield from ['a']\n") == [
        ("E0300", "Cannot yield string from a generator of Iterator[int32]")
    ]


def test_local_function_inside_a_generator_is_not_a_generator() -> None:
    assert (
        errors(
            "fn g() -> Iterator[int32]:\n    fn helper() -> int32:\n        yield 1\n        return 1\n    yield 2\n"
        )[0][0]
        == "E0326"
    )


def test_yield_in_a_lambda_is_rejected() -> None:
    source = (
        EFFECT
        + """
fn g() -> Iterator[int32]:
    let f = lambda -> int32 => handle ask():
        effect Ask.value():
            yield 1
            resume 7
    yield f()
"""
    )
    assert ("E0326", "yield is not allowed in a lambda") in errors(source)


def test_yield_in_an_async_function_is_rejected() -> None:
    ast = Parser(Lexer("generators.sl", ["fn g() -> Iterator[int32]:", "    yield 1"]).tokenize()).parse()
    declaration = ast["body"][0]

    class AsyncDeclaration(type(declaration.value)):  # type: ignore[misc]
        is_async = True

    declaration.value = AsyncDeclaration(
        **{name: getattr(declaration.value, name) for name in declaration.value.__dataclass_fields__}
    )
    with pytest.raises(ExceptionGroup) as raised:
        SemanticAnalyzer(ast).analyze()

    assert [(error.code, error.message) for error in raised.value.exceptions] == [
        ("E0326", "yield is not allowed in an async function")
    ]
