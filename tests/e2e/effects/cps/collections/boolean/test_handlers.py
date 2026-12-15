"""Handler iteration over boolean collections."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_handler_bool_list_iteration_resumes_for_true_items(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handlers iterate boolean collections.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.pick()
    print(value)
    return value

fn main() -> None:
    let flags: list[bool] = [true, false, true]
    let result: int32 = handle choose():
        effect Choice.pick():
            for flag in flags:
                if flag:
                    resume 1
            return 9
    print(result)
""",
        "1\n1\n9\n",
    )


def test_handler_bool_list_iteration_survives_outer_effect(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handler loop state survives propagation.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                let value: int32 = perform Choice.second()
                print(flag)
                resume value
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "true\n1\ntrue\n2\n18\n",
    )


def test_handler_bool_set_iteration_resumes_for_true_item(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handlers iterate boolean collections.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.pick()
    print(value)
    return value

fn main() -> None:
    let flags: set[bool] = {true, false}
    let result: int32 = handle choose():
        effect Choice.pick():
            for flag in flags:
                if flag:
                    resume 1
            return 9
    print(result)
""",
        "1\n9\n",
    )


def test_handler_bool_loop_nested_outer_effect_resumes_each_branch(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested clauses preserve loop and resume values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
            return 9

fn main() -> None:
    let flags: list[bool] = [true, false]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n2\n18\n",
    )


@pytest.mark.parametrize("discard", ["perform Choice.second()", "second()"])
def test_nested_loop_discards_outer_effect_result(tmp_path: Path, discard: str) -> None:
    # docs/examples/04-expert/20-effects.sl: discarded managed results are released.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn second() -> string & {Choice}:
    return perform Choice.second()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    DISCARD
                    resume 7
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let text: string = input()
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume text
    print(result)
""".replace("DISCARD", discard),
        "7\n9\n",
        input_data="owned\n",
    )


def test_nested_loop_effect_bindings_respect_nested_shadowing(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested declarations keep lexical scope.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 42
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    if flag:
                        let value: int32 = perform Choice.third()
                        resume value
                    resume value
                print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
        effect Choice.third() => resume 2
    print(result)
""",
        "2\n1\n42\n9\n",
    )


def test_loop_body_effect_binding_does_not_shadow_outer_local(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: loop locals do not escape.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 42
            for flag in flags:
                let value: int32 = perform Choice.second()
                if flag:
                    resume value
            print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""",
        "42\n9\n",
    )


def test_bool_array_loop_survives_outer_effect(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: fixed boolean arrays survive suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route(flags: array[bool, 2]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
            return 9

fn main() -> None:
    let flags: array[bool, 2] = ![true, false]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n2\n18\n",
    )


def test_int64_list_loop_survives_outer_effect(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: wide scalar elements survive suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route(values: list[int64]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for value in values:
                if value == value:
                    let result: int32 = perform Choice.second()
                    resume result
            return 9

fn main() -> None:
    let number: int64 = 7
    let values: list[int64] = [number]
    let result: int32 = handle route(values):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 3
    print(result)
""",
        "3\n9\n",
    )


@pytest.mark.parametrize("exit_statement", ["continue", ""])
def test_loop_releases_owned_effect_result_on_next_iteration(tmp_path: Path, exit_statement: str) -> None:
    # docs/examples/04-expert/20-effects.sl: iteration-local operation results are released.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let text: string = perform Choice.second()
                    print(text)
                    EXIT
                else:
                    resume 0
            return 9

fn main() -> None:
    let flags: list[bool] = [true, false]
    let text: string = input()
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume text
    print(result)
""".replace("                    EXIT\n", f"                    {exit_statement}\n" if exit_statement else ""),
        "owned\n9\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("exit_statement", ["continue", ""])
def test_conditional_loop_releases_owned_effect_result(tmp_path: Path, exit_statement: str) -> None:
    # docs/examples/04-expert/20-effects.sl: conditional loops release iteration locals.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let count: int32 = 0
            loop count < 2:
                count := count + 1
                if count == 1:
                    let text: string = perform Choice.second()
                    print(text)
                    EXIT
                else:
                    resume 0
            return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.second() => resume text
    print(result)
""".replace("                    EXIT\n", f"                    {exit_statement}\n" if exit_statement else ""),
        "owned\n9\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("exit_path", "expected"),
    [
        ("iteration", "1\n42\n42\n2\n42\n42\n18\n"),
        ("loop", "1\n42\n2\n42\n18\n"),
        ("abort", "3\n"),
    ],
)
def test_nested_effect_restores_shadowed_branch_local(tmp_path: Path, exit_path: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: branch locals do not escape after suspension.
    run_with_asan(
        tmp_path,
        (
            """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 42
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
                print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true, false]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""".replace(
                "                print(value)\n",
                "            print(value)\n" if exit_path == "loop" else "                print(value)\n",
            ).replace(
                "        effect Choice.second():\n"
                "            let first: int32 = resume 1\n"
                "            let second: int32 = resume 2\n"
                "            return first + second",
                "        effect Choice.second() => abort 3"
                if exit_path == "abort"
                else "        effect Choice.second():\n"
                "            let first: int32 = resume 1\n"
                "            let second: int32 = resume 2\n"
                "            return first + second",
            )
        ),
        expected,
    )


@pytest.mark.parametrize("flag", ["true", "false"])
def test_long_handler_bool_loop_with_nested_outer_effect_is_stack_bounded(tmp_path: Path, flag: str) -> None:
    # docs/examples/04-expert/20-effects.sl: nested loop paths do not exhaust the native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
            return 9

fn main() -> None:
    let flags: list[bool] = []
    for index in 0..50000:
        flags.append(FLAG)
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("FLAG", flag),
        "9\n",
    )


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
                    resume len(value)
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
                    resume len(value)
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


def test_nested_outer_effect_clones_managed_loop_capture(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned loop continuations retain managed captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(label)
    print(value)
    return value

fn route(flags: list[bool], label: string) -> int32 & {Choice}:
    return handle choose(label):
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
            return 9

fn main() -> None:
    let flags: list[bool] = [true, true]
    let label: string = input()
    let result: int32 = handle route(flags, label):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(label)
""",
        "owned\n1\nowned\n1\nowned\n2\nowned\n2\nowned\n1\nowned\n2\n36\nowned\n",
        input_data="owned\n",
    )


def test_nested_outer_effect_inside_conditional_loop(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: conditional loops preserve nested continuations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let count: int32 = 0
            loop count < 2:
                if count == 0:
                    let value: int32 = perform Choice.second()
                    resume value
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n2\n18\n",
    )


@pytest.mark.parametrize(
    ("exit_statement", "expected"),
    [("break", "1\n2\n18\n"), ("continue", "1\n1\n2\n2\n1\n2\n36\n")],
)
def test_nested_outer_effect_preserves_loop_exits(tmp_path: Path, exit_statement: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned branches preserve loop exits.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(value)
    return value

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
                    EXIT
            return 9

fn main() -> None:
    let flags: list[bool] = [true, true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""".replace("EXIT", exit_statement),
        expected,
    )


def test_nested_outer_abort_releases_loop_captures(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: abort cleans abandoned continuations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.first()
    finally:
        print(label)

fn route(flags: list[bool], label: string) -> int32 & {Choice}:
    return handle choose(label):
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let label: string = input()
    let result: int32 = handle route(flags, label):
        effect Choice.first() => resume 0
        effect Choice.second() => abort 33
    print(result)
    print(label)
""",
        "owned\n33\nowned\n",
        input_data="owned\n",
    )
