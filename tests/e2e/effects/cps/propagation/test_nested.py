"""Native propagation through nested synchronous handlers."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_unmatched_inner_operation_resumes_inside_inner_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second() => resume 4

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.first() => resume 2
        effect Choice.second() => resume 3
    print(result)
""",
        "12\n",
    )


def test_outer_resume_reinstalls_inner_handler_for_later_operation(tmp_path: Path) -> None:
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
        effect Choice.second() => resume 4

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.first() => resume 2
        effect Choice.second() => resume 3
    print(result)
""",
        "6\n",
    )


def test_nested_unmatched_suspension_retains_parent_frame_until_completion(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.first()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second() => resume 4

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.first() => resume 2
        effect Choice.second() => resume 3
    print(result)
""",
        "4\n",
    )


def test_inner_abort_returns_to_outer_resume_clause(tmp_path: Path) -> None:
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
        effect Choice.second() => abort 7

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.first():
            let branch: int32 = resume 2
            print(99)
            return branch
        effect Choice.second() => resume 3
    print(result)
""",
        "99\n7\n",
    )


def test_nested_handler_is_reinstalled_for_each_outer_resume(tmp_path: Path) -> None:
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
        effect Choice.second() => resume 4

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
""",
        "11\n",
    )


def test_unmatched_managed_operation_reaches_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.second() => resume 'inner'

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle route(operation):
        effect Choice.first() => resume 'outer'
        effect Choice.second() => resume 'fallback'
    print(result)
""",
        "outer\n",
    )


def test_nested_managed_handler_clones_frame_for_each_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.second() => resume 'inner'

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle route(operation):
        effect Choice.first():
            let first: string = resume 'owned'
            let second: string = resume 'two'
            print(first)
            print(second)
            return first
        effect Choice.second() => resume 'fallback'
    print(result)
""",
        "owned\ntwo\nowned\n",
    )


def test_nested_managed_abort_returns_owned_inner_handle_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.second()

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.second() => abort 'inner'

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle route(operation):
        effect Choice.first() => resume 'outer'
        effect Choice.second() => resume 'fallback'
    print(result)
""",
        "inner\n",
    )


def test_partial_handler_propagates_boolean_operation_to_outer(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.decide()
    if selected:
        return perform Choice.pick() + 10
    else:
        return 20

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.pick() => resume 2

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.decide() => resume true
        effect Choice.pick() => resume 3
    print(result)
""",
        "12\n",
    )


def test_boolean_propagation_reinstalls_inner_handler_for_each_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.decide()
    if selected:
        return perform Choice.pick() + 10
    else:
        return 20

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.pick() => resume 2

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.decide():
            let first: int32 = resume true
            let second: int32 = resume false
            return first + second
        effect Choice.pick() => resume 3
    print(result)
""",
        "32\n",
    )


def test_inner_managed_abort_after_resume_returns_owned_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.second()

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.second():
            let completed: string = resume 'owned'
            abort completed

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle route(operation):
        effect Choice.first() => resume 'outer'
        effect Choice.second() => resume 'fallback'
    print(result)
""",
        "owned\n",
    )


def test_nested_managed_operation_bindings_keep_borrowed_argument_alive(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(prompt: string) -> string:
        ...
    fn second(prompt: string) -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    return perform Choice.first(label)

fn route(callback: Callable[string, string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback(label):
        effect Choice.second(prompt) => resume prompt

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle route(operation, label):
        effect Choice.first(prompt) => resume prompt
        effect Choice.second(prompt) => resume prompt
    print(result)
    print(label)
""",
        "owned\nowned\n",
    )


def test_nested_scalar_operation_bindings_forward_arguments(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(value: int32) -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose(base: int32) -> int32 & {Choice}:
    return perform Choice.first(base) + base

fn route(callback: Callable[int32, int32] & {Choice}, base: int32) -> int32 & {Choice}:
    return handle callback(base):
        effect Choice.second(value) => resume value + 1

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation, 5):
        effect Choice.first(value) => resume value + 1
        effect Choice.second(value) => resume value + 2
    print(result)
""",
        "11\n",
    )


def test_nested_scalar_operation_binding_survives_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(value: int32) -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose(base: int32) -> int32 & {Choice}:
    return perform Choice.first(base) + base

fn route(callback: Callable[int32, int32] & {Choice}, base: int32) -> int32 & {Choice}:
    return handle callback(base):
        effect Choice.second(value) => resume value + 1

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation, 5):
        effect Choice.first(value):
            let first: int32 = resume value
            let second: int32 = resume value + 1
            return first + second
        effect Choice.second(value) => resume value + 2
    print(result)
""",
        "21\n",
    )


def test_nested_handler_uses_layout_of_selected_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(value: int32) -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(base: int32) -> int32 & {Choice}:
    return perform Choice.first(base) + base

fn route(callback: Callable[int32, int32] & {Choice}, base: int32) -> int32 & {Choice}:
    return handle callback(base):
        effect Choice.second() => resume 3

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation, 5):
        effect Choice.first(value) => resume value + 1
        effect Choice.second() => resume 4
    print(result)
""",
        "11\n",
    )


