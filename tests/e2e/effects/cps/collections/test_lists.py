"""Native CPS ownership for lists returned by effect operations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_dynamic_multistage_returns_shared_list_with_owned_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(values: list[int32]) -> list[int32] & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return values

fn factory(callback: Callable[list[int32], list[int32]] & {Choice}) -> (Callable[list[int32], list[int32]] & {Choice}):
    let alias: Callable[list[int32], list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let values: list[int32] = [1, 2]
    let operation: Callable[list[int32], list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation(values):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(len(result))
    print(len(values))
""",
        "2\n2\n",
    )


def test_list_literal_perform_element_survives_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> list[int32] & {Choice}:
    return [perform Choice.pick()]

fn main() -> None:
    let values: list[int32] = handle choose():
        effect Choice.pick():
            let first: list[int32] = resume 1
            let second: list[int32] = resume 2
            print(len(first))
            print(len(second))
            return first
    for item in values:
        print(item)
""",
        "1\n1\n1\n",
    )


def test_list_prefix_element_is_evaluated_once_before_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> list[int32] & {Choice}:
    return [prefix(), perform Choice.pick()]

fn main() -> None:
    let values: list[int32] = handle choose():
        effect Choice.pick():
            let first: list[int32] = resume 1
            let second: list[int32] = resume 2
            print(len(first))
            print(len(second))
            return first
    for item in values:
        print(item)
""",
        "prefix\n2\n2\n10\n1\n",
    )


def test_list_managed_prefix_survives_cloned_literal(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn prefix() -> string:
    print('prefix')
    return 'owned'

fn choose() -> list[string] & {Choice}:
    return [prefix(), perform Choice.read()]

fn main() -> None:
    let values: list[string] = handle choose():
        effect Choice.read():
            let first: list[string] = resume 'one'
            let second: list[string] = resume 'two'
            print(len(first))
            print(len(second))
            return first
    for item in values:
        print(item)
""",
        "prefix\n2\n2\nowned\none\n",
    )


def test_for_loop_source_can_suspend_before_iteration(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn values() -> list[int32]:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in perform Choice.values():
        total := total + item
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.values() => resume [1, 2]
    print(result)
""",
        "3\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "2\n"), ("Err(7)", "error\n")])
def test_list_literal_try_element_propagates_error(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose() -> Result[list[int32], int32] & {Choice}:
    return Ok([10, try perform Choice.check()])

fn main() -> None:
    let result: Result[list[int32], int32] = handle choose():
        effect Choice.check() => resume ANSWER
    match result:
        Ok(values) => print(values.get(1))
        _ => print('error')
""".replace("ANSWER", answer),
        expected,
    )


def test_result_operation_resume_reads_outer_list_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[list[int32], int32]:
        ...

fn choose() -> Result[list[int32], int32] & {Choice}:
    return perform Choice.check()

fn main() -> None:
    let ready: Result[list[int32], int32] = Ok([1, 2])
    let result: Result[list[int32], int32] = handle choose():
        effect Choice.check() => resume ready
    match result:
        Ok(values) => print(len(values))
        _ => print('error')
""",
        "2\n",
    )


def test_result_operation_multishot_reads_outer_list_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[list[int32], int32]:
        ...

fn choose() -> Result[list[int32], int32] & {Choice}:
    return perform Choice.check()

fn main() -> None:
    let ready: Result[list[int32], int32] = Ok([1, 2])
    let result: Result[list[int32], int32] = handle choose():
        effect Choice.check():
            let first: Result[list[int32], int32] = resume ready
            let second: Result[list[int32], int32] = resume ready
            return first
    match result:
        Ok(values) => print(len(values))
        _ => print('error')
""",
        "2\n",
    )


def test_result_continuation_multishot_reads_outer_list_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[list[int32], int32]:
        ...

fn choose() -> Result[list[int32], int32] & {Choice}:
    let selected: Result[list[int32], int32] = perform Choice.check()
    print('suffix')
    return selected

fn main() -> None:
    let ready: Result[list[int32], int32] = Ok([1, 2])
    let result: Result[list[int32], int32] = handle choose():
        effect Choice.check():
            let first: Result[list[int32], int32] = resume ready
            let second: Result[list[int32], int32] = resume ready
            return first
    match result:
        Ok(values) => print(len(values))
        _ => print('error')
""",
        "suffix\nsuffix\n2\n",
    )


