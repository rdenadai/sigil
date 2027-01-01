"""Git dependencies: `sigil fetch`, `add`, `remove`, `update`, and `tree` with local repositories and a private cache."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from src.cli.command import main as reference_cli
from src.packages.git import git_environment, tree_checksum
from src.packages.lock import parse_lock
from tests.packages.commands import check_json, sigil
from tests.packages.conftest import GIT_SKIP, git, write_files

# docs/examples/02-intermediate/21-packages/main.sl: git dependencies, sigil.lock, and the package commands.
pytestmark = GIT_SKIP

MATH_V1 = {
    "ops.sl": "import mathx.inner\n\nexport fn triple(x: int32) -> int32:\n    return mathx.inner.add(x, x * 2)\n"
}
INNER = {"inner.sl": "export fn add(a: int32, b: int32) -> int32:\n    return a + b\n"}
USE_MATH = "import mathx.ops\n\nfn main() -> None:\n    print(mathx.ops.triple(5))\n"


@pytest.fixture
def mathx(git_package: Callable[..., Path]) -> Path:
    git_package("mathx", {**MATH_V1, **INNER}, tag="v1.0.0", version="1.0.0")
    git_package("mathx", {"extra.sl": ""}, tag="v1.2.0", version="1.2.0")
    return git_package("mathx", {"next.sl": ""}, tag="v2.0.0", version="2.0.0")


def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> str:
    """A remote URL for a test repository: git packages may not name local repositories."""
    git_config(monkeypatch, {f"url.file://{tmp_path}/repos/.insteadOf": "https://example.invalid/"})
    return f"https://example.invalid/{name}"


def app(tmp_path: Path, dependencies: str, main: str = USE_MATH) -> Path:
    manifest = f'[package]\nname = "app"\nversion = "0.1.0"\n\n[dependencies]\n{dependencies}'
    return write_files(tmp_path / "app", {"sigil.toml": manifest, "main.sl": main})


def lock(folder: Path) -> dict[str, tuple[str | None, str]]:
    entries = parse_lock((folder / "sigil.lock").read_text(), "sigil.lock")
    return {name: (entry.version, entry.source.split("#")[0]) for name, entry in entries.items()}


def check(entry: Path, capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    capsys.readouterr()
    assert check_json(entry) == 0
    return json.loads(capsys.readouterr().out)["diagnostics"]


def test_fetch_picks_the_highest_matching_tag_and_locks_it(
    tmp_path: Path, mathx: Path, cache: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    assert lock(folder) == {"mathx": ("1.2.0", f"git+file://{mathx}")}
    [tree] = list((cache / "src").iterdir())
    assert "sha256v2:" + tree.name == parse_lock((folder / "sigil.lock").read_text(), "")["mathx"].checksum
    assert sorted(path.name for path in tree.iterdir()) == ["extra.sl", "inner.sl", "ops.sl", "sigil.toml"]
    assert check(folder / "main.sl", capsys) == []


def test_lock_is_deterministic_and_kept_until_update(
    tmp_path: Path, mathx: Path, git_package: Callable[..., Path], capsys: pytest.CaptureFixture[str]
) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    first = (folder / "sigil.lock").read_bytes()
    git_package("mathx", {"later.sl": ""}, tag="v1.3.0", version="1.3.0")
    assert sigil(["fetch", str(folder)]) == 0
    assert (folder / "sigil.lock").read_bytes() == first
    assert sigil(["update", "--target", str(folder)]) == 0
    assert lock(folder)["mathx"][0] == "1.3.0"
    assert "Updated sigil.lock" in capsys.readouterr().err


def test_tag_and_rev_dependencies(tmp_path: Path, mathx: Path) -> None:
    commit = git(mathx, "rev-parse", "v1.0.0")
    folder = app(
        tmp_path,
        f'mathx = {{ git = "file://{mathx}", tag = "v1.0.0" }}\n',
    )
    assert sigil(["fetch", str(folder)]) == 0
    assert lock(folder) == {"mathx": ("1.0.0", f"git+file://{mathx}?tag=v1.0.0")}
    assert (folder / "sigil.lock").read_text().count(commit) == 1
    (folder / "sigil.toml").write_text(
        f'[package]\nname = "app"\n\n[dependencies]\nmathx = {{ git = "file://{mathx}", rev = "{commit[:10]}" }}\n'
    )
    assert sigil(["fetch", str(folder)]) == 0
    assert lock(folder) == {"mathx": ("1.0.0", f"git+file://{mathx}?rev={commit[:10]}")}


def test_changed_checksum_fails_instead_of_updating(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    lock_path = folder / "sigil.lock"
    text = lock_path.read_text()
    real = parse_lock(text, "")["mathx"].checksum
    assert real is not None
    lock_path.write_text(text.replace(real, "sha256v2:" + "0" * 64))
    capsys.readouterr()
    assert sigil(["fetch", str(folder)]) == 1
    assert "checksum of package 'mathx' changed" in capsys.readouterr().err
    assert "0" * 64 in lock_path.read_text()


def test_versions_shared_by_two_requirements(
    tmp_path: Path,
    mathx: Path,
    git_package: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    url = remote(tmp_path, monkeypatch, "mathx")
    # The first requirement alone picks 1.2.0; the second rules it out, so resolution settles on 1.0.0.
    wrap = git_package(
        "wrap",
        {"sigil.toml": f'[package]\nname = "wrap"\n\n[dependencies]\nmathx = {{ git = "{url}", version = "<1.2" }}\n'},
        tag="v0.1.0",
    )
    folder = app(
        tmp_path,
        f'mathx = {{ git = "{url}", version = "^1.0" }}\nwrap = {{ git = "file://{wrap}" }}\n',
    )
    assert sigil(["fetch", str(folder)]) == 0
    assert lock(folder)["mathx"][0] == "1.0.0"
    assert sigil(["tree", str(folder)]) == 0
    mathx_source = f"git+{url}#{git(mathx, 'rev-parse', 'v1.0.0')}"
    wrap_source = f"git+file://{wrap}#{git(wrap, 'rev-parse', 'v0.1.0')}"
    assert capsys.readouterr().out == (
        f"app 0.1.0\n  mathx 1.0.0 ({mathx_source})\n  wrap 0.1.0 ({wrap_source})\n    mathx 1.0.0 ({mathx_source})\n"
    )


def test_unsatisfiable_versions_conflict(tmp_path: Path, mathx: Path, git_package, monkeypatch, capsys) -> None:
    url = remote(tmp_path, monkeypatch, "mathx")
    wrap = git_package(
        "wrap",
        {"sigil.toml": f'[package]\nname = "wrap"\n\n[dependencies]\nmathx = {{ git = "{url}", version = "^2.0" }}\n'},
        tag="v0.1.0",
    )
    folder = app(tmp_path, f'mathx = {{ git = "{url}", version = "^1.0" }}\nwrap = {{ git = "file://{wrap}" }}\n')
    assert sigil(["fetch", str(folder)]) == 1
    error = capsys.readouterr().err
    assert "error[E0340]: version conflict for package 'mathx'" in error
    assert "<wrap>/sigil.toml:5" in error
    assert not (folder / "sigil.lock").exists()


def test_git_package_cannot_use_path_dependencies(tmp_path: Path, git_package, capsys) -> None:
    bad = git_package("bad", {"sigil.toml": '[package]\nname = "bad"\n\n[dependencies]\nx = { path = "/etc" }\n'})
    folder = app(tmp_path, f'bad = {{ git = "file://{bad}", rev = "HEAD" }}\n', "fn main() -> None:\n    print(1)\n")
    assert sigil(["fetch", str(folder)]) == 1
    assert "a git package cannot have the path dependency 'x'" in capsys.readouterr().err


def test_no_matching_tag(tmp_path: Path, mathx: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^3.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 1
    assert "no vX.Y.Z tag" in capsys.readouterr().err


def test_changed_cached_tree_fails_online_use(tmp_path: Path, mathx: Path, cache: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", tag = "v1.0.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    [tree] = list((cache / "src").iterdir())
    (tree / "ops.sl").write_text("export fn triple(x: int32) -> int32:\n    return 0\n")
    capsys.readouterr()
    assert sigil(["fetch", str(folder)]) == 1
    assert f"the cached files of package 'mathx' at {tree} do not match" in capsys.readouterr().err
    assert check(folder / "main.sl", capsys) == []


def test_check_reports_a_locked_package_missing_from_the_cache(
    tmp_path: Path, mathx: Path, cache: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    for tree in (cache / "src").iterdir():
        tree.rename(cache / tree.name)
    [diagnostic] = check(folder / "main.sl", capsys)
    assert diagnostic["code"] == "E0342"
    assert diagnostic["message"] == "package 'mathx' is not fetched; run `sigil fetch`"
    assert not any((cache / "src").iterdir())


def test_check_accepts_two_requirements_of_a_package_that_is_not_locked(tmp_path: Path, mathx: Path, capsys) -> None:
    needs = f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n'
    write_files(tmp_path, {"wrap/sigil.toml": f'[package]\nname = "wrap"\n\n[dependencies]\n{needs}'})
    folder = app(tmp_path, f'{needs}wrap = {{ path = "../wrap" }}\n')
    [diagnostic] = check(folder / "main.sl", capsys)
    assert diagnostic["message"] == "package 'mathx' has no matching lock entry; run `sigil fetch`"


def test_add_and_remove_edit_the_manifest(
    tmp_path: Path, mathx: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = app(tmp_path, "", "fn main() -> None:\n    print(1)\n")
    write_files(tmp_path, {"greet/sigil.toml": '[package]\nname = "greet"\n'})
    (folder / "sub").mkdir()
    monkeypatch.chdir(folder / "sub")
    assert sigil(["add", "mathx", "--git", f"file://{mathx}", "--version", "^1.0"]) == 0
    assert sigil(["add", "greet", "--path", "../../greet"]) == 0
    manifest = (folder / "sigil.toml").read_text()
    assert f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n' in manifest
    assert 'greet = { path = "../greet" }\n' in manifest
    assert lock(folder) == {"greet": (None, "path+../greet"), "mathx": ("1.2.0", f"git+file://{mathx}")}
    assert sigil(["remove", "mathx"]) == 0
    assert "mathx" not in (folder / "sigil.toml").read_text()
    assert lock(folder) == {"greet": (None, "path+../greet")}
    capsys.readouterr()
    assert sigil(["add", "nope", "--git", f"file://{tmp_path}/missing"]) == 1
    assert "cannot fetch package 'nope'" in capsys.readouterr().err
    assert "nope" not in (folder / "sigil.toml").read_text()


def test_tree_checksum_covers_the_executable_bit_and_link_targets(tmp_path: Path) -> None:
    plain = write_files(tmp_path / "plain", {"run.sh": "echo hi\n"})
    executable = write_files(tmp_path / "executable", {"run.sh": "echo hi\n"})
    (executable / "run.sh").chmod(0o755)
    assert tree_checksum(plain) != tree_checksum(executable)
    assert tree_checksum(plain).startswith("sha256v2:")
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "run.sh").symlink_to("echo hi\n")
    assert len({tree_checksum(plain), tree_checksum(linked)}) == 2


def test_lock_with_the_older_checksum_is_locked_again(tmp_path: Path, mathx: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", tag = "v1.0.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    lock_path = folder / "sigil.lock"
    current = lock_path.read_text()
    entry = parse_lock(current, "")["mathx"]
    assert entry.checksum is not None
    lock_path.write_text(current.replace(entry.checksum, "sha256:" + "0" * 64))
    [diagnostic] = check(folder / "main.sl", capsys)
    assert diagnostic["message"] == "sigil.lock uses an older checksum format; run `sigil fetch` to lock it again"
    assert sigil(["fetch", str(folder)]) == 0
    assert lock_path.read_text() == current


def test_option_like_sources_never_reach_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    marker = tmp_path / "pwned"
    folder = app(tmp_path, f'x = {{ git = "--upload-pack=touch {marker}" }}\n')
    assert sigil(["fetch", str(folder)]) == 1
    assert "invalid git URL" in capsys.readouterr().err
    monkeypatch.chdir(folder)
    assert sigil(["add", "y", "--git", f"--upload-pack=touch {marker}"]) == 1
    assert not marker.exists()


def test_tree_checksum_ignores_git_metadata_and_order(tmp_path: Path, mathx: Path) -> None:
    copy = write_files(tmp_path / "copy", {})
    for path in sorted(mathx.rglob("*"), reverse=True):
        relative = path.relative_to(mathx)
        if relative.parts[0] != ".git" and path.is_file():
            write_files(copy, {str(relative): path.read_text()})
    assert tree_checksum(mathx) == tree_checksum(copy)
    (copy / "next.sl").write_text("changed")
    assert tree_checksum(mathx) != tree_checksum(copy)


def test_script_lock_sits_next_to_the_script(tmp_path: Path, mathx: Path, capsys) -> None:
    script = tmp_path / "tool.sl"
    script.write_text(
        f'# /// sigil\n# [dependencies]\n# mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n# ///\n' + USE_MATH
    )
    assert sigil(["fetch", str(script)]) == 0
    assert (tmp_path / "tool.sl.lock").is_file()
    assert check(script, capsys) == []


def test_symlinked_path_dependency_is_noted_and_locked_at_its_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = app(tmp_path, 'greet = { path = "vendor/greet" }\n', "fn main() -> None:\n    print(1)\n")
    write_files(tmp_path, {"greet/sigil.toml": '[package]\nname = "greet"\n'})
    (folder / "vendor").mkdir()
    (folder / "vendor/greet").symlink_to(tmp_path / "greet")
    assert sigil(["fetch", str(folder)]) == 0
    assert "warning: path dependency 'greet' follows a symlink to '../greet'" in capsys.readouterr().err
    assert 'source = "path+../greet"' in (tmp_path / "app/sigil.lock").read_text()
    assert check(folder / "main.sl", capsys) == []


def test_update_of_an_unknown_package_is_an_error(tmp_path: Path, mathx: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n')
    assert sigil(["update", "--target", str(folder), "mathx"]) == 0
    assert sigil(["update", "--target", str(folder), "nope"]) == 1
    assert "'nope' is not a dependency" in capsys.readouterr().err


def test_check_after_a_requirement_change_asks_for_a_fetch(tmp_path: Path, mathx: Path, capsys) -> None:
    folder = app(tmp_path, f'mathx = {{ git = "file://{mathx}", version = "^1.0" }}\n')
    assert sigil(["fetch", str(folder)]) == 0
    (folder / "sigil.toml").write_text(
        f'[package]\nname = "app"\n\n[dependencies]\nmathx = {{ git = "file://{mathx}", version = "^2.0" }}\n'
    )
    [diagnostic] = check(folder / "main.sl", capsys)
    assert diagnostic["message"] == "package 'mathx' has no matching lock entry; run `sigil fetch`"
    assert sigil(["fetch", str(folder)]) == 0
    assert lock(folder)["mathx"][0] == "2.0.0"


def test_symlink_out_of_a_package_is_not_extracted(tmp_path: Path, git_package, cache: Path, capsys) -> None:
    evil = git_package("evil", {})
    (evil / "escape").symlink_to("/etc/passwd")
    git(evil, "add", "--all")
    git(evil, "commit", "--quiet", "-m", "link")
    folder = app(tmp_path, f'evil = {{ git = "file://{evil}", rev = "HEAD" }}\n', "fn main() -> None:\n    print(1)\n")
    assert sigil(["fetch", str(folder)]) == 1
    assert "cannot fetch package 'evil'" in capsys.readouterr().err
    assert not (cache / "src").exists() or not any((cache / "src").iterdir())
    assert not any((cache / "tmp").iterdir())


def test_registry_dependency_without_an_index_fails_to_fetch(tmp_path: Path, capsys) -> None:
    folder = app(tmp_path, 'json = "0.5.1"\n', "fn main() -> None:\n    print(1)\n")
    assert sigil(["fetch", str(folder)]) == 1
    assert "no default package index is configured" in capsys.readouterr().err
    assert not (folder / "sigil.lock").exists()


def git_config(monkeypatch: pytest.MonkeyPatch, settings: dict[str, str]) -> None:
    """Give every git command these settings, as a user's global config would."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(settings)))
    for index, (key, value) in enumerate(settings.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{index}", key)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{index}", value)


