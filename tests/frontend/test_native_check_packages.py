"""Verify standalone check across modules, packages and registries."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from src.packages.git import tree_checksum
from src.packages.lock import LockEntry, render_lock
from tests.frontend.native_check import run_check


def test_native_project_root_and_package_modules(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "project"
    (project / "app").mkdir(parents=True)
    (project / "lib").mkdir()
    (project / "sigil.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\n')
    entry = project / "app/start.sl"
    entry.write_text("module demo.app.start\nfrom demo.lib.util import count\nfn main():\n    print(count())\n")
    utility = project / "lib/util.sl"
    utility.write_text("module demo.lib.util\nexport fn count() -> int32:\n    return 7\n")
    names = sorted(project.rglob("*"))

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry.relative_to(tmp_path)))
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == []
    assert sorted(project.rglob("*")) == names

    utility.write_text("module demo.lib.util\nexport fn count() -> int32:\n    let x = )\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert main(["check", "--format=json", str(entry)]) == 0
    assert json.loads(result.stdout) == json.loads(capsys.readouterr().out)


def test_native_manifest_diagnostic_keeps_the_entry_syntax_errors(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = tmp_path / "start.sl"
    entry.write_text("fn main():\n    let x = )\n")
    (tmp_path / "sigil.toml").write_text('[ package ] # answer\n  name = "wrong-name"\n')

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (result.returncode, result.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    assert json.loads(result.stdout) == json.loads(capsys.readouterr().out)


def test_native_project_refuses_an_owned_symlinked_manifest(native_check_binary: Path, tmp_path: Path) -> None:
    entry = tmp_path / "start.sl"
    entry.write_text("fn main():\n    pass\n")
    actual = tmp_path / "actual.toml"
    actual.write_text('[package]\nname = "demo"\n')
    manifest = tmp_path / "sigil.toml"
    manifest.symlink_to(actual)

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (result.returncode, result.stderr) == (0, "")
    [issue] = json.loads(result.stdout)["diagnostics"]
    assert issue["file"] == str(manifest)
    assert issue["message"] == f"refusing to follow symlink '{manifest}'"


def test_native_package_checks_imports_already_loaded_as_local_modules(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = tmp_path / "start.sl"
    entry.write_text("import standalone\nimport demo.helper\n")
    (tmp_path / "sigil.toml").write_text('[package]\nname = "demo"\n')
    (tmp_path / "standalone.sl").write_text("module standalone\n")
    (tmp_path / "helper.sl").write_text("module demo.helper\nimport standalone\n")

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert main(["check", "--format=json", str(entry)]) == 0
    diagnostics = json.loads(result.stdout)
    assert [item["code"] for item in diagnostics["diagnostics"]] == ["E0341"]
    assert diagnostics == json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("transitive", None),
        ("path_alias", None),
        ("missing", "E0343"),
        ("wrong_name", "E0343"),
        ("symlink_manifest", "E0343"),
        ("local_shadow", "E0339"),
        ("conflict", "E0340"),
        ("indirect_import", "E0341"),
        ("missing_module", "E0387"),
    ],
)
def test_native_path_dependency_graph(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, wrap, words = (tmp_path / name for name in ("app", "wrap", "words"))
    for folder in (app, wrap, words):
        folder.mkdir()
    top = 'wrap = { path = "../wrap" }\n'
    nested = 'words = { path = "../words" }\n'
    app_source = "import wrap.api\nfn main():\n    print(wrap.api.banner())\n"
    words_name = "words"
    wrap_source = "module wrap.api\nimport words.piece\nexport fn banner() -> string:\n    return words.piece.text()\n"
    if scenario == "path_alias":
        (tmp_path / "words_alias").symlink_to(words, target_is_directory=True)
        top += 'words = { path = "../words_alias" }\n'
    elif scenario == "missing":
        nested = nested.replace("../words", "../absent")
    elif scenario == "wrong_name":
        words_name = "other"
    elif scenario == "local_shadow":
        top += nested
        (app / "words").mkdir()
        app_source = "import words.piece\n" + app_source
    elif scenario == "conflict":
        other = tmp_path / "other"
        other.mkdir()
        (other / "sigil.toml").write_text('[package]\nname = "words"\n')
        top += nested
        nested = nested.replace("../words", "../other")
    elif scenario == "indirect_import":
        app_source = "import words.piece\n" + app_source
    elif scenario == "missing_module":
        wrap_source = wrap_source.replace("words.piece", "words.missing")

    entry = app / "start.sl"
    entry.write_text(app_source)
    (app / "sigil.toml").write_text('[package]\nname = "app"\n\n[dependencies]\n' + top)
    (wrap / "sigil.toml").write_text('[package]\nname = "wrap"\n\n[dependencies]\n' + nested)
    (wrap / "api.sl").write_text(wrap_source)
    manifest = words / "sigil.toml"
    if scenario == "symlink_manifest":
        original = words / "manifest.toml"
        original.write_text(f'[package]\nname = "{words_name}"\n')
        manifest.symlink_to(original)
    else:
        manifest.write_text(f'[package]\nname = "{words_name}"\n')
    (words / "piece.sl").write_text("module words.piece\nexport fn text() -> string:\n    return 'hello'\n")
    before = sorted(tmp_path.rglob("*"))

    native = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (native.returncode, native.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(native.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)
    assert sorted(tmp_path.rglob("*")) == before


@pytest.fixture
def locked_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    workspace = tmp_path / "workspace"
    member = workspace / "apps/tool"
    member.mkdir(parents=True)
    entry = member / "start.sl"
    entry.write_text("import demo.words\nfn main():\n    print(demo.words.hello())\n")
    (workspace / "sigil.toml").write_text('[workspace]\nmembers = ["apps/tool"]\n')
    (member / "sigil.toml").write_text(
        '[package]\nname = "tool"\n[dependencies]\n'
        'demo = { git = "https://example.invalid/demo", version = ">=1.2, <2" }\n'
    )
    cached = tmp_path / "tree"
    cached.mkdir()
    (cached / "sigil.toml").write_text('[package]\nname = "demo"\nversion = "1.3.0"\n')
    (cached / "words.sl").write_text("module demo.words\nexport fn hello() -> string:\n    return 'hello'\n")
    checksum = tree_checksum(cached)
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    source = cache / "sigil/src" / checksum.removeprefix("sha256v2:")
    source.parent.mkdir(parents=True)
    cached.rename(source)
    lock = workspace / "sigil.lock"
    commit = "a" * 40
    lock.write_text(render_lock([LockEntry("demo", "1.3.0", f"git+https://example.invalid/demo#{commit}", checksum)]))
    (member / "sigil.lock").write_text("version = 2\n")
    return entry, lock, source


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("locked", None),
        ("unlisted", "E0343"),
        ("nearest_unlisted", "E0343"),
        ("unrelated_parent", None),
        ("bad_root_lock", "E0343"),
        ("symlinked_lock", "E0343"),
        ("missing_lock", "E0342"),
        ("missing_cache", "E0342"),
        ("symlinked_cache", "E0342"),
        ("mismatched_version", "E0342"),
        ("invalid_checksum", "E0343"),
        ("legacy_checksum", "E0342"),
        ("missing_commit", "E0343"),
        ("duplicate_package", "E0343"),
    ],
)
def test_native_workspace_lock_selection_and_git_cache(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    locked_workspace: tuple[Path, Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    entry, lock, cached = locked_workspace
    if scenario == "unlisted":
        (lock.parent / "sigil.toml").write_text("[workspace]\nmembers = []\n")
    elif scenario == "nearest_unlisted":
        (entry.parent.parent / "sigil.toml").write_text("[workspace]\nmembers = []\n")
    elif scenario == "unrelated_parent":
        (entry.parent.parent / "sigil.toml").write_text("[package\n")
    elif scenario == "bad_root_lock":
        lock.write_text("version = 4\n")
    elif scenario == "symlinked_lock":
        actual = lock.with_suffix(".toml")
        lock.rename(actual)
        lock.symlink_to(actual)
    elif scenario == "missing_lock":
        lock.unlink()
    elif scenario in {"missing_cache", "symlinked_cache"}:
        moved = cached.with_name("moved")
        cached.rename(moved)
        if scenario == "symlinked_cache":
            cached.symlink_to(moved, target_is_directory=True)
    elif scenario == "mismatched_version":
        lock.write_text(lock.read_text().replace('version = "1.3.0"', 'version = "2.0.0"'))
    elif scenario == "invalid_checksum":
        lock.write_text(lock.read_text().replace(cached.name, "../outside"))
    elif scenario == "legacy_checksum":
        lock.write_text(lock.read_text().replace("sha256v2:", "sha256:"))
    elif scenario == "missing_commit":
        lock.write_text(lock.read_text().replace("#" + "a" * 40, ""))
    elif scenario == "duplicate_package":
        text = lock.read_text()
        lock.write_text(text + text[text.index("[[package]]") :])
    before = sorted(tmp_path.rglob("*"))

    native = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (native.returncode, native.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(native.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("default", None),
        ("named", None),
        ("inherited_mismatch", "E0342"),
        ("explicit_transitive", None),
        ("local_transitive", "E0343"),
        ("missing_default", "E0342"),
        ("invalid_default", "E0345"),
        ("unknown_named", "E0343"),
    ],
)
def test_native_registry_cache_uses_the_selected_index(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cache = tmp_path / "cache"
    config = tmp_path / "config" / "sigil"
    config.mkdir(parents=True)
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config.parent))

    private = "https://example.invalid/private"
    public = "https://example.invalid/public"
    selected = private
    requested = 'wrap = { version = "^1", registry = "inside" }\n'
    declared = f'[registries]\ninside = "{private}"\n'
    default = public
    nested = 'piece = "1"\n'
    nested_registries = ""
    piece_index = private
    if scenario in {"default", "missing_default", "invalid_default"}:
        requested, declared = 'wrap = "^1"\n', ""
        default = private if scenario == "default" else ""
        if scenario == "invalid_default":
            default = "http://example.invalid/index"
    if scenario == "inherited_mismatch":
        piece_index = public
    if scenario in {"explicit_transitive", "local_transitive"}:
        piece_index = public if scenario == "explicit_transitive" else "file:///srv/registry"
        nested_registries = f'[registries]\nexplicit = "{piece_index}"\n'
        nested = 'piece = { version = "1", registry = "explicit" }\n'
    if scenario == "unknown_named":
        declared = ""
    if default:
        (config / "config.toml").write_text(f'[registry]\nindex = "{default}"\n')

    entries = []
    for name, index, manifest, module, body in (
        (
            "wrap",
            selected,
            f'[package]\nname = "wrap"\n{nested_registries}\n[dependencies]\n{nested}',
            "ops.sl",
            "module wrap.ops\nfrom piece.text import hello\nexport fn wrap() -> string:\n    return hello()\n",
        ),
        (
            "piece",
            piece_index,
            '[package]\nname = "piece"\n',
            "text.sl",
            "module piece.text\nexport fn hello() -> string:\n    return 'registry'\n",
        ),
    ):
        tree = tmp_path / name
        tree.mkdir()
        (tree / "sigil.toml").write_text(manifest)
        (tree / module).write_text(body)
        checksum = tree_checksum(tree)
        target = cache / "sigil/src" / checksum.removeprefix("sha256v2:")
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.rename(target)
        entries.append(
            LockEntry(
                name,
                "1.1.0",
                f"registry+{index}#{'a' * 40}",
                checksum,
                f"https://example.invalid/{name}#{'b' * 40}",
            )
        )

    app = tmp_path / "app"
    app.mkdir()
    (app / "sigil.toml").write_text(f'[package]\nname = "app"\n{declared}\n[dependencies]\n{requested}')
    (app / "sigil.lock").write_text(render_lock(entries))
    entry = app / "start.sl"
    entry.write_text("from wrap.ops import wrap\nfn main():\n    print(wrap())\n")

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (result.returncode, result.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(result.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("locked", None),
        ("invalid_lock", "E0343"),
        ("missing_lock", "E0342"),
        ("missing_path", "E0343"),
        ("duplicate_block", "E0343"),
        ("unterminated_block", "E0343"),
        ("project_block", "E0343"),
    ],
)
def test_native_script_manifest_and_own_lock(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "sigil.toml").write_text('[package]\nname = "demo"\nversion = "1.0.0"\n')
    (tree / "text.sl").write_text("module demo.text\nexport fn hello() -> string:\n    return 'script'\n")
    checksum = tree_checksum(tree)
    target = cache / "sigil/src" / checksum.removeprefix("sha256v2:")
    target.parent.mkdir(parents=True)
    tree.rename(target)

    entry = tmp_path / "tool.sl"
    git = "https://example.invalid/demo"
    block = f'# /// sigil\n# [dependencies]\n# demo = {{ git = "{git}", version = "^1" }}\n# ///\n'
    if scenario == "duplicate_block":
        block += block
    elif scenario == "unterminated_block":
        block = block.removesuffix("# ///\n")
    elif scenario == "missing_path":
        block = '# /// sigil\n# [dependencies]\n# demo = { path = "absent" }\n# ///\n'
    elif scenario == "project_block":
        (tmp_path / "sigil.toml").write_text('[package]\nname = "app"\n')
    entry.write_text(
        "#!/usr/bin/env sigil\n# A script with a lockfile.\n\n" + block + "import demo.text\nprint(demo.text.hello())\n"
    )

    lock = tmp_path / "tool.sl.lock"
    if scenario == "invalid_lock":
        lock.write_text("version = 2\n")
    elif scenario != "missing_lock":
        lock.write_text(render_lock([LockEntry("demo", "1.0.0", f"git+{git}#{'a' * 40}", checksum)]))
    (tmp_path / "sigil.lock").write_text("version = 2\n")
    before = sorted(tmp_path.rglob("*"))

    result = run_check(native_check_binary, tmp_path, "--format=json", entry.name)
    assert (result.returncode, result.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(result.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    "url",
    ["we!ird@host:path", "git@h_bad:path", "git@host:-path", "git-user@host:path", ".git@host:path", "file:///path"],
)
def test_scp_like_dependency_matches_the_reference(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], url: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main():\n    print(42)\n", encoding="utf-8")
    (tmp_path / "sigil.toml").write_text(
        f'[package]\nname = "app"\n[dependencies]\ndemo = {{ git = "{url}", version = "^1" }}\n',
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", str(source))
    assert main(["check", "--format=json", str(source)]) == 0
    assert result.returncode == 0
    assert json.loads(result.stdout) == json.loads(capsys.readouterr().out)
    assert "we!ird" not in result.stdout


@pytest.mark.parametrize("url", ["https:///path", "ssh:///path"])
def test_network_dependency_requires_a_host(native_check_binary: Path, tmp_path: Path, url: str) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main():\n    print(42)\n", encoding="utf-8")
    (tmp_path / "sigil.toml").write_text(
        f'[package]\nname = "app"\n[dependencies]\ndemo = {{ git = "{url}", version = "^1" }}\n',
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", str(source))
    (issue,) = json.loads(result.stdout)["diagnostics"]
    assert issue["code"] == "E0343"
    assert "invalid git URL" in issue["message"]
