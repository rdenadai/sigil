"""Nested imports and exported storage. See docs/examples/02-intermediate/21-packages."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


def namespace_files(folder: Path) -> None:
    (folder / "pkg").mkdir()
    (folder / "pkg" / "state.sl").write_text(
        "export let count: int32 = 1\n"
        "export const fixed: int32 = 2\n"
        "export fn identity[T](value: T) -> T:\n    return value\n"
        "export record Pair:\n    n: int32\n"
    )
    (folder / "facade.sl").write_text("import pkg.state as store\nexport store\n")


@pytest.mark.e2e
@pytest.mark.parametrize(("imports", "path"), [("import pkg.state", "pkg.state"), ("import facade", "facade.store")])
def test_namespace_writes_and_callable_reads_share_storage(
    native_codegen: Path, tmp_path: Path, imports: str, path: str
) -> None:
    namespace_files(tmp_path)
    (tmp_path / "main.sl").write_text(
        f"{imports}\nfrom pkg.state import count as current\n"
        "fn main():\n"
        f"    let transform = {path}.identity[int32]\n"
        f"    {path}.count := transform(10)\n"
        f"    {path}.count += 2\n"
        f"    let old = {path}.count++\n"
        "    print(old)\n    print(current)\n"
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "12\n13\n", "")


@pytest.mark.e2e
def test_value_and_suffix_can_share_an_import(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "units.sl").write_text("export const m: int32 = 40\nexport literal m: int32 = $value\n")
    (tmp_path / "main.sl").write_text("from units import m as cm\nfn main():\n    print(cm + 2cm)\n")
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n", "")


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("import pkg.state\nfn main():\n    pkg.state.fixed++", "E0366"),
        ("import facade\nfn main():\n    facade.store.fixed := 0", "E0366"),
        ("import pkg.state\nfn main():\n    pkg.absent.count := 0", "E0362"),
        ("import pkg.state\nfn main():\n    pkg.state.absent := 0", "E0362"),
        ("import pkg.state as s\nfn main():\n    print(s.Pair)", "E0300"),
        ("from units import m as i", "E0383"),
        ("from units import m as _unit", "E0383"),
        ("from units import m\nfrom units import m\nfn main():\n    print(2m)", None),
        ("from units import m\nfrom other import m", "E0360"),
        ("from std.files.io import read_file", "E0362"),
        ("import std.files.io as io\nfn main():\n    io.write_file('a')", "E0362"),
        ("import std.concurrent.worker as w\nfn main():\n    let _ = w.spawn", "E0371"),
        ("from std.concurrent.worker import channel as make\nfn main():\n    let _ = make", "E0371"),
    ],
)
def test_namespace_diagnostics(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str, code: str | None
) -> None:
    namespace_files(tmp_path)
    for module in ("units", "other"):
        (tmp_path / f"{module}.sl").write_text("export literal m: int32 = $value\n")
    entry = tmp_path / "main.sl"
    entry.write_text(source + "\n")
    args = ["--format=json", str(entry)]
    assert main(["check", *args]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [item["code"] for item in expected] == ([] if code is None else [code])
    result = run_check(native_check_binary, tmp_path, *args)
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected
