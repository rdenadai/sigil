"""Native CPS loop continuation coverage."""

from pathlib import Path
import signal
import subprocess
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("return_type", "range_value", "expected"),
    [
        ("int32", "1..=3", "1\n2\n3\n0\n"),
        ("int32", "3..=1", "3\n2\n1\n0\n"),
        ("int64", "int64(2147483647)..=(int64(2147483647) + int64(2))", "2147483647\n2147483648\n2147483649\n0\n"),
    ],
)
def test_named_inclusive_range_preserves_bounds_across_suspension(
    tmp_path: Path, return_type: str, range_value: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn make() -> range[TYPE]:
    return RANGE
fn choose() -> int32 & {Choice}:
    let values: range[TYPE] = make()
    for value in values:
        perform Choice.pick()
        print(value)
    return 0
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""".replace("TYPE", return_type).replace("RANGE", range_value),
        expected,
    )


@pytest.mark.parametrize(
    ("kind", "span", "expected"),
    [
        ("int64", "int64(1)..=int64(3)", "1\n2\n3\n0\n"),
        ("int8", "int8(126)..=int8(127)", "126\n127\n0\n"),
        ("byte", "byte(126)..=byte(129)", "126\n127\n128\n129\n0\n"),
    ],
)
@pytest.mark.parametrize("named", [False, True])
def test_suspending_range_preserves_integer_width(
    tmp_path: Path, kind: str, span: str, expected: str, named: bool
) -> None:
    definition = f"let values: range[{kind}] = {span}\n    " if named else ""
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    DEFINITIONfor value in SPAN:
        perform Choice.pick()
        print(value)
    return 0
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""".replace("DEFINITION", definition).replace("SPAN", "values" if named else span),
        expected,
    )


def test_suspending_range_iteration_stops_on_step_overflow(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    let values = range(2147483646, 2147483647, 2)
    for value in values:
        perform Choice.pick()
        print(value)
    return 0
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""",
        "2147483646\n0\n",
    )


@pytest.mark.skipif(sys.platform != "linux", reason="checks Linux trap signal")
@pytest.mark.parametrize("arguments", ["3, 0, step", "...(3, 0, step)"], ids=["direct", "spread"])
def test_suspending_range_with_zero_step_traps(tmp_path: Path, arguments: str) -> None:
    source = tmp_path / "program.sl"
    source.write_text(
        """effect Choice:
    fn pick() -> int32:
        ...
fn choose(step: int32) -> int32 & {Choice}:
    let values = range(ARGUMENTS)
    for value in values:
        perform Choice.pick()
    return 0
fn main() -> None:
    let result: int32 = handle choose(0):
        effect Choice.pick() => resume 7
    print(result)
""".replace("ARGUMENTS", arguments)
    )
    build = tmp_path / "build"
    compiled = subprocess.run(
        [sys.executable, "-m", "src.main", str(source), "--build-dir", str(build)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert compiled.returncode == 0, compiled.stderr
    result = subprocess.run([str(build / "program")], capture_output=True, timeout=2, check=False)
    assert result.returncode == -signal.SIGILL


@pytest.mark.parametrize(("action", "iterations"), [("continue", 2), ("break", 1)])
@pytest.mark.parametrize("multishot", [False, True])
@pytest.mark.parametrize("via_call", [False, True])
def test_handler_repeated_branch_names_release_managed_values(
    tmp_path: Path, action: str, iterations: int, multishot: bool, via_call: bool
) -> None:
    # docs/examples/04-expert/20-effects.sl: sibling branch bindings have separate ownership.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn text() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn fetch() -> string & {Choice}:
    return perform Choice.text()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: string = perform Choice.text()
                    print(value)
                    resume 1
                if flag:
                    let value: string = perform Choice.text()
                    print(value)
                    resume 2
                if flag:
                    ACTION
                print('tail')
            return 9

fn main() -> None:
    let flags: list[bool] = [true, true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        TEXT_HANDLER
    print(result)
""".replace("ACTION", action)
        .replace(
            "let value: string = perform Choice.text()",
            "let value: string = fetch()" if via_call else "let value: string = perform Choice.text()",
        )
        .replace(
            "TEXT_HANDLER",
            "effect Choice.text():\n            resume 'text'\n            return resume 'text'"
            if multishot
            else "effect Choice.text() => resume 'text'",
        ),
        "text\n" * (2 * (4**iterations - 1) if multishot else 2 * iterations) + "9\n",
    )


