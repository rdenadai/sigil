"""Call statements whose arguments perform an operation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_call_statement_arguments_perform(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each resumed branch keeps the arguments evaluated before it.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn name() -> string:
        ...

fn report(count: int32, value: int32) -> None:
    print(count * 10 + value)

fn choose() -> int32 & {Choice}:
    let names: list[string] = []
    for i in 0..3:
        names.append(perform Choice.name())
    report(int32(len(names)), perform Choice.pick())
    return int32(len(names))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.name() => resume `n`
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "31\n32\n6\n",
    )


def test_method_arguments_perform_inside_templates_ternaries_and_and(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a perform nested in a method argument runs once, in order.
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

class Bag:
    pub items: list[string] = []
    fn add(self, v: string) -> None & {Name}:
        self.items.append(`{v}:{perform Name.get()}`)

fn work(c: bool) -> None & {Name}:
    let xs: list[string] = []
    let m: map[string, string] = {}
    xs.append(`<{perform Name.get()}>`)
    xs.append(c ? perform Name.get() : 'z')
    xs.append(c and perform Name.get() == 'N1' ? 'y' : 'n')
    m.set('k', `{perform Name.get()}!`)
    let b = Bag()
    b.add('x')
    print(xs)
    print(m)
    print(b.items)

fn main() -> None:
    for c in [true, false]:
        let k: int32 = 0
        handle work(c):
            effect Name.get():
                k += 1
                return resume `N{k}`
""",
        "[<N1>, N2, n]\n{k: N4!}\n[x:N5]\n[<N1>, z, n]\n{k: N2!}\n[x:N3]\n",
    )


def test_ternary_with_performing_condition_runs_only_when_its_branch_runs(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: `and`, `or` and a ternary branch skip a ternary that performs.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn flag() -> bool:
        ...

fn id(x: int32) -> int32:
    return x

fn work(first: bool) -> int32 & {Ask}:
    let t: bool = first and (perform Ask.flag() ? true : false)
    print(t)
    if first or (perform Ask.flag() ? true : false):
        print('or')
    return id(first ? 1 : (perform Ask.flag() ? 2 : 3))

fn main() -> None:
    for first in [true, false]:
        let k: int32 = 0
        let r: int32 = handle work(first):
            effect Ask.flag():
                k += 1
                return resume k < 2
        print(r)
        print(k)
""",
        "true\nor\n1\n1\nfalse\nor\n3\n2\n",
    )
