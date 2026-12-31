"""Check cleanup when a suspended computation is resumed more than once."""

from pathlib import Path
import signal

import pytest

from tests.e2e.native_harness import run_program, run_with_asan
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("            loop true:\n                return resume 7\n            return 0", "closed\nclosed\n7\n"),
        (
            "            try:\n                return resume 7\n            finally:\n                print('clause')",
            "closed\nclause\nclosed\n7\n",
        ),
    ],
)
def test_native_resume_inside_loop_or_finally_keeps_the_original_frame(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clause: str, expected: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        f"""effect Pick:
    fn value() -> int32:
        ...

fn choose() -> int32 & {{Pick}}:
    try:
        return perform Pick.value()
    finally:
        print('closed')

fn main() -> None:
    let found = handle choose():
        effect Pick.value():
{clause}
    print(found)
""",
        expected,
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("prefix", "expected"),
    [
        ("    loop total < 3:\n        total += 1\n        label := `{label} {total}`", "item 1 2 3\n15\n"),
        (
            "    for step in 1..4:\n        if step == 2:\n            continue\n"
            "        total += 1\n        label := `{label} {step}`",
            "item 1 3\n13\n",
        ),
    ],
)
def test_multishot_snapshots_locals_updated_by_a_prefix_loop(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str, expected: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        f"""effect Pick:
    fn value(message: string) -> int32:
        ...

fn choose() -> int32 & {{Pick}}:
    let total = 0
    let label = 'item'
{prefix}
    let choice = perform Pick.value(label)
    return total + choice

fn main() -> None:
    let found = handle choose():
        effect Pick.value(message):
            print(message)
            let first = resume 4
            let second = resume 5
            return first + second
    print(found)
""",
        expected,
    )


@pytest.mark.e2e
def test_multi_shot_resume_cleans_each_completed_or_discarded_branch(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choice:
    fn pick() -> int32:
        ...

let cleaned = 0

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        cleaned += 1

fn tail_path(only_one: bool) -> int32:
    return handle choose():
        effect Choice.pick():
            if only_one:
                return resume 4
            let _ = resume 3
            return resume 4

fn main() -> None:
    let combined: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(combined)
    print(cleaned)

    print(tail_path(true))
    print(cleaned)
    print(tail_path(false))
    print(cleaned)
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "23\n3\n14\n4\n14\n7\n", "")


@pytest.mark.e2e
def test_resumption_copies_scalar_arguments_and_locals(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choice:
    fn pick(seed: int32) -> int32:
        ...

let cleaned = 0

fn choose(base: int32) -> int32 & {Choice}:
    try:
        let doubled = base * 2
        let request = doubled + 1
        let answer = perform Choice.pick(request)
        doubled += answer
        return doubled
    finally:
        cleaned += 1

fn main() -> None:
    let total = handle choose(3):
        effect Choice.pick(seed):
            let first = resume seed
            let second = resume seed + 1
            return first + second
    print(total)
    print(cleaned)
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "27\n3\n", "")


@pytest.mark.e2e
def test_nested_abort_releases_a_managed_operation_payload(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Pick:
    fn items(source: list[int32]) -> list[int32]:
        ...

fn choose(values: list[int32]) -> list[int32] & {Pick}:
    return perform Pick.items(values)

fn main():
    let result: list[int32] = handle choose([1, 2]):
        effect Pick.items(values):
            let first: list[int32] = resume values
            if len(first) == 2:
                abort [3]
            return resume values
    print(result)
""",
        "[3]\n",
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("first_action", "expected"),
    [
        ("return resume `{prompt}!`", "first\nsaved 3!\n19\n"),
        ("abort 123", "first\n123\n"),
    ],
)
def test_single_shot_prefix_runs_once_before_later_resumptions(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first_action: str, expected: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn first(prompt: string) -> string:
        ...
    fn second(text: string) -> int32:
        ...

fn choose(seed: int32) -> int32 & {{Choice}}:
    let initial = `saved {{seed}}`
    let response = perform Choice.first(initial)
    let value = perform Choice.second(response)
    return value + int32(response.len())

fn main():
    let result = handle choose(3):
        effect Choice.first(prompt):
            print('first')
            {first_action}
        effect Choice.second(text):
            print(text)
            let left = resume 1
            let right = resume 2
            return left + right
    print(result)
""",
        expected,
    )


