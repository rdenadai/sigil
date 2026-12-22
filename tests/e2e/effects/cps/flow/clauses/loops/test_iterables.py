"""Handler clauses preserve iterable state and bindings across suspension."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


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
@pytest.mark.parametrize("iterable", ["0..LIMIT", "range(0, LIMIT, 1)"])
def test_clause_conditional_resume_inside_for(
    tmp_path: Path, limit: int, iterable: str, outer: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: conditional for-loop resumes remain stack bounded.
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
            for count in ITERABLE:
                if count == 0:
                    resume count
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER
    print(result)
""".replace("ITERABLE", iterable)
        .replace("LIMIT", str(limit))
        .replace("OUTER", outer),
        expected,
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "2\n2\n4\n"), ("false", "3\n3\n6\n")])
def test_forwarded_for_resume_preserves_pure_conditional_tail(tmp_path: Path, condition: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned tails share code without sharing local state.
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
            for value in 0..1:
                if value == 0:
                    resume value
                if CONDITION:
                    count := count + 2
                else:
                    count := count + 3
                print(count)
            return count

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""".replace("CONDITION", condition),
        expected,
    )


def test_conditional_for_resume_restores_shadowed_shared_binding(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: conditional for loops restore outer shared names.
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
    let count: int32 = 42
    let result: int32 = handle callback():
        effect Choice.first():
            for count in 0..2:
                if count == 0:
                    resume count
            return count
    print(count)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""",
        "42\n42\n",
    )


def test_conditional_for_resume_preserves_managed_iterator_value(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded clause loops retain managed iterator values.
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

fn route(callback: Callable[int32] & {Choice}, values: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                if value == 'owned':
                    resume 1
                print(value)
            return 9

fn main() -> None:
    let text: string = input()
    let values: list[string] = [text]
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(text)
""",
        "owned\nowned\n18\nowned\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("bounds", "outer", "expected"),
    [
        ("0..0", "effect Choice.second(value) => resume value", "9\n"),
        (
            "0..2",
            "effect Choice.second(value):\n            print(value)\n            return resume value",
            "0\n1\n9\n",
        ),
        (
            "2..0",
            "effect Choice.second(value):\n            print(value)\n            return resume value",
            "2\n1\n9\n",
        ),
        (
            "0..=1",
            "effect Choice.second(value):\n            print(value)\n            return resume value",
            "0\n1\n9\n",
        ),
        (
            "2147483647..=2147483647",
            "effect Choice.second(value):\n            print(value)\n            return resume value",
            "2147483647\n9\n",
        ),
        (
            "0..2",
            "effect Choice.second(value):\n            print(value)\n"
            "            let first: int32 = resume value\n"
            "            let second: int32 = resume value\n"
            "            return first + second",
            "0\n1\n1\n36\n",
        ),
        ("0..2", "effect Choice.second(value) => abort 33", "33\n"),
    ],
)
def test_iterative_clause_for_preserves_suspension(tmp_path: Path, bounds: str, outer: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: range loop fast path forwards each resume.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return perform Choice.second(first)

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for count in BOUNDS:
                resume count
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER
    print(result)
""".replace("BOUNDS", bounds).replace("OUTER", outer),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("effect Choice.second() => resume 0", "9\n"),
        (
            """effect Choice.second():
            let first: int32 = resume 0
            let second: int32 = resume 0
            return first + second""",
            "36\n",
        ),
        ("effect Choice.second() => abort 33", "33\n"),
    ],
)
def test_managed_clause_list_preserves_forwarded_resumes(tmp_path: Path, handler: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: managed elements transfer on suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    return value + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}, values: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                resume int32(len(value))
            return 9

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, [label, label]):
        effect Choice.first() => resume 0
        HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="x\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second(value):\n            print(value)\n            return resume value", "1\n2\n9\n"),
        (
            "effect Choice.second(value):\n            print(value)\n"
            "            let first: int32 = resume value\n"
            "            let second: int32 = resume value\n"
            "            return first + second",
            "1\n2\n2\n36\n",
        ),
        ("effect Choice.second(value) => abort 33", "33\n"),
    ],
)
@pytest.mark.parametrize(("collection_type", "literal"), [("list[int32]", "[1, 2]"), ("array[int32, 2]", "![1, 2]")])
def test_iterative_clause_list_preserves_suspension(
    tmp_path: Path, outer: str, expected: str, collection_type: str, literal: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: list-loop resumes still forward outer operations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return perform Choice.second(first)

fn route(callback: Callable[int32] & {Choice}, values: COLLECTION) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                resume value
            return 9

fn main() -> None:
    let values: COLLECTION = LITERAL
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        OUTER
    print(result)
""".replace("OUTER", outer)
        .replace("COLLECTION", collection_type)
        .replace("LITERAL", literal),
        expected,
    )


@pytest.mark.parametrize("stage", ["", "perform Choice.second()"])
def test_clause_iterator_error_releases_owned_locals(tmp_path: Path, stage: str) -> None:
    # docs/examples/04-expert/20-effects.sl: iterator errors release clause-owned values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let value: int32 = perform Choice.first()
    return Ok(value)

fn make(text: string) -> string:
    return `saved:{text}`

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32], text: string) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: string = make(text)
            STAGE
            for value in cursor:
                resume value
            print(saved)
            return Ok(9)

fn main() -> None:
    let text: string = input()
    let values: list[int32] = [1, 2]
    let cursor: Iterator[int32] = iter(values)
    values.append(3)
    let result: Result[int32, PipelineError] = handle route(choose, cursor, text):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    match result:
        Ok(value) => print(value)
        _ => print('invalidated')
""".replace("            STAGE\n", f"            {stage}\n" if stage else ""),
        "invalidated\n",
        input_data="owned\n",
    )