@pytest.mark.parametrize("multishot", [False, True])
def test_handler_branch_shadow_restores_outer_managed_value(tmp_path: Path, multishot: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: branch-local bindings end before the loop suffix.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn text() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: string = 'outer'
            for flag in flags:
                if flag:
                    let value: string = perform Choice.text()
                    print(value)
                    resume 1
                print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        TEXT_HANDLER
    print(result)
""".replace(
            "TEXT_HANDLER",
            "effect Choice.text():\n            resume 'inner'\n            return resume 'inner'"
            if multishot
            else "effect Choice.text() => resume 'inner'",
        ),
        "inner\nouter\n" * (2 if multishot else 1) + "9\n",
    )


@pytest.mark.parametrize(
    ("action", "expected"), [("continue", "text\ntext\ntext\ntext\n9\n"), ("break", "text\ntext\n9\n")]
)
def test_handler_join_managed_suspensions_and_loop_exit(tmp_path: Path, action: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: branch continuations share the following statements.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn text() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: string = perform Choice.text()
                    print(value)
                    resume 1
                if flag:
                    let second: string = perform Choice.text()
                    print(second)
                    resume 2
                if flag:
                    ACTION
                print('tail')
            return 9

fn main() -> None:
    let flags: list[bool] = [true, true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.text() => resume 'text'
    print(result)
""".replace("ACTION", action),
        expected,
    )


def test_handler_join_multishot_managed_suspensions(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned branches retain their managed captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn text() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
                if flag:
                    let first: string = perform Choice.text()
                    print(first)
                    resume 1
                if flag:
                    let second: string = perform Choice.text()
                    print(second)
                    resume 2
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.text():
            resume 'text'
            return resume 'text'
    print(result)
""",
        "text\ntext\ntext\ntext\ntext\ntext\n9\n",
    )


@pytest.mark.parametrize(("action", "expected"), [("continue", "text\ntail\n2\n"), ("break", "text\n1\n")])
def test_continue_after_suspending_branch_skips_tail(tmp_path: Path, action: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: continue exits a suspending branch.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn text() -> string:
        ...

fn choose() -> int32 & {Choice}:
    let count: int32 = 0
    loop count < 2:
        count := count + 1
        if count == 1:
            let count: string = perform Choice.text()
            print(count)
            ACTION
        print('tail')
    return count

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.text() => resume 'text'
    print(result)
""".replace("ACTION", action),
        expected,
    )


@pytest.mark.parametrize("endpoint", ["0", "2147483647", "(0 - 2147483647 - 1)"])
def test_inclusive_singleton_range_runs_suspending_body(tmp_path: Path, endpoint: str) -> None:
    # docs/examples/04-expert/20-effects.sl: continuation loops retain range bounds.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {{Choice}}:
    for value in {endpoint}..={endpoint}:
        let selected: int32 = perform Choice.pick()
        print(selected)
    return 0

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n0\n",
    )


@pytest.mark.parametrize(
    "loop",
    [
        "for item in 0..50000:\n        total := total + 1",
        "let values = 0..50000\n    for item in values:\n        total := total + 1",
        "loop total < 50000:\n        total := total + 1",
    ],
)
def test_long_pure_loop_after_resume_does_not_overflow_stack(tmp_path: Path, loop: str) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed computations iterate without growing stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.pick()
    let total: int32 = 0
    LOOP
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 0
    print(result)
""".replace("LOOP", loop),
        "50000\n",
    )


@pytest.mark.parametrize("setup", ["", "let values = 0..50000\n    "])
def test_long_effectful_loop_does_not_overflow_stack(tmp_path: Path, setup: str) -> None:
    # docs/examples/04-expert/20-effects.sl: repeated synchronous handling is stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    SETUPfor item in SPAN:
        let selected: int32 = perform Choice.pick()
        total := total + selected
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""".replace("SETUP", setup).replace("SPAN", "values" if setup else "0..50000"),
        "50000\n",
    )


