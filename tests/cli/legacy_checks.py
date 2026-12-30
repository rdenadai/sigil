"""Run public sigilc checks on the selected compiler, retaining Python-only toolchain mocks for builds."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

import src.main as main_module


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    compiler = os.environ.get("SIGIL_STANDALONE_E2E")
    options = args[: args.index("--")] if "--" in args else args
    if compiler and "--check" in options:
        # Check-only fixtures must work without a linker, runtime build tools or Python on PATH.
        result = subprocess.run(
            [Path(compiler).resolve(strict=True), "legacy", *args],
            env={**os.environ, "PATH": ""},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        return result.returncode
    monkeypatch.setattr(sys, "argv", ["sigilc", *args])
    return main_module.main()
