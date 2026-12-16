"""Handler clause loops preserve their cursor through outer operations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("span", "action", "control", "expected"),
    [
        ("0..2", "return resume 2", "", "1\n1\n1\n1\n1\n7\n"),
        ("0..0", "return resume 2", "", "1\n1\n1\n7\n"),
        ("2147483647..=2147483647", "return resume 2", "", "1\n1\n1\n1\n7\n"),
        ("0..2", "abort 9", "", "1\n9\n"),
        ("0..2", "return resume 2", "                break\n", "1\n1\n1\n1\n7\n"),
        ("0..2", "return resume 2", "                continue\n", "1\n1\n1\n1\n1\n7\n"),
    ],
)
def test_sequential_handler_suspending_loops(tmp_path: Path, span: str, action: str, control: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: sequential loops share their continuation.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let base: int32 = 7
            for first in SPAN:
                let one = perform Choice.next()
CONTROL            for second in 0..3:
                let two = perform Choice.next()
            return resume base
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next():
            print(1)
            ACTION
    print(result)
""".replace("ACTION", action).replace("SPAN", span).replace("CONTROL", control),
        expected,
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [("return resume 2", "ITEM\n2\nITEM\n2\n99\nITEM\n2\nITEM\n2\n99\n8\n"), ("abort 9", "ITEM\n9\n")],
)
@pytest.mark.parametrize("capture", ["string", "list"])
@pytest.mark.parametrize("named", [False, True])
def test_sequential_handler_suspending_loops_retain_capture(
    tmp_path: Path, action: str, expected: str, capture: str, named: bool
) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded resumes retain handler locals.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next(text: CAPTURE_TYPE) -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label: CAPTURE_TYPE = CAPTURE_VALUE
            let total: int32 = 0
            SETUPfor first in FIRST_SPAN:
                let one = perform Choice.next(label)
                print(one)
                total := total + one
            print(99)
            let first_total = total
            for second in SECOND_SPAN:
                let two = perform Choice.next(label)
                print(two)
                total := total + two
            print(99)
            return resume first_total + (total - first_total)
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next(text):
            print(PRINT_VALUE)
            ACTION
    print(result)
""".replace("ACTION", action)
        .replace("CAPTURE_TYPE", "string" if capture == "string" else "list[int32]")
        .replace("CAPTURE_VALUE", "'value'" if capture == "string" else "[1]")
        .replace("PRINT_VALUE", "text" if capture == "string" else "1")
        .replace("SETUP", "let left = 0..2\n            let right = 0..2\n            " if named else "")
        .replace("FIRST_SPAN", "left" if named else "0..2")
        .replace("SECOND_SPAN", "right" if named else "0..2"),
        expected.replace("ITEM", "value" if capture == "string" else "1"),
    )


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        ("1..=3", "1\n2\n3\n1\n"),
        ("3..=1", "3\n2\n1\n1\n"),
    ],
)
def test_handler_named_inclusive_range_with_resume(tmp_path: Path, span: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn make() -> range[int32]:
    return SPAN
fn route(callback: Callable[int32] & {Choice}, values: range[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                print(value)
                resume 1
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, make()):
        effect Choice.first() => resume 0
    print(result)
""".replace("SPAN", span),
        expected,
    )


@pytest.mark.parametrize("suspend", [False, True])
def test_handler_int64_range_after_suspending_guard(tmp_path: Path, suspend: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            for index in int64(2147483647)..=int64(2147483648):
                SUSPENDprint(index)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""".replace("int64(2147483648)", "(int64(2147483647) + int64(1))").replace(
            "SUSPEND", "let value = perform Choice.next()\n                " if suspend else ""
        ),
        "1\n2147483647\n2147483648\n1\n",
    )


@pytest.mark.parametrize(
    ("span", "expected"),
    [("int8(126)..=int8(127)", "126\n127\n1\n"), ("byte(126)..=byte(129)", "126\n127\n128\n129\n1\n")],
)
@pytest.mark.parametrize("named", [False, True])
def test_handler_narrow_range_across_suspension(tmp_path: Path, span: str, expected: str, named: bool) -> None:
    definition = f"let values = {span}\n            " if named else ""
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            DEFINITIONfor index in SPAN:
                let value = perform Choice.next()
                print(index)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""".replace("DEFINITION", definition).replace("SPAN", "values" if named else span),
        expected,
    )