@pytest.mark.parametrize("setup", ["", "let values = 0..50000\n    "])
@pytest.mark.parametrize(
    ("active", "handler", "expected"),
    [
        ("false", "resume 1", "done\n50000\n"),
        ("item < 100", "resume 1", "done\n50000\n"),
        ("item == 100", "abort 9", "9\n"),
    ],
)
def test_long_range_with_sometimes_inactive_effect_does_not_overflow_stack(
    tmp_path: Path, setup: str, active: str, handler: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous iterations must not grow the native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn select(active: bool) -> int32 & {Choice}:
    if active:
        return perform Choice.pick()
    return 1

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    let label: string = 'done'
    SETUPfor item in SPAN:
        let selected: int32 = select(ACTIVE)
        total := total + selected
    print(label)
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => HANDLER
    print(result)
""".replace("SETUP", setup)
        .replace("SPAN", "values" if setup else "0..50000")
        .replace("ACTIVE", active)
        .replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize("declaration", ["let label = `label {item}`", "let (label, _) = (`label {item}`, 0)"])
def test_long_range_releases_managed_local_each_iteration(tmp_path: Path, declaration: str) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous loop iterations drop their locals.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn select(active: bool) -> int32 & {Choice}:
    if active:
        return perform Choice.pick()
    return 1
fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    let values = 0..50000
    for item in values:
        DECLARATION
        let selected: int32 = select(item == 100)
        total := total + selected + int32(len(label)) - int32(len(label))
    return total
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""".replace("DECLARATION", declaration),
        "50001\n",
    )


def test_long_effectful_loop_with_stateful_handler_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: repeated handler clauses remain stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..50000:
        let selected: int32 = perform Choice.pick()
        total := total + selected
    return total

fn route() -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            return resume 1
    print(result)
    print(count)
    return perform Choice.other()

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 7
        effect Choice.pick() => resume 1
    print(result)
""",
        "50000\n50000\n7\n",
    )


@pytest.mark.parametrize("iterations", [2, 6000])
def test_stateful_handler_propagates_multishot_after_loop_cleanup(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: cleanup remains ordered across propagated resumptions.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let total: int32 = 0
        for item in 0..ITERATIONS:
            let selected: int32 = perform Choice.pick()
            total := total + selected
        return total + perform Choice.other()
    finally:
        print('cleanup')

fn route() -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            return resume 1
    print(count)
    return result

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other():
            let left: int32 = resume 2
            let right: int32 = resume 3
            return left + right
        effect Choice.pick() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        # The abandoned originals go when the handler suspends, and the last one when its operation is settled.
        "cleanup\n" * iterations + f"cleanup\n{iterations}\n" * 2 + f"cleanup\n{2 * iterations + 5}\n",
    )


@pytest.mark.parametrize(
    ("setup", "loop"),
    [
        ("", "for value in 0..1"),
        ("let values: list[int32] = [1]", "for value in values"),
        ("let text: string = 'x'", "for value in text"),
        ("let count: int32 = 0", "loop count < 1"),
    ],
)
def test_reassign_managed_loop_local_before_suspend(tmp_path: Path, setup: str, loop: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop locals retain owned values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    SETUP
    LOOP:
        label := 'changed'
        let selected: int32 = perform Choice.pick()
        print(label)
        break
    return 0

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose(label):
        effect Choice.pick() => resume 7
    print(label)
    print(result)
""".replace("SETUP", setup).replace("LOOP", loop),
        "changed\noriginal\n0\n",
        input_data="original\n",
    )


def test_nested_loop_continue_exits_enclosing_try_after_suspend(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: continue runs cleanup before next iteration.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    for outer in 0..2:
        try:
            for inner in 0..1:
                let value: int32 = perform Choice.pick()
            continue
        finally:
            print('cleanup')
        print('unexpected')
    return 0

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "cleanup\ncleanup\ncleanup\ncleanup\n0\n",
    )


def test_string_loop_preserves_scalar_cursor_across_multishot_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Visit:
    fn scalar(value: char) -> int32:
        ...

fn visit(text: string) -> int32 & {Visit}:
    for index, scalar in text:
        let resumed: int32 = perform Visit.scalar(scalar)
        if scalar == c'é':
            continue
        if scalar == c'Z':
            break
        print(index)
        print(scalar)
    return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle visit(text):
        effect Visit.scalar(value):
            if value == c'é':
                let first: int32 = resume 0
                let second: int32 = resume 0
                return first + second
            return resume 0
    print(result)
