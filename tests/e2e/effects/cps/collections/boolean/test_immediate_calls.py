"""Handler loops whose bodies call effectful functions."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_long_handler_loop_with_immediate_effectful_call_is_stack_bounded(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: immediately completed calls do not recurse per iteration.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn immediate() -> int32 & {Choice}:
    return 1

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = immediate()
                    resume value
            return 9

fn main() -> None:
    let flags: list[bool] = []
    for index in 0..50000:
        flags.append(true)
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""",
        "9\n",
    )


def test_long_handler_loop_with_immediate_managed_call_is_stack_bounded(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: managed immediate results do not recurse or leak.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn immediate(text: string) -> string & {Choice}:
    return text

fn route(flags: list[bool], text: string) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: string = immediate(text)
                    resume int32(len(value))
            return 9

fn main() -> None:
    let flags: list[bool] = []
    for index in 0..50000:
        flags.append(true)
    let text: string = input()
    let result: int32 = handle route(flags, text):
        effect Choice.first() => resume 0
    print(result)
    print(text)
""",
        "9\nowned\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("exit_statement", ["", "continue", "break"])
def test_immediate_managed_loop_local_is_released_on_exit(tmp_path: Path, exit_statement: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop-local owned results leave scope on every exit.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn immediate(text: string) -> string & {Choice}:
    return text

fn route(flags: list[bool], text: string) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: string = immediate(text)
                    print(value)
                    resume int32(len(value))
                    EXIT
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let text: string = input()
    let result: int32 = handle route(flags, text):
        effect Choice.first() => resume 0
    print(result)
    print(text)
""".replace("                    EXIT\n", f"                    {exit_statement}\n" if exit_statement else ""),
        "owned\n9\nowned\n",
        input_data="owned\n",
    )


def test_immediate_managed_loop_local_survives_multishot_suspend(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: captured loop locals survive cloned continuations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn immediate(text: string) -> string & {Choice}:
    return text

fn route(flags: list[bool], text: string) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: string = immediate(text)
                    let number: int32 = perform Choice.second()
                    print(value)
                    resume number
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let text: string = input()
    let result: int32 = handle route(flags, text):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(text)
""",
        "owned\nowned\n18\nowned\n",
        input_data="owned\n",
    )


def test_immediate_effectful_call_keeps_shadowed_outer_local(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: immediate calls retain lexical scope.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn immediate() -> int32 & {Choice}:
    return 1

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 42
            for flag in flags:
                if flag:
                    let value: int32 = immediate()
                    resume value
                print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
    print(result)
""",
        "1\n42\n9\n",
    )