@pytest.mark.e2e
def test_multishot_resumes_a_standalone_none_operation(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Log:
    fn queued(value: int32) -> None:
        ...

fn choose(value: int32) -> int32 & {Log}:
    let saved = value + 1
    try:
        perform Log.queued(saved)
        print('continuation')
        return saved
    finally:
        print('cleanup')

fn main():
    let result = handle choose(3):
        effect Log.queued(value):
            print(value)
            let left = resume print('first operand')
            let right = resume None
            return left + right
    print(result)
""",
        "4\nfirst operand\ncontinuation\ncleanup\ncontinuation\ncleanup\ncleanup\n8\n",
    )


@pytest.mark.e2e
def test_later_multishot_does_not_replay_a_standalone_none_prefix(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Signal:
    fn prepare() -> None:
        ...
    fn notify() -> None:
        ...

fn choose() -> int32 & {Signal}:
    perform Signal.prepare()
    perform Signal.notify()
    return 3

fn main():
    let result = handle choose():
        effect Signal.prepare() => resume print('prefix')
        effect Signal.notify():
            let left = resume None
            let right = resume None
            return left + right
    print(result)
""",
        "prefix\n6\n",
    )


@pytest.mark.e2e
def test_multishot_local_lambda_uses_its_captured_snapshot(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn value(prompt: string) -> string:
        ...

fn main():
    let holder = 5
    let label = `owned {holder}`
    const operation: Callable[int32, string] & {Ask} = lambda amount: int32 -> string & {Ask} => perform Ask.value(`{label}:{amount}`)
    label := 'changed'
    let result = handle operation(7):
        effect Ask.value(prompt):
            print(prompt)
            let first = resume `<{prompt}>`
            let second = resume 'again'
            print(second)
            return first
    print(result)
    print(label)
""",
        "owned 5:7\nagain\n<owned 5:7>\nchanged\n",
    )


@pytest.mark.e2e
@pytest.mark.parametrize(("choice", "prompt"), [("A", "heap12A"), ("B", "other12B:heap12")])
def test_multishot_factory_callable_uses_the_selected_body_and_capture(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, choice: str, prompt: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn value(prompt: string) -> string:
        ...

fn maker(label: string, other: string, choose_other: bool) -> (Callable[string] & {Ask}):
    let operation: Callable[string] & {Ask} = lambda -> string & {Ask} => perform Ask.value(`{label}A`)
    if choose_other:
        operation := lambda -> string & {Ask} => perform Ask.value(`{other}B:{label}`)
    print('factory')
    return operation

fn main():
    let base = 12
    let label = `heap{base}`
    let other = `other{base}`
    let operation = maker(label, other, input() == 'B')
    label := 'changed'
    other := 'discarded'
    let result = handle operation():
        effect Ask.value(prompt):
            print(prompt)
            let first = resume prompt
            let second = resume `again {prompt}`
            print(second)
            return first
    print(result)
""",
        f"factory\n{prompt}\nagain {prompt}\n{prompt}\n",
        input_data=f"{choice}\n",
    )


@pytest.mark.e2e
@pytest.mark.parametrize(("depth", "entered"), [("shallow", 0), ("deep", 3)])
def test_multishot_tail_recursion_preserves_the_base_request(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, depth: str, entered: int
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(entered: string) -> int32:
        ...

fn choose(remaining: int32, entered: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1, entered + 1)
    return perform Choice.pick(`depth {entered}`)

fn main():
    let count: int32 = input() == 'deep' ? 3 : 0
    let result = handle choose(count, 0):
        effect Choice.pick(entered):
            print(entered)
            let first = resume 7
            let second = resume 11
            return first + second
    print(result)
""",
        f"depth {entered}\n18\n",
        input_data=f"{depth}\n",
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("continue", "leaf 0\n13\n17\n30\ncleanup\n"),
        ("abort", "leaf 0\n99\ncleanup\n"),
    ],
)
def test_multishot_recursive_addition_preserves_parent_values_and_cleanup(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str, expected: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(message: string) -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1) + remaining
    else:
        return perform Choice.pick(`leaf {remaining}`)

fn main():
    let cancel = input() == 'abort'
    try:
        let result = handle choose(3):
            effect Choice.pick(message):
                print(message)
                if cancel:
                    abort 99
                let first = resume 7
                let second = resume 11
                print(first)
                print(second)
                return first + second
        print(result)
    finally:
        print('cleanup')
""",
        expected,
        input_data=f"{answer}\n",
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("answer", "status", "expected"),
    [("within", 0, "2147483647\n0\n0\n"), ("overflow", -signal.SIGILL, "")],
)
def test_recursive_resumption_checks_additions_in_return_order(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str, status: int, expected: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32, step: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1, -step) + step
    else:
        return perform Choice.pick()

