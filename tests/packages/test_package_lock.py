"""`sigil.lock`: a deterministic emitter, read back with tomllib."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.cli.project import find_project
from src.packages.context import context_for
from src.packages.lock import LockEntry, parse_lock, read_lock, render_lock, write_lock
from src.packages.model import PackageError
from src.packages.resolve import lock_entries, resolve

# docs/examples/02-intermediate/21-packages/main.sl: the committed sigil.lock is written by this emitter.
COMMIT = "a" * 40
CHECKSUM = "sha256v2:" + "b" * 64
ENTRIES = [
    LockEntry("zeta", "1.2.0", f"git+https://example.com/zeta.git?tag=v1.2.0#{COMMIT}", CHECKSUM),
    LockEntry("alpha", None, "path+../alpha", None),
    LockEntry("quote", "0.1.0", 'path+../we "quote" \\ this\x7f', None),
    LockEntry("reg", "2.0.0", f"registry+https://example.com/index.git#{COMMIT}", CHECKSUM, f"ssh://h/r.git#{COMMIT}"),
]


def test_lock_round_trips_and_is_sorted() -> None:
    text = render_lock(ENTRIES)
    assert parse_lock(text, "sigil.lock") == {entry.name: entry for entry in ENTRIES}
    assert text.index('name = "alpha"') < text.index('name = "quote"') < text.index('name = "zeta"')
    assert text.splitlines()[1] == "version = 1"


def test_lock_text_does_not_depend_on_input_order() -> None:
    assert render_lock(ENTRIES) == render_lock(reversed(ENTRIES))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("version = 2\n", "unsupported version"),
        ("[[package]]\nname = 'a'\nsource = 'path+a'\n", "unsupported version"),
        ("version = 1\n[[package]]\nname = 'a'\n", "unique name and a source"),
        ("version = 1\n[[package]]\nname = 'a'\nsource = 'path+a'\nchecksum = 'sha256:../../etc'\n", "bad checksum"),
        (
            f"version = 1\n[[package]]\nname = 'a'\nsource = 'git+u#--upload-pack=x'\nchecksum = '{CHECKSUM}'\n",
            "bad git",
        ),
        (f"version = 1\n[[package]]\nname = 'a'\nsource = 'git+u#{COMMIT}'\n", "bad git source"),
        ("version = 1\n[[package]]\nname = 1\nsource = 'x'\n", "holds strings"),
        (
            f"version = 1\n[[package]]\nname = 'a'\nversion = '1.0.0'\nsource = 'registry+i#{COMMIT}'\n"
            f"checksum = '{CHECKSUM}'\n",
            "bad registry source",
        ),
        (
            f"version = 1\n[[package]]\nname = 'a'\nversion = '1.0.0'\nsource = 'registry+i#{COMMIT}'\n"
            f"checksum = '{CHECKSUM}'\nrepository = 'http://h/r#{COMMIT}'\n",
            "bad registry source",
        ),
        (
            f"version = 1\n[[package]]\nname = 'a'\nsource = 'registry+i#{COMMIT}'\n"
            f"checksum = '{CHECKSUM}'\nrepository = 'https://h/r#{COMMIT}'\n",
            "bad registry source",
        ),
        (
            f"version = 1\n[[package]]\nname = 'a'\nsource = 'path+a'\nrepository = 'https://h/r#{COMMIT}'\n",
            "bad registry source",
        ),
    ],
)
def test_malformed_lock_is_an_error(text: str, message: str) -> None:
    with pytest.raises(PackageError, match=message):
        parse_lock(text, "sigil.lock")


def test_write_lock_only_writes_changes(tmp_path: Path) -> None:
    path = tmp_path / "sigil.lock"
    text = render_lock(ENTRIES)
    assert write_lock(path, text)
    assert not write_lock(path, text)
    assert read_lock(path, "sigil.lock") == {entry.name: entry for entry in ENTRIES}
    assert read_lock(tmp_path / "missing.lock", "missing.lock") == {}
    assert [item.name for item in tmp_path.iterdir()] == ["sigil.lock"]


def test_symlinked_lock_is_refused(tmp_path: Path) -> None:
    (tmp_path / "real.lock").write_text(render_lock([]))
    (tmp_path / "sigil.lock").symlink_to(tmp_path / "real.lock")
    with pytest.raises(PackageError, match="not a regular file"):
        read_lock(tmp_path / "sigil.lock", "sigil.lock")
    with pytest.raises(PackageError, match="symlinked"):
        write_lock(tmp_path / "sigil.lock", "x")


def test_example_lock_is_what_sigil_writes() -> None:
    example = Path(__file__).parents[2] / "docs/examples/02-intermediate/21-packages"
    context = context_for(example / "main.sl", find_project(example), None)
    assert context is not None
    resolution = resolve(context.base, context.manifest, {})
    assert (example / "sigil.lock").read_text() == render_lock(lock_entries(resolution))
