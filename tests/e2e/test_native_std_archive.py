"""Native tests of std.files.archive with the other programs that know ZIP and TAR as the other side.

Coverage program: docs/examples/02-intermediate/33-archives.sl.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from tests.e2e.archive_tool import Tool
from tests.e2e.native_harness import E2E_SKIP

pytestmark = E2E_SKIP

NAMES = ("a.zip", "a.tar", "a.tar.gz", "a.tgz")
LONG = "n" * 120 + "ã.txt"
TIME = 1_600_000_000


@pytest.fixture(scope="module")
def tool(tmp_path_factory: pytest.TempPathFactory) -> Tool:
    return Tool(tmp_path_factory.mktemp("tool"))


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with each kind of entry that an archive can keep."""
    root = tmp_path_factory.mktemp("tree") / "tree"
    (root / "sub/deep").mkdir(parents=True)
    (root / "text.txt").write_text("olá, mundo\n" * 5000)
    (root / "noise").write_bytes(random.Random(3).randbytes(200_001))
    (root / "sub/empty").touch()
    (root / "sub" / LONG).write_text("long")
    (root / "run.sh").write_text("exit 0")
    (root / "run.sh").chmod(0o755)
    (root / "sub/link").symlink_to("../text.txt")
    for path in (root / "text.txt", root / "sub/deep"):
        os.utime(path, (TIME, TIME))
    return root


def needs(program: str) -> str:
    found = shutil.which(program)
    if found is None:
        pytest.skip(f"{program} is not installed")
    return found


def run(*command: object, cwd: Path | None = None) -> None:
    ran = subprocess.run([str(word) for word in command], cwd=cwd, capture_output=True, text=True, check=False)
    assert ran.returncode == 0, ran.stdout + ran.stderr


def assert_same(found: Path, tree: Path) -> None:
    wanted = sorted(path.relative_to(tree) for path in tree.rglob("*"))
    assert sorted(path.relative_to(found) for path in found.rglob("*")) == wanted
    for path in wanted:
        assert (found / path).is_symlink() == (tree / path).is_symlink(), path
        if (tree / path).is_file():
            assert (found / path).read_bytes() == (tree / path).read_bytes(), path
            assert (found / path).stat().st_mode == (tree / path).stat().st_mode, path


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("level", [0, 9])
def test_python_reads_what_sigil_writes(tool: Tool, tree: Path, tmp_path: Path, name: str, level: int) -> None:
    packed = tmp_path / name
    assert tool.create(packed, tree, name="top", level=level) == "done"
    out = tmp_path / "out"
    if name.endswith(".zip"):
        with zipfile.ZipFile(packed) as archive:
            assert archive.testzip() is None
            for info in archive.infolist():
                target = Path(archive.extract(info, out))
                mode = info.external_attr >> 16
                if mode & 0o170000 == 0o120000:
                    target.unlink()
                    target.symlink_to(archive.read(info).decode())
                elif target.is_file():
                    target.chmod(mode & 0o777)
            assert archive.getinfo("top/text.txt").date_time[:3] == (2020, 9, 13)
            assert (archive.getinfo("top/text.txt").compress_type == zipfile.ZIP_STORED) == (level == 0)
    else:
        with tarfile.open(packed) as archive:
            archive.extractall(out, filter="fully_trusted")
            assert archive.getmember("top/text.txt").mtime == TIME
    assert (out / "text/olá.txt").read_text() == "olá"
    assert (out / "data").read_bytes() == b""
    assert_same(out / "top", tree)


@pytest.mark.parametrize("name", NAMES)
def test_sigil_reads_what_it_writes(tool: Tool, tree: Path, tmp_path: Path, name: str) -> None:
    packed = tmp_path / name
    assert tool.create(packed, tree, name="top") == "done"
    entries = {path: (kind, int(size), int(time)) for kind, size, time, path in tool.entries(packed)}
    assert entries["top/text.txt"] == ("File", 60_000, TIME * 1000)
    assert entries["top/sub/deep"] == ("Folder", 0, TIME * 1000)
    assert entries["top/sub/link"][:2] == ("Link", 0)
    assert entries[f"top/sub/{LONG}"][:2] == ("File", 4)
    assert tool.read(packed, "./text//olá.txt") == "olá\ndone"
    assert tool.read(packed, "top/sub/link") == "failed Other: 'top/sub/link' is not a file"
    assert tool.read(packed, "nothing") == f"failed NotFound: '{packed}' has no entry 'nothing'"
    assert tool("limit", packed, "", "top/text.txt", 60_000) == "60000\ndone"
    assert tool("limit", packed, "", "top/text.txt", 59_999) == (
        "failed TooLarge: 'top/text.txt' has more than 59999 bytes"
    )
    assert tool.extract(packed, tmp_path / "out") == "done"
    assert_same(tmp_path / "out/top", tree)


