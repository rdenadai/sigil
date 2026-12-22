"""Check native effect frames with an instrumented C runtime."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan as _run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_multi_shot_managed_captures_have_no_native_leaks_or_invalid_frees(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> string & {Choice}:
    let prefix: string = 'owned'
    let selected: int32 = perform Choice.pick()
    shared.append(selected)
    return `{prefix}:{selected}`

fn main() -> None:
    let first: string = 'outer'
    let shared: list[int32] = []
    let done: string = handle choose(shared):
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


def test_multi_shot_captures_local_list_before_perform(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let shared: list[int32] = [1]
    let picked: int32 = perform Choice.pick()
    shared.append(picked)
    return int32(len(shared))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 3
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "2\n3\n5\n",
    )


@pytest.mark.parametrize(("resume_value", "expected"), [("shared", "3\n2\n"), ("[1, 2]", "4\n2\n")])
def test_multi_shot_list_result_owns_each_resume_binding(tmp_path: Path, resume_value: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: list[int32] = perform Choice.pick()
    return int32(len(selected))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume RESUME_VALUE
            shared.append(2)
            let second: int32 = resume RESUME_VALUE
            return first + second
    print(result)
    print(len(shared))
""".replace("RESUME_VALUE", resume_value),
        expected,
    )


def test_multi_shot_reassigns_list_result_without_releasing_resume_source(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: list[int32] = perform Choice.pick()
    selected := [9]
    return int32(len(selected))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume shared
            let second: int32 = resume [1, 2]
            return first + second
    print(result)
    print(len(shared))
""",
        "2\n1\n",
    )


def test_multi_shot_borrowed_string_prefix_keeps_source_alive(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let prefix: string = label
    let picked: int32 = perform Choice.pick()
    return `{prefix}:{picked}`

fn main() -> None:
    let label: string = 'owned'
    let done: string = handle choose(label):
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


def test_multi_shot_owns_list_alias_declared_after_perform(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    let alias: list[int32] = shared
    alias.append(picked)
    return int32(len(alias))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 3
            print(first)
            print(second)
            return first + second
    print(result)
    print(len(shared))
""",
        "2\n3\n5\n3\n",
    )


def test_multi_shot_releases_fresh_list_declared_after_perform(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    let values: list[int32] = [picked]
    return int32(len(values))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "2\n",
    )


def test_multi_shot_operation_borrows_list_argument_without_freeing_source(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(values: list[int32]) -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick(shared)
    return picked + int32(len(shared))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared):
        effect Choice.pick(values):
            let first: int32 = resume int32(len(values))
            let second: int32 = resume int32(len(values))
            return first + second
    print(result)
    print(len(shared))
""",
        "4\n1\n",
    )


def test_multi_shot_handler_mutation_is_visible_to_later_resume(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(values: list[int32]) -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick(shared)
    return picked + int32(len(shared))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared):
        effect Choice.pick(values):
            values.append(2)
            let first: int32 = resume int32(len(values))
            values.append(3)
            let second: int32 = resume int32(len(values))
            print(first)
            print(second)
            return first + second
    print(result)
    print(len(shared))
""",
        "4\n6\n10\n3\n",
    )


def test_direct_handler_can_mutate_borrowed_operation_list(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(values: list[int32]) -> int32:
        ...

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle perform Choice.pick(shared):
        effect Choice.pick(values):
            values.append(2)
            return resume int32(len(values))
    print(result)
    print(len(shared))
""",
        "2\n2\n",
    )


@pytest.mark.parametrize(("operand", "expected"), [("values", "1\n1\n"), ("[1, 2]", "2\n1\n")])
def test_direct_operation_owns_list_argument(tmp_path: Path, operand: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(items: list[int32]) -> int32:
        ...

fn main() -> None:
    let values: list[int32] = [1]
    let result: int32 = handle perform Choice.pick(OPERAND):
        effect Choice.pick(items) => resume int32(len(items))
    print(result)
    print(len(values))
""".replace("OPERAND", operand),
        expected,
    )


def test_multi_shot_shared_list_prefix_runs_once_before_clones(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    try:
        shared.append(9)
        return perform Choice.pick()
    finally:
        shared.append(1)

fn main() -> None:
    let shared: list[int32] = []
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            print(len(shared))
            let second: int32 = resume 2
            print(len(shared))
            return first + second
    print(result)
    print(len(shared))
""",
        "2\n3\n3\n4\n",
    )


def test_multi_shot_finally_mutates_shared_heap_for_clones_and_original(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        shared.append(int32(len(shared)) + 1)

fn main() -> None:
    let shared: list[int32] = []
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            print(len(shared))
            let second: int32 = resume 2
            print(len(shared))
            return first + second
    print(result)
    print(len(shared))
""",
        "1\n2\n3\n3\n",
    )


def test_abort_after_resume_runs_shared_heap_finally_on_original(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        shared.append(1)

fn main() -> None:
    let shared: list[int32] = []
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            print(len(shared))
            abort 40
    print(result)
    print(len(shared))
""",
        "1\n40\n2\n",
    )


def test_multi_shot_accepts_pure_primitive_argument_without_leaking_captures(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(offset: int32) -> string & {Choice}:
    let prefix: string = 'picked'
    let picked: int32 = perform Choice.pick()
    return `{prefix}:{picked + offset}`

fn main() -> None:
    let result: string = handle choose(10):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(result)
""",
        "picked:11\npicked:12\npicked:11\n",
    )


