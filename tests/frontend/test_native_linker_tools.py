"""The standalone linker must return control when a build tool stalls."""

from pathlib import Path
import shutil

import pytest

from tests.frontend.native_linker import invoke


@pytest.mark.e2e
def test_linker_timeout_and_missing_tool(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "probe.sl"
    driver = Path(__file__).resolve().parents[2] / "src/compiler/sigil/driver/native"
    shutil.copyfile(driver / "native_linker.sl", tmp_path / "native_linker.sl")
    source.write_text(
        """from native_linker import invoke_linker

async fn main():
    print(await invoke_linker('/bin/sleep', ['15'], seconds=1))
    print(await invoke_linker('missing-compiler-for-test', []))
    print(await invoke_linker('/bin/true', []))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["124", "1", "0"]
    assert result.stderr.splitlines() == [
        "Error: command /bin/sleep 15 timed out after 1s",
        "Command not found: missing-compiler-for-test",
    ]


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("program", "libraries"),
    [
        ("fn main():\n    print(42)", set()),
        ("async fn main():\n    print(42)", {"-luv"}),
        (
            """import std.files.gzip as gzip
fn main():
    let compressor = gzip.Compressor(level=4)
    print(compressor.finish())""",
            {"-lz"},
        ),
        (
            """import std.data.sqlite as sqlite
fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    try db.execute('CREATE TABLE notes (id INTEGER PRIMARY KEY)')
    return Ok(None)""",
            {"-lsqlite3", "-luv"},
        ),
        (
            """import std.files.digest as digest
fn main():
    print(digest.check_password('p', ''))""",
            {"-lssl", "-lcrypto"},
        ),
    ],
)
def test_linker_selects_runtime_libraries(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, program: str, libraries: set[str]
) -> None:
    _, env = standalone_linker
    env["XDG_CACHE_HOME"] = str(tmp_path / "cache")
    source = tmp_path / "app.sl"
    source.write_text(program + "\n", encoding="utf-8")
    log = tmp_path / "args"
    env["ARG_LOG"] = str(log)
    cc = Path(env["PATH"]) / "cc"
    env["REAL_CC"] = str(cc.resolve())
    cc.unlink()
    cc.write_text(
        """#!/bin/sh
printf '%s\\n' "$@" > "$ARG_LOG"
exec "$REAL_CC" "$@"
""",
        encoding="utf-8",
    )
    cc.chmod(0o700)
    optional = {"-luv", "-lssl", "-lcrypto", "-lsqlite3", "-lz"}
    for _ in range(2):
        result = invoke(standalone_linker, source, "run", str(source))
        assert result.returncode == 0, result.stderr
        assert optional.intersection(log.read_text().splitlines()) == libraries
        log.unlink()
