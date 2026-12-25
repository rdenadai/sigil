"""`sigilc --check` accepts async programs, and compiling one links the async runtime.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import src.main as main_module

VALID = """async fn square(value: int32) -> int32:
    return value * value

async fn main() -> None:
    let first = spawn(square(3))
    print(await first)
"""


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["sigilc", *args])
    return main_module.main()


def test_check_accepts_a_valid_async_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "tasks.sl"
    source.write_text(VALID)

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check") == 0
    assert capsys.readouterr().err == ""
    assert not (tmp_path / "build").exists()


def test_check_json_reports_a_discarded_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "tasks.sl"
    source.write_text(VALID.replace("    print(await first)\n", "    square(4)\n"))

    assert run_main(monkeypatch, str(source), "--check", "--format=json") == 0
    [diagnostic] = json.loads(capsys.readouterr().out)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"]) == ("E0309", 6)
    assert diagnostic["message"] == "Task is discarded without running"
    assert diagnostic["help"] == "await it, spawn it, or discard it explicitly with 'let _ = ...'"


def test_check_text_reports_await_outside_async(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "tasks.sl"
    source.write_text(VALID.replace("async fn main", "fn main"))

    assert run_main(monkeypatch, str(source), "--check") == 1
    error = capsys.readouterr().err
    assert "spawn is only valid inside async fn" in error
    assert "await is only valid inside async fn" in error


def test_check_accepts_imported_async_functions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "lib.sl").write_text("export async fn fetch(id: int32) -> int32:\n    return id\n")
    source = tmp_path / "main.sl"
    source.write_text("from lib import fetch\n\nasync fn main() -> None:\n    print(await fetch(1))\n")

    assert run_main(monkeypatch, str(source), "--check") == 0


def record_links(monkeypatch: pytest.MonkeyPatch, *, generators: bool = False) -> list[tuple[bool, ...]]:
    """Skip llc and the link step; return the async_runtime and event_loop flags of each link.

    With `generators`, each entry also holds the generators flag.
    """
    links: list[tuple[bool, ...]] = []

    def link_program(*args, **_) -> bool:
        parts = args[-1]
        flags = (parts.async_runtime, parts.event_loop, parts.generators)
        links.append(flags if generators else flags[:2])
        return True

    monkeypatch.setattr(main_module, "run_command", lambda *args, **kwargs: None)
    monkeypatch.setattr(main_module, "link_program", link_program)
    return links


SYNC_MAIN = "fn main() -> None:\n    print(1)\n"
COLD_TASK = "async fn fetch(id: int32) -> int32:\n    return id\n\nfn main() -> None:\n    cancel(fetch(1))\n"
COUNTER = "fn count(n: int32) -> Iterator[int32]:\n    for i in 0..n:\n        yield i\n\n"


@pytest.mark.parametrize(
    ("source", "linked"),
    [(VALID, (True, True)), (COLD_TASK, (True, False)), (SYNC_MAIN, (False, False))],
    ids=["async-main", "sync-main-with-tasks", "sync"],
)
def test_compiling_links_libuv_only_for_an_async_entry_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str, linked: tuple[bool, bool]
) -> None:
    program = tmp_path / "tasks.sl"
    program.write_text(source)
    links = record_links(monkeypatch)

    assert run_main(monkeypatch, str(program), "--build-dir", str(tmp_path / "build")) == 0
    assert links == [linked]


def test_an_imported_async_module_links_the_task_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "lib.sl").write_text("export async fn fetch(id: int32) -> int32:\n    return id\n")
    program = tmp_path / "main.sl"
    program.write_text("from lib import fetch\n\nfn main() -> None:\n    let _ = fetch(1)\n")
    links = record_links(monkeypatch)

    assert run_main(monkeypatch, str(program), "--build-dir", str(tmp_path / "build")) == 0
    assert links == [(True, False)]


@pytest.mark.parametrize(
    ("tests", "linked"),
    [
        ("test 'awaits':\n    assert (await square(3)) == 9\n", (True, True)),
        ("test 'creates':\n    let _ = square(3)\n", (True, False)),
        ("test 'plain':\n    assert 1 == 1\n", (False, False)),
    ],
    ids=["async-test", "sync-test-with-a-task", "sync-test"],
)
def test_the_test_runner_links_libuv_only_for_async_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tests: str, linked: tuple[bool, bool]
) -> None:
    from src import test_runner
    from src.cli.toolchain import LinkOptions

    program = tmp_path / "tasks_test.sl"
    program.write_text("async fn square(value: int32) -> int32:\n    return value * value\n\n" + tests)
    links = record_links(monkeypatch)

    assert test_runner._build(program, tmp_path, tmp_path / "build", optimize=False, link=LinkOptions()) is not None
    assert links == [linked]


@pytest.mark.parametrize(
    ("source", "linked"),
    [
        (
            COUNTER
            + "fn main() -> Result[None, PipelineError]:\n    print(try to_list(count(2)))\n    return Ok(None)\n",
            (False, False, True),
        ),
        (COUNTER + VALID, (True, True, True)),
    ],
    ids=["generators-only", "async-and-generators"],
)
def test_generators_link_without_the_executor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str, linked: tuple[bool, bool, bool]
) -> None:
    # Coverage program: docs/examples/04-expert/21b-generators.sl.
    program = tmp_path / "mixed.sl"
    program.write_text(source)
    links = record_links(monkeypatch, generators=True)

    assert run_main(monkeypatch, str(program), "--build-dir", str(tmp_path / "build")) == 0
    assert links == [linked]
