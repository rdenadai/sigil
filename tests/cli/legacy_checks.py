"""Run public sigilc checks on the selected compiler, retaining Python-only toolchain mocks for builds."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

import src.main as main_module
from src.cli.command import main as reference_cli


def public_command(
    args: list[str], *, legacy: bool = False, without_tools: bool = False, forward_stdin: bool = False
) -> int:
    compiler = os.environ.get("SIGIL_STANDALONE_E2E")
    if not compiler:
        return main_module.main(args) if legacy else reference_cli(args)
    result = subprocess.run(
        [Path(compiler).resolve(strict=True), *(["legacy"] if legacy else []), *args],
        env={**os.environ, "PATH": ""} if without_tools else None,
        capture_output=True,
        input=sys.stdin.buffer.read() if forward_stdin else None,
        timeout=60,
        check=False,
    )
    sys.stdout.write(result.stdout.decode("utf-8"))
    sys.stderr.write(result.stderr.decode("utf-8"))
    return result.returncode


def legacy_command(args: list[str]) -> int:
    return public_command(args, legacy=True)


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    compiler = os.environ.get("SIGIL_STANDALONE_E2E")
    options = args[: args.index("--")] if "--" in args else args
    if compiler and "--check" in options:
        # Check-only fixtures must work without a linker, runtime build tools or Python on PATH.
        return public_command(list(args), legacy=True, without_tools=True)
    monkeypatch.setattr(sys, "argv", ["sigilc", *args])
    return main_module.main()
