"""Build and run programs through the standalone compiler and the system linker."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture
def standalone_linker(native_codegen: Path, tmp_path: Path) -> tuple[Path, dict[str, str]]:
    archive = Path(os.environ.get("SIGIL_RUNTIME_ARCHIVE", f"{native_codegen.resolve()}.runtime.a")).resolve()
    if not archive.is_file():
        pytest.skip("requires a native compiler bootstrapped with --with-runtime")
    toolchain = tmp_path / "toolchain"
    toolchain.mkdir()
    for executable in ("cc", "as", "ld"):
        resolved = shutil.which(executable)
        if resolved is None:
            pytest.skip(f"the native compiler needs {executable}")
        (toolchain / executable).symlink_to(resolved)
    environment = {**os.environ, "PATH": str(toolchain)}
    if "SIGIL_RUNTIME_ARCHIVE" in environment:
        environment["SIGIL_RUNTIME_ARCHIVE"] = str(archive)
    return native_codegen, environment


def invoke(toolchain: tuple[Path, dict[str, str]], source: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    compiler, environment = toolchain
    return subprocess.run(
        [compiler, *arguments],
        cwd=source.parent.parent,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=40,
    )


@pytest.mark.e2e
def test_standalone_build_and_run_use_the_native_linker(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    project = tmp_path / "project with spaces"
    project.mkdir()
    (project / "greeting.sl").write_text("module greeting\nexport const greeting = 'native'\n", encoding="utf-8")
    source = project / "main.sl"
    source.write_text(
        """from greeting import greeting
import std.system.env as env
extern 'C' fn answer() -> int32
fn main() -> int32:
    print(greeting)
    unsafe:
        print(answer())
    for argument in env.args():
        print(argument)
    return 7
""",
        encoding="utf-8",
    )
    c_file = project / "link input.c"
    c_file.write_text("int answer(void) { return 42; }\n", encoding="utf-8")
    options = ("--build-dir=build here", f"--link-arg={c_file}", "--optimize")
    built = invoke(standalone_linker, source, "build", *options, str(source))
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    build_dir = project / "build here"
    exe = build_dir / "main"
    assert list(build_dir.iterdir()) == [exe]
    original = exe.read_bytes()

    ran = invoke(standalone_linker, source, "run", *options, str(source), "--", "hello world", "--flag")
    assert (ran.returncode, ran.stdout, ran.stderr) == (7, "native\n42\nhello world\n--flag\n", "")

    failed = invoke(standalone_linker, source, "build", *options, "--link-lib=sigil_missing_test_library", str(source))
    assert failed.returncode != 0
    assert "sigil_missing_test_library" in failed.stderr
    assert exe.read_bytes() == original
    assert list(build_dir.iterdir()) == [exe]

    source.write_text("fn main() -> int32:\n    return false\n", encoding="utf-8")
    rejected = invoke(standalone_linker, source, "build", *options, str(source))
    assert rejected.returncode == 1
    assert "Cannot return bool from function returning int32" in rejected.stderr
    assert exe.read_bytes() == original
    assert list(build_dir.iterdir()) == [exe]


@pytest.mark.e2e
def test_standalone_run_links_the_async_runtime(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "async.sl"
    source.write_text(
        "async fn main() -> Result[None, Error]:\n    print('async')\n    return Ok(None)\n",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "async\n", "")
