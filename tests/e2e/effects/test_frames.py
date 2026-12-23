"""Managed continuation results."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_multi_shot_handle_returns_borrowed_list_without_freeing_source(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    let picked: list[int32] = perform Choice.pick()
    return picked

fn main() -> None:
    let shared: list[int32] = [1]
    let result: list[int32] = handle choose():
        effect Choice.pick():
            let first: list[int32] = resume shared
            print(int32(len(first)))
            shared.append(2)
            let second: list[int32] = resume shared
            print(int32(len(second)))
            return first
    print(int32(len(result)))
    print(int32(len(shared)))
""",
        "1\n2\n2\n2\n",
    )


@pytest.mark.parametrize(
    ("first_value", "second_value", "expected"),
    [
        ("[1]", "[1, 2]", "1\n2\n1\n2\n"),
        ("shared", "shared", "1\n2\n2\n2\n"),
    ],
)
def test_multi_shot_handle_returns_direct_list_from_resume(
    tmp_path: Path, first_value: str, second_value: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let shared: list[int32] = [1]
    let result: list[int32] = handle choose():
        effect Choice.pick():
            let first: list[int32] = resume FIRST_VALUE
            print(int32(len(first)))
            shared.append(2)
            let second: list[int32] = resume SECOND_VALUE
            print(int32(len(second)))
            return first
    print(int32(len(result)))
    print(int32(len(shared)))
""".replace("FIRST_VALUE", first_value).replace("SECOND_VALUE", second_value),
        expected,
    )


@pytest.mark.parametrize("scalar", ["float32", "float64"])
def test_multi_shot_float_operation_runs_both_resumed_branches(tmp_path: Path, scalar: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample(value: SCALAR) -> SCALAR:
        ...

fn measure() -> SCALAR & {Measure}:
    let selected: SCALAR = perform Measure.sample(SCALAR(1.5))
    return selected + SCALAR(0.25)

fn main() -> None:
    let total: SCALAR = handle measure():
        effect Measure.sample(value):
            let first: SCALAR = resume value
            let second: SCALAR = resume value + SCALAR(1.0)
            return first + second
    print(int32(total * SCALAR(2.0)))
""".replace("SCALAR", scalar),
        "9\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("yes\n", "6\n"), ("no\n", "8\n")])
def test_conditional_float_result_only_performs_in_taken_branch(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn choose(flag: bool) -> float64 & {Measure}:
    if flag:
        return perform Measure.sample() + float64(1.0)
    else:
        return float64(4.0)

fn main() -> None:
    let flag: bool = true
    if input() == 'no':
        flag := false
    let result: float64 = handle choose(flag):
        effect Measure.sample() => resume float64(2.0)
    print(int32(result * float64(2.0)))
""",
        expected,
        input_data=answer,
    )


@pytest.mark.parametrize(("answer", "expected"), [("yes\n", "7\n"), ("no\n", "3\n")])
def test_conditional_float_argument_survives_branch_lowering(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn choose(amount: float64, flag: bool) -> float64 & {Measure}:
    if flag:
        return perform Measure.sample() + amount
    else:
        return amount

fn main() -> None:
    let flag: bool = true
    if input() == 'no':
        flag := false
    let amount: float64 = float64(1.5)
    let result: float64 = handle choose(amount, flag):
        effect Measure.sample() => resume float64(2.0)
    print(int32(result * float64(2.0)))
""",
        expected,
        input_data=answer,
    )


def test_multi_shot_float_locals_survive_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn measure() -> float64 & {Measure}:
    let offset: float64 = float64(1.0)
    let sampled: float64 = perform Measure.sample()
    let total: float64 = sampled + offset
    return total

fn main() -> None:
    let result: float64 = handle measure():
        effect Measure.sample():
            let first: float64 = resume float64(1.0)
            let second: float64 = resume float64(2.0)
            return first + second
    print(int32(result * float64(2.0)))
""",
        "10\n",
    )


def test_multi_shot_can_reassign_float_local_after_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn measure() -> float64 & {Measure}:
    let selected: float64 = perform Measure.sample()
    let total: float64 = selected + float64(1.0)
    total := total + float64(0.5)
    return total

fn main() -> None:
    let result: float64 = handle measure():
        effect Measure.sample():
            let first: float64 = resume float64(1.0)
            let second: float64 = resume float64(2.0)
            return first + second
    print(int32(result * float64(2.0)))
""",
        "12\n",
    )


