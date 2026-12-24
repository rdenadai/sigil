"""Lemmas in the clause of a handler: none of their code runs, however often the clause resumes.

Coverage program: docs/examples/04-expert/32c-lemmas.sl
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP

SOURCE = """\
effect Choice:
    fn pick(names: list[string]) -> int32:
        ...

lemma fn small(n: int64) -> None:
    requires n >= 0
    ensures n * 0 == 0
    return

fn choose() -> string & {Choice}:
    let names = ['a', 'b', 'c']
    try:
        let picked = perform Choice.pick(names)
        small(names.len())
        return `{names.get(picked)}{picked}`
    finally:
        small(1)
        print('done')

fn main() -> None:
    let both = handle choose():
        effect Choice.pick(names):
            small(names.len())
            let first = resume 1
            small(first.len())
            let second = resume 2
            small(first.len() + second.len())
            return `{first} {second} of {names}`
    print(both)
"""


def test_a_handler_with_lemmas_resumes_twice(tmp_path: Path) -> None:
    without = "".join("\n" if line.strip().startswith("small(") else line for line in SOURCE.splitlines(keepends=True))
    for source in (without, SOURCE):
        run_with_asan(tmp_path, source, "done\ndone\ndone\nb1 c2 of [a, b, c]\n")