def test_sigil_reads_what_zip_writes(tool: Tool, tree: Path, tmp_path: Path) -> None:
    program = needs("zip")
    run(program, "-qry", tmp_path / "a.zip", ".", cwd=tree)
    assert tool.extract(tmp_path / "a.zip", tmp_path / "a") == "done"
    assert_same(tmp_path / "a", tree)
    # The old encryption, which is only read
    run(program, "-qry", "-P", "senha", tmp_path / "old.zip", ".", cwd=tree)
    assert tool.extract(tmp_path / "old.zip", tmp_path / "old", "senha") == "done"
    assert_same(tmp_path / "old", tree)
    # Written to a pipe, it has the sizes after the content, in the large form.
    packed = subprocess.run([program, "-q", "-", "text.txt"], cwd=tree, capture_output=True, check=True).stdout
    (tmp_path / "pipe.zip").write_bytes(packed)
    assert tool.read(tmp_path / "pipe.zip", "text.txt").count("olá, mundo\n") == 5000


@pytest.mark.parametrize("form", ["ustar", "pax", "gnu", "oldgnu", "v7"])
@pytest.mark.parametrize("zipped", [False, True])
def test_sigil_reads_what_tar_writes(tool: Tool, tree: Path, tmp_path: Path, form: str, zipped: bool) -> None:
    program = needs("tar")
    source = tmp_path / "source"
    shutil.copytree(tree, source, symlinks=True)
    if form in ("ustar", "v7"):
        (source / "sub" / LONG).unlink()  # They cannot hold it.
    os.link(source / "text.txt", source / "z-same")
    packed = tmp_path / "a.tar"
    run(program, "-czf" if zipped else "-cf", packed, f"--format={form}", "--sort=name", "-C", source, ".")
    assert tool.extract(packed, tmp_path / "out") == "done"
    assert_same(tmp_path / "out", source)


def test_7z_and_sigil_read_the_passwords_of_each_other(tool: Tool, tree: Path, tmp_path: Path) -> None:
    program = needs("7z")
    for level in (0, 6):
        mine = tmp_path / f"mine{level}.zip"
        assert tool.create(mine, tree, name="top", password="olá segredo", level=level) == "done"
        # 7z does not make a link with `..`, also when it stays inside.
        run(program, "x", "-polá segredo", f"-o{tmp_path}/{level}", "-x!top/sub/link", mine)
        assert (tmp_path / f"{level}/top/noise").read_bytes() == (tree / "noise").read_bytes()
        assert tool.extract(mine, tmp_path / f"own{level}", "olá segredo") == "done"
        assert_same(tmp_path / f"own{level}/top", tree)
        # The names can be read without the password.
        assert len(tool.entries(mine)) == len(list(tree.rglob("*"))) + 3
    for method in ("AES128", "AES192", "AES256", "ZipCrypto"):
        packed = tmp_path / f"{method}.zip"
        run(program, "a", "-tzip", f"-mem={method}", "-psenha", packed, tree / "text.txt")
        assert tool.read(packed, "text.txt", "senha").count("olá, mundo\n") == 5000
        assert tool.read(packed, "text.txt", "Senha") == ("failed WrongPassword: the password of 'text.txt' is wrong")
        assert tool.extract(packed, tmp_path / "none") == "failed WrongPassword: 'text.txt' needs a password"
        assert not (tmp_path / "none").exists()


def test_a_changed_byte_of_an_entry_with_a_password_is_found(tool: Tool, tmp_path: Path) -> None:
    (tmp_path / "noise").write_bytes(random.Random(5).randbytes(100_000))
    packed = tmp_path / "a.zip"
    assert tool.create(packed, tmp_path / "noise", name="noise", password="p", level=0) == "done"
    data = bytearray(packed.read_bytes())
    data[50_000] ^= 1
    packed.write_bytes(data)
    assert tool("limit", packed, "p", "noise", 10**9).startswith("failed Damaged: ")


def test_names_and_formats_that_cannot_be(tool: Tool, tree: Path, tmp_path: Path) -> None:
    file = tree / "run.sh"
    assert tool.create(tmp_path / "a.rar", file).startswith("failed NotAnArchive: ")
    assert tool.create(tmp_path / "a.tar", file, password="p") == (
        f"failed WrongPassword: '{tmp_path}/a.tar': a TAR archive cannot have a password"
    )
    assert not (tmp_path / "a.tar").exists()
    for name in ("../x", "/x", "a/../../x"):
        assert tool.create(tmp_path / "a.zip", file, name=name).startswith("failed Unsafe: "), name
    assert tool.create(tmp_path / "a.zip", file, file, name="x") == (
        "failed AlreadyExists: the archive has an entry 'x' already"
    )
    assert tool.create(tmp_path / "a.zip", tmp_path / "none").startswith("failed NotFound: ")
    # Without a name, a path has its own, without what leads to the root.
    assert tool.create(tmp_path / "a.zip", file) == "done"
    assert tool.entries(tmp_path / "a.zip")[0][3] == str(file).lstrip("/")


def test_the_archive_does_not_go_into_itself(tool: Tool, tmp_path: Path) -> None:
    (tmp_path / "in").mkdir()
    (tmp_path / "in/file").write_text("x")
    assert tool.create(tmp_path / "in/a.tar", tmp_path / "in", name=".") == "done"
    assert [entry[3] for entry in tool.entries(tmp_path / "in/a.tar")] == ["file", "text/olá.txt", "data"]
