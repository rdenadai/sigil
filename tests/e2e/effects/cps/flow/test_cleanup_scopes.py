"""Ownership and cleanup order across effectful function scopes."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_terminal_finally_entered_after_resume_runs_for_each_branch(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cleanup follows resumed scopes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    try:
        return picked
    finally:
        print('cleanup')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "cleanup\ncleanup\n3\n",
    )


def test_bare_return_after_perform(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a resumed None continuation can return.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> None:
        ...

fn work() -> None & {Choice}:
    perform Choice.tick()
    return

fn main() -> None:
    handle work():
        effect Choice.tick() => resume None
    print('done')
""",
        "done\n",
    )


@pytest.mark.parametrize("stop", [0, 2])
def test_terminal_finally_after_resume_survives_loop(tmp_path: Path, stop: int) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed cleanup crosses loop helpers.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {{Choice}}:
    try:
        let picked: int32 = perform Choice.pick()
        try:
            for item in 0..{stop}:
                print(item)
            return picked
        finally:
            print('inner')
    finally:
        print('outer')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        ("0\n1\ninner\nouter\n" if stop else "inner\nouter\n") * 2 + "outer\n3\n",
    )


@pytest.mark.parametrize(
    "loop",
    [
        "for item in [0, 1]:\n                print(item)",
        "let item: int32 = 0\n            loop item < 2:\n                print(item)\n                item := item + 1",
    ],
)
def test_terminal_finally_after_resume_survives_other_loops(tmp_path: Path, loop: str) -> None:
    # docs/examples/04-expert/20-effects.sl: all loop helpers preserve pending cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        try:
            LOOP
            return picked
        finally:
            print('inner')
    finally:
        print('outer')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""".replace("LOOP", loop),
        "0\n1\ninner\nouter\n1\n",
    )


def test_terminal_finally_after_resume_survives_string_loop(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: string iteration preserves pending cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        try:
            let text: string = 'ab'
            for item in text:
                print(item)
            return picked
        finally:
            print('inner')
    finally:
        print('outer')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "a\nb\ninner\nouter\n1\n",
    )


def test_terminal_finally_after_resume_survives_iterator_loop(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: iterator loops preserve pending cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        try:
            let cursor: Iterator[int32] = iter([0, 1])
            for item in cursor:
                print(item)
            return Ok(picked)
        finally:
            print('inner')
    finally:
        print('outer')

fn main() -> None:
    let result: Result[int32, PipelineError] = handle choose():
        effect Choice.pick() => resume 1
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "0\n1\ninner\nouter\n1\n",
    )


def test_inclusive_loop_releases_managed_locals_on_each_iteration(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: inclusive iterations release their captured values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(text: string) -> int32 & {Choice}:
    perform Choice.pick()
    for item in 0..=2:
        print(text)
    return 7

fn main() -> None:
    let text: string = input()
    let result: int32 = handle choose(text):
        effect Choice.pick() => resume 0
    print(result)
""",
        "owned\nowned\nowned\n7\n",
        input_data="owned\n",
    )


def test_terminal_finally_entered_after_resume_inside_outer_finally(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested cleanup preserves scope order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        try:
            return picked
        finally:
            print('inner')
    finally:
        print('outer')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "inner\nouter\ninner\nouter\nouter\n3\n",
    )


def test_terminal_finally_entered_after_resume_can_suspend_again(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cleanup transfers to the next frame.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    try:
        let second: int32 = perform Choice.pick()
        return first + second
    finally:
        print('cleanup')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "cleanup\n2\n",
    )


def test_nested_finally_entered_after_resume_can_suspend_again(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested cleanup moves to the next frame.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.pick()
        try:
            let second: int32 = perform Choice.pick()
            return first + second
        finally:
            print('inner')
    finally:
        print('outer')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "inner\nouter\n2\n",
    )


def test_reassigning_managed_parameter_preserves_caller_value(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: suspension preserves owned values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    label := 'changed'
    return perform Choice.pick()

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose(label):
        effect Choice.pick() => resume 1
    print(label)
    print(result)
""",
        "original\n1\n",
        input_data="original\n",
    )


def test_abort_after_completed_clone_unwinds_nested_finally_once_per_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let label: string = 'outer'
    try:
        try:
            let picked: int32 = try perform Choice.pick()
            return Ok(picked)
        catch _:
            return Ok(9)
        finally:
            print('inner')
    finally:
        print(label)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            let completed: Result[int32, string] = resume Ok(2)
            abort Err('stopped')
    match result:
        Err(message) => print(message)
        _ => print('unexpected')
""",
        "inner\nouter\ninner\nouter\nstopped\n",
    )