@pytest.mark.parametrize("span", ["0..50000", "range(0, 50000)"])
def test_handler_named_range_resume_is_stack_bounded(tmp_path: Path, span: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let values = SPAN
            for value in values:
                resume 1
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("SPAN", span),
        "1\n",
    )


@pytest.mark.parametrize(("active", "count", "expected"), [("false", 50000, "1\n"), ("true", 50000, "1\n")])
def test_handler_resume_loop_with_effectful_call(tmp_path: Path, active: str, count: int, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn next_value(active: bool) -> int32 & {Choice}:
    if active:
        return perform Choice.next()
    return 2
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 0..COUNT:
                resume 1
                let next = next_value(ACTIVE)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""".replace("COUNT", str(count)).replace("ACTIVE", active),
        expected,
    )


def test_handler_range_resume_stops_on_step_overflow(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let values = range(2147483646, 2147483647, 2)
            for value in values:
                print(value)
                resume 1
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "2147483646\n1\n",
    )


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


@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                count := count + 1",
        "count := count + 1\n                resume count",
    ],
)
def test_long_synchronous_clause_loop_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous resumes do not grow native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + 1

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                LOOP_BODY
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "9\n",
    )


@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                note(count)\n                count := count + 1",
        "note(count)\n                resume count\n                count := count + 1",
    ],
)
def test_long_synchronous_clause_loop_with_pure_call_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a pure call keeps the loop iterative.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn note(value: int32) -> None:
    return

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + 1

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                LOOP_BODY
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "9\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second():\n            print('outer')\n            return resume 0", "outer\nouter\n9\n"),
        ("effect Choice.second() => abort 33", "33\n"),
        (
            "effect Choice.second():\n            print('outer')\n"
            "            let first: int32 = resume 0\n"
            "            let second: int32 = resume 0\n"
            "            return first + second",
            "outer\nouter\nouter\n36\n",
        ),
    ],
)
@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                count := count + 1",
        "count := count + 1\n                resume count",
    ],
)
def test_iterative_clause_loop_preserves_suspending_resumes(
    tmp_path: Path, outer: str, expected: str, body: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: the iterative fast path forwards real suspensions once.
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
            loop count < 2:
                LOOP_BODY
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER
    print(result)
""".replace("OUTER", outer).replace("LOOP_BODY", body),
        expected,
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


def test_long_clause_loop_resumes_in_both_conditional_arms(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested synchronous resumes remain stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                if count < 25000:
                    resume 1
                else:
                    resume 2
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


def test_long_clause_loop_with_two_resumes_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: multiple synchronous resumes remain stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                resume count
                resume count
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


def test_iterative_clause_loop_preserves_borrowed_managed_result(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a borrowed managed branch result survives the loop.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    label: string = ''

    fn new(label: string):
        self.label := label

class Child(Base):
    fn new(label: string):
        super(label)

fn choose(ready: Child) -> Child & {Choice}:
    perform Choice.pick()
    return ready

fn main() -> None:
    let ready: Child = Child('owned')
    let result: Child = handle choose(ready):
        effect Choice.pick():
            for n in 1..5:
                resume n
            return ready
    print(result.label)
""",
        "owned\n",
    )


def test_iterative_clause_loop_forwards_each_of_two_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each resume forwards its own suspension exactly once.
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
            loop count < 2:
                resume count
                resume count
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            print('outer')
            return resume 0
    print(result)
""",
        "outer\nouter\nouter\nouter\n9\n",
    )


def test_iterative_clause_loop_preserves_owned_locals(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: iterative resumes retain clause-owned values.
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
            let count: int32 = 0
            loop count < 100:
                resume count
                count := count + 1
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
    "bounds", ["0..50000", "0..=49999", "2147483647..=2147483647", "(0 - 2147483647 - 1)..=(0 - 2147483647 - 1)"]
)
def test_long_synchronous_clause_for_does_not_overflow_stack(tmp_path: Path, bounds: str) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous for-loop resumes are iterative.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for count in BOUNDS:
                resume count
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("BOUNDS", bounds),
        "9\n",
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
                resume len(value)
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


def test_long_clause_managed_list_reuses_template_storage(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: iterative template storage stays stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn observe(text: string) -> None:
    return None

fn route(callback: Callable[int32] & {Choice}, values: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                observe(`item:{value}`)
                resume 0
            return 9

fn main() -> None:
    let values: list[string] = []
    for index in 0..50000:
        values.append('x')
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


def test_long_synchronous_clause_managed_list_is_stack_bounded(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: managed loop elements do not grow the stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, values: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                resume len(value)
            return 9

fn main() -> None:
    let values: list[string] = []
    for index in 0..50000:
        values.append('x')
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


@pytest.mark.parametrize("body", ["resume value", "resume value\n                resume value"])
def test_long_synchronous_clause_list_loop_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: list-loop resumes do not grow the native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, values: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                LOOP_BODY
            return 9

fn main() -> None:
    let values: list[int32] = []
    for index in 0..50000:
        values.append(index)
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "9\n",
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


def test_long_synchronous_clause_string_loop_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: string-loop resumes do not grow native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> char:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.first()
    return 1

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in text:
                resume value
            return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume c'a'
    print(result)
""",
        "9\n",
        input_data="x" * 30000 + "\n",
    )


def test_long_synchronous_clause_iterator_loop_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: iterator-loop resumes do not grow native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let value: int32 = perform Choice.first()
    return Ok(value)

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in cursor:
                resume value
            return Ok(9)

fn main() -> None:
    let values: list[int32] = []
    for index in 0..50000:
        values.append(index)
    let cursor: Iterator[int32] = iter(values)
    let result: Result[int32, PipelineError] = handle route(choose, cursor):
        effect Choice.first() => resume 0
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "9\n",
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


@pytest.mark.parametrize(
    "outer",
    [
        "print(value)\n            return resume value",
        "print(value)\n            let first: Result[int32, PipelineError] = resume value\n"
        "            let second: Result[int32, PipelineError] = resume value\n"
        "            return second",
    ],
)
def test_iterative_clause_iterator_preserves_suspension(tmp_path: Path, outer: str) -> None:
    # docs/examples/04-expert/20-effects.sl: iterator-loop resumes forward outer operations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second(first)
    return Ok(second)

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in cursor:
                resume value
            return Ok(9)

fn main() -> None:
    let cursor: Iterator[int32] = iter([1, 2])
    let result: Result[int32, PipelineError] = handle route(choose, cursor):
        effect Choice.first() => resume 0
        effect Choice.second(value):
            OUTER
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("OUTER", outer),
        "1\n2\n9\n",
    )


def test_iterative_clause_string_preserves_unicode_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: string-loop resumes preserve scalar order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> char:
        ...
    fn second(value: char) -> char:
        ...

fn choose() -> int32 & {Choice}:
    let first: char = perform Choice.first()
    perform Choice.second(first)
    return 1

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for index, value in text:
                print(index)
                resume value
            return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume c'a'
        effect Choice.second(value):
            print(value)
            return resume value
    print(result)
""",
        "0\na\n1\né\n2\n\0\n3\n中\n4\n🙂\n9\n",
        input_data="aé\0中🙂\n",
    )
    ir_text = (tmp_path / "build/program.ll").read_text()
    assert "call i64 @sigil_string_next_scalar" in ir_text
    assert "sigil_string_scalar_at" not in ir_text


def test_iterative_clause_set_preserves_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: set-loop fast path forwards resumed operations.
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

fn route(callback: Callable[int32] & {Choice}, values: set[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                resume value
            return 9

fn main() -> None:
    let values: set[int32] = {7}
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second(value):
            print(value)
            return resume value
    print(result)
""",
        "7\n9\n",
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
def test_long_clause_for_with_assignments_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: pure assignments surround iterative resumes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let total: int32 = 0
            for count in 0..50000:
                LOOP_BODY
            return total

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "50000\n",
    )


def test_long_clause_for_with_two_resumes_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: multiple range resumes remain stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for count in 0..50000:
                resume count
                resume count
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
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


@pytest.mark.parametrize("loop", ["loop", "for index in 0..1"])
def test_clause_loop_wraps_optional_resume_value(tmp_path: Path, loop: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.pick()
    return 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            LOOP:
                resume label
                break
            return 9
    print(result)
""".replace("LOOP", loop),
        "9\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("loop", ["loop", "for index in 0..1"])
@pytest.mark.parametrize(
    ("return_type", "expression"),
    [("string", "`value:{label}`"), ("Option[string]", "label"), ("Result[int32, string]", "Err(label)")],
)
def test_clause_loop_releases_discarded_pure_result(
    tmp_path: Path, loop: str, return_type: str, expression: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn decorate(label: string) -> RETURN_TYPE:
    return EXPRESSION

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            LOOP:
                decorate(label)
                resume 1
                break
            return 9
    print(result)
""".replace("LOOP", loop)
        .replace("RETURN_TYPE", return_type)
        .replace("EXPRESSION", expression),
        "9\n",
        input_data="owned\n",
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


def test_clause_loop_continues_after_outer_perform(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 1..3:
                print(n)
                let shift: int32 = perform Choice.third()
                resume n + shift
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 10
    print(result)
""",
        "1\n2\n99\n",
    )


def test_clause_loop_releases_managed_outer_perform_per_iteration(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> string:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 1..3:
                let shift: string = perform Choice.third()
                print(shift)
                resume n + len(shift)
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 'owned'
    print(result)
""",
        "owned\nowned\n99\n",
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
def test_long_clause_loop_with_effectful_condition_is_stack_bounded(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: handled predicates do not grow the stack per iteration.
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


@pytest.mark.parametrize("limit", [2, 50000])
def test_long_clause_loop_with_nonsuspending_effectful_predicate(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: immediate predicates do not grow the loop stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn keep(count: int32) -> bool & {Choice}:
    return count < LIMIT

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop keep(count):
                resume count
                count := count + 1
            return count

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("LIMIT", str(limit)),
        f"{limit}\n",
    )


@pytest.mark.parametrize("limit", [2, 50000])
def test_long_clause_loop_with_suspending_effectful_predicate(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: effectful predicate calls forward without growing the stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn test() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn keep() -> bool & {Choice}:
    return perform Choice.test()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop keep():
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


@pytest.mark.parametrize(
    ("condition", "step", "expected"),
    [
        ("count < 2", "count := count + 1\n                continue", "outer\n0\nouter\n1\n99\n"),
        ("", "break", "outer\n0\n99\n"),
    ],
)
def test_clause_loop_control_after_forwarded_resume(tmp_path: Path, condition: str, step: str, expected: str) -> None:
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
            loop CONDITION:
                print(label)
                print(count)
                resume count + 1
                STEP
            return 99

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("CONDITION", condition).replace("STEP", step),
        expected,
    )


def test_direct_handler_loop_breaks_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            loop:
                resume 1
                break
            return 99
    print(result)
""",
        "99\n",
    )


def test_direct_managed_handler_loop_breaks_after_resume(tmp_path: Path) -> None:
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
            loop:
                resume 1
                break
            return 'done'
    print(result)
""",
        "done\n",
    )


def test_clause_loop_conditional_break_after_forwarded_resume(tmp_path: Path) -> None:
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
            let count: int32 = 0
            loop count < 3:
                print(count)
                resume count + 1
                if count == 1:
                    break
                count := count + 1
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "0\n1\n99\n",
    )


@pytest.mark.parametrize(
    ("bounds", "exit_statement"),
    [
        ("0..1", "break"),
        ("2147483647..=2147483647", "if count == 0:\n                    print(count)\n                    break"),
    ],
)
def test_clause_range_break_preserves_shadowed_outer_binding(tmp_path: Path, bounds: str, exit_statement: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop exits restore lexical bindings.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 42
            for count in BOUNDS:
                resume count
                EXIT
            return count

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("BOUNDS", bounds).replace("EXIT", exit_statement),
        "42\n",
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
def test_clause_range_break_preserves_shadowed_managed_local(
    tmp_path: Path, second_handler: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: shadowed managed values survive a resume.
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
            let count: string = `owned:{text}`
            for count in 0..1:
                resume count
                break
            let after: int32 = perform Choice.third()
            print(count)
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
            return len(index)

fn main() -> None:
    let result: int32 = handle route(choose, [1, 2], 'abc'):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "3\n",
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


def test_clause_break_restores_shared_binding_through_second_perform(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: restored shared bindings survive another suspension.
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let n: int32 = 42
    let result: int32 = handle callback():
        effect Choice.first():
            for n in 0..3:
                resume n
                break
            let delta: int32 = perform Choice.third()
            n := n + delta
            return n
    print(n)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 1
    print(result)
""",
        "43\n43\n",
    )


def test_clause_break_restores_shadowed_shared_binding(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: shared bindings stay shared after break.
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
    let n: int32 = 42
    let result: int32 = handle callback():
        effect Choice.first():
            for n in 0..3:
                resume n
                break
            n := n + 1
            return n
    print(n)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "43\n43\n",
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


@pytest.mark.parametrize("loop", ["loop count < 50000", "for index in 0..50000"])
@pytest.mark.parametrize(("extra", "expected"), [("", "9\n"), ("print('done')\n                    ", "done\n9\n")])
def test_long_synchronous_clause_loop_with_conditional_break(
    tmp_path: Path, loop: str, extra: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous exits stay stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            LOOP:
                resume count
                if count == 49999:
                    EXTRAbreak
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("LOOP", loop).replace("EXTRA", extra),
        expected,
    )


@pytest.mark.parametrize("loop", ["loop", "for n in 2147483647..=2147483647"])
def test_clause_loop_exit_preserves_owned_local_across_later_perform(tmp_path: Path, loop: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop exit captures remain owned.
    body = "if true:\n                    break" if loop == "loop" else "if n == 0:\n                    break"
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
            LOOP:
                resume 0
                BODY
            let after: int32 = perform Choice.third()
            print(saved)
            return after

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 9
    print(result)
""".replace("LOOP", loop).replace("BODY", body),
        "owned:value\n9\n",
        input_data="value\n",
    )


def test_clause_loop_conditional_continue_skips_remaining_body(tmp_path: Path) -> None:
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
            let count: int32 = 0
            loop count < 2:
                resume count + 1
                count := count + 1
                if count == 1:
                    print('continue')
                    continue
                print('last')
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "continue\nlast\n99\n",
    )


def test_clause_range_loop_breaks_after_forwarded_resume(tmp_path: Path) -> None:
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
            for n in 0..3:
                print(n)
                resume n
                break
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "0\n99\n",
    )


def test_clause_range_loop_conditional_continue_skips_suffix(tmp_path: Path) -> None:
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
            for n in 0..3:
                resume n
                if n == 1:
                    continue
                print(n)
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "0\n2\n99\n",
    )


def test_clause_loop_return_after_forwarded_resume_exits_handler(tmp_path: Path) -> None:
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
            let count: int32 = 0
            loop count < 3:
                resume count + 1
                if count == 1:
                    return 77
                count := count + 1
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "77\n",
    )


def test_clause_loop_assignment_waits_for_outer_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.third()

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 3:
                resume count + 1
                count := pick()
                print(count)
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 3
    print(result)
""",
        "3\n99\n",
    )
