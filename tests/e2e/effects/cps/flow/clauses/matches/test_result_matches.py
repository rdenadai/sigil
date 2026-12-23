"""Matches on `Result` and `Option` values in handler clauses own what they read."""

from pathlib import Path
from textwrap import indent

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a clause may resume more than once, or abort.
SOURCE = """effect Ask:
    fn next(key: string) -> string:
        ...

fn parse(text: string) -> Result[string, string]:
    return text == 'z' ? Err(`bad {text}`) : Ok(`{text}!`)

fn work(tag: string) -> Result[string, string] & {Ask}:
    let first: string = perform Ask.next(tag)
    return first == 'stop' ? Err(first) : Ok(first)

fn run(tag: string) -> Result[string, string]:
    return handle work(tag):
        effect Ask.next(key):
BODY

fn main() -> None:
    let tag: string = input()
    for item in [tag, 'z']:
        match run(item):
            Ok(text) => print(`ok {text}`)
            Err(error) => print(`error {error}`)
"""


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "match parse(key):\n    Ok(text) => print(text)\n    Err(error) => print(error)\nreturn resume key",
            ["a!", "ok a", "bad z", "ok z"],
            id="statement",
        ),
        pytest.param(
            "let one: Result[string, string] = resume 'stop'\nlet two: Result[string, string] = resume key\n"
            "match one:\n    Ok(text) => print(text)\n    Err(error) => print(error)\n"
            "return match two:\n    Ok(text) => resume `{text}{key}`\n    Err(error) => abort Err(error)",
            ["stop", "ok aa", "stop", "ok zz"],
            id="resumed-twice",
        ),
        pytest.param(
            "return match parse(key):\n    Ok(text) => resume text\n    Err(error) => abort Err(`{error}?`)",
            ["ok a!", "error bad z?"],
            id="abort-arm",
        ),
        pytest.param(
            "let last: Result[string, string] = Err('none')\nmatch parse(key):\n    Ok(text) => last := resume text\n"
            "    Err(error) => last := resume `{error}+`\nreturn last",
            ["ok a!", "ok bad z+"],
            id="assigned-resume",
        ),
        pytest.param(
            "let got: Result[string, string] = resume 'stop'\nlet text: string = ''\ntry:\n    text := try parse(key)\n"
            "    text := `{text}{try got}`\ncatch 'other':\n    print('never')\ncatch error:\n    text := `{error} {text}`\n"
            "finally:\n    print(text)\nreturn resume text",
            ["stop a!", "ok stop a!", "bad z ", "ok bad z "],
            id="try",
        ),
        pytest.param(
            "for item in [key, 'z']:\n    match parse(item):\n        Ok(text) => print(text)\n"
            "        Err(error) => print(error)\n    match resume item:\n        Ok(text) => print(`r {text}`)\n"
            "        Err(error) => print(error)\nreturn resume 'end'",
            ["a!", "r a", "bad z", "r z", "ok end", "bad z", "r z", "bad z", "r z", "ok end"],
            id="loop",
        ),
    ],
)
def test_clause_match_owns_its_values(tmp_path: Path, body: str, expected: list[str]) -> None:
    source = SOURCE.replace("BODY", indent(body, " " * 12))
    run_with_asan(tmp_path, source, "\n".join(expected) + "\n", input_data="a\n")
