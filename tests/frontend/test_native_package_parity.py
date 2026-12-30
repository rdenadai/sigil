"""Workspace diagnostics from docs/examples/02-intermediate/21b-workspace."""

from pathlib import Path

import pytest

from src.cli.command import main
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