def test_finally_can_declare_owned_local_without_suspending(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let copy: string = label
        print(copy)

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick() => resume 2
    print(result)
""",
        "owned\n2\n",
    )
    assert "unsupported_effect:" not in (tmp_path / "build/program.ll").read_text()


def test_finally_can_update_live_scalar_without_specialized_trap(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let seen: int32 = 0
    try:
        return perform Choice.pick()
    finally:
        seen := seen + 1
        print(seen)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "1\n2\n",
    )
    assert "unsupported_effect:" not in (tmp_path / "build/program.ll").read_text()


def test_finally_can_mutate_shared_list_without_specialized_trap(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        shared.append(2)

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared):
        effect Choice.pick() => resume 2
    print(len(shared))
    print(result)
""",
        "2\n2\n",
    )
    assert "unsupported_effect:" not in (tmp_path / "build/program.ll").read_text()


def test_finally_reads_local_updated_after_conditional_join(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: clone cleanup sees writes after a conditional join.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(flag: bool) -> int32 & {Choice}:
    let current: int32 = 1
    try:
        let picked: int32 = perform Choice.pick()
        if flag:
            print(picked)
        current := picked + 1
        return current
    finally:
        print(current)

fn main() -> None:
    let result: int32 = handle choose(true):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n8\n8\n",
    )


def test_finally_reads_managed_local_updated_after_conditional_join(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: join preserves ownership and clone-local cleanup state.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let current: string = input()
    try:
        let picked: int32 = perform Choice.pick()
        if picked > 0:
            print('branch')
        current := 'new'
        return picked
    finally:
        print(current)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""",
        "branch\nnew\n7\n",
        input_data="old\n",
    )


def test_finally_updates_shared_class_field_for_each_frame(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cleanup mutates shared heap aliases once per frame.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0

fn choose(box: Box) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        box.value := box.value + 1

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle choose(box):
        effect Choice.pick():
            let first: int32 = resume 2
            print(box.value)
            let second: int32 = resume 3
            print(box.value)
            return first + second
    print(box.value)
    print(result)
""",
        "1\n2\n3\n5\n",
    )


def test_finally_can_select_pure_cleanup_branch_without_specialized_trap(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        if label == 'owned':
            print(label)
        else:
            print('unexpected')

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick() => resume 2
    print(result)
""",
        "owned\n2\n",
    )
    assert "unsupported_effect:" not in (tmp_path / "build/program.ll").read_text()


@pytest.mark.parametrize(
    ("label", "expected"), [("owned", "owned\nowned\n2\n"), ("other", "unexpected\nunexpected\n2\n")]
)
def test_finally_branch_owned_local_is_released_per_clone(tmp_path: Path, label: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        if label == 'owned':
            let copy: string = label
            print(copy)
        else:
            print('unexpected')

fn main() -> None:
    let result: int32 = handle choose('LABEL'):
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""".replace("LABEL", label),
        expected,
    )
    assert "unsupported_effect:" not in (tmp_path / "build/program.ll").read_text()


def test_finally_discards_owned_result_from_pure_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn make() -> string:
    return 'temporary'

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        make()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "2\n",
    )
    assert "unsupported_effect:" not in (tmp_path / "build/program.ll").read_text()


def test_nested_finally_can_declare_owned_local_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        try:
            return perform Choice.pick()
        finally:
            let copy: string = label
            print(copy)
    finally:
        print('outer')

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "owned\nouter\nowned\nouter\n2\n",
    )


def test_pure_assert_in_finally_runs_for_completed_clone_and_original(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        assert true
        print('cleanup')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "cleanup\ncleanup\n2\n",
    )


def test_finally_owned_option_local_survives_clone_and_original_cleanup(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[string]) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let copy: Option[string] = value
        let expected: Option[string] = 'owned'
        print(copy == expected)

fn main() -> None:
    let source: Option[string] = 'owned'
    let result: int32 = handle choose(source):
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "true\ntrue\n2\n",
    )


@pytest.mark.parametrize(("selected", "expected"), [("1", "selected\nselected\n2\n"), ("0", "other\nother\n2\n")])
def test_finally_pure_match_runs_once_per_frame(tmp_path: Path, selected: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: int32) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        match value:
            1 => print('selected')
            _ => print('other')

