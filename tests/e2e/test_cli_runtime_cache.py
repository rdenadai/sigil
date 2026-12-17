from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.main import c_compiler
from tests.e2e.native_harness import E2E_SKIP, ROOT


pytestmark = [pytest.mark.e2e, E2E_SKIP, pytest.mark.skipif(os.name != "posix", reason="requires a POSIX toolchain")]


@pytest.fixture
def runtime_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    compiler = shutil.which(c_compiler())
    if compiler is None:
        pytest.skip("Sigil C compiler is required")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    include = tmp_path / "include"
    include.mkdir()
    (include / "external.h").write_text("#define EXTERNAL 0\n")
    monkeypatch.setenv("CPATH", str(include))
    (runtime / "helper.h").write_text("#define VALUE 1\n")
    (runtime / "a.c").write_text("int helper(void) { return 0; }\n")
    (runtime / "b.c").write_text(
        '#include "helper.h"\n#include <external.h>\n#include <stdio.h>\n'
        "int helper(void);\n"
        'void sigil_print_i32(int n) { printf("%d\\n", n + helper() + VALUE + EXTERNAL + FLAG_VALUE); }\n'
    )
    log = tmp_path / "compile.log"
    failure = tmp_path / "fail"
    wrapper = tmp_path / c_compiler()
    wrapper.write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        f'  *" -E "*b.c*) echo preprocess >> {shlex.quote(str(tmp_path / "preprocess.log"))} ;;\n'
        '  *" -E "*) ;;\n'
        f'  *" -c "*) echo compile >> {shlex.quote(str(log))}\n'
        f'    case "$*" in *b.c*) if [ -e {shlex.quote(str(failure))} ]; then exit 78; fi ;; esac ;;\n'
        "esac\n"
        f'exec {shlex.quote(compiler)} "-DFLAG_VALUE=${{SIGIL_TEST_RUNTIME_FLAG:-0}}" "$@"\n'
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    return runtime, log, wrapper, failure


def _build(source: Path, runtime: Path) -> subprocess.CompletedProcess[str]:
    inputs = [str(runtime / filename) for filename in ("a.c", "b.c")]
    entrypoint = f"import sys; from src import main; main.runtime_inputs = lambda: {inputs!r}; sys.exit(main.main())"
    return subprocess.run(
        [sys.executable, "-c", entrypoint, str(source), "--run"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_runtime_cache_reuses_objects_and_invalidates_inputs(
    tmp_path: Path, runtime_fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime, log, wrapper, _ = runtime_fixture
    program = tmp_path / "main.sl"
    program.write_text("fn main() -> None:\n    print(7)\n")

    def check(output: str, compilations: int) -> None:
        result = _build(program, runtime)
        assert result.returncode == 0, result.stderr
        assert result.stdout == output
        assert log.exists()
        assert log.read_text().splitlines() == ["compile"] * compilations

    check("8\n", 2)
    check("8\n", 2)
    (runtime / "a.c").write_text("int helper(void) { return 1; }\n")
    check("9\n", 4)
    (runtime / "helper.h").write_text("#define VALUE 3\n")
    check("11\n", 6)
    (tmp_path / "include/external.h").write_text("#define EXTERNAL 4\n")
    check("15\n", 8)
    with wrapper.open("a") as handle:
        handle.write("# compiler wrapper changed at the same path\n")
    check("15\n", 10)
    monkeypatch.setenv("SIGIL_TEST_RUNTIME_FLAG", "2")
    check("17\n", 12)


def test_unchanged_runtime_is_not_preprocessed_again(tmp_path: Path, runtime_fixture) -> None:
    runtime, log, _, _ = runtime_fixture
    preprocessed = tmp_path / "preprocess.log"
    program = tmp_path / "main.sl"
    program.write_text("fn main() -> None:\n    print(7)\n")

    def build(output: str) -> int:
        previous = len(preprocessed.read_text().splitlines()) if preprocessed.exists() else 0
        result = _build(program, runtime)
        assert result.returncode == 0, result.stderr
        assert result.stdout == output
        return len(preprocessed.read_text().splitlines()) - previous

    assert build("8\n") == 2  # before and after the compilation
    assert build("8\n") == 0

    # The new content has the size and modification time of the old one.
    header = tmp_path / "include/external.h"
    status = header.stat()
    header.write_text("#define EXTERNAL 5\n")
    os.utime(header, ns=(status.st_atime_ns, status.st_mtime_ns))
    assert build("13\n") == 2

    (tmp_path / "build/.sigil-runtime/inputs.json").write_text("{")
    assert build("13\n") == 1
    assert build("13\n") == 0
    assert log.read_text().splitlines() == ["compile"] * 4


def test_runtime_cache_retries_failure_and_shares_concurrent_build(tmp_path: Path, runtime_fixture) -> None:
    runtime, log, _, failure = runtime_fixture
    programs = [tmp_path / f"program{i}.sl" for i in range(2)]
    for program in programs:
        program.write_text("fn main() -> None:\n    print(7)\n")

    failure.touch()
    failed = _build(programs[0], runtime)
    assert failed.returncode == 78, failed.stderr
    failure.unlink()
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda path: _build(path, runtime), programs))

    for result in results:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "8\n"
    assert log.read_text().splitlines() == ["compile"] * 4
