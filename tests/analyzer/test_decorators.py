from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FunctionType, INT32
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("decorators.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_decorated_function_keeps_public_signature() -> None:
    result = analyze(
        """
        fn identity(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
            return wrapped

        @identity
        fn increment(value: int32) -> int32:
            return value + 1

        fn main() -> None:
            let result: int32 = increment(1)
            print(result)
        """
    )

    increment = result["symbols"]["increment"]
    assert isinstance(increment.type, FunctionType)
    assert increment.type.parameters == (INT32,)
    assert increment.type.returns == INT32


def test_class_decorator_accepts_opaque_class_value() -> None:
    result = analyze(
        """
        fn register(value: ClassValue[Widget]) -> ClassValue[Widget]:
            return value

        @register
        class Widget:
            value: int32 = 1
        """
    )

    assert result["symbols"]["Widget"].name == "Widget"


def test_function_decorator_rejects_changed_signature() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn invalid(wrapped: Callable[int32, int32]) -> int32:
                return 0

            @invalid
            fn increment(value: int32) -> int32:
                return value + 1
            """
        )

    assert any("must accept and return the same function value type" in str(item) for item in error.value.exceptions)


def test_class_decorator_rejects_local_class_declarations() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                @register
                class NestedService:
                    value: int32 = 1
            """
        )

    assert any("Class decorators are only supported at module scope" in str(item) for item in error.value.exceptions)


def test_generic_identity_decorator_can_preserve_generic_function_signature() -> None:
    result = analyze(
        """
        fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
            return wrapped

        @identity
        fn echo[U](value: U) -> U:
            return value

        fn main() -> None:
            let result: int32 = echo[int32](41)
        """
    )

    assert result["symbols"]["echo"].type_parameters == ("U",)


def test_decorated_function_that_reads_input_still_blocks() -> None:
    # docs/examples/02-intermediate/13-decorators.sl
    with pytest.raises(ExceptionGroup) as caught:
        analyze(
            """
            fn trace(action: Callable[string]) -> Callable[string]:
                return action

            @trace
            fn read() -> string:
                return input()

            async fn go() -> string:
                return read()

            fn main() -> None:
                print('ok')
            """
        )

    assert [error.code for error in caught.value.exceptions] == ["E0374"]


EFFECT_DECORATORS = """effect Ask:
    fn ask() -> string:
        ...

fn plain(f: Callable[string]) -> Callable[string]:
    return f

fn keep(f: Callable[string] & {Ask}) -> (Callable[string] & {Ask}):
    return f

fn answer(f: Callable[string] & {Ask}) -> Callable[string]:
    fn wrapped() -> string:
        return handle f():
            effect Ask.ask() => resume 'answer'
    return wrapped

fn add(f: Callable[string]) -> (Callable[string] & {Ask}):
    fn wrapped() -> string & {Ask}:
        return perform Ask.ask()
    return wrapped

fn pick(n: int32) -> Callable[Callable[string], Callable[string]]:
    return plain

const plain_name = plain
const answer_name = answer
const add_name = add
const add_choice = true ? add : add

"""
ASKING = "fn late() -> string & {Ask}:\n    return perform Ask.ask()\n"
PURE = "fn late() -> string:\n    return 'late'\n"


def effect_errors(source: str) -> list[str | None]:
    try:
        analyze(EFFECT_DECORATORS + source)
    except ExceptionGroup as group:
        return [getattr(error, "code", None) for error in group.exceptions]
    return []


@pytest.mark.parametrize("decorators", ["@plain", "@plain_name", "@pick(1)", "@plain\n@keep", "@answer\n@plain"])
def test_a_decorator_cannot_hide_a_user_effect(decorators: str) -> None:
    # docs/examples/02-intermediate/13-decorators.sl
    assert effect_errors(f"{decorators}\n{ASKING}") == ["E0384"]


@pytest.mark.parametrize("decorators", ["@answer", "@answer_name", "@plain\n@answer", "@answer\n@keep"])
def test_a_decorator_that_handles_the_effect_removes_it(decorators: str) -> None:
    source = f"fn early() -> string:\n    return late()\n\n{decorators}\n{ASKING}"
    assert effect_errors(source) == []


@pytest.mark.parametrize("decorator", ["@add", "@add_name", "@add_choice"])
def test_a_caller_above_the_declaration_sees_an_added_effect(decorator: str) -> None:
    early = "fn early() -> string:\n    return late()\n\n"
    assert effect_errors(f"{early}{decorator}\n{PURE}") == ["E0375"]
    declared = early.replace("string:", "string & {Ask}:")
    assert effect_errors(f"{declared}{decorator}\n{PURE}") == []


def test_a_local_decorator_cannot_hide_a_user_effect() -> None:
    local = "\n".join(f"    {line}" for line in f"@plain\n{ASKING}".splitlines())
    assert effect_errors(f"fn outer() -> None:\n{local}\n    print('outer')\n") == ["E0384"]
