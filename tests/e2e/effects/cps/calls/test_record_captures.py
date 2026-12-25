"""Effectful record literals read the bindings of the function that writes them."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_effectful_record_reads_a_local_that_hides_a_module_binding(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an effectful field does not change name resolution.
    run_with_asan(
        tmp_path,
        """record Pair:
    left: int32
    right: string

effect Ask:
    fn ask(value: int32) -> int32:
        ...

let config = Pair { left: 1, right: 'module' }

fn hidden(value: string) -> string & {Ask}:
    let config = Pair { left: 5, right: value }
    let pair = Pair { right: config.right, left: perform Ask.ask(1) }
    return pair.right

fn visible() -> string & {Ask}:
    let pair = Pair { right: config.right, left: perform Ask.ask(1) }
    return pair.right

fn given(left: int32, right: string) -> string & {Ask}:
    let pair = Pair { right: right, left: perform Ask.ask(left) }
    return `{pair.left} {pair.right}`

fn main() -> None:
    let first: string = handle hidden('local'):
        effect Ask.ask(value) => resume value
    print(first)
    let second: string = handle visible():
        effect Ask.ask(value) => resume value
    print(second)
    let third: string = handle given(7, 'parameter'):
        effect Ask.ask(value) => resume value + 1
    print(third)
""",
        "local\nmodule\n8 parameter\n",
    )


def test_a_record_literal_performs_and_leaves_out_a_field(tmp_path: Path) -> None:
    # docs/examples/04-expert/20f-effect-places.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> string:
        ...

record Plain:
    name: string
    size: int64 = 4

record Asking:
    name: string
    owner: string = perform Ask.ask()

fn shown(plain: Plain) -> string:
    return `{plain.name} {plain.size}`

fn asks() -> None & {Ask}:
    print(Plain { name: perform Ask.ask() }.size)
    print(shown(Plain { name: `a {perform Ask.ask()}` }))
    print(Asking { name: 'b' }.owner)
    print(Asking { name: perform Ask.ask() }.name.len() + 1)

fn main() -> None:
    let asked: int64 = 0
    handle asks():
        effect Ask.ask():
            asked += 1
            return resume `s{asked}`
    print(asked)
""",
        "4\na s2 4\ns3\n3\n5\n",
    )
