"""Fixtures for testing the Sigil compiler with the Python frontend disabled."""

import os
from pathlib import Path
import shutil

import pytest

from src import main as compiler
from src import module_compiler, test_runner
from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


@pytest.fixture
def native_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    binary = os.environ.get("SIGIL_NATIVE_FRONTEND")
    if binary is None:
        pytest.skip("requires an optimized Sigil frontend executable")
    assert Path(binary).is_file()

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("the CLI called the Python frontend")

    monkeypatch.setattr(Lexer, "tokenize", forbidden)
    monkeypatch.setattr(Parser, "parse", forbidden)
    monkeypatch.setattr(SemanticAnalyzer, "analyze", forbidden)
    monkeypatch.setattr(compiler, "analyze_module_graph", forbidden)
    monkeypatch.setattr(module_compiler, "analyze_module_graph", forbidden)
    monkeypatch.setattr(test_runner, "analyze_module_graph", forbidden)


@pytest.fixture
def native_codegen(monkeypatch: pytest.MonkeyPatch) -> Path:
    binary = os.environ.get("SIGIL_NATIVE_CODEGEN")
    if binary is None:
        pytest.skip("requires a Sigil compiler executable built with --llvm-library")

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("object emission used the Python compiler")

    monkeypatch.setattr(Lexer, "tokenize", forbidden)
    monkeypatch.setattr(Parser, "parse", forbidden)
    monkeypatch.setattr(SemanticAnalyzer, "analyze", forbidden)
    return Path(binary).absolute()


@pytest.fixture
def standalone_linker(native_codegen: Path, tmp_path: Path) -> tuple[Path, dict[str, str]]:
    archive = Path(os.environ.get("SIGIL_RUNTIME_ARCHIVE", f"{native_codegen.resolve()}.runtime.a")).resolve()
    if not archive.is_file():
        pytest.skip("requires a native compiler bootstrapped with --with-runtime")
    toolchain = tmp_path / "toolchain"
    toolchain.mkdir()
    for executable in ("cc", "as", "ld", "ar"):
        resolved = shutil.which(executable)
        if resolved is None:
            pytest.skip(f"the native compiler needs {executable}")
        (toolchain / executable).symlink_to(resolved)
    environment = {**os.environ, "PATH": str(toolchain)}
    if "SIGIL_RUNTIME_ARCHIVE" in environment:
        environment["SIGIL_RUNTIME_ARCHIVE"] = str(archive)
    return native_codegen, environment


@pytest.fixture
def native_check_binary(monkeypatch: pytest.MonkeyPatch) -> Path:
    binary = os.environ.get("SIGIL_NATIVE_FRONTEND")
    if not binary:
        pytest.skip("requires a native Sigil compiler executable")
    monkeypatch.delenv("SIGIL_NATIVE_FRONTEND")
    monkeypatch.delenv("SIGIL_NATIVE_CODEGEN", raising=False)
    return Path(binary).absolute()