""",
        "0\nA\n" + "2\n\0\n3\n中\n4\n🙂\n" * 2 + "18\n",
        input_data="Aé\0中🙂Z\n",
    )
    ir_text = (tmp_path / "build/program.ll").read_text()
    assert ".effect.loop.string." in ir_text
    assert "call i64 @sigil_string_next_scalar" in ir_text
    assert "sigil_string_scalar_at" not in ir_text


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("effect Choice.pick() => resume 1", "3\n"),
        (
            "effect Choice.pick():\n            let first: int32 = resume 1\n            let second: int32 = resume 2\n            return first + second",
            "36\n",
        ),
    ],
)
@pytest.mark.parametrize("span", ["0..3", "3..0", "0..0"])
def test_dynamic_effectful_loop_resumes_each_iteration_multishot(
    tmp_path: Path, clause: str, expected: str, span: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for index in SPAN:
        let picked: int32 = perform Choice.pick()
        total := total + picked
    return total

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        CLAUSE
    print(result)
""".replace("CLAUSE", clause).replace("SPAN", span),
        "0\n" if span == "0..0" else expected,
    )


def test_dynamic_effectful_loop_keeps_temporary_string_alive_across_clones(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let total: int32 = 0
    for index in 0..3:
        let picked: int32 = perform Choice.pick()
        total := total + picked + int32(len(label))
    return total

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('tag'):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "108\n",
    )


def test_nested_effectful_loops_clone_each_iteration_state(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for outer in 0..2:
        for inner in 0..2:
            let picked: int32 = perform Choice.pick()
            total := total + picked
    return total

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "96\n",
    )


def test_abort_discards_effectful_loop_frame_and_managed_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let total: int32 = 0
    for index in 0..3:
        let picked: int32 = perform Choice.pick()
        total := total + picked + int32(len(label))
    return total

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('owned'):
        effect Choice.pick() => abort 9
    print(result)
""",
        "9\n",
    )


def test_effectful_method_loop_multishot_shares_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    value: int32 = 0

    fn choose(self) -> int32 & {Choice}:
        for index in 0..2:
            let picked: int32 = perform Choice.pick()
            self.value := self.value + picked
        return self.value

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(choices.value)
""",
        "22\n9\n",
    )


def test_multistage_finally_runs_per_clone_and_abandoned_original(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        return first + second
    finally:
        print('cleanup')

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first() => resume 1
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "cleanup\ncleanup\ncleanup\ncleanup\n7\n",
    )


def test_multistage_finally_unwinds_after_resume_then_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        return first + second + int32(len(label))
    finally:
        print('cleanup')

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('live'):
        effect Choice.first():
            let completed: int32 = resume 1
            print(completed)
            abort 42
        effect Choice.second() => resume 2
    print(result)
""",
        "cleanup\ncleanup\n7\ncleanup\n42\n",
    )


def test_multistage_finally_without_perform_runs_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(flag: bool) -> int32 & {Choice}:
    try:
        if flag:
            let first: int32 = perform Choice.first()
            let second: int32 = perform Choice.second()
            return first + second
        else:
            return 7
    finally:
        print('cleanup')

fn factory(callback: Callable[bool, int32] & {Choice}) -> (Callable[bool, int32] & {Choice}):
    let alias: Callable[bool, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(false):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""",
        "cleanup\n7\n",
    )


def test_effectful_loop_finally_unwinds_each_clone_and_original(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let total: int32 = 0
        for index in 0..2:
            let picked: int32 = perform Choice.pick()
            total := total + picked
        return total
    finally:
        print('cleanup')

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "cleanup\ncleanup\ncleanup\ncleanup\ncleanup\ncleanup\ncleanup\n12\n",
    )


def test_effectful_loop_finally_runs_on_empty_range(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        for index in 0..0:
            let picked: int32 = perform Choice.pick()
        return 7
    finally:
        print('cleanup')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "cleanup\n7\n",
    )


def test_effectful_loop_releases_managed_local_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for index in 0..3:
        let label: string = 'x'
        let picked: int32 = perform Choice.pick()
        total := total + picked + int32(len(label))
    return total

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "60\n",
    )


