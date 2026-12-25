"""The record `PipelineError` as an `Error`, and who may build one.

Coverage program: docs/examples/04-expert/26-iterators.sl.
"""

from __future__ import annotations

import pytest

from tests.analyzer.test_core_protocols import analyze, failure


def in_function(returns: str, body: str) -> str:
    return f"record Wrong:\n    message: string\n\nfn f(values: list[int32]) -> {returns}:\n    {body}\n"


LOOP = "for value in iter(values):\n        print(value)\n    return Ok(1)"
TRY = "let value = try next(iter(values))\n    return Ok(1)"


@pytest.mark.parametrize("body", [LOOP, TRY], ids=["for", "try"])
@pytest.mark.parametrize(
    "returns",
    [
        "Result[int32, Error]",
        "Result[int32, PipelineError]",
        "Result[int32, Union[PipelineError, Wrong]]",
    ],
)
def test_the_functions_that_can_fail_with_it(body: str, returns: str) -> None:
    analyze(in_function(returns, body))


@pytest.mark.parametrize("returns", ["Result[int32, string]", "Result[int32, Wrong]"])
def test_a_loop_in_another_function_is_an_error(returns: str) -> None:
    error = failure(in_function(returns, LOOP))
    message = "Iterator loops require a return type Result[..., PipelineError] or Result[..., Error]"
    assert (error.code, error.message) == ("E0369", message)


def test_it_has_a_code_and_a_message() -> None:
    analyze(
        "fn text_of(error: PipelineError) -> string:\n    return `{error.code}{error.message}`\n\n"
        "fn as_error(error: PipelineError) -> Error:\n    return error\n"
    )


def test_a_program_cannot_build_one() -> None:
    source = "fn f() -> Result[int32, PipelineError]:\n    return Err(PipelineError { code: 'a', message: 'b' })\n"
    error = failure(source)
    assert (error.code, error.message) == ("E0300", "A program cannot build a PipelineError")


def test_a_program_can_have_a_record_of_that_name() -> None:
    analyze(
        "record PipelineError:\n    size: int32\n\n"
        "fn f() -> Result[int32, PipelineError]:\n    return Err(PipelineError { size: 1 })\n"
    )
