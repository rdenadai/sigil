"""Handler clause loop conditions and branches can suspend and resume."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(("limit", "expected"), [(0, "9\n"), (1, "owned\n9\n")])
def test_clause_condition_loop_releases_owned_preloop_local(tmp_path: Path, limit: int, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop exits release clause-owned locals.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn tick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    return first + perform Choice.tick()

fn make() -> string:
    return 'owned'

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.pick():
            let text: string = make()
            let count: int32 = 0
            loop count < LIMIT:
                print(text)
                resume count
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.tick() => resume 0
        effect Choice.pick() => resume 0
    print(result)
""".replace("LIMIT", str(limit)),
        expected,
    )


@pytest.mark.parametrize("limit", [2, 50000])
def test_clause_conditional_resume_inside_unconditional_loop(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: unconditional clause loops remain stack bounded.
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
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop:
                if count == 0:
                    resume count
                count := count + 1
                if count == LIMIT:
                    break
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("LIMIT", str(limit)),
        "9\n",
    )


@pytest.mark.parametrize("limit", [2, 50000])
@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 1", "9\n"),
        (
            "effect Choice.second():\n"
            "            let first: int32 = resume 1\n"
            "            let second: int32 = resume 2\n"
            "            return first + second",
            "18\n",
        ),
        ("effect Choice.second() => abort 8", "8\n"),
    ],
)
def test_clause_conditional_resume_inside_loop(tmp_path: Path, limit: int, outer: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: conditional resumes work inside clause loops.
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
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < LIMIT:
                if count == 0:
                    resume count
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER
    print(result)
""".replace("LIMIT", str(limit)).replace("OUTER", outer),
        expected,
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 1", "2\n2\n"),
        (
            "effect Choice.second():\n"
            "            let first: int32 = resume 1\n"
            "            let second: int32 = resume 2\n"
            "            return first + second",
            "2\n2\n4\n",
        ),
        ("effect Choice.second() => abort 8", "8\n"),
    ],
)
def test_conditional_clause_resume_updates_shared_binding(tmp_path: Path, outer: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: shared clause bindings remain visible after suspension.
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
    let count: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            loop count < 2:
                if count == 0:
                    resume count
                count := count + 1
            return count
    print(count)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER
    print(result)
""".replace("OUTER", outer),
        expected,
    )


def test_sequential_conditional_resumes_forward_each_operation(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded resumes preserve following conditionals.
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
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 1:
                if count == 0:
                    resume 1
                if count == 0:
                    resume 2
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            print('forwarded')
            return resume 1
    print(result)
""",
        "forwarded\nforwarded\n9\n",
    )


def test_conditional_clause_resume_retains_managed_capture(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned conditional loops retain captured strings.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    perform Choice.first()
    perform Choice.second()
    return 'unused'

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 2:
                if count == 0:
                    resume count
                count := count + 1
            return label

fn main() -> None:
    let label: string = input()
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(result)
    print(label)
""",
        "owned\nowned\n",
        input_data="owned\n",
    )


def test_conditional_clause_resumes_preserve_loop_control(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: conditional resumes preserve break and continue.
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
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 5:
                count := count + 1
                if count == 1:
                    resume count
                    continue
                if count == 2:
                    resume count
                    break
                print('unexpected')
            print(count)
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""",
        "2\n9\n",
    )


def test_clause_condition_loop_continues_after_outer_resume(tmp_path: Path) -> None:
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
            loop count < 2:
                print(label)
                print(count)
                resume count + 1
                count := count + 1
            return 99

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "outer\n0\nouter\n1\n99\n",
    )


def test_clause_condition_loop_clones_local_per_outer_resume(tmp_path: Path) -> None:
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
            let count: int32 = 0
            loop count < 2:
                print(label)
                print(count)
                resume count
                count := count + 1
            return 99

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 0
    print(result)
""",
        "outer\n0\nouter\n1\nouter\n0\nouter\n1\n198\n",
    )


@pytest.mark.parametrize("limit", [2, 50000])
def test_effectful_condition_loop_allows_nested_conditional_resume(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: nested resumes preserve forwarded loop predicates.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn test() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop perform Choice.test():
                if count == 0:
                    resume count
                count := count + 1
            return count

fn main() -> None:
    let polls: int32 = 0
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.test():
            polls := polls + 1
            return resume polls <= LIMIT
    print(result)
    print(polls)
""".replace("LIMIT", str(limit)),
        f"{limit}\n{limit + 1}\n",
    )


def test_effectful_condition_loop_clones_nested_resume_and_managed_capture(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: predicate clones retain clause locals and managed captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn test() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop perform Choice.test():
                if count == 0:
                    resume count
                print(label)
                count := count + 1
            return count

fn main() -> None:
    let label: string = input()
    let polls: int32 = 0
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.test():
            polls := polls + 1
            if polls == 1:
                let first: int32 = resume true
                let second: int32 = resume false
                return first + second
            return resume false
    print(result)
    print(polls)
    print(label)
""",
        "owned\n1\n2\nowned\n",
        input_data="owned\n",
    )


def test_clause_loop_condition_performs_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop perform Choice.third():
                print(label)
                print(count)
                resume count + 1
                count := count + 1
            return 99

fn main() -> None:
    let label: string = 'outer'
    let polls: int32 = 0
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third():
            polls := polls + 1
            return resume polls < 3
    print(result)
    print(polls)
""",
        "outer\n0\nouter\n1\n99\n3\n",
    )


def test_managed_clause_loop_condition_performs_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.first()
    return `tag:{picked}`

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop perform Choice.second():
                print(label)
                resume count
                count := count + 1
            return 'done'

fn main() -> None:
    let label: string = 'outer'
    let polls: int32 = 0
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second():
            polls := polls + 1
            return resume polls < 3
    print(result)
    print(polls)
""",
        "outer\nouter\ndone\n3\n",
    )


def test_clause_loop_condition_preserves_prefix_before_outer_perform(tmp_path: Path) -> None:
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
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < perform Choice.third():
                print(label)
                print(count)
                resume count + 1
                count := count + 1
            return 99

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third():
            print('check')
            return resume 2
    print(result)
""",
        "check\nouter\n0\ncheck\nouter\n1\ncheck\n99\n",
    )


def test_clause_conditional_after_discarded_value_call(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: discarded values release before control flow.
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

fn text() -> string:
    return 'owned'

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 2:
                resume count + 1
                count := count + 1
                text()
                if count == 1:
                    continue
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "9\n",
    )