def test_iterative_clause_for_preserves_owned_local(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: range loop keeps owned locals until its suffix.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 1

fn make(text: string) -> string:
    return `owned:{text}`

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: string = make(text)
            for count in 0..100:
                resume count
            print(saved)
            return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
    print(result)
""",
        "owned:value\n9\n",
        input_data="value\n",
    )


@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                total := total + 1",
        "total := total + 1\n                resume count",
    ],
)
def test_iterative_clause_for_preserves_assignments_across_suspension(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarding does not replay loop assignments.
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
            let total: int32 = 0
            for count in 0..2:
                LOOP_BODY
            return total

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "2\n",
    )


def test_iterative_clause_for_forwards_two_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each range-loop resume forwards once.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return perform Choice.second(first)

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for count in 0..2:
                resume count
                resume count
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second(value):
            print(value)
            return resume value
    print(result)
""",
        "0\n0\n1\n1\n9\n",
    )


@pytest.mark.parametrize(
    ("second_handler", "expected"),
    [
        ("effect Choice.second() => resume 0", "owned:value\n9\n"),
        (
            """effect Choice.second():
            let first: int32 = resume 0
            let second: int32 = resume 0
            return first + second""",
            "owned:value\nowned:value\n18\n",
        ),
    ],
)
def test_clause_for_break_preserves_owned_local_across_suspension(
    tmp_path: Path, second_handler: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: break preserves live clause values.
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
            for n in 0..1:
                resume n
                break
            let after: int32 = perform Choice.third()
            print(saved)
            return after

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        SECOND_HANDLER
        effect Choice.third() => resume 9
    print(result)
""".replace("SECOND_HANDLER", second_handler),
        expected,
        input_data="value\n",
    )


def test_indexed_loop_continue_restores_shadowed_index(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: both indexed loop bindings are lexical.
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

fn route(callback: Callable[int32] & {Choice}, values: list[int32], index: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for index, n in values:
                resume n
                continue
            return int32(len(index))

fn main() -> None:
    let result: int32 = handle route(choose, [1, 2], 'abc'):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "3\n",
    )


def test_clause_collection_iterator_shadow_preserves_both_owned_values(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: both shadowed values retain ownership.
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

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let item: string = `outer:{text}`
            let values: list[string] = [text]
            for item in values:
                resume 0
                print(item)
                break
            let after: int32 = perform Choice.third()
            print(item)
            return after

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 9
    print(result)
""",
        "value\nouter:value\n9\n",
        input_data="value\n",
    )
