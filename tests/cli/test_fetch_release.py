import os
import shutil
import subprocess
from pathlib import Path

import pytest

BOOTSTRAP = Path(__file__).parents[2] / "src/compiler/bootstrap"


def run_fetch(tmp_path: Path, sha256: str, llvm: str = "21") -> subprocess.CompletedProcess[str]:
    """Run a copy of the script in an empty checkout, with a `curl` that writes a fixed archive."""
    bootstrap = tmp_path / "src/compiler/bootstrap"
    bootstrap.mkdir(parents=True)
    for name in ("fetch-release.sh", "install-bundle.sh"):
        shutil.copy2(BOOTSTRAP / name, bootstrap / name)
    (bootstrap / "release.txt").write_text(
        f"version=v0\nurl=https://example.invalid/a\nsha256={sha256}\nsha256_llvm20={'1' * 64}\nrevision={'a' * 40}\n"
    )
    curl = tmp_path / "curl"
    curl.write_text('#!/bin/sh\nwhile [ "$1" != --output ]; do shift; done\nprintf archive > "$2"\n')
    curl.chmod(0o755)
    path = f"{tmp_path}{os.pathsep}{os.environ['PATH']}"
    env = {**os.environ, "PATH": path, "SIGIL_RELEASE_LLVM": llvm}
    command = ["bash", str(bootstrap / "fetch-release.sh")]
    return subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize(
    ("sha256", "message"),
    [("", "has no sha256"), ("0" * 64, "does not match the pinned SHA-256")],
)
def test_fetch_release_installs_nothing_without_the_pinned_digest(tmp_path: Path, sha256: str, message: str) -> None:
    result = run_fetch(tmp_path, sha256)

    assert result.returncode == 2
    assert message in result.stderr
    assert not (tmp_path / "build/installed").exists()


@pytest.mark.parametrize(("llvm", "message"), [("20", "does not match the pinned SHA-256"), ("19", "is 21 or 20")])
def test_fetch_release_selects_the_archive_by_llvm_version(tmp_path: Path, llvm: str, message: str) -> None:
    # The LLVM 21 digest is empty, so a run for 20 passes the field check only with its own digest.
    result = run_fetch(tmp_path, "", llvm)

    assert result.returncode == 2
    assert message in result.stderr
