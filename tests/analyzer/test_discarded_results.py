"""A statement cannot drop a Result: see docs/proposals/018-result-and-try.md, "Discarded results"."""

from __future__ import annotations

import pytest

PROGRAM = """
record Failure:
    message: string

fn save() -> Result[None, Failure]:
    return Err(Failure { message: 'disk full' })

async fn later() -> Result[int32, string]:
    return Err('lost')

async fn quiet() -> int32:
    return 1

fn twice() -> Result[Result[None, Failure], Error]:
    return Ok(save())

effect Log:
    fn note(text: string) -> Result[None, Failure]:
        ...

fn note() -> None & {Log}:
    let _ = perform Log.note('')

class Store:
    pub last: Result[None, string] = Ok(None)

    pub fn put(self) -> Result[int32, string]:
        return Err('no')

fn same[T](value: T) -> T:
    return value

fn touch[T](value: T) -> None:
    same(value)

fn show(value: int32) -> None:
    print(value)

async fn main() -> Result[None, Error]:
    {statement}
    return Ok(None)
"""


def codes(analyze, statement: str) -> list[str]:
    try:
        analyze(PROGRAM.replace("{statement}", statement))
    except ExceptionGroup as error:
        return [item.code for item in error.exceptions]
    return []


@pytest.fixture
def analyze(parse):
    from src.analyzer import SemanticAnalyzer

    return lambda source: SemanticAnalyzer(parse(source)).analyze()


@pytest.mark.parametrize(
    "statement",
    [
        "save()",
        "Store().put()",
        "await later()",
        "spawn(later())",
        "same(save())",
        "try twice()",
        "[1] |> each(show)",
        "true ? save() : save()",
        "if true:\n        save()",
        "for x in [1]:\n        save()",
        "match 1:\n        1 => save()\n        _ => print(1)",
        "try:\n        print(1)\n    finally:\n        save()",
    ],
)
def test_discarded_result_is_an_error(analyze, statement: str) -> None:
    assert codes(analyze, statement) == ["E0437"]


def test_what_a_handler_answers_is_not_dropped(analyze) -> None:
    source = PROGRAM.replace("{statement}", "print(1)")
    analyze(source)
    with pytest.raises(ExceptionGroup) as caught:
        analyze(source.replace("let _ = perform", "perform"))
    assert [error.code for error in caught.value.exceptions] == ["E0437"]


@pytest.mark.parametrize(
    "statement",
    [
        "let _ = save()",
        "try save()",
        "let _ = await later()",
        "let _ = spawn(later())",
        "let task = spawn(later())\n    print(await task)",
        "spawn(quiet())",
        "await quiet()",
        "try [1] |> each(show)",
        "touch(save())",
        "let f = lambda => save()\n    let _ = f()",
        "match save():\n        Ok(_) => print(1)\n        Err(error) => print(error.message)",
        "let m: map[string, int32] = {}\n    m.remove('a')",
    ],
)
def test_result_that_is_used_or_dropped_on_purpose(analyze, statement: str) -> None:
    assert codes(analyze, statement) == []


def test_discarded_task_keeps_its_own_error(analyze) -> None:
    assert codes(analyze, "later()") == ["E0309"]


@pytest.mark.parametrize(
    ("statement", "advice"),
    [("save()", "`let _ = ...`"), ("match 1:\n        1 => save()\n        _ => print(1)", "`let _ = match ...`")],
)
def test_the_help_fits_the_place(analyze, statement: str, advice: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(PROGRAM.replace("{statement}", statement))
    assert caught.value.exceptions[0].help.endswith(f"discard it on purpose with {advice}")
