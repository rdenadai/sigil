"""LLVM IR size of handler clauses with several suspending branches."""

import sys
import time

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

pytestmark = pytest.mark.performance

SOURCE = """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flag: bool) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 1
BODY
            return resume value

fn main() -> None:
    let result: int32 = handle route(true):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
"""


def _ir_size(branches: int, name: str) -> int:
    body = "\n".join(
        f"            if flag:\n"
        f"                let {name.format(index)}: int32 = perform Choice.second()\n"
        f"                print({name.format(index)})"
        for index in range(branches)
    )
    tokens = Lexer("clause.sl", SOURCE.replace("BODY", body).splitlines()).tokenize()
    return len(CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate())


@pytest.mark.parametrize("name", ["item{}", "value"], ids=["distinct", "shadowing"])
def test_consecutive_suspending_branches_do_not_multiply_ir(name: str) -> None:
    # Emitting the suffix once per arm doubled the IR for every branch.
    assert _ir_size(8, name) < 4 * _ir_size(4, name)


MATCH_SOURCE = """effect Ask:
    fn note(text: string) -> int32:
        ...

effect Outer:
    fn word() -> string:
        ...

fn describe() -> string & {Ask}:
    let first: int32 = perform Ask.note('abc')
    return `{first}`

fn route() -> string & {Outer}:
    let total: string = handle describe():
        effect Ask.note(text):
BODY
    return total

fn main() -> None:
    let result: string = handle route():
        effect Outer.word() => resume `w`
    print(result)
"""


def _match_cost(matches: int) -> tuple[int, float]:
    body = "\n".join(
        f"            let label{index}: string = match len(text) + {index}:\n"
        f"                3 => perform Outer.word()\n"
        f"                4 => `four`\n"
        f"                _ => `other`"
        for index in range(matches)
    )
    body += "\n            return resume int32(" + " + ".join(f"len(label{index})" for index in range(matches)) + ")"
    started = time.process_time()
    tokens = Lexer("clause.sl", MATCH_SOURCE.replace("BODY", body).splitlines()).tokenize()
    size = len(CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate())
    return size, time.process_time() - started


def test_consecutive_match_values_grow_linearly() -> None:
    # Running the rest of the block in every arm of a match value tripled the IR for every match.
    small_size, small_time = _match_cost(4)
    large_size, large_time = _match_cost(8)
    assert large_size < 4 * small_size
    assert large_time < 6 * small_time + 1.0


SEQUENCE_SOURCE = """effect Ask:
    fn next(key: string) -> string:
        ...

effect Log:
    fn log(key: string) -> string:
        ...

fn parse(text: string) -> Result[string, string]:
    return Ok(text)

fn work() -> Result[string, string] & {Ask}:
    return Ok(perform Ask.next('k'))

fn run() -> Result[string, string] & {Log}:
    return handle work():
        effect Ask.next(key):
            let text: string = key
BODY
            return resume text

fn main() -> None:
    let result: Result[string, string] = handle run():
        effect Log.log(key) => resume key
"""

# docs/examples/04-expert/20d-effect-clauses.sl: a clause holds the statements of a function.
STATEMENTS = {
    "loop": "for i in 0..3:\n    let said: string = perform Log.log('i')\n    text := `{text}{said}`",
    "loop_control": "for i in 0..3:\n    if i == 1:\n        continue\n    text := perform Log.log(text)\n    if text == 'q':\n        break",
    "loop_resume": "for i in 0..3:\n    resume text",
    "try_catch": "try:\n    text := perform Log.log(try parse(text))\ncatch error:\n    text := perform Log.log(error)",
    "try_finally": "try:\n    text := perform Log.log(text)\nfinally:\n    print('done')",
    "match": "match parse(text):\n    Ok(value) => print(perform Log.log(value))\n    Err(error) => print(error)",
}


def _sequence_ir_size(statement: str, count: int) -> int:
    body = "\n".join("            " + line for line in statement.split("\n") * count)
    tokens = Lexer("clause.sl", SEQUENCE_SOURCE.replace("BODY", body).splitlines()).tokenize()
    return len(CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate())


@pytest.mark.parametrize("statement", STATEMENTS.values(), ids=STATEMENTS.keys())
def test_consecutive_statements_grow_linearly(statement: str) -> None:
    # Each loop that performs multiplied the IR by 4.5: five of them took 17 MB and 30 seconds.
    started = time.process_time()
    assert _sequence_ir_size(statement, 16) < 2.5 * _sequence_ir_size(statement, 8)
    assert time.process_time() - started < 10


def _nested_ir_size(depth: int) -> int:
    lines = ["text := perform Log.log(text)"]
    for index in range(depth):
        lines = [f"for i{index} in 0..2:", *(f"    {line}" for line in lines), "text := perform Log.log(text)"]
    tokens = Lexer(
        "clause.sl", SEQUENCE_SOURCE.replace("BODY", "\n".join(f"            {line}" for line in lines)).splitlines()
    ).tokenize()
    return len(CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate())


def test_nested_loops_do_not_multiply_ir() -> None:
    assert _nested_ir_size(8) < 3 * _nested_ir_size(4)


NESTED = {
    "optional": ("perform Ask.next('z')", "a?.join({}) ?? 'q'"),
    "ternary_in_a_call": ("next('z')", "next(s == 'a' ? {} : next('b'))"),
    "ternary_beside_a_call": ("next('z')", "same(s == 'a' ? {} : next('b'))"),
}


@pytest.mark.parametrize("form", list(NESTED))
def test_nested_arguments_do_not_double_the_work(form: str) -> None:
    """Each level was lowered once to check it and once more to emit it."""

    def calls(depth: int) -> int:
        value, level = NESTED[form]
        for _ in range(depth):
            value = level.format(value)
        source = f"""effect Ask:
    fn next(k: string) -> string:
        ...
class A:
    pub fn join(self, k: string) -> string:
        return k
fn same(k: string) -> string:
    return k
fn next(k: string) -> string & {{Ask}}:
    return perform Ask.next(k)
fn nested(a: Option[A], s: string) -> string & {{Ask}}:
    return {value}
fn main() -> None:
    let r: string = handle nested(None, 's'):
        effect Ask.next(k) => resume k
    print(r)
"""
        analysis = SemanticAnalyzer(Parser(Lexer("nested.sl", source.splitlines()).tokenize()).parse()).analyze()
        count = 0

        def profile(frame, event, argument):
            nonlocal count
            count += event == "call"

        previous = sys.getprofile()
        sys.setprofile(profile)
        try:
            CodeGenerator(analysis).generate()
        finally:
            sys.setprofile(previous)
        return count

    assert calls(12) < 4 * calls(6)