def test_handle_list_literal_with_performed_element(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn main() -> None:
    let values: list[int32] = handle [prefix(), perform Choice.pick()]:
        effect Choice.pick() => resume 2
    for item in values:
        print(item)
""",
        "prefix\n10\n2\n",
    )


def test_dynamic_multistage_owns_local_list_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> list[int32] & {Choice}:
    let values: list[int32] = [1, 2]
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return values

fn factory(callback: Callable[list[int32]] & {Choice}) -> (Callable[list[int32]] & {Choice}):
    let alias: Callable[list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(len(result))
""",
        "2\n",
    )


def test_dynamic_multistage_returns_performed_list(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    let picked: int32 = perform Choice.pick()
    let values: list[int32] = perform Choice.read()
    return values

fn factory(callback: Callable[list[int32]] & {Choice}) -> (Callable[list[int32]] & {Choice}):
    let alias: Callable[list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation():
        effect Choice.pick() => resume 1
        effect Choice.read() => resume [1, 2]
    print(len(result))
""",
        "2\n",
    )


def test_effectful_list_iteration_clones_index_and_shared_elements(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: list[int32]) -> int32 & {Choice}:
    let total: int32 = 0
    for index, value in values:
        let picked: int32 = perform Choice.pick()
        total := total + int32(index) + value + picked
    return total

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: int32 = handle choose(values):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(len(values))
""",
        "28\n2\n",
    )


def test_effectful_local_list_iteration_releases_each_finally_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let values: list[int32] = [1, 2]
        let total: int32 = 0
        for index, value in values:
            let picked: int32 = perform Choice.pick()
            total := total + int32(index) + value + picked
        return total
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
        "cleanup\n" * 7 + "28\n",
    )


def test_partial_handler_multishot_transfers_owned_list_results(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn read() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    let first: int32 = perform Choice.first()
    let items: list[int32] = perform Choice.read()
    return items

fn route(callback: Callable[list[int32]] & {Choice}) -> list[int32] & {Choice}:
    return handle callback():
        effect Choice.first():
            let left: list[int32] = resume 1
            let right: list[int32] = resume 2
            return left

fn main() -> None:
    let result: list[int32] = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.read() => resume [1, 2]
    print(len(result))
""",
        "2\n",
    )


def test_effectful_bool_list_iteration_skips_untaken_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: list[bool]) -> int32 & {Choice}:
    let total: int32 = 0
    for flag in values:
        if flag:
            let picked: int32 = perform Choice.pick()
            total := total + picked
    return total

fn main() -> None:
    let values: list[bool] = [true, false]
    let result: int32 = handle choose(values):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "3\n",
    )


def test_effectful_string_list_iteration_retains_item_across_clones(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: list[string]) -> int32 & {Choice}:
    let total: int32 = 0
    for item in values:
        let picked: int32 = perform Choice.pick()
        total := total + int32(len(item)) + picked
    return total

fn main() -> None:
    let first: string = 'a'
    let second: string = 'bb'
    let values: list[string] = []
    values.append(first)
    values.append(second)
    let result: int32 = handle choose(values):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(len(values))
""",
        "24\n2\n",
    )


def test_string_list_literal_releases_elements_without_effects(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let first: string = 'a'
    let second: string = 'bb'
    let values: list[string] = []
    values.append(first)
    values.append(second)
    print(len(values))
""",
        "2\n",
    )


@pytest.mark.parametrize("binding", ["item", "index, item"])
def test_plain_string_list_iteration_releases_copied_items(tmp_path: Path, binding: str) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[string] = ['a', 'bb']
    for BINDING in values:
        print(item)
    print(len(values))
""".replace("BINDING", binding),
        "a\nbb\n2\n",
    )


def test_plain_string_list_iteration_transfers_returned_item(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn first(values: list[string]) -> string:
    for item in values:
        return item
    return 'none'

fn main() -> None:
    let values: list[string] = ['a', 'bb']
    print(first(values))
    print(len(values))
""",
        "a\n2\n",
    )


def test_effectful_nested_list_iteration_retains_inner_list(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(groups: list[list[int32]]) -> int32 & {Choice}:
    let total: int32 = 0
    for group in groups:
        let picked: int32 = perform Choice.pick()
        total := total + int32(len(group)) + picked
    return total

fn main() -> None:
    let groups: list[list[int32]] = [[1], [1, 2]]
    let result: int32 = handle choose(groups):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(len(groups))
""",
        "24\n2\n",
    )


