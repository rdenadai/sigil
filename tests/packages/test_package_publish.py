"""`sigil publish`: validate a tagged package and commit its entry into a local clone of an index."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.packages.git import cache_root, run_git
from src.packages.registry import parse_index
from tests.packages.commands import sigil
from tests.packages.conftest import GIT_SKIP, git, write_files
from tests.packages.test_package_registry import OPS, USE_MATH, configure, locked, make_index

# docs/examples/02-intermediate/21-packages/main.sl: publishing a package to a registry index.
pytestmark = GIT_SKIP


@pytest.fixture(autouse=True)
def identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Publishing commits into the index, which needs an author; the user's git config is not read in tests.

    A published package names a remote URL; git maps it to the test repositories, as a user's config could.
    """
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.file://{tmp_path}/repos/.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://example.invalid/")


@pytest.fixture
def mathx(git_package: Callable[..., Path]) -> Path:
    return git_package("mathx", OPS, tag="v1.0.0", version="1.0.0")


def test_publish_commits_an_entry_that_consumers_can_fetch(
    tmp_path: Path, mathx: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index = make_index(tmp_path / "index")
    assert sigil(["publish", str(mathx), "--index", str(index), "--git", f"https://example.invalid/{mathx.name}"]) == 0
    assert f"Push it with: git -C {index} push" in capsys.readouterr().out
    assert git(index, "log", "-1", "--format=%s") == "publish mathx 1.0.0"
    [entry] = parse_index((index / "mathx.toml").read_text(), "mathx", "mathx.toml")
    assert (entry.version, entry.tag, entry.git) == ("1.0.0", "v1.0.0", "https://example.invalid/mathx")
    assert entry.commit == git(mathx, "rev-parse", "HEAD")
    configure(tmp_path, str(index))
    app = write_files(
        tmp_path / "app",
        {"sigil.toml": '[package]\nname = "app"\n[dependencies]\nmathx = "1.0"\n', "main.sl": USE_MATH},
    )
    assert sigil(["fetch", str(app)]) == 0
    assert locked(app)["mathx"][0] == "1.0.0"


def test_a_version_is_published_once(tmp_path: Path, mathx: Path, capsys) -> None:
    index = make_index(tmp_path / "index")
    assert sigil(["publish", str(mathx), "--index", str(index), "--git", f"https://example.invalid/{mathx.name}"]) == 0
    assert sigil(["publish", str(mathx), "--index", str(index), "--git", f"https://example.invalid/{mathx.name}"]) == 1
    assert "mathx 1.0.0 is already in the index; versions are immutable" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda repo: (repo / "new.sl").write_text(""), "working tree is not clean"),
        (lambda repo: git(repo, "tag", "-d", "v1.0.0"), "HEAD must carry the tag v1.0.0"),
        (lambda repo: git(repo, "commit", "--quiet", "--allow-empty", "-m", "later"), "HEAD must carry the tag"),
    ],
)
def test_publish_needs_a_clean_tagged_head(
    tmp_path: Path, mathx: Path, change: Callable[[Path], object], message: str, capsys
) -> None:
    index = make_index(tmp_path / "index")
    change(mathx)
    assert sigil(["publish", str(mathx), "--index", str(index), "--git", f"https://example.invalid/{mathx.name}"]) == 1
    assert message in capsys.readouterr().err
    assert not (index / "mathx.toml").exists()


def test_publish_refuses_path_dependencies_and_insecure_urls(
    tmp_path: Path, git_package: Callable[..., Path], capsys
) -> None:
    index = make_index(tmp_path / "index")
    manifest = '[package]\nname = "bad"\nversion = "1.0.0"\n\n[dependencies]\nlib = { path = "../lib" }\n'
    bad = git_package("bad", {**OPS, "sigil.toml": manifest}, tag="v1.0.0")
    assert sigil(["publish", str(bad), "--index", str(index), "--git", f"https://example.invalid/{bad.name}"]) == 1
    assert "dependency 'lib' names a local folder" in capsys.readouterr().err
    good = git_package("good", OPS, tag="v1.0.0", version="1.0.0")
    assert sigil(["publish", str(good), "--index", str(index), "--git", "http://example.com/good.git"]) == 1
    assert (
        "error[E0345]: package URL: git URL 'http://example.com/good.git' is not encrypted" in capsys.readouterr().err
    )
    assert sigil(["publish", str(good), "--index", str(index)]) == 1
    assert "origin" in capsys.readouterr().err


def test_publish_stops_when_a_source_file_does_not_check(
    tmp_path: Path, git_package: Callable[..., Path], capsys
) -> None:
    index = make_index(tmp_path / "index")
    broken = git_package("broken", {"ops.sl": "export fn f() -> int32:\n    return 'text'\n"}, tag="v0.1.0")
    assert (
        sigil(["publish", str(broken), "--index", str(index), "--git", f"https://example.invalid/{broken.name}"]) == 1
    )
    assert not (index / "broken.toml").exists()


def test_publish_to_a_named_registry_clones_it(tmp_path: Path, git_package: Callable[..., Path], capsys) -> None:
    index = make_index(tmp_path / "index")
    manifest = f'[package]\nname = "mathx"\nversion = "1.0.0"\n\n[registries]\nwork = "{index}"\n'
    mathx = git_package("mathx", {**OPS, "sigil.toml": manifest}, tag="v1.0.0")
    assert sigil(["publish", str(mathx), "--index", "work", "--git", f"https://example.invalid/{mathx.name}"]) == 0
    [clone] = list((cache_root() / "index").iterdir())
    assert git(clone, "log", "-1", "--format=%s") == "publish mathx 1.0.0"
    assert not (index / "mathx.toml").exists()
    assert f"Push it with: git -C {clone} push" in capsys.readouterr().out
    assert sigil(["publish", str(mathx), "--index", "nowhere", "--git", f"https://example.invalid/{mathx.name}"]) == 1
    assert "'nowhere' is neither a folder nor a registry" in capsys.readouterr().err


