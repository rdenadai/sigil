"""Invoke the standalone compiler with the environment selected by its test fixture."""

from pathlib import Path
import re
import subprocess


def invoke(toolchain: tuple[Path, dict[str, str]], source: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    compiler, environment = toolchain
    return subprocess.run(
        [compiler, *arguments],
        cwd=source.parent.parent,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=40,
    )


# The options of `sigil test` that only the Sigil compiler has: the reference gets no new features.
NATIVE_TEST_OPTIONS = re.compile(
    r" \[--jobs N\]| \[--profile NAME\]|\n {18}\[--replay\] \[--no-replay\] \[--random-seed\]"
    r"|\n {18}\[--cov(?:\[=PATH\]\]|-report|-branch-fail)[^\n]*"
    r"|\n  --(?:jobs N|profile NAME|replay|no-replay|random-seed|no-cov|cov[^ \n]*) [^\n]*(?:\n {24}[^\n]*)*"
)


def without_native_options(text: str) -> str:
    return NATIVE_TEST_OPTIONS.sub("", text)
