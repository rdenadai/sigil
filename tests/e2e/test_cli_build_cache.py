"""Builds that reuse the object file of an earlier one."""

import subprocess
import sys
from pathlib import Path

import pytest

from src import build_cache
from src.build_cache import CACHE_FOLDER
from src.cli.command import main as sigil
from tests.e2e.native_harness import E2E_SKIP, ROOT

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.fixture
def analyses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Count the analyses, which a cached build skips."""
    from src import main, test_runner

    calls: list[str] = []
    monkeypatch.setattr(build_cache, "_STARTED", 1 << 62)
    for module in (main, test_runner):
        original = module.analyze_module_graph

        def analyze(graph, *arguments, original=original, **options):
            calls.append(graph.root_name)
            return original(graph, *arguments, **options)

        monkeypatch.setattr(module, "analyze_module_graph", analyze)
    return calls


def _run(program: Path) -> tuple[int, str]:
    result = subprocess.run(
        [str(program.parent / "build" / program.stem)], capture_output=True, text=True, timeout=30, check=False
    )
    return result.returncode, result.stdout


def test_an_unchanged_program_is_only_linked(tmp_path: Path, analyses: list[str]) -> None:
    program = tmp_path / "main.sl"
    (tmp_path / "lib.sl").write_text("export let value = 1\n")
    program.write_text("import lib\nfn numbers() -> Iterator[int32]:\n    yield lib.value\nprint(lib.value)\n")
    assert sigil(["build", str(program)]) == 0
    first = (tmp_path / "build/main.ll").read_bytes(), (tmp_path / "build/main.o").read_bytes()
    (tmp_path / "build/main").unlink()
    assert sigil(["build", str(program)]) == 0
    assert len(analyses) == 1
    assert _run(program) == (0, "1\n")
    assert ((tmp_path / "build/main.ll").read_bytes(), (tmp_path / "build/main.o").read_bytes()) == first

    (tmp_path / "lib.sl").write_text("export let value = 2\n")
    assert sigil(["build", str(program)]) == 0
    assert _run(program) == (0, "2\n")
    assert sigil(["build", "--optimize", str(program)]) == 0
    assert _run(program) == (0, "2\n")
    assert len(analyses) == 3
    assert (tmp_path / "build/main_opt.ll").is_file()


def test_a_damaged_entry_is_built_again(tmp_path: Path, analyses: list[str]) -> None:
    program = tmp_path / "main.sl"
    program.write_text("print('ok')\n")
    assert sigil(["build", str(program)]) == 0
    [entry] = (tmp_path / "build" / CACHE_FOLDER).iterdir()
    entry.write_bytes(entry.read_bytes()[:-20])
    assert sigil(["build", str(program)]) == 0
    assert len(analyses) == 2
    assert _run(program) == (0, "ok\n")


def test_tests_reuse_their_object_and_keep_apart_from_the_program(
    tmp_path: Path, analyses: list[str], capfd: pytest.CaptureFixture[str]
) -> None:
    program = tmp_path / "main.sl"
    program.write_text("print('ran')\ntest 'one':\n    assert 1 == 1\n")
    for _ in range(2):
        assert sigil(["test", str(program)]) == 0
        assert "test one ... ok" in capfd.readouterr().out
    assert len(analyses) == 1
    assert sigil(["build", str(program)]) == 0
    assert _run(program) == (0, "ran\n")
    assert len(analyses) == 2


def test_an_error_is_reported_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    program = tmp_path / "main.sl"
    program.write_text("print(missing)\n")
    for _ in range(2):
        assert sigil(["build", str(program)]) == 1
        assert "Undefined variable 'missing'" in capsys.readouterr().err


def test_builds_at_the_same_time_share_one_build_folder(tmp_path: Path) -> None:
    names = [f"p{index}" for index in range(3)]
    for name in names:
        (tmp_path / f"{name}.sl").write_text(f"print('{name}')\n")
    commands = [[sys.executable, "-m", "src.cli", "run", str(tmp_path / f"{name}.sl")] for name in names * 2]
    running = [
        subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for command in commands
    ]
    results = [(process.communicate(timeout=170), process.returncode) for process in running]
    assert [(out, code) for (out, _), code in results] == [(f"{name}\n", 0) for name in names * 2], results


@pytest.mark.parametrize("mode", ["--run", "--test"])
def test_programs_with_one_name_in_one_build_folder_keep_apart(tmp_path: Path, mode: str) -> None:
    names = ["one", "two", "three"]
    for name in names:
        (tmp_path / name).mkdir()
        source = f"fn main() -> None:\n    print('{name}')\ntest '{name}':\n    print('{name}')\n"
        (tmp_path / name / "m.sl").write_text(source)

    def command(name: str) -> list[str]:
        options = [mode, "--build-dir", str(tmp_path / "shared"), *(["--no-capture"] if mode == "--test" else [])]
        return [sys.executable, "-m", "src.main", str(tmp_path / name / "m.sl"), *options]

    def start(name: str) -> subprocess.Popen[str]:
        return subprocess.Popen(command(name), cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    for _ in range(3):
        running = [(name, start(name)) for name in names * 2]
        for name, process in running:
            output = process.communicate(timeout=170)[0]
            assert process.returncode == 0 and name in output.splitlines(), output
    # An entry that holds the object of another program would show up in every later build.
    for name in names:
        output = start(name).communicate(timeout=60)[0]
        assert name in output.splitlines() and not set(output.splitlines()) & (set(names) - {name}), output
    assert not list((tmp_path / "shared").glob(".build-*"))
