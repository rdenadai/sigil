import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import (
    ASAN_CACHE_ENV,
    ASAN_FLAGS,
    E2E_SKIP,
    _runtime_objects,
    asan_binary,
    require_asan,
    run_asan_binary,
)


@E2E_SKIP
def test_sanitized_runtime_objects_are_instrumented() -> None:
    def undefined_symbols(*flags: str) -> str:
        command = ["nm", "-u", str(_runtime_objects(*flags) / "effects.o")]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout

    assert "__asan_report" in undefined_symbols(*ASAN_FLAGS)
    assert "__asan_report" not in undefined_symbols()


@E2E_SKIP
def test_string_iterator_uses_sequential_scalar_decoder() -> None:
    command = ["nm", "-u", str(_runtime_objects() / "iterator.o")]
    symbols = subprocess.run(command, capture_output=True, text=True, check=True).stdout

    assert "sigil_string_next_scalar" in symbols
    assert "sigil_string_scalar_at" not in symbols


@E2E_SKIP
def test_a_kept_program_still_runs_and_changed_code_is_built_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_asan()
    kept = tmp_path / "kept"
    monkeypatch.setenv(ASAN_CACHE_ENV, str(kept))
    program = tmp_path / "program.ll"
    leak = "declare i8* @malloc(i64)\ndefine i32 @main() {\n  %p = call i8* @malloc(i64 8)\n  ret i32 0\n}\n"

    program.write_text(leak)
    for _ in range(2):  # built, then taken from the folder: the leak is reported each time
        with pytest.raises(AssertionError, match="LeakSanitizer"):
            run_asan_binary(asan_binary(tmp_path, program))
    assert len(list(kept.iterdir())) == 1

    program.write_text("define i32 @main() {\n  ret i32 0\n}\n")
    assert run_asan_binary(asan_binary(tmp_path, program)).returncode == 0
    assert len(list(kept.iterdir())) == 2
