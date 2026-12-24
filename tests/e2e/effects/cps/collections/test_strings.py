"""Effectful string iteration retains scalar position across resumes."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_handler_loop_discards_managed_resume_results(tmp_path: Path) -> None:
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
            for n in 1..3:
                print(n)
                resume n
            return 'done'
    print(result)
""",
        "1\n2\ndone\n",
    )


def test_forwarded_managed_handler_loop_keeps_string_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return `{first}:{second}`

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.second():
            for n in 1..3:
                print(label)
                resume n
            return 'done'

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 10
    print(result)
""",
        "owned\nowned\ndone\n",
    )


def test_forwarded_clause_loop_keeps_mutable_local_after_resume(tmp_path: Path) -> None:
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
            let total: int32 = resume 0
            for n in 1..3:
                total := total + n
                print(label)
                resume n
            return total

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 3
    print(result)
""",
        "owned\nowned\n6\n",
    )


def test_forwarded_clause_loop_clones_mutated_local_per_outer_resume(tmp_path: Path) -> None:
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
        effect Choice.second():
            let total: int32 = resume 0
            for n in 1..3:
                total := total + n
                print(label)
                resume n
            return total

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
""",
        "owned\n" * 4 + "9\n",
    )


@pytest.mark.parametrize("arguments", ["1, 4, 2", "4, 0, -2"])
def test_forwarded_handler_loop_uses_range_step(tmp_path: Path, arguments: str) -> None:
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
            for n in range(ARGUMENTS):
                print(label)
                resume n
            return 99

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 10
    print(result)
""".replace("ARGUMENTS", arguments),
        "owned\nowned\n99\n",
    )


def test_forwarded_handler_loop_runs_finally_for_each_clone(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 1..3:
                print(label)
                resume n
            return 99

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 10
    print(result)
""",
        # The outer resume copies the request that `first` holds too, so its `finally` runs twice more.
        "owned\ncleanup\nowned\n" + "cleanup\n" * 6 + "99\n",
    )


def test_forwarded_handler_loop_aborts_after_completed_resumes(tmp_path: Path) -> None:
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
            for n in 1..3:
                print(label)
                resume n
            abort 77

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 10
    print(result)
""",
        "owned\nowned\n77\n",
    )


def test_forwarded_handler_loop_retains_borrowed_abort_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return `{first}:{second}`

fn route(callback: Callable[string] & {Choice}, ready: string) -> string & {Choice}:
    return handle callback():
        effect Choice.second():
            for n in 1..3:
                resume n
            abort ready

fn main() -> None:
    let ready: string = 'owned'
    let result: string = handle route(choose, ready):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 10
    print(result)
""",
        "owned\n",
    )


def test_forwarded_handler_loop_does_not_exhaust_native_stack(tmp_path: Path) -> None:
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
            for n in range(0, 10000):
                resume n
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "99\n",
    )


def test_partial_handler_string_loop_continues_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> char:
        ...
    fn second() -> int32:
        ...

fn choose() -> char & {Choice}:
    let first: char = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first

fn route(callback: Callable[char] & {Choice}, text: string) -> char & {Choice}:
    return handle callback():
        effect Choice.first():
            for scalar in text:
                print(scalar)
                resume scalar
            return c'z'

fn main() -> None:
    let result: char = handle route(choose, 'ab'):
        effect Choice.first() => resume c'q'
        effect Choice.second() => resume 0
    print(result)
""",
        "a\nb\nz\n",
    )


def test_handler_clause_continues_after_outer_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = perform Choice.second()
            print(label)
            return resume picked

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "owned\n12\n",
    )


def test_handler_clause_perform_retains_owned_string_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(prompt: string) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = perform Choice.second(`prefix {label}`)
            print(label)
            return resume picked

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second(prompt):
            print(prompt)
            return resume 2
    print(result)