def test_effectful_loop_keeps_owned_local_from_prefix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let label: string = 'x'
    let total: int32 = 0
    for index in 0..2:
        let picked: int32 = perform Choice.pick()
        total := total + picked + int32(len(label))
    return total

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "20\n",
    )


def test_multistage_finally_reads_managed_capture_from_each_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        return first + second
    finally:
        print(label)

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('owned'):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""",
        "owned\nowned\nowned\n3\n",
    )


def test_multistage_finally_observes_shared_receiver_after_each_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Choices:
    value: int32 = 0

    fn choose(self) -> int32 & {Choice}:
        try:
            let first: int32 = perform Choice.first()
            self.value := self.value + first
            let second: int32 = perform Choice.second()
            self.value := self.value + second
            return self.value
        finally:
            print(self.value)

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
    print(choices.value)
""",
        "4\n4\n9\n9\n9\n13\n9\n",
    )


def test_multistage_finally_reads_owned_local_live_before_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let label: string = 'owned'
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        return first + second
    finally:
        print(label)

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""",
        "owned\nowned\nowned\n3\n",
    )


def test_effectful_conditional_loop_rechecks_cloned_state(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let iteration: int32 = 0
    let total: int32 = 0
    loop iteration < 3:
        let picked: int32 = perform Choice.pick()
        total := total + picked
        iteration := iteration + 1
    return total

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "36\n",
    )


def test_effectful_unconditional_loop_breaks_after_resumed_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let count: int32 = 0
    let total: int32 = 0
    loop:
        let picked: int32 = perform Choice.pick()
        total := total + picked
        count := count + 1
        if count >= 2:
            break
        else:
            continue
    return total

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "12\n",
    )


def test_unconditional_loop_break_runs_finally_per_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let count: int32 = 0
        let total: int32 = 0
        loop:
            let picked: int32 = perform Choice.pick()
            total := total + picked
            count := count + 1
            if count >= 2:
                break
            else:
                continue
        return total
    finally:
        print('cleanup')

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "cleanup\ncleanup\ncleanup\ncleanup\ncleanup\ncleanup\ncleanup\n12\n",
    )


def test_partial_handler_clause_keeps_operation_arguments_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(value: int32) -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first(10)
        let second: int32 = perform Choice.second(first)
        return first + second
    finally:
        print('cleanup')

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first(value):
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first(value) => resume 99
        effect Choice.second(value) => resume value + 1
    print(result)
""",
        # The outer resume copies the request that `first` holds too, so its `finally` runs twice more.
        "cleanup\n" * 7 + "8\n",
    )


def test_partial_handler_clause_retains_string_operation_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(prompt: string) -> int32:
        ...
    fn second(prompt: string) -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first(label)
        let second: int32 = perform Choice.second(label)
        return first + second
    finally:
        print('cleanup')

fn route(callback: Callable[string, int32] & {Choice}) -> int32 & {Choice}:
    return handle callback('owned'):
        effect Choice.first(prompt):
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first(prompt) => resume 99
        effect Choice.second(text) => resume int32(len(text))
    print(result)
""",
        # The outer resume copies the request that `first` holds too, so its `finally` runs twice more.
        "cleanup\n" * 7 + "13\n",
    )


def test_partial_handler_clause_delegates_mixed_operation_layouts(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(prompt: string) -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second(label)
        return first + second
    finally:
        print('cleanup')

fn route(callback: Callable[string, int32] & {Choice}) -> int32 & {Choice}:
    return handle callback('owned'):
        effect Choice.first():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.second(text) => resume int32(len(text))
    print(result)
""",
        # The outer resume copies the request that `first` holds too, so its `finally` runs twice more.
        "cleanup\n" * 7 + "13\n",
    )


def test_partial_handler_clause_delegates_boolean_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: bool = perform Choice.second()
    if second:
        return first + 10
    else:
        return first

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.second() => resume true
    print(result)
""",
        "23\n",
    )


def test_partial_handler_clause_delegates_owned_string_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let label: string = perform Choice.second()
    return first + int32(len(label))

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 'tag'
    print(result)
""",
        "9\n",
    )


def test_perform_in_return_expression_runs_finally_for_each_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        return perform Choice.second(first) + first
    finally:
        print('cleanup')

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
        effect Choice.second(value) => resume value + 3
    print(result)
""",
        "cleanup\ncleanup\ncleanup\ncleanup\ncleanup\n12\n",
    )
