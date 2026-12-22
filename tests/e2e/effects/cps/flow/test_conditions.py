"""Native CPS branching before and after suspension."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_branch_shadow_does_not_escape_after_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: continuations preserve lexical scope.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    if first > 0:
        let first: int32 = 9
        let second: int32 = perform Choice.second()
    return first

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""",
        "1\n",
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "12\n"), ("false", "7\n")])
@pytest.mark.parametrize("condition", ["flag", "flag == true"])
def test_dynamic_cps_chooses_effectful_branch(tmp_path: Path, flag: str, expected: str, condition: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(flag: bool) -> int32 & {Choice}:
    if CONDITION:
        return perform Choice.pick() + 10
    else:
        return 7

fn factory(callback: Callable[bool, int32] & {Choice}) -> (Callable[bool, int32] & {Choice}):
    let alias: Callable[bool, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(FLAG):
        effect Choice.pick() => resume 2
    print(result)
""".replace("FLAG", flag).replace("CONDITION", condition),
        expected,
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "11\n"), ("false", "22\n")])
def test_dynamic_cps_dispatches_performed_operation_in_selected_branch(
    tmp_path: Path, flag: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(flag: bool) -> int32 & {Choice}:
    if flag:
        return perform Choice.first() + 10
    else:
        return perform Choice.second() + 20

fn factory(callback: Callable[bool, int32] & {Choice}) -> (Callable[bool, int32] & {Choice}):
    let alias: Callable[bool, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(FLAG):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""".replace("FLAG", flag),
        expected,
    )


@pytest.mark.parametrize(("suffix", "expected"), [("", "2\n"), (" + 1", "5\n")])
def test_dynamic_cps_resumes_recursive_callable(tmp_path: Path, suffix: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1)SUFFIX
    else:
        return perform Choice.pick()

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(3):
        effect Choice.pick() => resume 2
    print(result)
""".replace("SUFFIX", suffix),
        expected,
    )


def test_dynamic_cps_recursive_frames_clone_for_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1) + 1
    else:
        return perform Choice.pick()

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(3):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "9\n",
    )


def test_dynamic_cps_pure_suffix_runs_once_per_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    print(picked)
    return picked + amount

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(5):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n2\n13\n",
    )


def test_dynamic_cps_linear_suffix_retains_managed_parameter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    print(label)
    return picked + int32(len(label))

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(label):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(label)
""",
        "owned\nowned\n13\nowned\n",
    )


def test_dynamic_cps_branches_on_resumed_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    if picked > 0:
        return picked + 10
    else:
        return picked - 10

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume -2
            return first + second
    print(result)
""",
        "-1\n",
    )


def test_dynamic_cps_conditional_return_keeps_managed_parameter_alive(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    if picked > 0:
        return label
    else:
        return 'fallback'

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'kept'
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let first: string = handle operation(label):
        effect Choice.pick() => resume 1
    let second: string = handle operation(label):
        effect Choice.pick() => resume -1
    print(first)
    print(second)
    print(label)
""",
        "kept\nfallback\nkept\n",
    )


def test_dynamic_cps_repeats_pure_loop_after_each_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    let total: int32 = 0
    for index in 0..3:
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
        "9\n",
    )


def test_dynamic_cps_conditional_return_owns_temporary_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    if picked > 0:
        return label
    else:
        return 'fallback'

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle operation('temporary'):
        effect Choice.pick() => resume 1
    print(result)
""",
        "temporary\n",
    )


def test_dynamic_cps_reenters_three_dependent_performs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...
    fn third(value: int32) -> int32:
        ...

fn choose(bias: int32) -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second(first + bias)
    let third: int32 = perform Choice.third(second)
    return first + second + third

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(3):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second(value) => resume value + 1
        effect Choice.third(value) => resume value + 2
    print(result)
""",
        "29\n",
    )


def test_dynamic_cps_sequence_clones_owned_string_across_performs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second(first)
    return first + second + int32(len(label))

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('owned'):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second(value) => resume value + 1
    print(result)
