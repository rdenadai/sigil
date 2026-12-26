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
    for executable in ("cc", "as", "ld", "ar"):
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


@pytest.mark.e2e
def test_standalone_build_exports_the_c_abi_in_both_library_formats(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    project = tmp_path / "library, with spaces"
    project.mkdir()
    (project / "counter.sl").write_text(
        """module counter
let count: int32 = 11
export extern 'C' as 'advance' fn step(delta: int8) -> int32:
    count += int32(delta)
    return count
""",
        encoding="utf-8",
    )
    source = project / "example.sl"
    source.write_text(
        """from counter import step
export extern 'C' fn negate_flag(value: bool) -> bool:
    return not value
export extern 'C' fn advance_by_one() -> int32:
    return step(1)
export extern 'C' fn increment(location: ptr[int32]) -> None:
    unsafe:
        location.write(location.read() + 1)
export extern 'C' fn twice(value: float32) -> float32:
    return value + value
""",
        encoding="utf-8",
    )
    built = invoke(
        standalone_linker,
        source,
        "build",
        "--optimize",
        "--emit=shared",
        "--emit=staticlib",
        "--emit=header",
        str(source),
    )
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    build = project / "build"
    assert sorted(path.name for path in build.iterdir()) == ["example.h", "libexample.a", "libexample.so"]
    header = (build / "example.h").read_text(encoding="utf-8")
    assert "int32_t advance(int8_t delta);" in header
    assert "bool negate_flag(bool value);" in header
    assert "int32_t advance_by_one(void);" in header
    c_client = project / "client.c"
    c_client.write_text(
        """#include "example.h"
int main(void) {
    if (advance(-2) != 9) return 1;
    if (advance_by_one() != 10) return 2;
    if (advance(4) != 14) return 3;
    if (!negate_flag(false) || negate_flag(true)) return 4;
    int32_t number = 4;
    increment(&number);
    if (number != 5 || twice(1.25f) != 2.5f) return 5;
    return 0;
}
""",
        encoding="utf-8",
    )
    _, environment = standalone_linker
    for suffix in ("a", "so"):
        client = project / f"client-{suffix}"
        linked = subprocess.run(
            [
                "cc",
                "-Wall",
                "-Werror",
                "-I",
                build,
                c_client,
                build / f"libexample.{suffix}",
                "-Xlinker",
                f"-rpath={build}",
                "-o",
                client,
            ],
            cwd=project,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert (linked.returncode, linked.stdout, linked.stderr) == (0, "", "")
        ran = subprocess.run([client], env=environment, capture_output=True, text=True, check=False, timeout=10)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


@pytest.mark.e2e
def test_standalone_build_rejects_an_entry_point_in_a_c_library(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main():\n    print(1)\n", encoding="utf-8")
    built = invoke(standalone_linker, source, "build", "--emit=shared", "--emit=header", str(source))
    assert built.returncode == 1
    assert "library for C cannot declare main" in built.stderr
    assert list((tmp_path / "build").iterdir()) == []


@pytest.mark.e2e
def test_standalone_header_only_needs_no_runtime_archive(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "empty.sl"
    source.write_text("export extern 'C' fn noop():\n    return\n", encoding="utf-8")
    environment = {**os.environ, "PATH": "", "SIGIL_RUNTIME_ARCHIVE": str(tmp_path / "missing.a")}
    built = invoke((native_codegen, environment), source, "build", "--emit=header", str(source))
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    build = tmp_path / "build"
    assert sorted(path.name for path in build.iterdir()) == ["empty.h"]
    assert "void noop(void);" in (build / "empty.h").read_text(encoding="utf-8")