def test_multi_shot_owns_string_literal_argument_once(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `{label}:{picked}`

fn main() -> None:
    let result: string = handle choose('owned'):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(result)
""",
        "owned:1\nowned:2\nowned:1\n",
    )


def test_multi_shot_owns_pure_string_template_argument_once(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `{label}:{picked}`

fn main() -> None:
    let result: string = handle choose(`owned-{2}`):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(result)
""",
        "owned-2:1\nowned-2:2\nowned-2:1\n",
    )


def test_multi_shot_string_assignment_releases_each_clones_current_value(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let text: string = 'original'
    let picked: int32 = perform Choice.pick()
    text := `branch:{picked}`
    return text

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(result)
""",
        "branch:1\nbranch:2\nbranch:1\n",
    )


def test_multi_shot_string_assignment_retains_borrowed_value(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let text: string = 'original'
    let picked: int32 = perform Choice.pick()
    text := label
    return text

fn main() -> None:
    let label: string = 'borrowed'
    let result: string = handle choose(label):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(result)
""",
        "borrowed\nborrowed\nborrowed\n",
    )


def test_multi_shot_owns_string_local_declared_after_perform(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    let result: string = `{label}:{picked}`
    return result

fn main() -> None:
    let label: string = 'owned'
    let done: string = handle choose(label):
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


def test_multi_shot_reassigns_string_local_declared_after_perform(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    let text: string = 'before'
    text := `branch:{picked}`
    return text

fn main() -> None:
    let done: string = handle choose():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(done)
""",
        "branch:1\nbranch:2\nbranch:1\n",
    )


def test_multi_shot_can_reassign_perform_binding_in_each_clone(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    picked := picked + 1
    return picked

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "2\n3\n5\n",
    )


def test_multi_shot_borrowed_string_resume_does_not_release_source(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    let picked: string = perform Choice.pick()
    return picked

fn main() -> None:
    let seed: string = 'seed'
    let done: string = handle choose():
        effect Choice.pick():
            let first: string = resume seed
            let second: string = resume seed
            print(first)
            print(second)
            return first
    print(done)
    print(seed)
""",
        "seed\nseed\nseed\nseed\n",
    )


@pytest.mark.parametrize(
    ("resumed", "expected"),
    [
        ("seed", "seed\nseed\nseed\nseed\n"),
        ("string(seed)", "seed\nseed\nseed\nseed\n"),
        ("'fresh'", "fresh\nfresh\nfresh\nseed\n"),
    ],
)
def test_multi_shot_direct_string_perform_preserves_resume_ownership(
    tmp_path: Path, resumed: str, expected: str
) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let seed: string = 'seed'
    let done: string = handle choose():
        effect Choice.pick():
            let first: string = resume RESUME_VALUE
            let second: string = resume RESUME_VALUE
            print(first)
            print(second)
            return first
    print(done)
    print(seed)
""".replace("RESUME_VALUE", resumed),
        expected,
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("resume seed", "seed\nseed\n"),
        ("abort seed", "seed\nseed\n"),
        ("resume 'fresh'", "fresh\nseed\n"),
        ("abort 'fresh'", "fresh\nseed\n"),
    ],
)
def test_direct_handle_preserves_string_result_ownership(tmp_path: Path, action: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn main() -> None:
    let seed: string = 'seed'
    let result: string = handle perform Choice.pick():
        effect Choice.pick() => ACTION
    print(result)
    print(seed)
""".replace("ACTION", action),
        expected,
    )


@pytest.mark.parametrize(("result", "expected"), [("seed", "seed\nseed\n"), ("'fresh'", "fresh\nseed\n")])
def test_function_handle_abort_preserves_string_result_ownership(tmp_path: Path, result: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let seed: string = 'seed'
    let result: string = handle choose():
        effect Choice.pick() => abort RESULT
    print(result)
    print(seed)
""".replace("RESULT", result),
        expected,
    )


@pytest.mark.parametrize(
    ("resumed", "expected"),
    [("seed", "seed!\nseed!\nseed!\nseed\n"), ("'fresh'", "fresh!\nfresh!\nfresh!\nseed\n")],
)
def test_multi_shot_reassigns_string_resume_without_freeing_source(tmp_path: Path, resumed: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    let picked: string = perform Choice.pick()
    picked := `{picked}!`
    return picked

fn main() -> None:
    let seed: string = 'seed'
    let done: string = handle choose():
        effect Choice.pick():
            let first: string = resume RESUME_VALUE
            let second: string = resume RESUME_VALUE
            print(first)
            print(second)
            return first
    print(done)
    print(seed)
""".replace("RESUME_VALUE", resumed),
        expected,
    )


def test_multi_shot_releases_non_returned_string_local_after_perform(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    let temporary: string = `temp:{picked}`
    print(temporary)
    return picked

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "temp:1\ntemp:2\n3\n",
    )


def test_multi_shot_keeps_borrowed_suffix_alias_alive(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    let text: string = `{label}:{picked}`
    let alias: string = text
    return alias

fn main() -> None:
    let label: string = 'owned'
    let done: string = handle choose(label):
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


def test_comparison_borrows_assigned_string_value(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """fn main() -> None:
    let text: string = 'first'
    if (text := 'second') == 'second':
        print(text)
""",
        "second\n",
    )


def test_direct_handle_retains_borrowed_list_result(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...
fn main() -> None:
    let shared: list[int32] = [1]
    let result: list[int32] = handle perform Choice.pick():
        effect Choice.pick() => resume shared
    print(len(result) + len(shared))
""",
        "2\n",
    )