fn main():
    let step: int32 = input() == 'overflow' ? -1 : 1
    let result = handle choose(2, step):
        effect Choice.pick():
            let first = resume 2147483647
            let second = resume 0
            print(first)
            print(second)
            return second
    print(result)
""",
        capture_native_output=True,
        input_data=f"{answer}\n",
    )
    assert (result.returncode, result.stdout) == (status, expected)
    if status:
        assert "integer overflow" in result.stderr
    else:
        assert result.stderr == ""


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (
            "continue",
            "leaf 0\nparent 0\nparent 1\nparent 2\nparent 3\n"
            "parent 0\nparent 1\nparent 2\nparent 3\n13\n17\n"
            "parent 0\nparent 1\nparent 2\nparent 3\n30\ncleanup\n",
        ),
        ("abort", "leaf 0\nparent 0\nparent 1\nparent 2\nparent 3\n99\ncleanup\n"),
        ("consume", "leaf 0\nparent 0\nparent 1\nparent 2\nparent 3\n13\ncleanup\n"),
        ("shallow", "leaf 0\nparent 0\nparent 0\n7\n11\nparent 0\n18\ncleanup\n"),
    ],
)
def test_multishot_recursive_finally_runs_in_frame_order(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str, expected: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(message: string) -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    try:
        if remaining > 0:
            return choose(remaining - 1) + remaining
        else:
            return perform Choice.pick(`leaf {remaining}`)
    finally:
        print(`parent {remaining}`)

fn main():
    let answer = input()
    let depth: int32 = answer == 'shallow' ? 0 : 3
    try:
        let result = handle choose(depth):
            effect Choice.pick(message):
                print(message)
                if answer == 'abort':
                    abort 99
                if answer == 'consume':
                    return resume 7
                let first = resume 7
                let second = resume 11
                print(first)
                print(second)
                return first + second
        print(result)
    finally:
        print('cleanup')
""",
        expected,
        input_data=f"{answer}\n",
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("extra", "clause", "expected"),
    [
        (
            "",
            """            if x != 1:
                return resume x
            let first = resume 1
            let second = resume 9
            return first + second""",
            "opened\nclosed [n, 1, 2]\nclosed [n, 1, 2, 9, 2]\nclosed [n, 1, 2, 9, 2]\n8\n",
        ),
        (
            "        held.append(`{perform Ask.ask(3)}`)\n",
            """            let result = resume x
            return result""",
            "opened\n" + "closed [n, 1, 2, 3]\n" * 4 + "4\n",
        ),
    ],
)
def test_multishot_keeps_list_mutations_across_consecutive_suspensions(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: str, clause: str, expected: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(
        tmp_path,
        f"""effect Ask:
    fn ask(x: int32) -> int32:
        ...

fn asks(name: string) -> int32 & {{Ask}}:
    let held = [name]
    print('opened')
    try:
        held.append(`{{perform Ask.ask(1)}}`)
        held.append(`{{perform Ask.ask(2)}}`)
{extra}        return int32(held.len())
    finally:
        print(`closed {{held}}`)

fn main():
    let end: int32 = handle asks('n'):
        effect Ask.ask(x):
{clause}
    print(end)
""",
        expected,
    )


@pytest.mark.e2e
@pytest.mark.parametrize("source", ["list[int32] = [1, 2]", "set[int32] = {1, 2}", "string = 'é🙂'"])
def test_multishot_template_fold_keeps_input_cursor_and_cleanup(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    # Two requests produce four completed branches and three discarded
    # originals. Each string iteration must advance one whole UTF-8 scalar.
    run_with_asan(
        tmp_path,
        f"""effect Ask:
    fn ask(tag: string) -> string:
        ...

fn work(tag: string) -> string & {{Ask}}:
    try:
        let items: {source}
        let total: string = ''
        for item in items:
            total := `{{total}}{{perform Ask.ask(tag)}}`
        return total
    finally:
        print('finished')

fn main():
    let result = handle work('x'):
        effect Ask.ask(q):
            let first = resume q
            let second = resume `{{q}}!`
            return `{{first}}|{{second}}`
    print(result)
""",
        "finished\n" * 7 + "xx|xx!|x!x|x!x!\n",
    )
