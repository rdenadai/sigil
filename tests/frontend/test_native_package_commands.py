"""Standalone package commands preserve the Python CLI's project and lock formats."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from src.packages.lock import parse_lock
from tests.frontend.test_native_fetch import ROOT, package


def native(binary: Path, *args: str, search_path: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), *args], env={**os.environ, "PATH": search_path}, capture_output=True, text=True, timeout=30
    )


def reference(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "src.cli", *args], cwd=ROOT, capture_output=True, text=True, timeout=30
    )


def test_native_new_matches_python_templates(native_codegen: Path, tmp_path: Path) -> None:
    folder = tmp_path / "departments" / "my_app"
    native_result = native(native_codegen, "new", str(folder))
    assert (native_result.returncode, native_result.stderr) == (0, "")
    assert native_result.stdout == f"Created package 'my_app' in {folder}\n"
    templates = {path.name: path.read_bytes() for path in folder.iterdir()}
    assert set(templates) == {".gitignore", "sigil.toml", "main.sl"}
    existing = native(native_codegen, "new", str(folder))
    assert existing.returncode == 1
    assert "already exists" in existing.stderr
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == templates
    shutil.rmtree(folder)
    expected = reference("new", str(folder))
    assert expected.returncode == 0, expected.stderr
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == templates

    bad = tmp_path / "invalid-package"
    refused = native(native_codegen, "new", str(bad))
    assert refused.returncode == 1
    assert "not a package name" in refused.stderr
    assert not bad.exists()
    dangling = tmp_path / "some_package"
    dangling.symlink_to(tmp_path / "missing")
    refused = native(native_codegen, "new", str(dangling))
    assert refused.returncode == 1
    assert "already exists" in refused.stderr
    assert dangling.is_symlink()


def test_native_tree_matches_python_order_and_transitive_repeats(native_codegen: Path, tmp_path: Path) -> None:
    root = tmp_path / "app"
    package(root, "app", {"z": '{ path = "../z" }', "b": '{ path = "../b" }'})
    package(tmp_path / "z", "z", {"shared": '{ path = "../shared" }'})
    package(tmp_path / "b", "b", {"shared": '{ path = "../shared" }'})
    package(tmp_path / "shared", "shared", {"leaf": '{ path = "../leaf" }'})
    package(tmp_path / "leaf", "leaf")
    result = native(native_codegen, "tree", str(root))
    assert (result.returncode, result.stderr) == (0, "Updated sigil.lock\n")
    assert "  z 1.2.3 (path+../z)\n" in result.stdout
    assert "    shared 1.2.3 (path+../shared) (*)\n" in result.stdout
    lock = root / "sigil.lock"
    prior = lock.read_bytes()
    lock.unlink()
    expected = reference("tree", str(root))
    assert (result.returncode, result.stdout, result.stderr) == (expected.returncode, expected.stdout, expected.stderr)
    assert lock.read_bytes() == prior


def test_native_tree_from_workspace_member_uses_shared_lock(native_codegen: Path, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    member = root / "member"
    package(root, "workspace", workspace='["member"]')
    package(member, "member", {"local": '{ path = "../local" }'})
    package(root / "local", "local")
    result = native(native_codegen, "tree", str(member))
    assert (result.returncode, result.stderr) == (0, "Updated sigil.lock\n")
    expected = reference("tree", str(member))
    assert expected.returncode == 0, expected.stderr
    assert result.stdout == expected.stdout == "member 1.2.3\n  local 1.2.3 (path+local)\n"
    assert (root / "sigil.lock").exists()
    assert not (member / "sigil.lock").exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="the fetch uses Git as its transport")
def test_native_update_refreshes_only_requested_packages(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def git(folder: Path, *args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test", *args], cwd=folder, check=True
        )

    def release(folder: Path, version: str) -> None:
        (folder / "version").write_text(version)
        git(folder, "add", ".")
        git(folder, "commit", "-qm", version)
        git(folder, "tag", f"v{version}")

    dependencies = {}
    for name in ["alpha", "beta"]:
        folder = tmp_path / name
        package(folder, name)
        git(folder, "init", "--quiet")
        release(folder, "1.0.0")
        dependencies[name] = f'{{ git = "{folder.as_uri()}", version = "1" }}'
    root = tmp_path / "app"
    package(root, "app", dependencies)
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))
    fetched = native(native_codegen, "fetch", str(root), search_path=str(tools))
    assert fetched.returncode == 0, fetched.stderr
    lock = root / "sigil.lock"
    original = lock.read_bytes()
    for name in dependencies:
        release(tmp_path / name, "1.1.0")

    result = native(native_codegen, "update", "alpha", "--target", str(root), search_path=str(tools))
    assert (result.returncode, result.stderr) == (0, "Updated sigil.lock\n")
    updated = lock.read_bytes()
    entries = parse_lock(updated.decode(), str(lock))
    assert entries["alpha"].version == "1.1.0"
    assert entries["beta"].version == "1.0.0"
    lock.write_bytes(original)
    expected = reference("update", "alpha", "--target", str(root))
    assert expected.returncode == 0, expected.stderr
    assert lock.read_bytes() == updated

    refused = native(native_codegen, "update", "unknown", "--target", str(root), search_path=str(tools))
    assert refused.returncode == 1
    assert "'unknown' is not a dependency" in refused.stderr
    assert lock.read_bytes() == updated
    result = native(native_codegen, "update", f"--target={root}", search_path=str(tools))
    assert (result.returncode, result.stderr) == (0, "Updated sigil.lock\n")
    assert parse_lock(lock.read_text(), str(lock))["beta"].version == "1.1.0"


def test_native_add_remove_preserves_manifest_and_rolls_back_failed_resolution(
    native_codegen: Path, tmp_path: Path
) -> None:
    root = tmp_path / "app"
    dependency = tmp_path / "library"
    package(root, "app")
    package(dependency, "library")
    manifest = root / "sigil.toml"
    manifest.write_text(manifest.read_text() + "\n[dependencies]\n# This comment stays.\n\n[lint]\nunused = false\n")
    manifest.chmod(0o640)
    original = manifest.read_bytes()
    lock = root / "sigil.lock"

    def command(*args: str, python: bool = False) -> subprocess.CompletedProcess[str]:
        argv = [sys.executable, "-m", "src.cli", *args] if python else [str(native_codegen), *args]
        env = {**os.environ, "PATH": os.environ["PATH"] if python else "", "PYTHONPATH": str(ROOT)}
        return subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True, timeout=30)

    added = command("add", "library", "--path", "../library")
    assert (added.returncode, added.stderr) == (0, "Updated sigil.lock\n")
    after = manifest.read_bytes()
    assert after == original.replace(
        b"# This comment stays.\n", b'# This comment stays.\nlibrary = { path = "../library" }\n'
    )
    prior = lock.read_bytes()
    assert manifest.stat().st_mode & 0o777 == 0o640

    failed = command("add", "absent", "--path", "../missing")
    assert failed.returncode == 1
    assert "path dependency 'absent' not found" in failed.stderr
    assert manifest.read_bytes() == after and lock.read_bytes() == prior

    removed = command("remove", "library")
    assert (removed.returncode, removed.stderr) == (0, "Updated sigil.lock\n")
    assert manifest.read_bytes() == original
    empty = lock.read_bytes()
    lock.unlink()
    assert command("add", "library", "--path", "../library", python=True).returncode == 0
    assert manifest.read_bytes() == after and lock.read_bytes() == prior
    assert command("remove", "library", python=True).returncode == 0
    assert manifest.read_bytes() == original and lock.read_bytes() == empty


def test_native_remove_workspace_member_dependency_updates_shared_lock(native_codegen: Path, tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    member = workspace / "member"
    package(workspace, "workspace", workspace='["consumer", "member"]')
    package(workspace / "consumer", "consumer", {"member": '{ path = "../member" }'})
    package(member, "member", {"extra": '{ path = "../extra" }'})
    package(workspace / "extra", "extra")
    locked = native(native_codegen, "fetch", str(workspace))
    assert locked.returncode == 0, locked.stderr
    lock = workspace / "sigil.lock"
    assert set(parse_lock(lock.read_text(), str(lock))) == {"member", "extra"}
    removed = subprocess.run(
        [native_codegen, "remove", "extra"],
        cwd=member,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (removed.returncode, removed.stderr) == (0, "Updated sigil.lock\n")
    assert set(parse_lock(lock.read_text(), str(lock))) == {"member"}
    assert not (member / "sigil.lock").exists()


def test_native_interrupted_add_keeps_manifest(native_codegen: Path, tmp_path: Path) -> None:
    root = tmp_path / "app"
    package(root, "app")
    manifest = root / "sigil.toml"
    original = manifest.read_bytes()
    tools = tmp_path / "tools"
    tools.mkdir()
    ready = tmp_path / "ready"
    stub = tools / "git"
    stub.write_text('#!/bin/sh\n: > "$READY"\nexec /bin/sleep 60\n')
    stub.chmod(0o700)
    environment = {**os.environ, "PATH": str(tools), "READY": str(ready), "XDG_CACHE_HOME": str(tmp_path / "cache")}
    with subprocess.Popen(
        [native_codegen, "add", "words", "--git", "file:///unused"],
        cwd=root,
        env=environment,
        start_new_session=True,
    ) as child:
        try:
            deadline = time.monotonic() + 30
            while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            assert ready.exists()
            os.killpg(child.pid, signal.SIGINT)
            assert child.wait(timeout=10) in (-signal.SIGINT, 130)
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
    assert manifest.read_bytes() == original
    assert list(root.iterdir()) == [manifest]


def test_native_unwritable_lock_keeps_project(native_codegen: Path, tmp_path: Path) -> None:
    root = tmp_path / "app"
    package(tmp_path / "words", "words")
    package(root, "app", {"words": '{ path = "../words" }'})
    manifest = root / "sigil.toml"
    original = manifest.read_bytes()
    root.chmod(0o555)
    try:
        if os.access(root, os.W_OK):
            pytest.skip("this account can write in read-only directories")
        result = native(native_codegen, "fetch", str(root))
    finally:
        root.chmod(0o755)
    assert result.returncode == 1
    assert result.stderr and "Traceback" not in result.stderr
    assert manifest.read_bytes() == original
    assert list(root.iterdir()) == [manifest]
