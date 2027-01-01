"""Keep the plain Sigil source preparer equivalent to the stage-0 reference."""

from dataclasses import fields
import os
from pathlib import Path
import subprocess
import sys

import pytest

from src.frontend.build import SOURCES, module_sources, prepare_sources
from src import runtime_sources

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("llvm", [False, True], ids=["frontend", "llvm"])
def test_the_stage_zero_reference_accepts_the_native_sources(tmp_path: Path, llvm: bool) -> None:
    """The pinned Python compiler must accept the source of the native compiler."""
    prepare_sources(tmp_path, llvm=llvm)
    # A differential run may enable the native adapters in the parent.
    # Stage zero must still use the independent reference implementation.
    environment = os.environ.copy()
    environment.pop("SIGIL_NATIVE_FRONTEND", None)
    environment.pop("SIGIL_NATIVE_CODEGEN", None)
    checked = subprocess.run(
        [sys.executable, "-m", "src.cli", "check", str(tmp_path / "frontend.sl")],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_module_names_are_unique_across_the_source_folders() -> None:
    """The preparers put every module in one folder, so a second module of a name would replace the first."""
    names = [module.stem for stage in SOURCES.iterdir() if stage.is_dir() for module, _ in module_sources(stage)]
    assert sorted(names) == sorted(set(names))


def test_c_names_bootstrap_snapshot_matches_reference(tmp_path: Path) -> None:
    prepare_sources(tmp_path, llvm=True)
    reference = tmp_path / "analyzer_c_names.sl"
    native = ROOT / "src/compiler/bootstrap/analyzer_c_names.sl"
    assert native.read_bytes() == reference.read_bytes()


@pytest.mark.e2e
def test_native_preparer_matches_stage_zero(native_codegen: Path, tmp_path: Path) -> None:
    runtime = Path(os.environ.get("SIGIL_RUNTIME_ARCHIVE", f"{native_codegen}.runtime.a")).resolve()
    if not runtime.is_file():
        pytest.skip("requires a native compiler bootstrapped with --with-runtime")
    build = tmp_path / "build"
    native = tmp_path / "native"
    reference = tmp_path / "reference"
    reference.mkdir()
    env = {**os.environ, "SIGIL_RUNTIME_ARCHIVE": str(runtime)}
    subprocess.run(
        [
            native_codegen,
            "build",
            "--optimize",
            f"--build-dir={build}",
            ROOT / "src/compiler/bootstrap/prepare_sources.sl",
        ],
        check=True,
        env=env,
        timeout=60,
    )
    subprocess.run([build / "prepare_sources", ROOT, native], check=True, env={**env, "PATH": ""}, timeout=60)
    prepare_sources(reference, llvm=True)
    assert {p.name: p.read_bytes() for p in native.iterdir()} == {p.name: p.read_bytes() for p in reference.iterdir()}


def test_standalone_runtime_manifest_covers_the_stage_zero_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    def reported_flags(*args: str) -> tuple[list[str], runtime_sources.LinkOptions]:
        return [], runtime_sources.LinkOptions()

    for name in ("libuv_flags", "openssl_flags", "sqlite_flags"):
        monkeypatch.setattr(runtime_sources, name, reported_flags)
    switches = {field.name: True for field in fields(runtime_sources.RuntimeParts)}
    sources, _, _ = runtime_sources.RuntimeParts(**switches).sources("cc")
    runtime = ROOT / "src/runtime"
    manifest = ROOT / "src/compiler/bootstrap/runtime_sources.txt"
    actual = [line for line in manifest.read_text().splitlines() if line and not line.startswith("#")]
    assert actual == [Path(source).relative_to(runtime).as_posix() for source in sources]
