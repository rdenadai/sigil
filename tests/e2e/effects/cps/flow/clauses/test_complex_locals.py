from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

SOURCE = """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn point() -> complex:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flag: bool) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let saved: complex = complex(1.0, 2.0)
BODY
            print(saved)
            return resume 5

fn main() -> None:
    let result: int32 = handle route(true):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
        effect Choice.guard() => resume true
        effect Choice.point():
            POINT
    print(result)
"""
ONCE = "return resume complex(3.0, 4.0)"
TWICE = """let a: int32 = resume complex(3.0, 4.0)
            let b: int32 = resume complex(9.0, 9.0)
            return a + b"""


def _source(body: str, point: str = ONCE) -> str:
    indented = "\n".join(f"            {line}" for line in body.splitlines())
    return SOURCE.replace("BODY", indented).replace("POINT", point)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("let x: int32 = perform Choice.second()\nprint(x)", "1\n1+2i\n5\n"),
        ("let other: complex = saved\nlet x: int32 = perform Choice.second()\nprint(other)", "1+2i\n1+2i\n5\n"),
        ("if flag:\n    let y: complex = perform Choice.point()\n    print(y)", "3+4i\n1+2i\n5\n"),
        ("if flag:\n    let saved: complex = perform Choice.point()\n    print(saved)", "3+4i\n1+2i\n5\n"),
        ("for i in 1..3:\n    let y: complex = perform Choice.point()\n    print(y)", "3+4i\n3+4i\n1+2i\n5\n"),
        (
            "for i in 1..3:\n    let y: complex = complex(7.0, 8.0)\n"
            "    let x: int32 = perform Choice.second()\n    print(y)",
            "7+8i\n7+8i\n1+2i\n5\n",
        ),
        ("for i in 1..3:\n    let y: complex = perform Choice.point()\n    print(y)\n    break", "3+4i\n1+2i\n5\n"),
        (
            "let n: int32 = 0\nloop n < 2:\n    n += 1\n    let y: complex = perform Choice.point()\n    print(y)",
            "3+4i\n3+4i\n1+2i\n5\n",
        ),
        (
            "match 3:\n    number if perform Choice.guard() => print(saved)\n    _ => print(0)",
            "1+2i\n1+2i\n5\n",
        ),
        (
            "try:\n    let y: complex = perform Choice.point()\n    print(y)\nfinally:\n    print(saved)",
            # The resumed clone and the discarded original frame each run their finally.
            "3+4i\n1+2i\n1+2i\n1+2i\n5\n",
        ),
        ("let r: int32 = resume 2\nprint(r)", "2\n1+2i\n5\n"),
    ],
    ids=["perform", "alias", "branch", "shadow", "for", "for_pure", "break", "loop", "guard", "finally", "resume"],
)
def test_complex_clause_local_is_copied_and_freed(tmp_path: Path, body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a complex local has its own allocation, without a reference count.
    run_with_asan(tmp_path, _source(body), expected)


def test_complex_clause_locals_survive_repeated_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each resume continues with its own copies.
    body = "let n: int32 = 0\nloop n < 2:\n    n += 1\n    let y: complex = perform Choice.point()\n    print(y)"
    run_with_asan(
        tmp_path,
        _source(body, TWICE),
        "3+4i\n3+4i\n1+2i\n9+9i\n1+2i\n9+9i\n3+4i\n1+2i\n9+9i\n1+2i\n20\n",
    )
