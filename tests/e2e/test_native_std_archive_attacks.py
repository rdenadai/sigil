"""std.files.archive with archives that somebody made to do harm, and with damaged ones.

Coverage program: docs/examples/02-intermediate/33-archives.sl.
"""

from __future__ import annotations

import io
import stat
import struct
import tarfile
import zipfile
from pathlib import Path

import pytest

from tests.e2e.archive_tool import Tool
from tests.e2e.native_harness import E2E_SKIP

pytestmark = E2E_SKIP

type Items = list[tuple[str, str, str]]  # a name, a kind, and a content or a target

KINDS = {
    "file": tarfile.REGTYPE,
    "folder": tarfile.DIRTYPE,
    "link": tarfile.SYMTYPE,
    "hard": tarfile.LNKTYPE,
    "device": tarfile.CHRTYPE,
    "pipe": tarfile.FIFOTYPE,
}


@pytest.fixture(scope="module")
def tool(tmp_path_factory: pytest.TempPathFactory) -> Tool:
    return Tool(tmp_path_factory.mktemp("tool"))


def write_tar(path: Path, items: Items) -> None:
    with tarfile.open(path, "w") as archive:
        for name, kind, content in items:
            info = tarfile.TarInfo(name)
            info.type = KINDS[kind]
            data = content.encode() if kind == "file" else b""
            info.size = len(data)
            info.linkname = "" if kind == "file" else content
            archive.addfile(info, io.BytesIO(data))


def write_zip(path: Path, items: Items) -> None:
    modes = {"file": stat.S_IFREG, "folder": stat.S_IFDIR, "link": stat.S_IFLNK, "pipe": stat.S_IFIFO}
    with zipfile.ZipFile(path, "w") as archive:
        for name, kind, content in items:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (modes[kind] | 0o644) << 16
            archive.writestr(info, content)


ATTACKS: dict[str, tuple[Items, str]] = {
    "above": ([("../evil", "file", "x")], "'../evil' leaves the folder"),
    "above in the middle": ([("a/../../evil", "file", "x")], "'a/../../evil' leaves the folder"),
    "root": ([("/tmp/evil", "file", "x")], "'/tmp/evil' leaves the folder"),
    "link to the root": ([("a", "link", "/etc")], "'a' is a link that leaves the folder"),
    "link above": ([("d/a", "link", "../../x")], "'d/a' is a link that leaves the folder"),
    "through a link": ([("a", "link", "b"), ("a/x", "file", "x")], "'a/x' goes through a link or a file"),
    "through a later link": ([("a/x", "file", "x"), ("a", "link", "b")], "'a/x' goes through a link or a file"),
    # `d/l` is `d`, so the target of the other link is above the folder.
    "link through a link": (
        [("d/l", "link", "."), ("e", "link", "d/l/../../x")],
        "'e' is a link that leaves the folder",
    ),
    "twice": ([("a", "file", "x"), ("./a", "file", "y")], "'a' is there twice"),
    "file and link": ([("a", "link", "b"), ("a", "file", "y")], "'a' is there twice"),
    "file as a folder": ([("a", "file", "x"), ("a/b", "file", "y")], "'a/b' goes through a link or a file"),
    "the folder": ([(".", "file", "x")], "'.' is the folder itself"),
    "pipe": ([("p", "pipe", "")], "'p' is not a file, a folder, or a link"),
}


@pytest.mark.filterwarnings("ignore:Duplicate name")
@pytest.mark.parametrize("form", ["tar", "zip"])
@pytest.mark.parametrize("attack", ATTACKS)
def test_an_attack_writes_nothing(tool: Tool, tmp_path: Path, attack: str, form: str) -> None:
    items, message = ATTACKS[attack]
    packed = tmp_path / "a.bin"
    (write_tar if form == "tar" else write_zip)(packed, [("first", "file", "good"), *items])
    out = tmp_path / "deep/out"
    assert tool.extract(packed, out) == f"failed Unsafe: {message}"
    assert not out.exists()


def test_a_device_and_a_hard_link_to_nowhere_are_refused(tool: Tool, tmp_path: Path) -> None:
    for kind in ("device", "hard"):
        write_tar(tmp_path / "a.tar", [("a", kind, "/etc/passwd")])
        assert tool.extract(tmp_path / "a.tar", tmp_path / "out") == (
            "failed Unsafe: 'a' is not a file, a folder, or a link"
        )


