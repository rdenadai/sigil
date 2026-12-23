"""Type patterns and narrowing across effect operations, for docs/examples/03-advanced/15f-union-patterns.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PRELUDE = """record Point:
    x: int32
    name: string

effect Ask:
    fn value(seed: int32) -> Union[int32, string, Point, list[string]]:
        ...
    fn note(text: string) -> int32:
        ...

fn make(seed: int32) -> Union[int32, string, Point, list[string]]:
    if seed == 0:
        return 7
    if seed == 1:
        return `s{seed}`
    if seed == 2:
        return Point { x: seed, name: `p{seed}` }
    return [`l{seed}`, 'm']

"""

HANDLER = """            effect Ask.value(seed) => resume make(seed)
            effect Ask.note(text):
                print(`note {text}`)
                return resume int32(len(text))
"""


def test_bindings_live_across_operations_in_match_arms(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        PRELUDE
        + """fn describe(seed: int32) -> string & {Ask}:
    match perform Ask.value(seed):
        n: int32 => perform Ask.note(`int {n}`)
        s: string => perform Ask.note(s)
        Point { x, name } => perform Ask.note(`{name} {x}`)
        items: list[string] => perform Ask.note(items.get(1))
    let value = perform Ask.value(seed)
    let size = perform Ask.note('size')
    return match value:
        n: int32 => `int {n + size}`
        s: string => `{s} {size}`
        Point { name } => `{name} {size}`
        items: list[string] => `{items.get(0)} {size}`

fn main() -> None:
    for seed in 0..4:
        let result: string = handle describe(seed):
"""
        + HANDLER
        + """        print(result)
""",
        "note int 7\nnote size\nint 11\nnote s1\nnote size\ns1 4\nnote p2 2\nnote size\np2 4\n"
        "note m\nnote size\nl3 4\n",
    )


def test_narrowing_and_type_tests_across_operations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        PRELUDE
        + """fn measure(seed: int32) -> int64 & {Ask}:
    let value = perform Ask.value(seed)
    if value is int32:
        return 0
    if perform Ask.value(seed) is Point:
        perform Ask.note('point')
    if value is not Point:
        perform Ask.note('text')
        return value is string ? int32(len(value)) : int32(len(value)) + 10
    perform Ask.note(value.name)
    return int32(len(value.name))

fn main() -> None:
    for seed in 0..4:
        let result: int64 = handle measure(seed):
"""
        + HANDLER
        + """        print(result)
""",
        "0\nnote text\n2\nnote point\nnote p2\n2\nnote text\n12\n",
    )


def test_resuming_twice_clones_narrowed_and_bound_members(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        PRELUDE
        + """effect Choice:
    fn pick() -> int32:
        ...

fn twice(seed: int32) -> string & {Choice}:
    let value = make(seed)
    if value is string:
        let extra = perform Choice.pick()
        return `{value}{extra}`
    let picked = perform Choice.pick()
    return match value:
        Point { name } => `{name}{picked}`
        _ => 'other'

fn main() -> None:
    for seed in 1..3:
        let result: string = handle twice(seed):
            effect Choice.pick():
                let first: string = resume 1
                let second: string = resume 2
                return `{first}+{second}`
        print(result)
""",
        "s11+s12\np21+p22\n",
    )


def test_abort_releases_bindings_of_generic_class_and_managed_members(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Holder[T]:
    pub value: T

    fn new(value: T):
        self.value = value

effect Stop:
    fn check(text: string) -> int32:
        ...

fn run(value: Union[int32, string, list[string], Holder[string]]) -> string & {Stop}:
    match value:
        s: string => perform Stop.check(s)
        items: list[string] => perform Stop.check(items.get(0))
        h: Holder[string] => perform Stop.check(h.value)
        n: int32 => print(n)
    if value is not int32:
        perform Stop.check('again')
    return 'done'

fn main() -> None:
    let values: list[Union[int32, string, list[string], Holder[string]]] = [`s{1}`, [`l{1}`], Holder[string](`h{1}`), 3]
    for value in values:
        let result: string = handle run(value):
            effect Stop.check(text) => abort `stopped {text}`
        print(result)
""",
        "stopped s1\nstopped l1\nstopped h1\n3\ndone\n",
    )
