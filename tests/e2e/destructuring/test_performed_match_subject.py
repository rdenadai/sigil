"""Performed match subjects with rest patterns for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """record Pair:
    label: string
    count: int32

record Count:
    count: int32

effect Source:
    fn items() -> list[string]:
        ...
    fn pair() -> Pair:
        ...
    fn many() -> tuple[string, ...]:
        ...

fn run() -> string & {Source}:
    BODY

fn main() -> None:
    let result = handle run():
        effect Source.items():
            let full = resume [`a{1}`, 'b']
            let empty = resume []
            return `{full}|{empty}`
        effect Source.pair():
            let first = resume Pair { label: `p{1}`, count: 1 }
            let second = resume Pair { label: `q{2}`, count: 2 }
            return `{first}|{second}`
        effect Source.many():
            let first = resume (`m{1}`, 'n')
            let second = resume (`o{2}`,)
            return `{first}|{second}`
    print(result)
"""


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "let head = match perform Source.items():\n        [first, ...rest] => first\n        _ => 'empty'\n"
            "    return head",
            "a1|empty\n",
        ),
        (
            "match perform Source.items():\n        [first, ...rest] => print(first)\n        _ => print('empty')\n"
            "    return 'done'",
            "a1\nempty\ndone|done\n",
        ),
        (
            "return match perform Source.pair():\n        Pair { label, ...rest: Count } => label\n        _ => 'none'",
            "p1|q2\n",
        ),
        ("return match perform Source.many():\n        (head, ...tail) => head", "m1|o2\n"),
        (
            "let whole = match perform Source.many():\n        (...all_items,) => all_items\n    return 'kept'",
            "kept|kept\n",
        ),
    ],
)
def test_performed_subject_is_bound_once_per_resumed_branch(tmp_path, body, expected):
    run_asan(tmp_path, PROGRAM.replace("BODY", body), expected)
