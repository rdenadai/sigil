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


# docs/examples/04-expert/20-effects.sl: a clause owns nothing of the function around its `handle`.
FORWARDING = """effect Ask:
    fn next(k: string) -> string:
        ...
effect Out:
    fn o(k: string) -> string:
        ...
fn parse(t: string) -> Result[string, string]:
    return t.contains('z') ? Err(`bad {t}`) : Ok(`{t}!`)
fn work(p: string) -> Result[string, string] & {Ask}:
    let a: string = perform Ask.next(p)
    let b: string = perform Ask.next(`{p}z`)
    return Ok(`{a}{b}`)
fn relay(p: string, items: list[string]) -> Result[string, string] & {Out}:
    return handle work(p):
        effect Ask.next(k):
            if k.contains('p'):
                try:
                    print(try parse(k))
                catch c:
                    print(c)
            for i in 0..2:
                try:
                    print(try parse(`{k}{i}`))
                catch c:
                    print(c)
            let up: string = perform Out.o(`{k}{items.len()}`)
            return resume up
fn main() -> None:
    let r: Result[string, string] = handle relay(`p{1}`, [`x{2}`]):
        effect Out.o(k) => resume k
    match r:
        Ok(v) => print(v)
        Err(e) => print(e)
"""

PLAIN = """effect Ask:
    fn next(k: string) -> string:
        ...
fn parse(t: string) -> Result[string, string]:
    return t.contains('z') ? Err(`bad {t}`) : Ok(`{t}!`)
fn work(p: string) -> Result[string, string] & {Ask}:
    return Ok(perform Ask.next(p))
fn relay(p: string) -> Result[string, string]:
    let own: list[string] = [`o{p}`]
    return handle work(p):
        effect Ask.next(k):
            if k.contains('p'):
                try:
                    print(try parse(`{k}z`))
                catch c:
                    print(c)
            return resume `{k}{own.len()}`
fn main() -> None:
    match relay(`p{1}`):
        Ok(v) => print(v)
        Err(e) => print(e)
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(FORWARDING, "p1!\np10!\np11!\nbad p1z\nbad p1z0\nbad p1z1\np11p1z1\n", id="parameters"),
        pytest.param(PLAIN, "bad p1z\np11\n", id="no-effects"),
    ],
)
def test_clause_try_leaves_the_values_of_its_function(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)
