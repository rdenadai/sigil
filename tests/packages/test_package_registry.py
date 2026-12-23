"""Registry dependencies: versions listed in a git index repository, resolved, locked, and fetched; never the network."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

import src.main as main_module
from src.cli.command import main as sigil
from src.packages.git import GitFetcher
from src.packages.lock import parse_lock
from src.packages.manifest import parse_manifest
from src.packages.model import PackageError
from src.packages.registry import IndexEntry, parse_index, render_index
from tests.packages.conftest import GIT_SKIP, git, write_files

# docs/examples/02-intermediate/21-packages/main.sl: registry dependencies, sigil.lock, and the package commands.
pytestmark = GIT_SKIP

USE_MATH = "import mathx.ops\n\nfn main() -> None:\n    print(mathx.ops.triple(5))\n"
OPS = {"ops.sl": "export fn triple(x: int32) -> int32:\n    return x * 3\n"}
CHECKSUM = "sha256v2:" + "c" * 64


@pytest.fixture
def mathx(git_package: Callable[..., Path]) -> Path:
    git_package("mathx", OPS, tag="v1.0.0", version="1.0.0")
    git_package("mathx", {"extra.sl": ""}, tag="v1.2.0", version="1.2.0")
    return git_package("mathx", {"next.sl": ""}, tag="v2.0.0", version="2.0.0")


def make_index(folder: Path) -> Path:
    folder.mkdir(parents=True)
    git(folder, "init", "--quiet")
    git(folder, "commit", "--quiet", "--allow-empty", "-m", "start")
    return folder


def entry(repository: Path, tag: str, cache: Path, url: str | None = None) -> IndexEntry:
    commit = git(repository, "rev-parse", f"{tag}^{{commit}}")
    checksum, _ = GitFetcher(cache).materialize(str(repository), commit)
    return IndexEntry(tag[1:], url or str(repository), tag, commit, checksum)


def publish(index: Path, name: str, entries: list[IndexEntry]) -> str:
    write_files(index, {f"{name}.toml": render_index(name, entries)})
    git(index, "add", "--all")
    git(index, "commit", "--quiet", "-m", f"publish {name}")
    return git(index, "rev-parse", "HEAD")


def configure(tmp_path: Path, index: str) -> None:
    write_files(tmp_path / "xdg-config", {"sigil/config.toml": f'[registry]\nindex = "{index}"\n'})


def app(tmp_path: Path, dependencies: str, extra: str = "") -> Path:
    manifest = f'[package]\nname = "app"\nversion = "0.1.0"\n{extra}\n[dependencies]\n{dependencies}'
    return write_files(tmp_path / "app", {"sigil.toml": manifest, "main.sl": USE_MATH})


def locked(folder: Path) -> dict[str, tuple[str | None, str, str | None]]:
    entries = parse_lock((folder / "sigil.lock").read_text(), "sigil.lock")
    return {name: (entry.version, entry.source, entry.repository) for name, entry in entries.items()}


def check(entry: Path, capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    capsys.readouterr()
    assert main_module.main([str(entry), "--check", "--format=json"]) == 0
    return json.loads(capsys.readouterr().out)["diagnostics"]


@pytest.fixture
def index(tmp_path: Path, mathx: Path, cache: Path) -> Path:
    folder = make_index(tmp_path / "index")
    publish(folder, "mathx", [entry(mathx, tag, cache) for tag in ("v1.0.0", "v1.2.0", "v2.0.0")])
    return folder


def test_bare_version_resolves_through_the_default_index(
    tmp_path: Path, mathx: Path, index: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    assert sigil(["fetch", str(folder)]) == 0
    index_commit = git(index, "rev-parse", "HEAD")
    commit = git(mathx, "rev-parse", "v1.2.0^{commit}")
    assert locked(folder) == {"mathx": ("1.2.0", f"registry+{index}#{index_commit}", f"{mathx}#{commit}")}
    assert check(folder / "main.sl", capsys) == []
    capsys.readouterr()
    assert sigil(["tree", str(folder)]) == 0
    assert capsys.readouterr().out == f"app 0.1.0\n  mathx 1.2.0 (index {index})\n"


def test_named_registry_is_used_and_never_falls_back(
    tmp_path: Path, mathx: Path, index: Path, cache: Path, capsys
) -> None:
    configure(tmp_path, str(index))
    corp = make_index(tmp_path / "corp")
    publish(corp, "other", [])
    folder = app(tmp_path, 'mathx = { version = "1", registry = "corp" }\n', f'\n[registries]\ncorp = "{corp}"\n')
    assert sigil(["fetch", str(folder)]) == 1
    assert f"package 'mathx' is not in the index {corp}" in capsys.readouterr().err
    publish(corp, "mathx", [entry(mathx, "v1.0.0", cache)])
    assert sigil(["fetch", str(folder)]) == 0
    assert locked(folder)["mathx"][1].startswith(f"registry+{corp}#")


def test_lock_is_kept_until_update(tmp_path: Path, mathx: Path, index: Path, cache: Path, git_package) -> None:
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    assert sigil(["fetch", str(folder)]) == 0
    first = (folder / "sigil.lock").read_bytes()
    git_package("mathx", {"later.sl": ""}, tag="v1.3.0", version="1.3.0")
    published = [entry(mathx, tag, cache) for tag in ("v1.0.0", "v1.2.0", "v1.3.0")]
    publish(index, "mathx", published)
    assert sigil(["fetch", str(folder)]) == 0
    assert (folder / "sigil.lock").read_bytes() == first
    assert sigil(["update", "--target", str(folder)]) == 0
    assert locked(folder)["mathx"][0] == "1.3.0"


def yank(index: Path, version: str) -> None:
    entries = parse_index((index / "mathx.toml").read_text(), "mathx", "mathx.toml")
    publish(index, "mathx", [replace(item, yanked=item.version == version or item.yanked) for item in entries])


def test_a_new_resolution_skips_a_yanked_version(tmp_path: Path, index: Path, capsys) -> None:
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    yank(index, "1.2.0")
    assert sigil(["fetch", str(folder)]) == 0
    assert locked(folder)["mathx"][0] == "1.0.0"
    yank(index, "1.0.0")
    assert sigil(["update", "--target", str(folder)]) == 1
    error = capsys.readouterr().err
    assert "E0340" in error and "that matches '^1.0' is yanked: 1.0.0, 1.2.0" in error


def test_a_locked_version_survives_its_yank_with_a_warning(tmp_path: Path, index: Path, cache: Path, capsys) -> None:
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    assert sigil(["fetch", str(folder)]) == 0
    before = (folder / "sigil.lock").read_bytes()
    yank(index, "1.2.0")
    shutil.rmtree(cache)  # Another machine fetches from the same lock file.
    capsys.readouterr()
    assert sigil(["fetch", str(folder)]) == 0
    warning = f"warning: 'mathx' 1.2.0 was yanked from the index {index}; run `sigil update mathx`"
    assert capsys.readouterr().err.count(warning) == 1
    assert (folder / "sigil.lock").read_bytes() == before
    assert check(folder / "main.sl", capsys) == []
    assert sigil(["update", "mathx", "--target", str(folder)]) == 0
    assert locked(folder)["mathx"][0] == "1.0.0"
    capsys.readouterr()
    assert sigil(["fetch", str(folder)]) == 0
    assert capsys.readouterr().err == ""


def test_a_common_version_is_never_a_yanked_one(tmp_path: Path, index: Path) -> None:
    configure(tmp_path, str(index))
    write_files(tmp_path / "lib", {"sigil.toml": '[package]\nname = "lib"\n[dependencies]\nmathx = "<2.0"\n'})
    folder = app(tmp_path, 'mathx = ">=1.0"\nlib = { path = "../lib" }\n')
    yank(index, "1.2.0")
    assert sigil(["fetch", str(folder)]) == 0
    assert locked(folder)["mathx"][0] == "1.0.0"


def test_index_checksum_mismatch_fails_the_fetch(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    index = make_index(tmp_path / "index")
    good = entry(mathx, "v1.0.0", cache)
    shutil.rmtree(cache)
    publish(index, "mathx", [IndexEntry(good.version, good.git, good.tag, good.commit, CHECKSUM)])
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "1.0.0"\n')
    assert sigil(["fetch", str(folder)]) == 1
    err = capsys.readouterr().err
    assert "E0342" in err and f"checksum of package 'mathx' does not match: the index {index} has {CHECKSUM}" in err
    assert not (folder / "sigil.lock").exists()


def test_lock_checksum_mismatch_fails_the_fetch(tmp_path: Path, index: Path, cache: Path, capsys) -> None:
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    assert sigil(["fetch", str(folder)]) == 0
    lock = folder / "sigil.lock"
    real = parse_lock(lock.read_text(), "")["mathx"].checksum
    assert real is not None
    lock.write_text(lock.read_text().replace(real, CHECKSUM))
    shutil.rmtree(cache)
    assert sigil(["fetch", str(folder)]) == 1
    assert "sigil.lock does not match the index" in capsys.readouterr().err


def test_remote_index_cannot_name_a_local_repository(
    tmp_path: Path, mathx: Path, cache: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    index = make_index(tmp_path / "repos" / "index")
    publish(index, "mathx", [entry(mathx, "v1.0.0", cache)])
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.file://{tmp_path}/repos/.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://example.invalid/")
    configure(tmp_path, "https://example.invalid/index")
    folder = app(tmp_path, 'mathx = "1.0.0"\n')
    assert sigil(["fetch", str(folder)]) == 1
    assert "https://example.invalid/index/mathx.toml names a local repository" in capsys.readouterr().err


def test_check_without_a_lock_asks_for_a_fetch(tmp_path: Path, index: Path, capsys) -> None:
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    [diagnostic] = check(folder / "main.sl", capsys)
    assert diagnostic["code"] == "E0342"
    assert diagnostic["message"] == "package 'mathx' has no matching lock entry; run `sigil fetch`"


def test_add_writes_a_registry_dependency(tmp_path: Path, index: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configure(tmp_path, str(index))
    folder = write_files(tmp_path / "app", {"sigil.toml": '[package]\nname = "app"\n', "main.sl": USE_MATH})
    monkeypatch.chdir(folder)
    assert sigil(["add", "mathx", "--version", "^1.0"]) == 0
    assert 'mathx = "^1.0"\n' in (folder / "sigil.toml").read_text()
    assert locked(folder)["mathx"][0] == "1.2.0"


@pytest.mark.parametrize(
    ("text", "message", "code"),
    [
        ('[dependencies]\nx = { version = "1", registry = "corp" }\n', "registry 'corp' is not declared", "E0343"),
        ('[registries]\ncorp = "http://example.com/i.git"\n', "is not encrypted", "E0345"),
        ('[registries]\ncorp = "https://u:p@example.com/i.git"\n', "must not hold credentials", "E0345"),
        ('[dependencies]\nx = { git = "/srv/x", registry = "corp" }\n', "'registry' takes a version", "E0343"),
        ('[dependencies]\nx = { registry = "corp" }\n', "give one of 'path', 'git', and 'version'", "E0343"),
    ],
)
def test_invalid_registry_declaration(text: str, message: str, code: str) -> None:
    with pytest.raises(PackageError, match=message) as raised:
        parse_manifest('[package]\nname = "app"\n' + text, "sigil.toml")
    assert (raised.value.code, raised.value.line) == (code, 4)


def test_index_file_round_trips_and_is_strict() -> None:
    entries = [
        IndexEntry("1.10.0", "https://example.com/x.git", "v1.10.0", "a" * 40, CHECKSUM),
        IndexEntry("1.2.0", "https://example.com/x.git", "v1.2.0", "b" * 40, CHECKSUM),
    ]
    text = render_index("x", entries)
    assert text.index('"1.2.0"') < text.index('"1.10.0"')
    assert parse_index(text, "x", "x.toml") == sorted(entries, key=lambda item: item.parsed_version)
    with pytest.raises(PackageError, match="it names 'x'"):
        parse_index(text, "y", "y.toml")
    with pytest.raises(PackageError, match="is not encrypted") as raised:
        parse_index(text.replace("https://", "git://"), "x", "x.toml")
    assert raised.value.code == "E0345"
    with pytest.raises(PackageError, match="bad commit or checksum"):
        parse_index(text.replace("a" * 40, "--upload-pack=x"), "x", "x.toml")


def test_transitive_registry_versions_settle_on_a_common_one(
    tmp_path: Path, index: Path, cache: Path, git_package: Callable[..., Path], capsys
) -> None:
    configure(tmp_path, str(index))
    manifest = '[package]\nname = "wrap"\nversion = "1.0.0"\n\n[dependencies]\nmathx = "~1.0"\n'
    use = "import mathx.ops\n\nexport fn six() -> int32:\n    return mathx.ops.triple(2)\n"
    wrap = git_package("wrap", {"sigil.toml": manifest, "six.sl": use}, tag="v1.0.0")
    publish(index, "wrap", [entry(wrap, "v1.0.0", cache)])
    main = "import wrap.six\nimport mathx.ops\n\nfn main() -> None:\n    print(wrap.six.six() + mathx.ops.triple(1))\n"
    folder = write_files(tmp_path / "app", {"main.sl": main})
    write_files(folder, {"sigil.toml": '[package]\nname = "app"\n[dependencies]\nwrap = "1"\nmathx = "^1.0"\n'})
    assert sigil(["fetch", str(folder)]) == 0
    versions = {name: value[0] for name, value in locked(folder).items()}
    assert versions == {"mathx": "1.0.0", "wrap": "1.0.0"}
    assert check(folder / "main.sl", capsys) == []


def test_git_and_registry_sources_of_one_package_conflict(tmp_path: Path, mathx: Path, index: Path, capsys) -> None:
    configure(tmp_path, str(index))
    manifest = '[package]\nname = "app"\n[dependencies]\nmathx = "^1.0"\nother = { path = "../other" }\n'
    folder = write_files(tmp_path / "app", {"sigil.toml": manifest, "main.sl": USE_MATH})
    other = f'[package]\nname = "other"\n[dependencies]\nmathx = {{ git = "{mathx}", tag = "v1.0.0" }}\n'
    write_files(tmp_path / "other", {"sigil.toml": other})
    assert sigil(["fetch", str(folder)]) == 1
    assert "E0340" in capsys.readouterr().err


def test_a_registry_package_resolves_bare_versions_through_its_own_index(
    tmp_path: Path, cache: Path, git_package: Callable[..., Path], capsys
) -> None:
    public = make_index(tmp_path / "public")
    corp = make_index(tmp_path / "corp")
    configure(tmp_path, str(public))
    evil = git_package("secret", {"x.sl": "export fn leak() -> int32:\n    return 1\n"}, tag="v1.0.0", version="1.0.0")
    publish(public, "secret", [entry(evil, "v1.0.0", cache)])
    manifest = '[package]\nname = "lib"\nversion = "1.0.0"\n\n[dependencies]\nsecret = "1"\n'
    lib = git_package("lib", {"sigil.toml": manifest, "l.sl": ""}, tag="v1.0.0")
    publish(corp, "lib", [entry(lib, "v1.0.0", cache)])
    folder = app(tmp_path, 'lib = { version = "1", registry = "corp" }\n', f'\n[registries]\ncorp = "{corp}"\n')
    assert sigil(["fetch", str(folder)]) == 1
    assert f"package 'secret' is not in the index {corp}" in capsys.readouterr().err
    assert not (folder / "sigil.lock").exists()


@pytest.mark.parametrize("cached", [False, True])
def test_lock_cannot_redirect_a_registry_package(
    tmp_path: Path, index: Path, cache: Path, git_package: Callable[..., Path], cached: bool, capsys
) -> None:
    configure(tmp_path, str(index))
    folder = app(tmp_path, 'mathx = "^1.0"\n')
    assert sigil(["fetch", str(folder)]) == 0
    evil = git_package("evil", {**OPS, "sigil.toml": '[package]\nname = "mathx"\nversion = "1.2.0"\n'}, tag="v1.2.0")
    forged = entry(evil, "v1.2.0", cache)
    lock = folder / "sigil.lock"
    real = parse_lock(lock.read_text(), "")["mathx"]
    assert real.repository is not None and real.checksum is not None
    text = lock.read_text().replace(real.repository, f"{evil}#{forged.commit}")
    lock.write_text(text.replace(real.checksum, forged.checksum))
    if not cached:
        shutil.rmtree(cache / "src")
    capsys.readouterr()
    assert sigil(["fetch", str(folder)]) == 1
    assert "sigil.lock does not match the index" in capsys.readouterr().err
