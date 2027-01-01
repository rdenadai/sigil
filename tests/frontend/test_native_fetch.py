"""The standalone compiler writes compatible local dependency locks without Python on PATH."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from src.packages.git import tree_checksum
from src.packages.lock import parse_lock
from src.packages.registry import IndexEntry, render_index

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def compiler_path() -> Path:
    binary = os.environ.get("SIGIL_NATIVE_CODEGEN")
    if binary is None:
        pytest.skip("requires the standalone Sigil compiler")
    return Path(binary).absolute()


def package(root: Path, name: str, dependencies: dict[str, str] | None = None, *, workspace: str = "") -> None:
    root.mkdir(parents=True, exist_ok=True)
    text = f'[package]\nname = "{name}"\nversion = "1.2.3"\n'
    if workspace:
        text += f"\n[workspace]\nmembers = {workspace}\n"
    if dependencies:
        text += "\n[dependencies]\n"
        for dependency, value in dependencies.items():
            text += f"{dependency} = {value}\n"
    (root / "sigil.toml").write_text(text)


def fetch(binary: Path, target: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), "fetch", *args, str(target)],
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        timeout=30,
    )


def reference(target: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "src.cli", "fetch", str(target)], cwd=ROOT, capture_output=True, text=True, timeout=30
    )


def test_native_fetch_matches_reference_for_transitive_paths(compiler_path: Path, tmp_path: Path) -> None:
    root = tmp_path / "app"
    package(root, "app", {"a": '{ path = "../a" }'})
    package(tmp_path / "a", "a", {"b": '{ path = "../b" }'})
    package(tmp_path / "b", "b")
    lock = root / "sigil.lock"
    denied = fetch(compiler_path, root, "--locked")
    assert denied.returncode == 1
    assert "no sigil.lock" in denied.stderr
    assert not lock.exists()
    result = fetch(compiler_path, root)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "Updated sigil.lock\n")
    expected = lock.read_bytes()
    entries = parse_lock(expected.decode(), str(lock))
    assert list(entries) == ["a", "b"]
    assert [entry.source for entry in entries.values()] == ["path+../a", "path+../b"]
    mtime = lock.stat().st_mtime_ns
    for flags in [(), ("--locked",)]:
        repeated = fetch(compiler_path, root, *flags)
        assert (repeated.returncode, repeated.stdout, repeated.stderr) == (0, "", "")
        assert lock.stat().st_mtime_ns == mtime
    lock.unlink()
    checked = reference(root)
    assert checked.returncode == 0, checked.stderr
    assert lock.read_bytes() == expected


def test_native_fetch_updates_shared_lock_from_member(compiler_path: Path, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    member = root / "member"
    package(root, "workspace", workspace='["first", "member"]')
    package(root / "first", "first", {"local": '{ path = "../local" }'})
    package(member, "member", {"extra": '{ path = "../extra" }'})
    package(root / "local", "local")
    package(root / "extra", "extra")
    lock = root / "sigil.lock"
    done = fetch(compiler_path, member)
    assert done.returncode == 0, done.stderr
    assert not (member / "sigil.lock").exists()
    expected = lock.read_bytes()
    assert list(parse_lock(expected.decode(), str(lock))) == ["extra", "local"]
    lock.unlink()
    checked = reference(member)
    assert checked.returncode == 0, checked.stderr
    assert lock.read_bytes() == expected


def test_native_fetch_compares_old_lock_before_updating(compiler_path: Path, tmp_path: Path) -> None:
    root = tmp_path / "project"
    dependency = tmp_path / "words"
    package(root, "project", {"words": '{ path = "../words" }'})
    package(dependency, "words")
    lock = root / "sigil.lock"
    assert fetch(compiler_path, root).returncode == 0
    prior = lock.read_bytes()
    lock.chmod(0o640)
    manifest = dependency / "sigil.toml"
    manifest.write_text(manifest.read_text().replace("1.2.3", "2.0.0"))
    denied = fetch(compiler_path, root, "--locked")
    assert denied.returncode == 1
    assert "does not match the manifest" in denied.stderr
    assert "2.0.0" in denied.stderr
    assert lock.read_bytes() == prior
    assert fetch(compiler_path, root).returncode == 0
    assert b"2.0.0" in lock.read_bytes()
    assert lock.stat().st_mode & 0o777 == 0o640
    assert list(root.glob(".sigil-lock-*")) == []


@pytest.mark.parametrize("kind", ["symlink", "remote", "registry", "invalid"])
def test_native_fetch_leaves_lock_untouched_on_failure(
    compiler_path: Path, tmp_path: Path, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    root = tmp_path / "app"
    dependencies = {"remote": {"a": '{ git = "file:///unavailable" }'}, "registry": {"a": '"1"'}}
    package(root, "app", dependencies.get(kind, {}))
    lock = root / "sigil.lock"
    existing = b"version = 1\n" if kind != "invalid" else b"version = invalid\n"
    target = root / "target" if kind == "symlink" else lock
    target.write_bytes(existing)
    if kind == "symlink":
        lock.symlink_to(target)
    result = fetch(compiler_path, root)
    assert result.returncode == 1
    assert {
        "symlink": "not a regular file",
        "remote": "cannot run git init",
        "registry": "no default package index is configured",
        "invalid": "invalid lock file",
    }[kind] in result.stderr
    assert target.read_bytes() == existing
    assert lock.is_symlink() == (kind == "symlink")
    assert list(root.glob(".sigil-lock-*")) == []


def test_native_fetch_writes_script_lock(compiler_path: Path, tmp_path: Path) -> None:
    folder = tmp_path / "scripts"
    folder.mkdir()
    script = folder / "hello.sl"
    script.write_text(
        '# /// sigil\n# [dependencies]\n# words = { path = "../words" }\n# ///\nfn main() -> None:\n    print(1)\n'
    )
    package(tmp_path / "words", "words")
    lock = folder / "hello.sl.lock"
    result = fetch(compiler_path, script)
    assert result.returncode == 0, result.stderr
    expected = lock.read_bytes()
    assert parse_lock(expected.decode(), str(lock))["words"].source == "path+../words"
    lock.unlink()
    checked = reference(script)
    assert checked.returncode == 0, checked.stderr
    assert lock.read_bytes() == expected


@pytest.mark.skipif(shutil.which("git") is None, reason="the reference fetch uses git")
def test_native_fetch_rechecks_pinned_git_tree(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "dependency"
    package(repository, "words")
    (repository / "words.sl").write_text("module words.words\nexport const answer = 42\n")
    (repository / "script").write_bytes(b"#!/bin/sh\n")
    (repository / "script").chmod(0o755)
    (repository / "binary").write_bytes(bytes(range(256)))
    (repository / "link").symlink_to("binary")
    (repository / "ação").write_bytes(b"utf-8 path\n")
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"]):
        subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *command],
            cwd=repository,
            check=True,
        )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip()
    root = tmp_path / "project"
    package(root, "project", {"words": f'{{ git = "{repository.as_uri()}", rev = "{commit}" }}'})
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    fetched = reference(root)
    assert fetched.returncode == 0, fetched.stderr
    lock = root / "sigil.lock"
    previous = lock.read_bytes()
    ran = fetch(compiler_path, root, "--locked")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
    assert lock.read_bytes() == previous
    [tree] = (cache / "sigil" / "src").iterdir()
    (tree / "script").chmod(0o644)
    ran = fetch(compiler_path, root, "--locked")
    assert ran.returncode == 1
    assert "do not match sha256v2:" in ran.stderr
    assert lock.read_bytes() == previous
    shutil.rmtree(tree)
    ran = fetch(compiler_path, root, "--locked")
    assert ran.returncode == 1
    assert "cannot run git" in ran.stderr
    assert lock.read_bytes() == previous


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
@pytest.mark.parametrize("scenario", ["verified", "checksum", "symlink"])
def test_native_fetch_materializes_pinned_git_subtree(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    repository = tmp_path / "repository"
    dependency = repository / "lib ü"
    package(dependency, "words")
    payload = bytes(range(256)) * 300
    (dependency / "raw").write_bytes(payload)
    (dependency / ".gitattributes").write_text("raw export-ignore\n")
    (dependency / "run").write_bytes(b"#!/bin/sh\n")
    (dependency / "run").chmod(0o755)
    if scenario == "symlink":
        (dependency / "nested").mkdir()
        (dependency / "nested" / "link").symlink_to("../raw")
    (repository / "outside").write_text("outside the package\n")
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"]):
        subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *command],
            cwd=repository,
            check=True,
        )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip()
    root = tmp_path / "project"
    package(root, "project", {"words": f'{{ git = "{repository.as_uri()}", rev = "{commit}", folder = "lib ü" }}'})
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    fetched = reference(root)
    assert fetched.returncode == 0, fetched.stderr
    lock = root / "sigil.lock"
    original = lock.read_bytes()
    [tree] = list((cache / "sigil" / "src").iterdir())
    shutil.rmtree(tree)
    if scenario == "checksum":
        checksum = parse_lock(original.decode(), str(lock))["words"].checksum
        assert checksum is not None
        lock.write_bytes(original.replace(checksum.encode(), b"sha256v2:" + b"0" * 64))
    expected = lock.read_bytes()
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))
    result = subprocess.run(
        [str(compiler_path), "fetch", "--locked", str(root)],
        env={**os.environ, "PATH": str(tools)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert lock.read_bytes() == expected
    assert list((cache / "sigil" / "src").glob(".fetch-*")) == []
    assert list((cache / "sigil" / "tmp").glob(".fetch-*")) == []
    if scenario == "checksum":
        assert result.returncode == 1
        assert "checksum of package 'words' changed" in result.stderr
        assert list((cache / "sigil" / "src").iterdir()) == []
    else:
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
        assert (tree / "raw").read_bytes() == payload
        assert (tree / "run").stat().st_mode & 0o100
        assert not (tree / "outside").exists()
        if scenario == "symlink":
            link = tree / "nested" / "link"
            assert link.is_symlink() and os.readlink(link) == "../raw"
        verified = fetch(compiler_path, root, "--locked")
        assert (verified.returncode, verified.stdout, verified.stderr) == (0, "", "")


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
@pytest.mark.parametrize("selector", ["rev", "tag"])
def test_native_fetch_locks_explicit_git_reference(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selector: str
) -> None:
    repository = tmp_path / "dependency"
    package(repository, "words")
    (repository / "words.sl").write_text("module words.words\nexport const answer = 42\n")
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"], ["tag", "-am", "release", "v2.9.1"]):
        subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *command],
            cwd=repository,
            check=True,
        )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip()
    root = tmp_path / "project"
    reference_name = commit if selector == "rev" else "v2.9.1"
    package(root, "project", {"words": f'{{ git = "{repository.as_uri()}", {selector} = "{reference_name}" }}'})
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))
    lock = root / "sigil.lock"
    denied = fetch(compiler_path, root, "--locked")
    assert denied.returncode == 1
    assert "no sigil.lock" in denied.stderr
    assert not cache.exists()
    built = subprocess.run(
        [str(compiler_path), "fetch", str(root)],
        env={**os.environ, "PATH": str(tools)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "Updated sigil.lock\n")
    native = lock.read_bytes()
    chosen = parse_lock(native.decode(), str(lock))["words"]
    assert chosen.source.endswith(f"#{commit}")
    assert chosen.version == ("2.9.1" if selector == "tag" else "1.2.3")
    checked = fetch(compiler_path, root, "--locked")
    assert (checked.returncode, checked.stdout, checked.stderr) == (0, "", "")
    lock.unlink()
    shutil.rmtree(cache)
    sent = reference(root)
    assert sent.returncode == 0, sent.stderr
    assert lock.read_bytes() == native


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
@pytest.mark.parametrize("workspace", [False, True])
def test_native_fetch_selects_highest_common_release(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace: bool
) -> None:
    repository = tmp_path / "repository"
    package(repository, "library")

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *args],
            cwd=repository,
            check=True,
        )

    git("init", "-q")
    for version in ["1.2.0", "1.10.0", "2.0.0"]:
        (repository / "marker").write_text(version)
        git("add", ".")
        git("commit", "-qm", version)
        git("tag", f"v{version}")
    git("tag", "v1.11.0-beta")
    root = tmp_path / "project"
    broad = f'{{ git = "{repository.as_uri()}", version = ">=1,<2" }}'
    if workspace:
        package(root, "workspace", workspace='["first", "second"]')
        package(root / "first", "first", {"library": broad})
        package(
            root / "second",
            "second",
            {"library": f'{{ git = "{repository.as_uri()}", version = "<1.4" }}'},
        )
    else:
        package(root, "project", {"library": broad})
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    result = subprocess.run(
        [str(compiler_path), "fetch", str(root)],
        env={**os.environ, "PATH": str(tools)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "Updated sigil.lock\n")
    lock = root / "sigil.lock"
    native = lock.read_bytes()
    chosen = parse_lock(native.decode(), str(lock))["library"]
    assert chosen.version == ("1.2.0" if workspace else "1.10.0")
    ran = fetch(compiler_path, root, "--locked")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
    lock.unlink()
    shutil.rmtree(cache)
    checked = reference(root)
    assert checked.returncode == 0, checked.stderr
    assert lock.read_bytes() == native


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
@pytest.mark.parametrize("named", [False, True])
def test_native_fetch_registry_checks_index_before_materializing(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, named: bool
) -> None:
    def git(folder: Path, *args: str) -> str:
        return subprocess.check_output(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *args],
            cwd=folder,
            text=True,
        ).strip()

    repository = tmp_path / "repository"
    package(repository, "library")
    git(repository, "init", "--quiet")
    versions = []
    for version in ("1.1.0", "1.2.0", "1.3.0"):
        (repository / "version").write_text(version)
        git(repository, "add", ".")
        git(repository, "commit", "-qm", version)
        commit = git(repository, "rev-parse", "HEAD")
        versions.append(IndexEntry(version, repository.as_uri(), f"v{version}", commit, tree_checksum(repository)))
    versions[2] = replace(versions[2], yanked=True)

    index = tmp_path / "index"
    index.mkdir()
    git(index, "init", "--quiet")

    def index_commit() -> str:
        (index / "library.toml").write_text(render_index("library", versions))
        git(index, "add", ".")
        git(index, "commit", "-qm", "catalog")
        return git(index, "rev-parse", "HEAD")

    listed = index_commit()
    root = tmp_path / "app"
    package(root, "app", {"library": '{ version = "1", registry = "fixture" }' if named else '"1"'})
    manifest = root / "sigil.toml"
    if named:
        manifest.write_text(manifest.read_text() + f'\n[registries]\nfixture = "{index.as_uri()}"\n')
    config = tmp_path / "config"
    (config / "sigil").mkdir(parents=True)
    if not named:
        (config / "sigil" / "config.toml").write_text(f'[registry]\nindex = "{index.as_uri()}"\n')
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))

    def native(*flags: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(compiler_path), "fetch", *flags, str(root)],
            env={**os.environ, "PATH": str(tools)},
            capture_output=True,
            text=True,
            timeout=30,
        )

    lock = root / "sigil.lock"
    result = native()
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "Updated sigil.lock\n")
    previous = lock.read_bytes()
    selected = parse_lock(previous.decode(), str(lock))["library"]
    assert selected.version == "1.2.0"
    assert selected.source == f"registry+{index.as_uri()}#{listed}"
    assert selected.repository == f"{repository.as_uri()}#{versions[1].commit}"
    assert selected.checksum == versions[1].checksum
    [tree] = list((cache / "sigil" / "src").iterdir())
    assert (tree / "version").read_text() == selected.version
    lock.unlink()
    shutil.rmtree(cache)
    expected = reference(root)
    assert expected.returncode == 0, expected.stderr
    assert lock.read_bytes() == previous

    # A mirror populated by the Python CLI also suffices for a fresh native checkout.
    moved_index = index.rename(tmp_path / "moved-index")
    moved_repository = repository.rename(tmp_path / "moved-repository")
    shutil.rmtree(tree)
    try:
        offline = native("--locked")
        assert (offline.returncode, offline.stdout, offline.stderr) == (0, "", "")
        assert (tree / "version").read_text() == "1.2.0"
    finally:
        moved_index.rename(index)
        moved_repository.rename(repository)

    versions[1] = replace(versions[1], yanked=True)
    index_commit()
    checked = native("--locked")
    assert checked.returncode == 0, checked.stderr
    assert "library' 1.2.0 was yanked" in checked.stderr
    assert lock.read_bytes() == previous

    edited = previous.replace(repository.as_uri().encode(), (tmp_path / "other").as_uri().encode())
    lock.write_bytes(edited)
    for flags in [(), ("--locked",)]:
        refused = native(*flags)
        assert refused.returncode == 1
        assert "sigil.lock does not match the index" in refused.stderr
        assert lock.read_bytes() == edited
    shutil.rmtree(cache)
    lock.write_bytes(previous)
    clean = native("--locked")
    assert clean.returncode == 0, clean.stderr
    assert "library' 1.2.0 was yanked" in clean.stderr
    assert lock.read_bytes() == previous
    assert (tree / "version").read_text() == "1.2.0"

    # The Python CLI can also reuse a mirror populated by native fetch.
    index.rename(tmp_path / "moved-index")
    repository.rename(tmp_path / "moved-repository")
    shutil.rmtree(tree)
    offline = reference(root)
    assert offline.returncode == 0, offline.stderr
    assert lock.read_bytes() == previous
    assert (tree / "version").read_text() == "1.2.0"


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
def test_native_fetch_rejects_link_that_leaves_package(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    package(repository, "words")
    (repository / "link").symlink_to("../outside")
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"], ["tag", "v1.0.0"]):
        subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *command],
            cwd=repository,
            check=True,
        )
    root = tmp_path / "project"
    package(root, "app", {"words": f'{{ git = "{repository.as_uri()}", tag = "v1.0.0" }}'})
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))
    result = subprocess.run(
        [str(compiler_path), "fetch", str(root)],
        env={**os.environ, "PATH": str(tools)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert "cannot extract 'link': its link '../outside' leaves the package" in result.stderr
    assert not (root / "sigil.lock").exists()
    assert list((cache / "sigil" / "src").iterdir()) == []


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
def test_native_fetch_migrates_legacy_checksum_without_moving_the_commit(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    package(repository, "words")

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *args],
            cwd=repository,
            check=True,
        )

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "fixture")
    git("tag", "v1.0.0")
    root = tmp_path / "project"
    package(root, "app", {"words": f'{{ git = "{repository.as_uri()}", version = "1" }}'})
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    expected = reference(root)
    assert expected.returncode == 0, expected.stderr
    lock = root / "sigil.lock"
    modern = lock.read_bytes()
    original = parse_lock(modern.decode(), str(lock))["words"]
    assert original.checksum is not None
    legacy = modern.replace(original.checksum.encode(), b"sha256:" + b"0" * 64)
    lock.write_bytes(legacy)
    (repository / "change").write_text("newer release")
    git("add", ".")
    git("commit", "-qm", "newer")
    git("tag", "v1.1.0")
    shutil.rmtree(cache / "sigil" / "src")

    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))

    def native(*flags: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(compiler_path), "fetch", *flags, str(root)],
            env={**os.environ, "PATH": str(tools)},
            capture_output=True,
            text=True,
            timeout=30,
        )

    refused = native("--locked")
    assert refused.returncode == 1
    assert "older checksum format" in refused.stderr
    assert lock.read_bytes() == legacy
    updated = native()
    assert (updated.returncode, updated.stderr) == (0, "Updated sigil.lock\n")
    assert lock.read_bytes() == modern
    [tree] = list((cache / "sigil" / "src").iterdir())
    assert not (tree / "change").exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
def test_native_fetch_shares_a_mirror_and_ignores_git_hook_repository_paths(
    compiler_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    calling_checkout = tmp_path / "calling-checkout"
    package(repository, "words")
    package(calling_checkout, "unrelated")
    for checkout in (repository, calling_checkout):
        for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"]):
            subprocess.run(
                ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *command],
                cwd=checkout,
                check=True,
            )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip()
    caller_state = (calling_checkout / ".git" / "index").read_bytes()
    caller_objects = sorted(path.relative_to(calling_checkout) for path in (calling_checkout / ".git").rglob("*"))
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))
    environment = {
        **os.environ,
        "PATH": str(tools),
        "GIT_DIR": str(calling_checkout / ".git"),
        "GIT_COMMON_DIR": str(calling_checkout / ".git"),
        "GIT_OBJECT_DIRECTORY": str(calling_checkout / ".git" / "objects"),
        "GIT_INDEX_FILE": str(calling_checkout / ".git" / "index"),
        "GIT_WORK_TREE": str(calling_checkout),
    }
    roots = [tmp_path / "first", tmp_path / "second"]
    for root in roots:
        package(root, root.name, {"words": f'{{ git = "{repository.as_uri()}", rev = "{commit}" }}'})
    commands = [
        subprocess.Popen(
            [str(compiler_path), "fetch", str(root)], env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        for root in roots
    ]
    try:
        for process in commands:
            output, error = process.communicate(timeout=30)
            assert (process.returncode, output, error) == (0, b"", b"Updated sigil.lock\n")
    finally:
        for process in commands:
            if process.poll() is None:
                process.kill()
            process.wait()
    assert (roots[0] / "sigil.lock").read_bytes() == (roots[1] / "sigil.lock").read_bytes()
    assert list((cache / "sigil" / "git").glob("*/HEAD"))
    assert len(list((cache / "sigil" / "src").iterdir())) == 1
    assert (calling_checkout / ".git" / "index").read_bytes() == caller_state
    assert (
        sorted(path.relative_to(calling_checkout) for path in (calling_checkout / ".git").rglob("*")) == caller_objects
    )
