"""Native behaviour of the calls of `std.fs` that act on names: walk, glob, copy, atomic writes, links, and more.

Coverage program: docs/examples/02-intermediate/22c-paths-and-names.sl.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from tests.e2e.files.programs import run
from tests.e2e.native_harness import E2E_SKIP

pytestmark = [pytest.mark.e2e, E2E_SKIP]
needs_permissions = pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root ignores permissions"
)

NAMES = """fn names(found: Result[list[string], IoError]) -> None:
    match found:
        Ok(paths) => print(' '.join(paths))
        Err(error) => print(`{error.code}: {error.message}`)
        _ => print('never')

"""


def tree(box: Path) -> None:
    for name in ("a/x.txt", "a/b/y.txt", "a/b/.h/z.txt", "a/b/c/y.md", "a.txt", ".secret/s.txt", "d e/ç.txt"):
        file = box / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(name)
    (box / "a/loop").symlink_to("..")
    (box / "a/broken").symlink_to("nowhere")


def test_walk_lists_everything_below_without_following_links(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "for found in try fs.walk(box):\n    print(found)\nnames(fs.walk(`{box}/none`))\nnames(fs.walk(`{box}/a.txt`))\n"
        "print((try fs.walk(`{box}/a/b/c`)).len())",
        functions=NAMES,
        setup=tree,
    )
    names = (
        ".secret .secret/s.txt a a.txt a/b a/b/.h a/b/.h/z.txt a/b/c a/b/c/y.md a/b/y.txt a/broken a/loop a/x.txt"
    ).split()
    assert out.splitlines() == [
        *(f"BOX/{name}" for name in [*names, "d e", "d e/ç.txt"]),
        "not_found: list_dir 'BOX/none': No such file or directory",
        "not_directory: list_dir 'BOX/a.txt': Not a directory",
        "1",
    ]


def test_relative_paths_stay_relative(tmp_path: Path) -> None:
    body = "names(fs.walk('a/b'))\nnames(fs.glob('*'))\nnames(fs.glob('./a/*.txt'))\nnames(fs.glob('a/../*.txt'))\n"
    out, _ = run(tmp_path, body + "names(fs.glob('**/*.md'))\nnames(fs.walk('.'))", functions=NAMES, setup=tree)
    lines = out.splitlines()
    assert lines[:5] == [
        "a/b/.h a/b/.h/z.txt a/b/c a/b/c/y.md a/b/y.txt",
        "a a.txt d e",
        "./a/x.txt",
        "a/../a.txt",
        "a/b/c/y.md",
    ]
    assert lines[5].startswith("./.secret ./.secret/s.txt ./a ")


def test_glob_expands_each_part_of_a_pattern(tmp_path: Path) -> None:
    table = {
        "*.txt": "a.txt",
        "a/*": "a/b a/broken a/loop a/x.txt",
        "a/*/": "a/b a/loop",
        "a/*/y.*": "a/b/y.txt",
        "a/**/y.*": "a/b/c/y.md a/b/y.txt",
        "**/*.txt": "a.txt a/b/y.txt a/x.txt d e/ç.txt",
        "a/**/**/*.md": "a/b/c/y.md",
        "a/b/**": "a/b/c a/b/c/y.md a/b/y.txt",
        "a/**/": "a a/b a/b/c",
        "**/c/**/y.md": "a/b/c/y.md",
        "a/b/.*/*": "a/b/.h/z.txt",
        ".secret/*": ".secret/s.txt",
        "a/broken": "a/broken",
        "a/loop/*.txt": "a/loop/a.txt",
        "a.txt/*": "",
        "a.txt": "a.txt",
        "none/*": "",
        "none": "",
        "d e/?.txt": "d e/ç.txt",
        "*/**/*.md": "a/b/c/y.md",
        "a**": "a a.txt",
        "a/broken/**": "",
        "a.txt/**": "",
    }
    body = "".join(f"names(fs.glob(`{{box}}/{pattern}`))\n" for pattern in table)
    out, _ = run(tmp_path, body + "names(fs.glob(''))", functions=NAMES, setup=tree)
    found = [line.replace("BOX/", "") for line in out.splitlines()]
    assert dict(zip([*table, ""], found, strict=True)) == table | {"": ""}


@needs_permissions
def test_walk_and_glob_report_what_they_cannot_read(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "closed").mkdir()
        (box / "closed").chmod(0)

    out, _ = run(
        tmp_path,
        "names(fs.walk(box))\nnames(fs.glob(`{box}/*/*`))\nnames(fs.glob(`{box}/*`))\nnames(fs.glob(`{box}/closed/x`))",
        functions=NAMES,
        setup=setup,
        check=lambda box: (box / "closed").chmod(0o700),
    )
    refused = "permission_denied: list_dir 'BOX/closed': Permission denied"
    assert out.splitlines() == [
        refused,
        refused,
        "BOX/closed",
        "permission_denied: info 'BOX/closed/x': Permission denied",
    ]


@needs_permissions
def test_walk_and_glob_fail_where_they_cannot_look_at_an_entry(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "blind/sub").mkdir(parents=True)
        (box / "blind/g.txt").touch()
        (box / "blind").chmod(0o400)  # names, but no information about them

    out, _ = run(
        tmp_path,
        "names(fs.walk(box))\nnames(fs.glob(`{box}/**/*.txt`))\nnames(fs.glob(`{box}/blind/*/`))\n"
        "names(fs.glob(`{box}/blind/g.txt`))\nnames(fs.glob(`{box}/blind/*`))",
        functions=NAMES,
        setup=setup,
        check=lambda box: (box / "blind").chmod(0o700),
    )
    lines = out.splitlines()
    assert all(line.startswith("permission_denied: info 'BOX/blind/") for line in lines[:4]), lines
    assert lines[4] == "BOX/blind/g.txt BOX/blind/sub"


def test_walk_fails_below_the_longest_path(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        folder = os.open(box, os.O_RDONLY)
        for _ in range(30):
            os.mkdir("d" * 200, dir_fd=folder)
            inner = os.open("d" * 200, os.O_RDONLY, dir_fd=folder)
            os.close(folder)
            folder = inner
        os.close(os.open("leaf.txt", os.O_CREAT | os.O_WRONLY, dir_fd=folder))
        os.close(folder)

    try:
        out, _ = run(tmp_path, "names(fs.walk(box))\nnames(fs.glob(`{box}/**/leaf.txt`))", functions=NAMES, setup=setup)
    finally:
        # Tools that work by path, such as `git worktree remove`, cannot delete a tree this deep.
        shutil.rmtree(tmp_path / "box", ignore_errors=True)
    assert [line.split(":")[0] for line in out.splitlines()] == ["invalid_argument", "invalid_argument"]


def test_copy_takes_the_content_and_the_permissions(tmp_path: Path) -> None:
    data = bytes(range(256)) * 3000

    def setup(box: Path) -> None:
        (box / "file").write_bytes(data)
        (box / "file").chmod(0o750)
        (box / "old").write_bytes(b"x" * (len(data) + 5))
        (box / "dir").mkdir()
        (box / "same").symlink_to("file")

    def check(box: Path) -> None:
        for name in ("new", "old", "file"):
            assert (box / name).read_bytes() == data
            assert (box / name).stat().st_mode & 0o777 == 0o750

    out, _ = run(
        tmp_path,
        "let file = `{box}/file`\n"
        "for target in ['new', 'old', 'file', 'same', 'dir', 'none/x', '']:\n"
        "    show(fs.copy(file, target == '' ? '' : `{box}/{target}`))\n"
        "show(fs.copy(`{box}/none`, `{box}/other`))\nshow(fs.copy(`{box}/dir`, `{box}/other`))\n"
        "print(fs.exists(`{box}/other`))\nshow(fs.copy('/proc/self/mem', `{box}/mem`))",
        setup=setup,
        check=check,
    )
    assert out.splitlines() == [
        "ok",
        "ok",
        "invalid_argument: copy 'BOX/file': Invalid argument",
        "invalid_argument: copy 'BOX/same': Invalid argument",
        "is_directory: copy 'BOX/dir': Is a directory",
        "not_found: copy 'BOX/none/x': No such file or directory",
        "invalid_argument: copy '': Invalid argument",
        "not_found: copy 'BOX/none': No such file or directory",
        "is_directory: copy 'BOX/dir': Is a directory",
        "false",
        "io_failure: copy '/proc/self/mem': Input/output error",
    ]


def test_an_atomic_write_replaces_the_file_in_one_step(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "old").write_text("old")
        (box / "old").chmod(0o640)
        os.link(box / "old", box / "before")
        (box / "real").write_text("old")
        (box / "link").symlink_to("real")
        (box / "tool").write_text("old")
        (box / "tool").chmod(0o6755)

    def check(box: Path) -> None:
        assert (box / "tool").stat().st_mode & 0o7777 == 0o6755  # A write clears set-ID bits.
        assert (box / "before").read_text() == "old"  # A new file took the name.
        assert (box / "old").read_text() == "new"
        assert (box / "old").stat().st_mode & 0o777 == 0o640
        assert (box / "link").is_symlink()
        assert (box / "real").read_bytes() == b"\x00\xff"
        (box / "plain").touch()
        assert (box / "created").stat().st_mode == (box / "plain").stat().st_mode
        assert sorted(entry.name for entry in box.iterdir()) == [
            "before",
            "created",
            "link",
            "old",
            "plain",
            "real",
            "tool",
        ]

    out, _ = run(
        tmp_path,
        "try fs.write_text(`{box}/old`, 'new', atomic=true)\ntry fs.write_text(`{box}/created`, '', atomic=true)\n"
        "try fs.write_bytes(`{box}/link`, [byte(0), byte(255)], atomic=true)\n"
        "try fs.write_text(`{box}/tool`, 'new', atomic=true)",
        setup=setup,
        check=check,
    )
    assert out == ""


def test_an_atomic_write_that_fails_leaves_nothing(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "dir").mkdir()
        (box / "broken").symlink_to("nowhere")
        os.mkfifo(box / "pipe")

    def check(box: Path) -> None:
        assert sorted(entry.name for entry in box.iterdir()) == ["broken", "dir", "here", "pipe"]

    names = ["dir", "broken", "pipe", "none/x", "dir/", ""]
    out, _ = run(
        tmp_path,
        "".join(f"show(fs.write_text('{name}', 'x', atomic=true))\n" for name in [*names, "here"]),
        setup=setup,
        check=check,
    )
    codes = [line.split(":")[0] for line in out.splitlines()]
    assert codes == [
        "is_directory",
        "not_found",
        "invalid_argument",
        "not_found",
        "is_directory",
        "invalid_argument",
        "ok",
    ]


@needs_permissions
def test_an_atomic_write_needs_the_directory(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "closed").mkdir()
        (box / "closed/file").write_text("old")
        (box / "closed").chmod(0o500)

    def check(box: Path) -> None:
        (box / "closed").chmod(0o700)
        assert [entry.read_text() for entry in (box / "closed").iterdir()] == ["old"]

    out, _ = run(tmp_path, "show(fs.write_text(`{box}/closed/file`, 'x', atomic=true))", setup=setup, check=check)
    assert out == "permission_denied: write_text 'BOX/closed/file': Permission denied\n"


def test_links_are_made_and_read(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "file").write_text("text")
        (box / "bytes").symlink_to(os.fsdecode(b"\xff"))

    out, _ = run(
        tmp_path,
        "try fs.make_link('file', `{box}/link`)\nprint(try fs.read_link(`{box}/link`))\nread(`{box}/link`)\n"
        "print((try fs.info(`{box}/link`, follow=false)).kind)\nshow(fs.make_link('x', `{box}/link`))\n"
        "show(fs.make_link('', `{box}/empty`))\n"
        "for name in ['file', 'none', 'bytes']:\n    match fs.read_link(`{box}/{name}`):\n"
        "        Err(error) => print(`{error.code}: {error.message}`)\n        _ => print('never')",
        setup=setup,
    )
    assert out.splitlines() == [
        "file",
        "[text]",
        "link",
        "already_exists: make_link 'BOX/link': File exists",
        "invalid_argument: make_link '': Invalid argument",
        "invalid_argument: read_link 'BOX/file': Invalid argument",
        "not_found: read_link 'BOX/none': No such file or directory",
        "invalid_data: read_link 'BOX/bytes': the path is not valid UTF-8",
    ]


def test_permissions_are_set(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "let file = `{box}/file`\ntry fs.set_mode(file, 0o600)\nprint((try fs.info(file)).mode == 0o600)\n"
        "show(fs.set_mode(file, -1))\nshow(fs.set_mode(file, 0o10000))\nshow(fs.set_mode(`{box}/none`, 0o600))",
        setup=lambda box: (box / "file").touch(0o644),
    )
    assert [line.split(":")[0] for line in out.splitlines()] == [
        "true",
        "invalid_argument",
        "invalid_argument",
        "not_found",
    ]


def test_temporary_files_and_directories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def setup(box: Path) -> None:
        monkeypatch.setenv("TMPDIR", f"{box}//")

    out, _ = run(
        tmp_path,
        "let file = try fs.temp_file()\ntry file.write('one\\ntwo')\ntry file.seek(4)\nprint(try file.read_text())\n"
        "print((try fs.list_dir(box)).len())\nlet first = try fs.temp_dir()\nlet second = try fs.temp_dir()\n"
        "print(first != second and path.parent(first) == box)\nprint((try fs.info(first)).mode == 0o700)\n"
        "try fs.remove_dir(first)\ntry fs.remove_dir(second)\nprint((try fs.list_dir(box)).len())",
        setup=setup,
    )
    assert out == "two\n0\ntrue\ntrue\n0\n"


def test_temporary_files_need_their_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out, _ = run(
        tmp_path,
        "match fs.temp_dir():\n    Err(error) => print(`{error.code}: {error.message}`)\n    _ => print('never')\n"
        "match fs.temp_file():\n    Err(error) => print(`{error.code}: {error.message}`)\n    _ => print('never')",
        setup=lambda box: monkeypatch.setenv("TMPDIR", str(box / "none")),
    )
    assert out.splitlines() == [
        "not_found: temp_dir 'BOX/none': No such file or directory",
        "not_found: temp_file 'BOX/none': No such file or directory",
    ]


def test_a_temporary_directory_name_must_be_utf8(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out, _ = run(
        tmp_path,
        "match fs.temp_dir():\n    Err(error) => print(`{error.code}: {error.message}`)\n    _ => print('never')\n"
        "match fs.temp_file():\n    Err(error) => print(`{error.code}: {error.message}`)\n    _ => print('never')",
        setup=lambda box: monkeypatch.setenv("TMPDIR", "/tmp/\udcff"),
    )
    assert out.splitlines() == [
        "invalid_data: temp_dir: TMPDIR is not valid UTF-8",
        "invalid_data: temp_file: TMPDIR is not valid UTF-8",
    ]
