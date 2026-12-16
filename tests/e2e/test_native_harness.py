import subprocess

from tests.e2e.native_harness import ASAN_FLAGS, E2E_SKIP, _runtime_objects


@E2E_SKIP
def test_sanitized_runtime_objects_are_instrumented() -> None:
    def undefined_symbols(*flags: str) -> str:
        command = ["nm", "-u", str(_runtime_objects(*flags) / "effects.o")]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout

    assert "__asan_report" in undefined_symbols(*ASAN_FLAGS)
    assert "__asan_report" not in undefined_symbols()
