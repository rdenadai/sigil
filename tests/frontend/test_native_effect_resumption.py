"""Check cleanup when a suspended computation is resumed more than once."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_with_asan
from tests.frontend.test_native_objects import build_and_run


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
