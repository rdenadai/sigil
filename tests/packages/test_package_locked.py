"""`sigil fetch --locked`: fetch what the lock file names, and fail instead of changing it."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from src.packages.lock import parse_lock
from tests.packages.commands import sigil
from tests.packages.conftest import GIT_SKIP, git, write_files
from tests.packages.test_package_registry import configure, entry, make_index, publish

# docs/examples/02-intermediate/21-packages/main.sl: git dependencies, sigil.lock, and the package commands.
pytestmark = GIT_SKIP

STALE = "error[E0343]: sigil.lock does not match the manifest; run `sigil fetch` and commit it:\n"


@pytest.fixture
def mathx(git_package: Callable[..., Path]) -> Path:
    git_package("mathx", {"a.sl": ""}, tag="v1.0.0", version="1.0.0")
    return git_package("mathx", {"b.sl": ""}, tag="v2.0.0", version="2.0.0")


def app(tmp_path: Path, dependencies: str) -> Path:
    manifest = f'[package]\nname = "app"\n\n[dependencies]\n{dependencies}'
    return write_files(tmp_path / "app", {"sigil.toml": manifest, "main.sl": "fn main() -> None:\n    print(1)\n"})


def fails(folder: Path, capsys: pytest.CaptureFixture[str]) -> str:
    """Return the error of `fetch --locked`, which must leave the lock file as it is."""
    path = folder / "sigil.lock"
    before = path.read_bytes() if path.exists() else None
    capsys.readouterr()
    assert sigil(["fetch", "--locked", str(folder)]) == 1
    assert (path.read_bytes() if path.exists() else None) == before
    return capsys.readouterr().err


def test_an_empty_cache_is_filled_from_the_lock(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    write_files(tmp_path, {"near/sigil.toml": '[package]\nname = "near"\n'})
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\nnear = {{ path = "../near" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    path = folder / "sigil.lock"
    # Other line ends are not a difference: git may write them.
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    before = path.read_bytes()
    shutil.rmtree(cache)
    capsys.readouterr()
    assert sigil(["fetch", "--locked", str(folder)]) == 0
    assert capsys.readouterr().err == ""
    assert path.read_bytes() == before
    assert len(list((cache / "src").iterdir())) == 1


def test_a_missing_lock_fails(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}" }}\n')
    assert "error[E0343]: no sigil.lock; run `sigil fetch` and commit it" in fails(folder, capsys)
    assert not cache.exists()
    empty = app(tmp_path / "other", "")
    assert sigil(["fetch", "--locked", str(empty)]) == 0


def test_a_changed_manifest_fails_and_fetches_nothing(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    source = f"git+file://{mathx}"
    commit = git(mathx, "rev-parse", "v1.0.0")
    app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^2.0" }}\nnew = {{ git = "file:///nowhere" }}\n')
    assert fails(folder, capsys).startswith(
        f"{STALE}  'mathx' is locked as 1.0.0 from {source}#{commit}, but sigil.toml requires ^2.0 from {source}\n"
        "  'new' is not locked\n"
    )
    assert len(list((cache / "src").iterdir())) == 1
    app(tmp_path, "")
    assert fails(folder, capsys).startswith(f"{STALE}  nothing requires 'mathx'\n")


def test_a_changed_path_dependency_fails(tmp_path: Path, capsys) -> None:
    near = write_files(tmp_path / "near", {"sigil.toml": '[package]\nname = "near"\nversion = "1.0.0"\n'})
    folder = app(tmp_path, 'near = { path = "../near" }\n')
    assert sigil(["fetch", str(folder)]) == 0
    write_files(near, {"sigil.toml": '[package]\nname = "near"\nversion = "1.1.0"\n'})
    change = "  'near' is locked as 1.0.0 from path+../near, but it is 1.1.0 from path+../near\n"
    assert fails(folder, capsys).startswith(STALE + change)


def test_a_changed_cache_fails(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", tag = "v1.0.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    [tree] = (cache / "src").iterdir()
    (tree / "a.sl").write_text("changed")
    assert f"the cached files of package 'mathx' at {tree} do not match" in fails(folder, capsys)


def test_a_moved_tag_keeps_the_locked_commit(tmp_path: Path, mathx: Path, cache: Path) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", tag = "v1.0.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    locked = (folder / "sigil.lock").read_text()
    git(mathx, "tag", "--force", "v1.0.0", "v2.0.0")
    shutil.rmtree(cache)
    assert sigil(["fetch", "--locked", str(folder)]) == 0
    assert (folder / "sigil.lock").read_text() == locked
    [tree] = (cache / "src").iterdir()
    assert "sha256v2:" + tree.name == parse_lock(locked, "")["mathx"].checksum
    assert not (tree / "b.sl").exists()


def test_a_dependency_of_a_dependency(tmp_path: Path, mathx: Path, capsys) -> None:
    def wrap(version: str) -> None:
        nested = f'[dependencies]\nmathx = {{ git = "file://{mathx}", version = "{version}" }}\n'
        write_files(tmp_path, {"wrap/sigil.toml": f'[package]\nname = "wrap"\n\n{nested}'})

    wrap("^1.0")
    folder = app(tmp_path, 'wrap = { path = "../wrap" }\n')
    assert sigil(["fetch", str(folder)]) == 0
    assert sigil(["fetch", "--locked", str(folder)]) == 0
    wrap("^2.0")
    assert "but ../wrap/sigil.toml requires ^2.0 from git+file:" in fails(folder, capsys)


def test_two_requirements_of_a_package_that_is_not_locked(tmp_path: Path, mathx: Path, capsys) -> None:
    needs = f'[dependencies]\nmathx = {{ git = "file://{mathx}", version = "^1.0" }}\n'
    write_files(tmp_path, {"wrap/sigil.toml": f'[package]\nname = "wrap"\n\n{needs}'})
    folder = app(tmp_path, 'wrap = { path = "../wrap" }\n')
    write_files(folder, {"sigil.toml": f'[package]\nname = "app"\n\n{needs}wrap = {{ path = "../wrap" }}\n'})
    (folder / "sigil.lock").write_text("version = 1\n")
    assert fails(folder, capsys).startswith(f"{STALE}  'mathx' is not locked\n  'wrap' is not locked\n")


def test_a_registry_package(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    index = make_index(tmp_path / "index")
    publish(index, "mathx", [entry(mathx, tag, cache) for tag in ("v1.0.0", "v2.0.0")])
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    assert sigil(["fetch", str(folder)]) == 0
    assert sigil(["fetch", "--locked", str(folder)]) == 0
    app(tmp_path, 'mathx = "^2.0"\n')
    assert f"but sigil.toml requires ^2.0 from registry+{index}\n" in fails(folder, capsys)