def test_the_name_with_a_backslash_of_another_system(tool: Tool, tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as archive:
        info = zipfile.ZipInfo("a")
        info.filename = "..\\evil"
        info.create_system = 0
        archive.writestr(info, "x")
    assert tool.extract(tmp_path / "a.zip", tmp_path / "out") == "failed Unsafe: '../evil' leaves the folder"


@pytest.mark.parametrize("form", ["a.zip", "a.tar"])
def test_a_link_on_the_disk_is_not_followed(tool: Tool, tmp_path: Path, form: str) -> None:
    write = write_tar if form == "a.tar" else write_zip
    write(tmp_path / form, [("d/file", "file", "new")])
    out, other = tmp_path / "out", tmp_path / "other"
    out.mkdir()
    other.mkdir()
    (out / "d").symlink_to(other)
    assert tool.extract(tmp_path / form, out, how="overwrite") == (
        f"failed Unsafe: '{out}/d' is a link on the disk, which can leave the folder"
    )
    assert list(other.iterdir()) == []
    (out / "d").unlink()
    (out / "d").mkdir()
    (other / "kept").write_text("old")
    (out / "d/file").symlink_to(other / "kept")
    assert tool.extract(tmp_path / form, out) == f"failed AlreadyExists: '{out}/d/file' exists already"
    # The new file takes the place of the link, not of the file where it goes.
    assert tool.extract(tmp_path / form, out, how="overwrite") == "done"
    assert (out / "d/file").read_text() == "new"
    assert not (out / "d/file").is_symlink()
    assert (other / "kept").read_text() == "old"


def test_the_bits_that_give_the_rights_of_the_owner_are_dropped(tool: Tool, tmp_path: Path) -> None:
    with tarfile.open(tmp_path / "a.tar", "w") as archive:
        info = tarfile.TarInfo("run")
        info.mode = 0o6755
        archive.addfile(info)
    assert tool.extract(tmp_path / "a.tar", tmp_path / "out") == "done"
    assert (tmp_path / "out/run").stat().st_mode & 0o7777 == 0o755


@pytest.mark.parametrize("form", ["a.zip", "a.tar.gz"])
def test_a_bomb_stops_at_the_limit(tool: Tool, tmp_path: Path, form: str) -> None:
    packed = tmp_path / form
    data = bytes(3_000_000)
    if form == "a.zip":
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in ("a", "b"):
                archive.writestr(name, data)
    else:
        with tarfile.open(packed, "w:gz") as archive:
            for name in ("a", "b"):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    message = f"failed TooLarge: '{packed}' has more than 5999999 bytes"
    assert tool.extract(packed, tmp_path / "out", limit=5_999_999) == message
    assert not (tmp_path / "out").exists()
    assert tool.extract(packed, tmp_path / "out", limit=6_000_000) == "done"


def test_too_many_entries(tool: Tool, tmp_path: Path) -> None:
    for form, write in (("a.tar", write_tar), ("a.zip", write_zip)):
        write(tmp_path / form, [(f"f{index}", "file", "") for index in range(101)])
        assert tool.extract(tmp_path / form, tmp_path / "out") == (
            f"failed TooLarge: '{tmp_path}/{form}' has more than 100 entries"
        )


@pytest.mark.parametrize("stated", [10, 2_999_999, 3_000_001])
def test_a_size_that_is_a_lie(tool: Tool, tmp_path: Path, stated: int) -> None:
    packed = tmp_path / "a.zip"
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("a", bytes(3_000_000))
    data = packed.read_bytes()
    packed.write_bytes(data.replace(struct.pack("<I", 3_000_000), struct.pack("<I", stated)))
    assert tool("limit", packed, "", "a", 10**9).startswith("failed Damaged: ")
    assert tool.extract(packed, tmp_path / "out", limit=5_000_000).startswith("failed Damaged: ")


def test_the_two_names_of_an_entry_of_a_zip(tool: Tool, tmp_path: Path) -> None:
    write_zip(tmp_path / "a.zip", [("good", "file", "x")])
    data = (tmp_path / "a.zip").read_bytes()
    (tmp_path / "a.zip").write_bytes(data.replace(b"good", b"evil", 1))
    assert tool.extract(tmp_path / "a.zip", tmp_path / "out") == (
        f"failed Damaged: '{tmp_path}/a.zip/good': the header has another name"
    )


@pytest.mark.parametrize("form", ["a.zip", "a.tar", "a.tar.gz"])
def test_an_archive_cut_at_each_place(tool: Tool, tmp_path: Path, form: str) -> None:
    whole = tmp_path / form
    if form == "a.zip":
        write_zip(whole, [("a", "file", "text" * 10), ("b", "folder", "")])
    else:
        write_tar(tmp_path / "a.tar", [("a", "file", "text" * 10), ("b", "folder", "")])
        if form == "a.tar.gz":
            with tarfile.open(whole, "w:gz") as archive:
                archive.addfile(tarfile.TarInfo("a"))
    data = whole.read_bytes()
    cut = tmp_path / "cut"
    # The blocks after the end of a TAR hold nothing.
    end = 512 * 4 if form == "a.tar" else len(data)
    places = sorted({*range(0, end, 97 if form == "a.tar" else 7), end - 1})
    for place in places:
        cut.write_bytes(data[:place])
        found = tool("extract", cut, "", tmp_path / "out", 10**9, "overwrite", native=place % 5 != 0)
        assert found.startswith(("failed Damaged: ", "failed NotAnArchive: ")), (place, found)
    cut.write_bytes(data)
    assert tool.extract(cut, tmp_path / "out", how="overwrite") == "done"


@pytest.mark.parametrize("form", ["zip", "tar"])
def test_any_changed_byte_ends_with_an_answer(tool: Tool, tmp_path: Path, form: str) -> None:
    whole = tmp_path / "a.bin"
    items: Items = [("a", "file", "text" * 10), ("d/b", "file", "")]
    (write_zip if form == "zip" else write_tar)(whole, items)
    data = whole.read_bytes()
    places = range(0, len(data), 3) if form == "zip" else range(0, 1024, 13)
    changed = tmp_path / "changed"
    for place in places:
        for value in (data[place] ^ 1, 255):
            changed.write_bytes(data[:place] + bytes([value]) + data[place + 1 :])
            found = tool("extract", changed, "", tmp_path / "out", 10**9, "overwrite", native=place % 2 == 0)
            assert found.startswith(("done", "failed ")), (place, value, found)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["a.bin", "changed", "out"]


def test_names_in_an_old_alphabet(tool: Tool, tmp_path: Path) -> None:
    write_zip(tmp_path / "a.zip", [("caf#", "file", "x")])
    data = (tmp_path / "a.zip").read_bytes()
    (tmp_path / "a.zip").write_bytes(data.replace(b"caf#", b"caf\x82"))
    assert tool.read(tmp_path / "a.zip", "café") == "x\ndone"
    with tarfile.open(tmp_path / "a.tar", "w", format=tarfile.USTAR_FORMAT, encoding="latin-1") as archive:
        archive.addfile(tarfile.TarInfo("café"))
    assert tool.entries(tmp_path / "a.tar")[0][3] == "caf\ufffd"


def test_a_zip_after_a_program_and_with_a_comment(tool: Tool, tmp_path: Path) -> None:
    write_zip(tmp_path / "a.zip", [("a", "file", "inside")])
    with zipfile.ZipFile(tmp_path / "a.zip", "a") as archive:
        archive.comment = b"PK\x05\x06 is no end here"
    (tmp_path / "b.exe").write_bytes(b"MZ" * 1000 + (tmp_path / "a.zip").read_bytes())
    assert tool.read(tmp_path / "a.zip", "a") == "inside\ndone"
    assert tool.read(tmp_path / "b.exe", "a") == "inside\ndone"


def test_files_that_are_no_archive(tool: Tool, tmp_path: Path) -> None:
    for data in (b"", b"P", b"PK", b"PK\x03\x04", b"text " * 1000, b"\x1f\x8b\x08"):
        (tmp_path / "a").write_bytes(data)
        assert tool("list", tmp_path / "a", "").startswith(("failed NotAnArchive: ", "failed Damaged: ")), data
    assert tool("list", tmp_path / "none", "").startswith("failed NotFound: ")
    assert tool("list", tmp_path, "").startswith("failed ")
