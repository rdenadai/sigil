"""Programs that use packages: a path dependency, and a git dependency that `sigil run` fetches first."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, compile_program

# docs/examples/02-intermediate/21-packages/main.sl: programs that import path and git packages run.
pytestmark = [pytest.mark.e2e, E2E_SKIP]

GREET = {
    "sigil.toml": '[package]\nname = "greet"\nversion = "0.2.0"\n',
    "words.sl": "import greet.style\n\nexport fn hello(name: string) -> string:\n    return greet.style.loud(`hi {name}`)\n",
    "style.sl": "export fn loud(text: string) -> string:\n    return `{text}!`\n",
}


def write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


def test_path_dependency_runs(tmp_path: Path) -> None:
    write(tmp_path / "greet", GREET)
    write(
        tmp_path / "app",
        {
            "sigil.toml": '[package]\nname = "app"\n\n[dependencies]\ngreet = { path = "../greet" }\n',
            "main.sl": "import greet.words\n\nfn main() -> None:\n    print(greet.words.hello('you'))\n",
        },
    )
    result = compile_program(tmp_path / "app/main.sl", tmp_path / "build", "--run")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "hi you!\n"


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_sigil_run_fetches_a_git_dependency(tmp_path: Path) -> None:
    # The user's git config (signing, hooks) stays out of the repository and of the fetch.
    environment = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    repository = tmp_path / "repos/greet"
    write(repository, GREET)
    for command in (["init", "--quiet"], ["add", "--all"], ["commit", "--quiet", "-m", "one"], ["tag", "v0.2.0"]):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *command], cwd=repository, env=environment, check=True
        )
    script = tmp_path / "tool.sl"
    script.write_text(
        f'# /// sigil\n# [dependencies]\n# greet = {{ git = "file://{repository}", version = "^0.2" }}\n# ///\n'
        "import greet.words\n\nfn main() -> None:\n    print(greet.words.hello('git'))\n"
    )
    # The shipped `sigil run` runs here, not the prebuilt compiler of the other tests: only `sigil` fetches,
    # and the fetch must see this test's XDG_CACHE_HOME, which the long-lived compiler process does not.
    result = subprocess.run(
        [sys.executable, "-m", "src.cli", "run", str(script)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "hi git!\n"
    assert (tmp_path / "tool.sl.lock").is_file()
    assert any((tmp_path / "cache/sigil/src").iterdir())
