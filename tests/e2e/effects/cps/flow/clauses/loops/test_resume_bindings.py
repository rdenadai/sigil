"""Clause loops that bind or assign resume values of any type."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """effect Choice:
    fn pick() -> int32:
        ...

effect Probe:
    fn ask() -> int32:
        ...

record Pair:
    a: int32
    b: int32

fn more(k: int32) -> bool & {Probe}:
    return k < 3

fn choose() -> RESULT & {Choice, Probe}:
    let first: int32 = perform Choice.pick()
    let extra: int32 = perform Probe.ask()
    let second: int32 = perform Choice.pick()
    return VALUE

fn route() -> RESULT & {Probe}:
    return handle choose():
        effect Choice.pick():
CLAUSE

fn main() -> None:
    let result: RESULT = handle route():
        effect Probe.ask() => resume 5
    print(OUTPUT)
"""

STRING = ("string", "`{first}{extra}{second}`", "result")


def _program(kind: tuple[str, str, str], clause: str) -> str:
    result, value, output = kind
    body = "\n".join(f"            {line}" for line in clause.strip("\n").splitlines())
    return PROGRAM.replace("RESULT", result).replace("VALUE", value).replace("OUTPUT", output).replace("CLAUSE", body)


@pytest.mark.parametrize(
    ("kind", "clause", "expected"),
    [
        pytest.param(
            STRING,
            """let seen: string = `>`
for k in 1..3:
    let value: string = resume k
    seen := `{seen}{value},`
return seen""",
            ">>151,152,,>251,252,,\n",
            id="range-string",
        ),
        pytest.param(
            STRING,
            """let seen: string = `>`
let k: int32 = 1
loop k < 3:
    let value: string = resume k
    seen := `{seen}{value},`
    k := k + 1
return seen""",
            ">>151,152,,>251,252,,\n",
            id="condition-string",
        ),
        pytest.param(
            STRING,
            """let seen: string = `>`
let k: int32 = 1
loop more(k):
    let value: string = resume k
    seen := `{seen}{value},`
    k := k + 1
return seen""",
            ">>151,152,,>251,252,,\n",
            id="immediate-condition-string",
        ),
        pytest.param(
            STRING,
            """let seen: string = ``
for k in 1..3:
    seen := resume k
return seen""",
            "252\n",
            id="assigned-string",
        ),
        pytest.param(
            STRING,
            """let seen: string = `>`
for k in 1..3:
    seen := `{seen}{resume k},`
return seen""",
            ">>151,152,,>251,252,,\n",
            id="interpolated",
        ),
        pytest.param(
            STRING,
            """let seen: string = `>`
for k in 1..3:
    let tag: string = `t{k}`
    let value: string = resume k
    seen := `{seen}{tag}{value}`
return seen""",
            ">t1>t1151t2152t2>t1251t2252\n",
            id="pure-binding",
        ),
        pytest.param(
            ("int64", "first * 100 + extra * 10 + second", "result"),
            """let total: int64 = 0
for k in 1..3:
    total := total + resume k
return total""",
            "806\n",
            id="int64",
        ),
        pytest.param(
            ("list[int32]", "[first, extra, second]", "result"),
            """let count: int32 = 0
let last: list[int32] = []
for k in 1..3:
    let items: list[int32] = resume k
    count := count + int32(len(items))
    last := items
last.append(count)
return last""",
            "[2, 5, 2, 6, 8]\n",
            id="list",
        ),
        pytest.param(
            ("Pair", "Pair { a: first, b: second }", "result.a * 10 + result.b"),
            """let best: Pair = Pair { a: 0, b: 0 }
for k in 1..3:
    let value: Pair = resume k
    if value.a + value.b > best.a + best.b:
        best := value
return best""",
            "22\n",
            id="record",
        ),
    ],
)
def test_clause_loop_binds_resume_value(tmp_path: Path, kind: tuple[str, str, str], clause: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: each resumed value is owned by its binding until the iteration ends.
    run_with_asan(tmp_path, _program(kind, clause), expected)


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param(
            """let seen: string = `>`
for k in 1..4:
    if k == 2:
        seen := `{seen}a{resume k},`
    else if k == 3:
        let value: string = resume k
        seen := `{seen}b{value},`
    else:
        seen := `{seen}c,`
return seen""",
            ">c,a>c,a252,b253,,b>c,a352,b353,,\n",
            id="arms",
        ),
        pytest.param(
            """let seen: string = `>`
let k: int32 = 0
loop k < 3:
    k := k + 1
    if k != 2:
        let value: string = resume k
        seen := `{seen}{value},`
return seen""",
            ">>151,153,,>351,353,,\n",
            id="condition-loop",
        ),
        pytest.param(
            """let best: int32 = 0
for k in 1..4:
    if k > 1:
        best := best + resume k
return best""",
            "1210\n",
            id="scalar",
        ),
        pytest.param(
            """let seen: string = `>`
for k in 1..4:
    let tag: string = `t{k}`
    if k == 2:
        return resume k
    seen := `{seen}{tag}`
return seen""",
            "252\n",
            id="returned-string",
        ),
    ],
)
def test_clause_loop_binds_resume_value_in_branch(tmp_path: Path, clause: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a branch may bind a resume value; the value lives until the branch ends.
    kind = STRING if "string" in clause else ("int32", "first * 100 + extra * 10 + second", "result")
    run_with_asan(tmp_path, _program(kind, clause), expected)
