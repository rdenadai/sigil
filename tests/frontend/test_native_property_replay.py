"""Regression checks for the standalone property runner's final replay."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_linker import invoke


@pytest.mark.e2e
def test_final_replay_forgets_an_unstable_property(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "unstable.sl"
    source.write_text(
        f"""import std.files.fs as fs

test 'unstable'(value: int32):
    let first = '{tmp_path / "first"}'
    let second = '{tmp_path / "second"}'
    let ready = fs.is_file(second)
    let _ = fs.write_text(fs.is_file(first) ? second : first, 'seen')
    assert ready
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--max-shrinks=0", str(source))
    assert result.returncode == 1, result.stderr
    (outcome,) = json.loads(result.stdout)["results"]
    report = outcome["property"]
    assert report["flaky"] is True
    assert report["shrinks"] == 0
    assert report["counterexample"] is None
    assert not (tmp_path / "build/unstable.test.failures.json").exists()


@pytest.mark.e2e
def test_passed_test_preserves_only_the_first_runtime_note(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "notes.sl"
    note = "note: the search for objects that nothing can reach gave up: "
    source.write_text(
        f"""import std.files.io as io

test 'notes':
    let _ = io.stderr().write_line('hidden')
    let _ = io.stderr().write_line('{note}first')
    let _ = io.stderr().write_line('{note}second')
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", str(source))
    assert result.returncode == 0, result.stderr
    assert f"test notes ... ok\n{note}first\n" in result.stdout
    assert "hidden" not in result.stdout and "second" not in result.stdout
    assert result.stderr == ""


@pytest.mark.e2e
def test_directory_replays_same_named_properties_independently(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    suite = tmp_path / "suite"
    output = tmp_path / "shared"
    for folder in ("one", "two"):
        source = suite / folder / "sample.sl"
        source.parent.mkdir(parents=True)
        source.write_text("test 'same'(n: int32):\n    assert n != n\n", encoding="utf-8")

    for replay in (False, True):
        result = invoke(
            standalone_linker, source, "test", "--format=json", "--max-shrinks=0", f"--build-dir={output}", str(suite)
        )
        assert result.returncode == 1, result.stderr
        reports = json.loads(result.stdout)["results"]
        assert [item["property"]["saved"] for item in reports] == [replay, replay]
        for folder in ("one", "two"):
            assert (output / folder / "sample.test.failures.json").is_file()
        assert not (output / "sample.test.failures.json").exists()