fn main() -> None:
    let result: int32 = handle choose(SELECTED):
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""".replace("SELECTED", selected),
        expected,
    )


def test_finally_pure_match_releases_managed_pattern_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        match label:
            'owned' as selected => print(selected)
            _ => print('unexpected')

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick() => resume 2
    print(result)
""",
        "owned\n2\n",
    )


def test_finally_pure_for_releases_each_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[string]) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        for item in shared:
            print(item)

fn main() -> None:
    let shared: list[string] = ['owned']
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "owned\nowned\n2\n",
    )


def test_finally_pure_range_runs_once_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        for index in 0..2:
            print(index)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "0\n1\n0\n1\n2\n",
    )


def test_finally_pure_for_supports_continue_and_break(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        for index in 0..3:
            if index == 1:
                continue
            if index == 2:
                break
            print(index)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "0\n2\n",
    )


def test_finally_pure_loop_runs_once_per_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let count: int32 = 0
        loop count < 2:
            print(count)
            count := count + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "0\n1\n0\n1\n2\n",
    )


def test_finally_handles_pure_nested_try_without_suspending(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        return Ok(picked)
    finally:
        try:
            let value: int32 = try Err('bad')
            print(value)
        catch _ as error:
            print(error)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume 2
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "bad\n2\n",
    )


def test_finally_nested_catch_releases_only_its_borrowed_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(source: Result[int32, string]) -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        return Ok(picked)
    finally:
        try:
            let value: int32 = try source
            print(value)
        catch _ as error:
            print(error)

fn main() -> None:
    let source: Result[int32, string] = Err('bad')
    let result: Result[int32, string] = handle choose(source):
        effect Choice.pick() => resume 2
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "bad\n2\n",
    )


def test_finally_runs_pure_nested_finalizer_inside_out_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        try:
            print('inner')
        finally:
            print('after inner')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "inner\nafter inner\ninner\nafter inner\n2\n",
    )


def test_finally_nested_finalizer_reads_owned_protected_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let label: string = 'owned'
        try:
            print(label)
        finally:
            print(label)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "owned\nowned\n2\n",
    )


@pytest.mark.parametrize("source", ["input()", "read()"])
def test_sync_finally_can_call_transitive_blocking_without_suspending(tmp_path: Path, source: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn read() -> string:
    return input()

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let label: string = SOURCE
        print(label)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""".replace("SOURCE", source),
        "first\n2\n",
        input_data="first\nsecond\n",
    )


def test_sync_finally_can_branch_on_blocking_condition(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        if input() == 'first':
            print('first')
        else:
            print('other')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "first\n2\n",
        input_data="first\nsecond\n",
    )


def test_sync_finally_can_interpolate_blocking_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let label: string = `input:{input()}`
        print(label)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "input:first\n2\n",
        input_data="first\nsecond\n",
    )


def test_sync_finally_can_match_blocking_subject(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        match input():
            'first' => print('first')
            _ => print('other')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "first\n2\n",
        input_data="first\nsecond\n",
    )


def test_sync_finally_can_invoke_blocking_callable_alias(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn read() -> string:
    return input()

fn choose(callback: Callable[string] & {Blocking}) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let label: string = callback()
        print(label)

fn main() -> None:
    let callback: Callable[string] & {Blocking} = read
    let result: int32 = handle choose(callback):
        effect Choice.pick() => resume 2
    print(result)
""",
        "first\n2\n",
        input_data="first\nsecond\n",
    )


def test_sync_finally_checks_blocking_omitted_default_at_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn read(value: string = input()) -> string:
    return value

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let label: string = read()
        print(label)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "first\n2\n",
        input_data="first\nsecond\n",
    )


def test_sync_finally_can_reevaluate_blocking_loop_condition(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        loop input() == 'go':
            print('go')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "go\n2\n",
        input_data="go\nstop\ngo\nstop\n",
    )


def test_sync_finally_can_assert_blocking_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        assert input() != ''

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "2\n",
        input_data="first\nsecond\n",
    )


def test_sync_finally_can_iterate_blocking_input(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        for character in input():
            print(character)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "a\nb\n2\n",
        input_data="ab\nc\n",
    )


def test_finally_local_function_releases_managed_capture_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        fn show() -> None:
            print(label)
            return
        show()

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick():
            let last = resume 2
            return last
    print(result)
""",
        "owned\nowned\n2\n",
    )


def test_finally_can_declare_but_not_call_effectful_local_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        fn later() -> int32 & {Choice}:
            return perform Choice.pick()
        print(label)

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick() => resume 2
    print(result)
""",
        "owned\n2\n",
    )