def fetch_raw(tmp_path: Path, raw: Path, cache: Path) -> Path:
    folder = app(tmp_path, f'raw = {{ git = "file://{raw}" }}\n', "fn main() -> None:\n    print(1)\n")
    assert sigil(["fetch", str(folder)]) == 0
    [tree] = list((cache / "src").iterdir())
    return tree


def test_line_endings_do_not_follow_the_user_config(
    tmp_path: Path, git_package: Callable[..., Path], cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git_config(monkeypatch, {"core.eol": "crlf"})
    raw = git_package("raw", {".gitattributes": "* text=auto\n", "lines.txt": "a\nb\n"}, tag="v1.0.0")
    tree = fetch_raw(tmp_path, raw, cache)
    assert (tree / "lines.txt").read_bytes() == b"a\nb\n"


def test_export_subst_is_not_expanded(
    tmp_path: Path, git_package: Callable[..., Path], cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Expanded, `%(describe)` would change whenever the repository gets a new tag.
    files = {".gitattributes": "version.txt export-subst\n", "version.txt": "$Format:%(describe)$ $Format:%H$\n"}
    tree = fetch_raw(tmp_path, git_package("raw", files, tag="v1.0.0"), cache)
    assert (tree / "version.txt").read_text() == "$Format:%(describe)$ $Format:%H$\n"


def test_smudge_filters_do_not_run(
    tmp_path: Path, git_package: Callable[..., Path], cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "smudged"
    files = {".gitattributes": "*.txt filter=spy\n", "data.txt": "stored\n"}
    raw = git_package("raw", files, tag="v1.0.0")
    git_config(monkeypatch, {"filter.spy.smudge": f"touch {marker}; cat", "filter.spy.required": "true"})
    tree = fetch_raw(tmp_path, raw, cache)
    assert (tree / "data.txt").read_text() == "stored\n"
    assert not marker.exists()


def test_add_is_undone_when_the_cache_fails(
    tmp_path: Path, mathx: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = app(tmp_path, "", "fn main() -> None:\n    print(1)\n")
    before = (folder / "sigil.toml").read_bytes()
    (tmp_path / "not-a-folder").write_text("")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "not-a-folder"))
    monkeypatch.chdir(folder)
    assert sigil(["add", "mathx", "--git", f"file://{mathx}"]) == 1
    error = capsys.readouterr().err
    assert "error[E0342]: cannot fetch package 'mathx'" in error and "Traceback" not in error
    assert (folder / "sigil.toml").read_bytes() == before
    assert sorted(path.name for path in folder.iterdir()) == ["main.sl", "sigil.toml"]


# These two faults are injected into Python functions. The subprocess cases
# in test_native_package_commands exercise the same failures without mocks.
def test_interrupted_add_is_undone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    folder = app(tmp_path, "", "fn main() -> None:\n    print(1)\n")
    before = (folder / "sigil.toml").read_bytes()

    def interrupt(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("src.packages.commands.sync", interrupt)
    monkeypatch.chdir(folder)
    assert reference_cli(["add", "x", "--path", "."]) == 130
    assert (folder / "sigil.toml").read_bytes() == before


def test_fetch_reports_an_unwritable_lock_without_a_traceback(tmp_path: Path, monkeypatch, capsys) -> None:
    write_files(tmp_path, {"greet/sigil.toml": '[package]\nname = "greet"\n'})
    folder = app(tmp_path, 'greet = { path = "../greet" }\n', "fn main() -> None:\n    print(1)\n")

    def fail(*args: object) -> None:
        raise PermissionError("read-only")

    monkeypatch.setattr("src.packages.lock.os.replace", fail)
    assert reference_cli(["fetch", str(folder)]) == 1
    assert "Error: read-only" in capsys.readouterr().err
    assert sorted(path.name for path in folder.iterdir()) == ["main.sl", "sigil.toml"]


@pytest.mark.parametrize("scheme", ["file://", ""])
def test_git_package_cannot_use_local_git_dependencies(
    tmp_path: Path, mathx: Path, git_package: Callable[..., Path], scheme: str, capsys
) -> None:
    manifest = f'[package]\nname = "bad"\n\n[dependencies]\nmathx = {{ git = "{scheme}{mathx}" }}\n'
    bad = git_package("bad", {"sigil.toml": manifest})
    folder = app(tmp_path, f'bad = {{ git = "file://{bad}", rev = "HEAD" }}\n', "fn main() -> None:\n    print(1)\n")
    assert sigil(["fetch", str(folder)]) == 1
    assert "a fetched package cannot have the local git dependency 'mathx'" in capsys.readouterr().err


def test_ssh_never_prompts_unless_the_user_configured_it() -> None:
    assert git_environment({})["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes"
    assert git_environment({})["GIT_TERMINAL_PROMPT"] == "0"
    assert git_environment({"GIT_SSH_COMMAND": "ssh -i key"})["GIT_SSH_COMMAND"] == "ssh -i key"
    assert "GIT_SSH_COMMAND" not in git_environment({"GIT_SSH": "/usr/bin/plink"})