def test_nested_managed_handler_uses_selected_operation_layout(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(prompt: string) -> string:
        ...
    fn second() -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    return perform Choice.first(label)

fn route(callback: Callable[string, string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback(label):
        effect Choice.second() => resume 'inner'

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle route(operation, 'owned'):
        effect Choice.first(prompt) => resume prompt
        effect Choice.second() => resume 'fallback'
    print(result)
""",
        "owned\n",
    )


def test_dynamic_cps_finally_releases_managed_capture_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        return `{label}:{picked}`
    finally:
        print(1)

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle operation(label):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(result)
    print(label)
""",
        "1\n1\n1\nowned:1\nowned\n",
    )


def test_partial_handler_propagates_integer_operation_with_managed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        return `{label}:{picked}`
    finally:
        print(1)

fn route(callback: Callable[string, string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback(label):
        effect Choice.other() => resume 3

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle route(operation, 'owned'):
        effect Choice.pick() => resume 2
        effect Choice.other() => resume 4
    print(result)
""",
        "1\nowned:2\n",
    )


def test_dynamic_handler_clause_perform_reaches_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.pick():
            let answer: int32 = perform Choice.pick()
            return resume answer

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_outer_multishot_reenters_dynamic_handler_clause(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.pick():
            let answer: int32 = perform Choice.pick()
            return resume answer

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "1\n2\n3\n",
    )


def test_handler_clause_performs_different_operation_to_outer(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let answer: int32 = perform Choice.second()
            return resume answer

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle route(operation):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""",
        "12\n",
    )


@pytest.mark.parametrize(
    ("clause", "outer", "result", "cleanups"),
    [
        ("effect Choice.first() => resume 1", "effect Choice.second() => resume 2", 3, 1),
        ("effect Choice.first():\n            let left: int32 = resume 1\n            let right: int32 = resume 2\n            return left + right", "effect Choice.second() => resume 2", 7, 3),
        ("effect Choice.first():\n            let left: int32 = resume 1\n            let right: int32 = resume 2\n            return left + right", "effect Choice.second():\n            let left: int32 = resume 2\n            let right: int32 = resume 3\n            return left + right", 32, 16),
    ],
)
def test_partial_handler_propagates_multistage_finally_to_outer(
    tmp_path: Path, clause: str, outer: str, result: int, cleanups: int
) -> None:
    # An outer resume that copies takes the request that `first` holds too, so its `finally` runs once more for each copy.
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        CLAUSE

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 99
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer).replace("CLAUSE", clause),
        "cleanup\n" * cleanups + f"{result}\n",
    )


def test_dynamic_managed_handler_can_reassign_resumed_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.pick():
            let first: string = resume 'one'
            first := `changed:{first}`
            let second: string = resume 'two'
            print(second)
            return first
    print(result)
""",
        "two\nchanged:one\n",
    )


def test_direct_handle_abort_in_resumed_condition_skips_outer_clause(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...
    fn again() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.decide()
    if selected:
        return perform Choice.again() + 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.decide():
            let branch: int32 = resume true
            print(99)
            return branch
        effect Choice.again() => abort 7
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize("helper_first", [True, False], ids=["declared-before", "declared-after"])
def test_handled_computation_lowers_regardless_of_declaration_order(tmp_path: Path, helper_first: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: a handled function may be declared after its handler.
    helper = """fn helper() -> int32 & {Choice}:
    return perform Choice.pick() + perform Choice.pick()

"""
    choose = """fn choose() -> int32 & {Choice}:
    return handle helper():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first * 10 + second

"""
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

"""
        + (helper + choose if helper_first else choose + helper)
        + """fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "264\n",
    )