def test_publish_with_tests_stops_when_a_test_fails(tmp_path: Path, git_package: Callable[..., Path], capsys) -> None:
    index = make_index(tmp_path / "index")
    failing = {"ops.sl": "fn one() -> int32:\n    return 1\n\ntest 'one is two':\n    assert_eq(one(), 2)\n"}
    flaky = git_package("flaky", failing, tag="v0.1.0")
    assert sigil(["publish", str(flaky), "--index", str(index), "--git", f"https://example.invalid/{flaky.name}"]) == 0
    git(index, "reset", "--quiet", "--hard", "HEAD~1")
    assert (
        sigil(
            ["publish", str(flaky), "--index", str(index), "--git", f"https://example.invalid/{flaky.name}", "--test"]
        )
        == 1
    )
    assert not (index / "flaky.toml").exists()


def test_publish_checks_the_tagged_commit_and_writes_nothing_into_the_repository(
    tmp_path: Path, git_package: Callable[..., Path]
) -> None:
    index = make_index(tmp_path / "index")
    git_package("lib", {"l.sl": "export fn one() -> int32:\n    return 1\n"}, tag="v1.0.0", version="1.0.0")
    manifest = (
        '[package]\nname = "app"\nversion = "1.0.0"\n\n[dependencies]\nlib = { git = "https://example.invalid/lib" }\n'
    )
    use = "import lib.l\n\nexport fn two() -> int32:\n    return lib.l.one() + 1\n"
    files = {"sigil.toml": manifest, "ops.sl": use, ".gitignore": "scratch.sl\n"}
    app = git_package("app", files, tag="v1.0.0")
    # An ignored file is in the working tree but not in the commit that consumers fetch.
    (app / "scratch.sl").write_text("fn broken() -> int32:\n    return 'text'\n")
    assert sigil(["publish", str(app), "--index", str(index), "--git", "https://example.invalid/app"]) == 0
    assert not (app / "sigil.lock").exists()
    assert git(app, "status", "--porcelain") == ""


@pytest.mark.parametrize("scheme", ["", "file://"])
def test_publish_refuses_a_local_package_url_for_any_index(tmp_path: Path, mathx: Path, scheme: str, capsys) -> None:
    index = make_index(tmp_path / "index")
    assert sigil(["publish", str(mathx), "--index", str(index), "--git", f"{scheme}{mathx}"]) == 1
    assert "cannot list the local repository" in capsys.readouterr().err
    assert not (index / "mathx.toml").exists()


def test_git_never_follows_http_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def record(command: list[str], **options: object) -> SimpleNamespace:
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", record)
    run_git("ls-remote", "--", "https://example.invalid/x")
    assert "http.followRedirects=false" in calls[0]


def test_a_version_is_yanked_and_offered_again(tmp_path: Path, mathx: Path, capsys) -> None:
    index = make_index(tmp_path / "index")
    command = ["publish", str(mathx), "--index", str(index)]
    assert sigil([*command, "--git", "https://example.invalid/mathx"]) == 0
    first = (index / "mathx.toml").read_text()
    (mathx / "draft.sl").write_text("")  # A yank says nothing about the working tree.
    assert sigil([*command, "--yank", "1.0.0"]) == 0
    assert "Yanked mathx 1.0.0" in capsys.readouterr().out
    assert (index / "mathx.toml").read_text() == first + "yanked = true\n"
    assert git(index, "log", "-1", "--format=%s") == "yank mathx 1.0.0"
    assert sigil([*command, "--unyank", "1.0.0"]) == 0
    assert (index / "mathx.toml").read_text() == first
    assert git(index, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--yank", "9.0.0"], "mathx 9.0.0 is not in the index"),
        (["--unyank", "1.0.0"], "mathx 1.0.0 is not yanked"),
        (["--yank", "1.0.0", "--test"], "--git and --test do not apply to --yank and --unyank"),
    ],
)
def test_a_yank_that_changes_nothing_is_an_error(
    tmp_path: Path, mathx: Path, options: list[str], message: str, capsys
) -> None:
    index = make_index(tmp_path / "index")
    command = ["publish", str(mathx), "--index", str(index)]
    assert sigil([*command, "--git", "https://example.invalid/mathx"]) == 0
    assert sigil([*command, *options]) == 1
    assert message in capsys.readouterr().err


def test_a_yanked_version_cannot_be_published_again(tmp_path: Path, mathx: Path, capsys) -> None:
    index = make_index(tmp_path / "index")
    command = ["publish", str(mathx), "--index", str(index)]
    assert sigil([*command, "--git", "https://example.invalid/mathx"]) == 0
    assert sigil([*command, "--yank", "1.0.0"]) == 0
    assert sigil([*command, "--git", "https://example.invalid/mathx"]) == 1
    assert "versions are immutable" in capsys.readouterr().err


def test_a_package_whose_modules_import_each_other_is_published(
    tmp_path: Path, git_package: Callable[..., Path]
) -> None:
    modules = {
        "inner.sl": "export let value = 1\n",
        "ops.sl": "import mathx.inner\n\nexport let two = mathx.inner.value * 2\n",
    }
    repository = git_package("mathx", modules, tag="v1.0.0", version="1.0.0")
    index = make_index(tmp_path / "index")
    assert sigil(["publish", str(repository), "--index", str(index), "--git", "https://example.invalid/mathx"]) == 0
