"""`--version` reports the values that the build embedded."""

from pathlib import Path
import re
import subprocess
import tomllib

import pytest

from src.frontend.build import prepare_sources

ROOT = Path(__file__).resolve().parents[2]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def test_prepared_sources_embed_the_version_and_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGIL_SOURCE_REVISION", "0123abcd")
    prepare_sources(tmp_path)
    generated = (tmp_path / "version_info.sl").read_text(encoding="utf-8")
    assert f"return '{VERSION}'" in generated
    assert "return '0123abcd'" in generated


@pytest.mark.e2e
@pytest.mark.parametrize("command", [("sigil",), ("sigilc", "legacy")], ids=["sigil", "sigilc"])
def test_version_names_compiler_commit_and_llvm(native_codegen: Path, command: tuple[str, ...]) -> None:
    name, *prefix = command
    result = subprocess.run(
        [native_codegen, *prefix, "--version"], capture_output=True, text=True, timeout=30, check=False
    )
    assert (result.returncode, result.stderr) == (0, "")
    expected = rf"{name} {re.escape(VERSION)}\ncommit: (unknown|[0-9a-f]+(-dirty)?)\nLLVM: \d+\.\d+\.\d+\n"
    assert re.fullmatch(expected, result.stdout), result.stdout