""",
        "18\n",
    )


def test_dynamic_cps_branch_selects_second_perform_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    if first > 0:
        let second: int32 = perform Choice.second()
        return first + second
    else:
        return first - 1

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first():
            let positive: int32 = resume 1
            let negative: int32 = resume -1
            return positive + negative
        effect Choice.second() => resume 2
    print(result)
""",
        "1\n",
    )


def test_dynamic_cps_mixed_bool_and_int_stages(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn ready() -> bool:
        ...
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let ready: bool = perform Choice.ready()
    let first: int32 = perform Choice.first()
    if ready:
        let second: int32 = perform Choice.second(first)
        return first + second
    else:
        return first - 1

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.ready() => resume true
        effect Choice.first() => resume 3
        effect Choice.second(value) => resume value + 2
    print(result)
""",
        "8\n",
    )


def test_dynamic_cps_sequence_retains_owned_operation_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let label: string = perform Choice.read()
    let picked: int32 = perform Choice.pick()
    return int32(len(label)) + picked

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.read():
            let first: int32 = resume 'left'
            let second: int32 = resume 'right'
            return first + second
        effect Choice.pick() => resume 1
    print(result)
""",
        "11\n",
    )


def test_dynamic_cps_sequence_captures_updated_local_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let total: int32 = first + 1
    total := total * 2
    let second: int32 = perform Choice.second(total)
    return total + second

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second(value) => resume value + 1
    print(result)
""",
        "22\n",
    )


def test_dynamic_cps_sequence_runs_prefix_once_and_suffix_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    print('prefix')
    let first: int32 = perform Choice.first()
    print(first)
    let second: int32 = perform Choice.second()
    print(second)
    return first + second

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
""",
        "prefix\n1\n3\n2\n3\n9\n",
    )


def test_dynamic_cps_sequence_releases_managed_local_after_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let label: string = 'owned'
    let second: int32 = perform Choice.second()
    return first + second + int32(len(label))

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
        "17\n",
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "19\n"), ("false", "13\n")])
def test_dynamic_cps_managed_local_survives_only_taken_branch(tmp_path: Path, flag: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(flag: bool) -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let label: string = 'owned'
    if flag:
        let second: int32 = perform Choice.second()
        return first + second + int32(len(label))
    else:
        return first + int32(len(label))

fn factory(callback: Callable[bool, int32] & {Choice}) -> (Callable[bool, int32] & {Choice}):
    let alias: Callable[bool, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(FLAG):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
""".replace("FLAG", flag),
        expected,
    )


def test_dynamic_cps_sequence_binds_string_operation_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(prompt: string) -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(prompt: string) -> int32 & {Choice}:
    let first: int32 = perform Choice.first(prompt)
    let second: int32 = perform Choice.second()
    return first + second

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('owned'):
        effect Choice.first(text) => resume int32(len(text))
        effect Choice.second() => resume 2
    print(result)
""",
        "7\n",
    )


def test_dynamic_cps_sequence_preserves_heterogeneous_operation_layout(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(code: int32, flag: bool, prompt: string) -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose(prompt: string) -> int32 & {Choice}:
    let first: int32 = perform Choice.first(3, true, prompt)
    let second: int32 = perform Choice.second(first)
    return second + int32(len(prompt))

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('owned'):
        effect Choice.first(code, enabled, text) => resume code + int32(len(text))
        effect Choice.second(value) => resume value + 1
    print(result)
""",
        "14\n",
    )


def test_dynamic_cps_sequence_resumes_performs_inside_expressions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first() + 10
    print(first)
    return perform Choice.second(first) + first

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
        "11\n12\n52\n",
    )


def test_dynamic_cps_sequence_performs_inside_pure_call_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn add(value: int32, increment: int32) -> int32:
    return value + increment

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = add(perform Choice.second(first), first)
    return second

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
        "12\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "23\n"), ("false", "3\n")])
def test_dynamic_cps_sequence_performs_in_condition(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn ready() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    if perform Choice.ready():
        return first + 10
    else:
        return first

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
        effect Choice.ready() => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


def test_loop_condition_prefix_runs_before_each_suspension(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    let count: int32 = 0
    loop prefix() < perform Choice.pick():
        count := count + 1
        if count == 2:
            break
    return count

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 11
    print(result)
""",
        "prefix\nprefix\n2\n",
    )