def test_multi_shot_finally_updates_each_frames_local_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let counter: int32 = 0
    try:
        return perform Choice.pick()
    finally:
        counter := counter + 1
        print(counter)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n1\n1\n3\n",
    )


def test_multi_shot_finally_reassigns_borrowed_string_per_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let text: string = 'before'
    try:
        return perform Choice.pick()
    finally:
        text := label
        print(text)

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle choose(label):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(label)
""",
        "owned\nowned\nowned\n3\nowned\n",
    )


def test_multi_shot_finally_reassigns_borrowed_list_per_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let snapshot: list[int32] = [0]
    try:
        return perform Choice.pick()
    finally:
        snapshot := shared
        print(int32(len(snapshot)))

fn main() -> None:
    let shared: list[int32] = [1, 2]
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(int32(len(shared)))
""",
        "2\n2\n2\n3\n2\n",
    )


def test_handler_can_reassign_managed_resume_local_between_branches(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let first: string = resume 'one'
            first := `changed:{first}`
            let second: string = resume 'two'
            print(first)
            print(second)
            return first
    print(result)
""",
        "changed:one\ntwo\nchanged:one\n",
    )


def test_handler_pure_local_owns_borrowed_string_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = 'handler'
    let done: string = handle choose():
        effect Choice.pick():
            let prefix: string = label
            let first: string = resume 'one'
            let second: string = resume 'two'
            print(prefix)
            print(first)
            print(second)
            return prefix
    print(done)
    print(label)
""",
        "handler\none\ntwo\nhandler\nhandler\n",
    )


def test_handler_releases_fresh_list_local_after_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let values: list[int32] = [1]
            let first: int32 = resume int32(len(values))
            values := [1, 2]
            let second: int32 = resume int32(len(values))
            return first + second
    print(result)
""",
        "3\n",
    )


@pytest.mark.parametrize(("initializer", "printed"), [("label", "owned"), ("`cleanup:{label}`", "cleanup:owned")])
def test_multi_shot_finally_releases_local_string_per_frame(tmp_path: Path, initializer: str, printed: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let message: string = INITIAL
        print(message)

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle choose(label):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(label)
""".replace("INITIAL", initializer),
        f"{printed}\n{printed}\n{printed}\n3\nowned\n",
    )


def test_multi_shot_finally_releases_reassigned_local_list(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let values: list[int32] = [0]
        values := shared
        print(int32(len(values)))

fn main() -> None:
    let shared: list[int32] = [1, 2]
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(int32(len(shared)))
""",
        "2\n2\n2\n3\n2\n",
    )


@pytest.mark.parametrize(
    ("argument", "printed", "expected"),
    [
        ("5", "5", "13\n"),
        ("fixed()", "5", "5\n13\n"),
        ("fixed()", "'arg'", "arg\n13\n"),
        ("fixed()", "string(text)", "seed\n13\n"),
        ("fixed()", "string('arg')", "arg\n13\n"),
        ("fixed()", "`arg:{text}`", "arg:seed\n13\n"),
    ],
)
def test_effectful_wrapper_forwards_primitive_argument_to_callee(
    tmp_path: Path, argument: str, printed: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    let text: string = 'seed'
    print(PRINTED)
    return 5

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer() -> int32 & {Choice}:
    return inner(ARGUMENT)

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""".replace("ARGUMENT", argument).replace("PRINTED", printed),
        expected,
    )


def test_effectful_wrapper_forwards_owned_string_argument_to_callee(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner(label: string) -> string & {Choice}:
    let selected: int32 = perform Choice.pick()
    return `{label}:{selected}`

fn outer() -> string & {Choice}:
    return inner('owned')

fn main() -> None:
    let done: string = handle outer():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(done)
""",
        "owned:1\nowned:2\nowned:1\n",
    )


@pytest.mark.parametrize(("argument", "expected"), [("5", "13\n"), ("fixed()", "5\n13\n")])
def test_parameterized_wrapper_forwards_primitive_argument_once(tmp_path: Path, argument: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    print(5)
    return 5

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer(amount: int32) -> int32 & {Choice}:
    return inner(amount)

fn main() -> None:
    let result: int32 = handle outer(ARGUMENT):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""".replace("ARGUMENT", argument),
        expected,
    )