""",
        "prefix owned\nowned\n12\n",
    )


def test_handler_clause_perform_clones_outer_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(prompt: string) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = perform Choice.second(`prefix {label}`)
            print(label)
            return resume picked

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second(prompt):
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "owned\nowned\n25\n",
    )


def test_handler_clause_continues_after_two_outer_performs(tmp_path: Path) -> None:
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
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let second: int32 = perform Choice.second()
            let third: int32 = perform Choice.third()
            print(label)
            return resume second + third

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
        effect Choice.third() => resume 2
    print(result)
""",
        "owned\n13\n",
    )


def test_handler_clause_releases_managed_result_from_outer_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: string = perform Choice.second()
            print(label)
            return resume int32(len(picked))

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\n15\n",
    )


def test_handler_clause_returns_outer_perform_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            print(label)
            return perform Choice.second()

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "outer\n2\n",
    )


def test_managed_handler_clause_returns_outer_perform_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            print(label)
            return perform Choice.second()

fn main() -> None:
    let label: string = 'outer'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 'fallback'
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\nowned\n",
    )


def test_handler_clause_continues_after_discarded_outer_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> None:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            perform Choice.second()
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume None
    print(result)
""",
        "outer\n11\n",
    )


def test_handler_clause_releases_discarded_outer_perform_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            perform Choice.second()
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\n11\n",
    )


@pytest.mark.parametrize(
    ("argument", "expected"),
    [("perform Choice.third()", "outer\n13\n"), ("add(perform Choice.third())", "outer\n14\n")],
)
def test_handler_clause_normalizes_nested_perform_argument(tmp_path: Path, argument: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn add(value: int32) -> int32:
    return value + 1

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = perform Choice.second(ARGUMENT)
            print(label)
            return resume picked

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second(value) => resume value + 1
        effect Choice.third() => resume 2
    print(result)
""".replace("ARGUMENT", argument),
        expected,
    )


@pytest.mark.parametrize(
    ("argument", "expected"),
    [("perform Choice.second()", "outer\n12\n"), ("prefix() + perform Choice.second()", "outer\nprefix\n15\n")],
)
def test_handler_clause_perform_in_resume_argument_uses_outer_handler(
    tmp_path: Path, argument: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn prefix() -> int32:
    print('prefix')
    return 3

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            print(label)
            return resume ARGUMENT

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""".replace("ARGUMENT", argument),
        expected,
    )


def test_handler_clause_perform_in_abort_argument_uses_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            print(label)
            abort perform Choice.second()

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 42
    print(result)
""",
        "outer\n42\n",
    )


def test_effectful_string_iteration_repeats_scalar_suffix_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(text: string) -> int32 & {Choice}:
    let total: int32 = 0
    for index, scalar in text:
        let picked: int32 = perform Choice.pick()
        print(scalar)
        total := total + picked + int32(index)
    return total

fn main() -> None:
    let text: string = 'AB'
    let result: int32 = handle choose(text):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(text)
""",
        "A\nB\nB\nA\nB\nB\n16\nAB\n",
    )


def test_effectful_string_loop_evaluates_temporary_source_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn source() -> string:
    print('source')
    return 'AB'

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for scalar in source():
        let picked: int32 = perform Choice.pick()
        total := total + picked
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "source\n12\n",
    )


def test_effectful_template_reads_nested_class_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {Choice}:
        return perform Choice.read()

class Holder:
    item: Secret

    fn new(item: Secret):
        self.item = item

fn main() -> None:
    let holder: Holder = Holder(Secret())
    let result: string = handle `{holder.item}`:
        effect Choice.read() => resume 'safe'
    print(result)
""",
        "safe\n",
    )


def test_pure_template_reads_nested_class_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Secret:
    fn to_string(self) -> string:
        return 'safe'

class Holder:
    item: Secret

    fn new(item: Secret):
        self.item = item

fn main() -> None:
    let holder: Holder = Holder(Secret())
    print(`{holder.item}`)
""",
        "safe\n",
    )
