"""Clause cleanup on the dispatch stack; coverage program: docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SOURCE = """effect Choice:
    fn pick() -> int32:
        ...
    fn other(value: int32) -> int32:
        ...

fn choose(count: int32) -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..count:
        total := total + perform Choice.pick()
    return total

fn route(count: int32) -> int32 & {Choice}:
    let runs: int32 = 0
    let result: int32 = handle choose(count):
        effect Choice.pick():
            try:
PROTECTED
            finally:
                runs := runs + 1
    print(`route {result} {runs}`)
    return result

fn main() -> None:
    let result: int32 = handle route(COUNT):
        effect Choice.other(value):
OUTER
        effect Choice.pick() => resume 1
    print(result)
"""
TWICE = "let left: int32 = resume value\n            let right: int32 = resume value + 1\n            return left + right"


def _program(protected: str, count: int, outer: str = "return resume value") -> str:
    protected = "\n".join(f"                {line}" for line in protected.splitlines())
    outer = "            " + outer
    return SOURCE.replace("PROTECTED", protected).replace("OUTER", outer).replace("COUNT", str(count))


@pytest.mark.parametrize(
    "protected",
    ["return resume 1", "let result: int32 = resume 1\nreturn result"],
    ids=["terminal", "with_code_after"],
)
def test_clause_finally_does_not_limit_depth(tmp_path: Path, protected: str) -> None:
    result = run_program(tmp_path, _program(protected, 200_000), capture_native_output=True)
    assert (result.returncode, result.stdout) == (0, "route 200000 200000\n200000\n"), result.stderr


@pytest.mark.parametrize(
    ("protected", "outer", "expected"),
    [
        pytest.param("return resume 1", "return resume value", "route 3 3\n3\n", id="terminal"),
        pytest.param(
            "let a: int32 = resume 1\nlet b: int32 = resume 2\nreturn a + b",
            "return resume value",
            "route 36 7\n36\n",
            id="resumes_twice",
        ),
        pytest.param(
            "let a: int32 = resume 1\nlet b: int32 = perform Choice.other(a)\nreturn b + 1",
            "return resume value",
            "route 6 3\n6\n",
            id="suspends_after_resume",
        ),
        pytest.param(
            "let a: int32 = resume 1\nlet b: int32 = perform Choice.other(a)\nreturn b + 1",
            TWICE,
            "route 6 3\nroute 7 3\nroute 7 3\nroute 8 3\nroute 7 3\nroute 8 3\nroute 8 3\nroute 9 3\n60\n",
            id="outer_resumes_twice",
        ),
        pytest.param(
            "let a: int32 = resume 1\nlet b: int32 = perform Choice.other(a)\nreturn b + 1",
            "abort 77",
            "77\n",
            id="outer_aborts",
        ),
        pytest.param(
            "let a: int32 = resume 1\nif a > 1:\n    return 5\nelse:\n    return a",
            "return resume value",
            "route 5 3\n5\n",
            id="branches_after_resume",
        ),
    ],
)
def test_clause_finally_runs_once_per_resume(tmp_path: Path, protected: str, outer: str, expected: str) -> None:
    run_with_asan(tmp_path, _program(protected, 3, outer), expected)


# An outer resume copies the requests that the clauses hold, and drops the original from the newest to the oldest.
FORWARDED_TWICE = """effect Out:
    fn o(t: string) -> string:
        ...

effect Ask:
    fn next(key: string) -> string:
        ...

fn work(p: string) -> string & {Ask}:
    let n: string = '1'
    try:
        perform Ask.next('1')
        n := '2'
        perform Ask.next('2')
    finally:
        print(`fin {n}`)
    print('end')
    return 'r'

fn relay(p: string) -> string & {Out}:
    return handle work(p):
        effect Ask.next(k):
            let x: string = perform Out.o(k)
            return resume x

fn main() -> None:
    let r = handle relay('p'):
        effect Out.o(t):
            let done = resume t
            return done
    print(r)
"""

FORWARDED_AFTER_COPY = """effect Out:
    fn o(t: string) -> string:
        ...

effect Ask:
    fn next(key: string) -> string:
        ...

fn work(p: string) -> string & {Ask}:
    try:
        perform Ask.next('A')
        print('done A')
    finally:
        print('fin A')
    perform Ask.next('B')
    return 'r'

fn relay(p: string) -> string & {Out}:
    return handle work(p):
        effect Ask.next(k):
            if k == 'B':
                let c: string = perform Out.o(k)
                return resume c
            resume k
            print('again')
            return resume k

fn main() -> None:
    let r = handle relay('p'):
        effect Out.o(t):
            let done = resume t
            return done
    print(r)
"""

# Each forward of one clause leaves an original: every one drops `n` before `a`.
FORWARDED_IN_A_ROW = """effect Ask:
    fn next(k: string) -> string:
        ...
    fn num(k: string) -> string:
        ...
effect Out:
    fn o(k: string) -> string:
        ...
fn work() -> string & {Ask}:
    try:
        perform Ask.next('a')
    finally:
        print('fin a')
    try:
        perform Ask.num('n')
    finally:
        print('fin n')
    return 'end'
fn run() -> string & {Out}:
    return handle work():
        effect Ask.next(k):
            let r1: string = resume '1'
            print('between')
            let r2: string = resume '2'
            return r1
        effect Ask.num(k):
            perform Out.o('x')
            print('mid')
            perform Out.o('y')
            return resume '1'
fn main() -> None:
    print(handle run():
        effect Out.o(t):
            let done = resume t
            return done)
"""


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        pytest.param(FORWARDED_TWICE, "fin 2\nend\nfin 2\nfin 1\nr\n", id="order"),
        pytest.param(FORWARDED_AFTER_COPY, "done A\nfin A\nagain\ndone A\nfin A\nfin A\nfin A\nr\n", id="count"),
        pytest.param(
            FORWARDED_IN_A_ROW,
            "fin a\nmid\nfin n\nbetween\nfin a\nmid\nfin n\nfin a\n" + "fin n\nfin a\n" * 4 + "end\n",
            id="originals",
        ),
    ],
)
def test_forwarding_copies_held_requests(tmp_path: Path, program: str, expected: str) -> None:
    run_with_asan(tmp_path, program, expected)
