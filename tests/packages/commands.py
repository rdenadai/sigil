"""Run package CLI assertions against the reference or an explicit standalone compiler."""

import os
import subprocess
import sys
from pathlib import Path

from src.cli.command import main as reference_cli
from src.main import main as reference_compiler


def sigil(args: list[str]) -> int:
    executable = os.environ.get("SIGIL_STANDALONE_PACKAGES")
    if executable is None:
        return reference_cli(args)
    result = subprocess.run(
        [executable, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90, check=False
    )
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


def check_json(entry: Path) -> int:
    if "SIGIL_STANDALONE_PACKAGES" in os.environ:
        return sigil(["check", "--format=json", str(entry)])
    return reference_compiler([str(entry), "--check", "--format=json"])