def test_effectful_loop_owns_temporary_list_source(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for value in [1, 2]:
        let picked: int32 = perform Choice.pick()
        total := total + value + picked
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "24\n",
    )


def test_dynamic_cps_returns_borrowed_list_without_consuming_source(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    return perform Choice.pick()

fn factory(callback: Callable[list[int32]] & {Choice}) -> (Callable[list[int32]] & {Choice}):
    let alias: Callable[list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation():
        effect Choice.pick() => resume shared
    print(len(result))
    print(len(shared))
""",
        "1\n1\n",
    )


def test_dynamic_cps_multishot_lists_share_heap_mutations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    return perform Choice.pick()

fn factory(callback: Callable[list[int32]] & {Choice}) -> (Callable[list[int32]] & {Choice}):
    let alias: Callable[list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation():
        effect Choice.pick():
            let first: list[int32] = resume shared
            shared.append(2)
            let second: list[int32] = resume shared
            print(len(first))
            print(len(second))
            return first
    print(len(result))
    print(len(shared))
""",
        "2\n2\n2\n2\n",
    )


def test_dynamic_cps_abort_returns_owned_list_without_freeing_shared_heap(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    return perform Choice.pick()

fn factory(callback: Callable[list[int32]] & {Choice}) -> (Callable[list[int32]] & {Choice}):
    let alias: Callable[list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation():
        effect Choice.pick():
            let completed: list[int32] = resume shared
            shared.append(2)
            abort completed
    print(len(result))
    print(len(shared))
""",
        "2\n2\n",
    )


def test_dynamic_cps_retains_list_operation_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(values: list[int32]) -> list[int32]:
        ...

fn choose(values: list[int32]) -> list[int32] & {Choice}:
    return perform Choice.pick(values)

fn factory(callback: Callable[list[int32], list[int32]] & {Choice}) -> (Callable[list[int32], list[int32]] & {Choice}):
    let alias: Callable[list[int32], list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32], list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation(shared):
        effect Choice.pick(values) => resume values
    print(len(result))
    print(len(shared))
""",
        "1\n1\n",
    )


def test_dynamic_cps_list_argument_shares_mutations_between_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(values: list[int32]) -> list[int32]:
        ...

fn choose(values: list[int32]) -> list[int32] & {Choice}:
    return perform Choice.pick(values)

fn factory(callback: Callable[list[int32], list[int32]] & {Choice}) -> (Callable[list[int32], list[int32]] & {Choice}):
    let alias: Callable[list[int32], list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32], list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation(shared):
        effect Choice.pick(values):
            let first: list[int32] = resume values
            shared.append(2)
            let second: list[int32] = resume values
            print(len(first))
            print(len(second))
            return first
    print(len(result))
    print(len(shared))
""",
        "2\n2\n2\n2\n",
    )


def test_dynamic_cps_suffix_mutates_shared_list_per_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    shared.append(picked)
    return int32(len(shared))

fn factory(callback: Callable[list[int32], int32] & {Choice}) -> (Callable[list[int32], int32] & {Choice}):
    let alias: Callable[list[int32], int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32], int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
    print(len(shared))
""",
        "2\n3\n5\n3\n",
    )


def test_dynamic_cps_abort_keeps_completed_list_mutation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    shared.append(picked)
    return int32(len(shared))

fn factory(callback: Callable[list[int32], int32] & {Choice}) -> (Callable[list[int32], int32] & {Choice}):
    let alias: Callable[list[int32], int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32], int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(shared):
        effect Choice.pick():
            let completed: int32 = resume 2
            abort 7
    print(result)
    print(len(shared))
""",
        "7\n2\n",
    )


def test_dynamic_cps_linear_suffix_returns_owned_shared_list(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> list[int32] & {Choice}:
    let picked: int32 = perform Choice.pick()
    shared.append(picked)
    return shared

fn factory(callback: Callable[list[int32], list[int32]] & {Choice}) -> (Callable[list[int32], list[int32]] & {Choice}):
    let alias: Callable[list[int32], list[int32]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32], list[int32]] & {Choice} = factory(choose)
    let result: list[int32] = handle operation(shared):
        effect Choice.pick():
            let first: list[int32] = resume 1
            let second: list[int32] = resume 2
            return first
    print(len(result))
    print(len(shared))
""",
        "3\n3\n",
    )