def test_parameterized_wrapper_preserves_borrowed_string_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner(label: string) -> string & {Choice}:
    let selected: int32 = perform Choice.pick()
    return `{label}:{selected}`

fn outer(label: string) -> string & {Choice}:
    return inner(label)

fn main() -> None:
    let label: string = 'owned'
    let done: string = handle outer(label):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(done)
    print(label)
""",
        "owned:1\nowned:2\nowned:1\nowned\n",
    )


def test_parameterized_wrapper_runs_suffix_once_per_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer(amount: int32) -> int32 & {Choice}:
    return inner(amount) + 5

fn main() -> None:
    let result: int32 = handle outer(5):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "11\n12\n23\n",
    )


def test_effectful_wrapper_runs_pure_prefix_once_before_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer(amount: int32) -> int32 & {Choice}:
    print(5)
    return inner(amount) + 5

fn main() -> None:
    let result: int32 = handle outer(5):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "5\n11\n12\n23\n",
    )


def test_zero_arg_wrapper_runs_prefix_before_computed_callee_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    print(1)
    return 5

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer() -> int32 & {Choice}:
    print(2)
    return inner(fixed())

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "2\n1\n13\n",
    )


def test_parameterized_wrapper_suffix_uses_captured_callee_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    print(5)
    return 5

fn inner(value: int32) -> int32 & {Choice}:
    return perform Choice.pick() + value

fn outer(amount: int32) -> int32 & {Choice}:
    return inner(amount) + amount

fn main() -> None:
    let result: int32 = handle outer(fixed()):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "5\n11\n12\n23\n",
    )


def test_parameterized_wrapper_suffix_uses_second_callee_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner(left: int32, right: int32) -> int32 & {Choice}:
    return perform Choice.pick() + left

fn outer(first: int32, second: int32) -> int32 & {Choice}:
    return inner(first, second) + second

fn main() -> None:
    let result: int32 = handle outer(5, 10):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "33\n",
    )


def test_direct_handler_local_owns_borrowed_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn main() -> None:
    let seed: string = 'seed'
    let result: string = handle perform Choice.pick():
        effect Choice.pick():
            let message: string = seed
            return resume message
    print(result)
    print(seed)
""",
        "seed\nseed\n",
    )


@pytest.mark.parametrize(
    ("initial", "action", "expected"),
    [
        ("shared", "return resume chosen", "1\n1\n"),
        ("[1, 2]", "return resume chosen", "2\n1\n"),
        ("shared", "return chosen", "1\n1\n"),
        ("[1, 2]", "return chosen", "2\n1\n"),
    ],
)
def test_direct_handler_local_owns_list(tmp_path: Path, initial: str, action: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn main() -> None:
    let shared: list[int32] = [1]
    let result: list[int32] = handle perform Choice.pick():
        effect Choice.pick():
            let chosen: list[int32] = INITIAL
            ACTION
    print(int32(len(result)))
    print(int32(len(shared)))
""".replace("INITIAL", initial).replace("ACTION", action),
        expected,
    )


def test_direct_handler_reassigns_borrowed_string_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn main() -> None:
    let seed: string = 'seed'
    let result: string = handle perform Choice.pick():
        effect Choice.pick():
            let message: string = seed
            message := `updated:{message}`
            return resume message
    print(result)
    print(seed)
""",
        "updated:seed\nseed\n",
    )


def test_direct_handler_reassigns_borrowed_list_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn main() -> None:
    let shared: list[int32] = [1]
    let result: list[int32] = handle perform Choice.pick():
        effect Choice.pick():
            let chosen: list[int32] = shared
            chosen := [1, 2]
            return resume chosen
    print(int32(len(result)))
    print(int32(len(shared)))
""",
        "2\n1\n",
    )


def test_direct_handler_can_return_without_resuming(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let result: int32 = handle perform Choice.pick():
        effect Choice.pick():
            return 42
    print(result)
""",
        "42\n",
    )


def test_direct_handler_return_retains_borrowed_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn main() -> None:
    let seed: string = 'seed'
    let result: string = handle perform Choice.pick():
        effect Choice.pick():
            return seed
    print(result)
    print(seed)
""",
        "seed\nseed\n",
    )
