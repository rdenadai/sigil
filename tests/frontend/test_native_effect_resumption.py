"""Check cleanup when a suspended computation is resumed more than once."""

from pathlib import Path

import pytest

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
