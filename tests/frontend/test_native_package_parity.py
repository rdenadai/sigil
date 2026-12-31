"""Package and workspace parity for docs/examples/02-intermediate/21-packages and 21b-workspace."""

from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_linker import invoke
from tests.frontend.test_native_package_commands import native


@pytest.mark.parametrize(
    ("command", "problem"),
    [
        ("fetch", "missing"),
        ("tree", "duplicate"),
        ("update", "nested"),
        ("fetch", "absent_manifest"),
        ("tree", "invalid_dependency"),
    ],
)
def test_workspace_errors_point_to_the_declaring_manifest(
    native_codegen: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str, problem: str
) -> None:
    root = tmp_path / "workspace"
    app = root / "app"
    app.mkdir(parents=True)
    (app / "sigil.toml").write_text('[package]\nname = "app"\n')
    manifest = root / "sigil.toml"
    manifest.write_text('# project\n\n[workspace]\n# include both packages\nmembers = [\n  "app",\n  "libs/b",\n]\n')
    other = root / "libs/b/sigil.toml"
    if problem != "missing":
        other.parent.mkdir(parents=True)
    if problem == "duplicate":
        other.write_text('[package]\nname = "app"\n')
    elif problem == "nested":
        other.write_text("[workspace]\nmembers = []\n")
    elif problem == "invalid_dependency":
        other.write_text('[package]\nname = "b"\n[dependencies]\nstd = "1"\n')
    lock = root / "sigil.lock"
    original = b"# keep this lock\nversion = 1\n"
    lock.write_bytes(original)
    args = [command, "--target", str(app)] if command == "update" else [command, str(app)]
    assert main(args) == 1
    expected = capsys.readouterr()
    assert "error[E0343]" in expected.err
    if problem == "absent_manifest":
        assert f"package has no manifest '{other}'" in expected.err
    elif problem == "invalid_dependency":
        assert f"  --> {other}:4\n" in expected.err
    else:
        assert f"  --> {manifest}:5\n" in expected.err
    assert lock.read_bytes() == original

    result = native(native_codegen, *args)
    assert (result.returncode, result.stdout, result.stderr) == (1, expected.out, expected.err)
    assert lock.read_bytes() == original
    assert not (app / "sigil.lock").exists()


@pytest.fixture
def script_alias(tmp_path: Path) -> Path:
    actual = tmp_path / "real/work"
    actual.mkdir(parents=True)
    shortcut = tmp_path / "shortcut"
    shortcut.symlink_to(actual, target_is_directory=True)
    for parent, number in [(actual.parent, 42), (tmp_path, 99)]:
        dependency = parent / "greet"
        dependency.mkdir()
        (dependency / "sigil.toml").write_text(f'[package]\nname = "greet"\nversion = "1.0.{number}"\n')
        (dependency / "hello.sl").write_text(f"export fn answer() -> int64:\n    return {number}\n")
    script = shortcut / "app.sl"
    script.write_text(
        '# /// sigil\n# [dependencies]\n# greet = { path = "../greet" }\n# ///\n'
        "import greet.hello\nprint(greet.hello.answer())\n"
    )
    return script


def test_fetch_uses_the_real_script_directory_for_relative_dependencies(
    native_codegen: Path, script_alias: Path
) -> None:
    lock = script_alias.with_suffix(".sl.lock")
    assert main(["fetch", str(script_alias)]) == 0
    expected = lock.read_bytes()
    assert b'version = "1.0.42"' in expected
    assert b'source = "path+../greet"' in expected
    locked = native(native_codegen, "fetch", "--locked", str(script_alias))
    assert (locked.returncode, locked.stderr) == (0, "")
    assert lock.read_bytes() == expected
    lock.unlink()
    fetched = native(native_codegen, "fetch", str(script_alias))
    assert fetched.returncode == 0, fetched.stderr
    assert lock.read_bytes() == expected


@pytest.mark.e2e
def test_script_run_through_directory_alias_loads_the_locked_package(
    standalone_linker: tuple[Path, dict[str, str]], script_alias: Path
) -> None:
    assert main(["fetch", str(script_alias)]) == 0
    lock = script_alias.with_suffix(".sl.lock")
    expected = lock.read_bytes()
    result = invoke(standalone_linker, script_alias, "run", str(script_alias))
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n", "")
    assert lock.read_bytes() == expected


@pytest.mark.parametrize("declared", [True, False])
def test_script_fetch_distinguishes_empty_and_omitted_versions(
    native_codegen: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], declared: bool
) -> None:
    dependency = tmp_path / "greet"
    dependency.mkdir()
    version = 'version = ""\n'
    (dependency / "sigil.toml").write_text('[package]\nname = "greet"\n' + (version if declared else ""))
    script = tmp_path / "app.sl"
    script.write_text('# /// sigil\n# [dependencies]\n# greet = { path = "greet" }\n# ///\nprint(42)\n')
    lock = tmp_path / "app.sl.lock"
    lock.write_text('version = 1\n[[package]]\nname = "greet"\nsource = "path+greet"\n' + ("" if declared else version))
    original = lock.read_bytes()
    args = ["fetch", "--locked", str(script)]
    assert main(args) == 1
    expected = capsys.readouterr()
    assert "does not match the manifest" in expected.err
    denied = native(native_codegen, *args)
    assert (denied.returncode, denied.stderr) == (1, expected.err)
    assert lock.read_bytes() == original

    assert main(["fetch", str(script)]) == 0
    repaired = lock.read_bytes()
    assert (version.encode() in repaired) == declared
    lock.write_bytes(original)
    result = native(native_codegen, "fetch", str(script))
    assert result.returncode == 0, result.stderr
    assert lock.read_bytes() == repaired
    assert native(native_codegen, *args).returncode == 0
