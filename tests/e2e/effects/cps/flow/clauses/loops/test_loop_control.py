"""Handler clause loop exits preserve scope and control across suspension."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("condition", "step", "expected"),
    [
        ("count < 2", "count := count + 1\n                continue", "outer\n0\nouter\n1\n99\n"),
        ("", "break", "outer\n0\n99\n"),
    ],
)
def test_clause_loop_control_after_forwarded_resume(tmp_path: Path, condition: str, step: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop CONDITION:
                print(label)
                print(count)
                resume count + 1
                STEP
            return 99

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("CONDITION", condition).replace("STEP", step),
        expected,
    )


def test_direct_handler_loop_breaks_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            loop:
                resume 1
                break
            return 99
    print(result)
""",
        "99\n",
    )


def test_direct_managed_handler_loop_breaks_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `tag:{picked}`

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            loop:
                resume 1
                break
            return 'done'
    print(result)
""",
        "done\n",
    )


def test_clause_loop_conditional_break_after_forwarded_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 3:
                print(count)
                resume count + 1
                if count == 1:
                    break
                count := count + 1
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "0\n1\n99\n",
    )


def test_clause_break_restores_shared_binding_through_second_perform(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: restored shared bindings survive another suspension.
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
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let n: int32 = 42
    let result: int32 = handle callback():
        effect Choice.first():
            for n in 0..3:
                resume n
                break
            let delta: int32 = perform Choice.third()
            n := n + delta
            return n
    print(n)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 1
    print(result)
""",
        "43\n43\n",
    )


def test_clause_break_restores_shadowed_shared_binding(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: shared bindings stay shared after break.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let n: int32 = 42
    let result: int32 = handle callback():
        effect Choice.first():
            for n in 0..3:
                resume n
                break
            n := n + 1
            return n
    print(n)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "43\n43\n",
    )


@pytest.mark.parametrize("loop", ["loop", "for n in 2147483647..=2147483647"])
def test_clause_loop_exit_preserves_owned_local_across_later_perform(tmp_path: Path, loop: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop exit captures remain owned.
    body = "if true:\n                    break" if loop == "loop" else "if n == 0:\n                    break"
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn make(text: string) -> string:
    return `owned:{text}`

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: string = make(text)
            LOOP:
                resume 0
                BODY
            let after: int32 = perform Choice.third()
            print(saved)
            return after

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 9
    print(result)
""".replace("LOOP", loop).replace("BODY", body),
        "owned:value\n9\n",
        input_data="value\n",
    )


def test_clause_loop_conditional_continue_skips_remaining_body(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 2:
                resume count + 1
                count := count + 1
                if count == 1:
                    print('continue')
                    continue
                print('last')
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "continue\nlast\n99\n",
    )


def test_clause_loop_return_after_forwarded_resume_exits_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 3:
                resume count + 1
                if count == 1:
                    return 77
                count := count + 1
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "77\n",
    )


@pytest.mark.parametrize(
    ("control", "expected"),
    [
        ("if k == 1:\n                    continue", "165\n"),
        ("if k > 1:\n                    break", "22\n"),
    ],
)
def test_clause_loop_control_before_first_resume(tmp_path: Path, control: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause loop may leave an iteration before it resumes.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {{Choice}}:
    let first: int32 = perform Choice.pick()
    return first * 10 + perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let total: int32 = 0
            for k in 0..4:
                {control}
                total := total + resume k
            return total
    print(result)
""",
        expected,
    )
