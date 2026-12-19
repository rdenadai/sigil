"""Native behaviour of `std.fs`, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/22-files.sl.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = """import std.fs as fs
from std.io import IoError

fn show(result: Result[None, IoError]) -> None:
    match result:
        Err(error) => print(`{error.code}: {error.message}`)
        _ => print('ok')

fn read(path: string) -> None:
    match fs.read_text(path):
        Ok(text) => print(`[{text}]`)
        Err(error) => print(`{error.code}: {error.message}`)
        _ => print('never')

"""


def nothing(box: Path) -> None:
    pass


def run(
    tmp_path: Path,
    body: str,
    *,
    setup: Callable[[Path], None] = nothing,
    check: Callable[[Path], None] = nothing,
    returns: str = "Result[None, IoError]",
    status: int = 0,
    functions: str = "",
) -> tuple[str, str]:
    """Run `body` in both builds, each with its own new folder, which the program calls `box`."""
    box = tmp_path / "box"
    lines = "".join(f"    {line}\n" if line else "\n" for line in body.splitlines())
    end = "    return Ok(None)\n" if returns.startswith("Result") else ""
    source = f"{HEADER}{functions}fn main() -> {returns}:\n    let box = '{box}'\n{lines}{end}"
    outputs = set()
    for index, binary in enumerate(binaries(tmp_path, source)):
        shutil.rmtree(box, ignore_errors=True)
        box.mkdir()
        setup(box)
        if index == 0:
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        else:
            result = run_asan_binary(binary)
        assert result.returncode == status, result.stderr
        check(box)
        outputs.add((result.stdout.replace(str(box), "BOX"), result.stderr.replace(str(box), "BOX")))
    [output] = outputs
    return output


def test_text_is_read_written_and_appended_as_is(tmp_path: Path) -> None:
    def check(box: Path) -> None:
        assert (box / "ação 1.txt").read_bytes() == "a\r\nçedilha\0x\nend".encode()

    out, _ = run(
        tmp_path,
        "let file = `{box}/ação 1.txt`\n"
        "try fs.write_text(file, 'this text is longer than the next one')\n"
        "try fs.write_text(file, 'a\\r\\nçedilha\\0x\\n')\n"
        "try fs.append_text(file, 'end')\n"
        "print(len(try fs.read_text(file)))\n"
        "print((try fs.read_text(file)) == 'a\\r\\nçedilha\\0x\\nend')\n"
        "try fs.append_text(`{box}/new`, 'made')\n"
        "read(`{box}/new`)",
        check=check,
    )
    assert out == "16\ntrue\n[made]\n"


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"", ""),
        (b"\n", "[]\n"),
        (b"one", "[one]\n"),
        (b"one\n", "[one]\n"),
        (b"one\r\n\r\ntwo", "[one]\n[]\n[two]\n"),
    ],
)
def test_lines_drop_their_ending(tmp_path: Path, content: bytes, expected: str) -> None:
    out, _ = run(
        tmp_path,
        "for line in try fs.read_lines(`{box}/file`):\n    print(`[{line}]`)",
        setup=lambda box: (box / "file").write_bytes(content) and None,
    )
    assert out == expected


def test_bytes_round_trip_past_every_buffer_size(tmp_path: Path) -> None:
    data = bytes(range(256)) * 1025

    def check(box: Path) -> None:
        assert (box / "copy").read_bytes() == data
        assert (box / "empty").read_bytes() == b""

    out, _ = run(
        tmp_path,
        "let data = try fs.read_bytes(`{box}/file`)\n"
        "print(len(data))\n"
        "try fs.write_bytes(`{box}/copy`, data)\n"
        "try fs.write_bytes(`{box}/empty`, [])\n"
        "print(len(try fs.read_bytes(`{box}/empty`)))",
        setup=lambda box: (box / "file").write_bytes(data) and None,
        check=check,
    )
    assert out == "262400\n0\n"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc and /dev/full")
def test_files_without_a_size_and_full_devices(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "print(len(try fs.read_text('/proc/self/status')) > 100)\n"
        "show(fs.write_text('/dev/full', 'x'))\n"
        "print((try fs.info('/dev/full')).kind)",
    )
    assert out == "true\nno_space: write_text '/dev/full': No space left on device\nother\n"


def test_text_that_is_not_utf8_is_an_error(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "bad").write_bytes(b"ok\nno\xff\n")
        (box / "cut").write_bytes("é".encode()[:1])

    out, _ = run(
        tmp_path,
        "read(`{box}/bad`)\n"
        "read(`{box}/cut`)\n"
        "match fs.read_lines(`{box}/bad`):\n"
        "    Err(error) => print(error.message)\n"
        "    _ => print('never')\n"
        "print(len(try fs.read_bytes(`{box}/bad`)))",
        setup=setup,
    )
    assert out == (
        "invalid_data: read_text 'BOX/bad': not valid UTF-8 at byte 5\n"
        "invalid_data: read_text 'BOX/cut': not valid UTF-8 at byte 0\n"
        "read_lines 'BOX/bad': not valid UTF-8 at byte 5\n"
        "7\n"
    )


def test_errors_have_stable_codes_and_name_the_path(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "file").write_text("x")
        (box / "full/inner").mkdir(parents=True)

    out, _ = run(
        tmp_path,
        "read(`{box}/none`)\n"
        "read(box)\n"
        "read(`{box}/file/x`)\n"
        "read('')\n"
        "read('a\\0b')\n"
        "show(fs.write_text(box, 'x'))\n"
        "show(fs.make_dir(`{box}/file`))\n"
        "show(fs.make_dir(`{box}/file`, parents=true))\n"
        "show(fs.make_dir(`{box}/a/b`))\n"
        "show(fs.remove(`{box}/full`))\n"
        "show(fs.remove_dir(`{box}/full`))\n"
        "show(fs.remove_dir(`{box}/file`))\n"
        "show(fs.remove_dir(`{box}/file`, recursive=true))\n"
        "show(fs.remove_dir(`{box}/none`, recursive=true))\n"
        "show(fs.remove_dir(`{box}/full/.`, recursive=true))\n"
        "show(fs.remove_dir(`{box}/full/inner/..`, recursive=true))\n"
        "show(fs.rename(`{box}/none`, `{box}/x`))\n"
        "show(fs.rename(`{box}/file`, `{box}/full`))\n"
        "show(fs.rename('', `{box}/x`))\n"
        "show(fs.rename(`{box}/file`, ''))\n"
        "print(try fs.list_dir(`{box}/full`))",
        setup=setup,
    )
    lines = [line.split(": ", 1) for line in out.splitlines()]
    assert [line[0] for line in lines[:-1]] == [
        "not_found",
        "is_directory",
        "not_directory",
        "invalid_argument",
        "invalid_argument",
        "is_directory",
        "already_exists",
        "already_exists",
        "not_found",
        "is_directory",
        "not_empty",
        "not_directory",
        "not_directory",
        "not_found",
        "invalid_argument",
        "invalid_argument",
        "not_found",
        "is_directory",
        "invalid_argument",
        "invalid_argument",
    ]
    assert lines[0][1] == "read_text 'BOX/none': No such file or directory"
    assert lines[17][1].startswith("rename 'BOX/file' to 'BOX/full': ")
    assert out.splitlines()[-1] == "[inner]"


def test_a_file_in_the_middle_of_a_path_is_not_a_directory(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "for parents in [false, true]:\n    show(fs.make_dir(`{box}/file/b`, parents=parents))\n"
        "show(fs.make_dir(`{box}/file/`, parents=true))",
        setup=lambda box: (box / "file").write_text("x") and None,
    )
    assert [line.split(":")[0] for line in out.splitlines()] == ["not_directory", "not_directory", "already_exists"]


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root ignores permissions")
def test_recursive_removal_takes_an_empty_directory_it_cannot_read(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "tree/closed").mkdir(parents=True)
        (box / "tree/closed").chmod(0)

    out, _ = run(tmp_path, "show(fs.remove_dir(`{box}/tree`, recursive=true))", setup=setup)
    assert out == "ok\n"


EFFECT = """effect Log:
    fn log(text: string) -> None:
        ...

fn saved(path: string) -> bool:
    return fs.exists(path)

"""


@pytest.mark.parametrize(
    ("body", "result"),
    [
        (
            "    try fs.write_text(path, 'x')\n    perform Log.log('end')\n    return Ok(None)\n",
            "Result[None, IoError]",
        ),
        ("    if not fs.exists(path):\n        print('missing')\n    fs.write_text(path, 'x')\n", "None"),
        ("    if not saved(path):\n        print('missing')\n    fs.write_text(path, 'x')\n", "None"),
    ],
    ids=["try", "condition", "helper"],
)
def test_files_work_in_functions_with_effects(tmp_path: Path, body: str, result: str) -> None:
    out, _ = run(
        tmp_path,
        f"let done: {result} = handle work(`{{box}}/a`):\n"
        "    effect Log.log(text):\n        print(text)\n        return resume None\n"
        "print(try fs.read_text(`{box}/a`))"
        if result != "None"
        else "handle work(`{box}/a`):\n"
        "    effect Log.log(text):\n        print(text)\n        return resume None\n"
        "print(try fs.read_text(`{box}/a`))",
        functions=EFFECT + f"fn work(path: string) -> {result} & {{Log}}:\n    perform Log.log('start')\n{body}\n",
    )
    assert out == ("start\nend\nx\n" if result != "None" else "start\nmissing\nx\n")


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root ignores permissions")
def test_a_refused_file_is_permission_denied(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "file").write_text("x")
        (box / "file").chmod(0)

    out, _ = run(tmp_path, "read(`{box}/file`)\nshow(fs.write_text(`{box}/file`, 'y'))", setup=setup)
    assert [line.split(":")[0] for line in out.splitlines()] == ["permission_denied"] * 2


def test_info_and_checks_follow_links_unless_told(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "file").write_text("12345")
        (box / "file").chmod(0o640)
        os.utime(box / "file", ns=(0, 1_700_000_000_123_456_789))
        (box / "link").symlink_to("file")
        (box / "dangling").symlink_to("nowhere")

    out, _ = run(
        tmp_path,
        "for name in ['file', 'link']:\n"
        "    let details = try fs.info(`{box}/{name}`)\n"
        "    print(`{details.kind} {details.size} {details.modified_ms} {details.mode}`)\n"
        "print((try fs.info(`{box}/link`, follow=false)).kind)\n"
        "print((try fs.info(`{box}/dangling`, follow=false)).kind)\n"
        "print((try fs.info(box)).kind)\n"
        "print([fs.exists(`{box}/dangling`), fs.exists(`{box}/link`), fs.is_file(`{box}/link`)])\n"
        "print([fs.is_dir(`{box}/link`), fs.is_dir(box), fs.is_file(box), fs.exists('')])",
        setup=setup,
    )
    details = f"file 5 1700000000123 {0o640}\n"
    assert out == details * 2 + "link\nlink\ndirectory\n[false, true, true]\n[false, true, false, false]\n"


def test_directories_are_made_listed_renamed_and_removed(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "try fs.make_dir(`{box}//a/b/c/`, parents=true)\n"
        "try fs.make_dir(`{box}/a/b`, parents=true)\n"
        "for name in ['z', 'B', 'a b', 'é', '.hidden']:\n"
        "    try fs.write_text(`{box}/a/{name}`, name)\n"
        "print(try fs.list_dir(`{box}/a`))\n"
        "print(len(try fs.list_dir(`{box}/a/b/c`)))\n"
        "try fs.rename(`{box}/a/z`, `{box}/a/B`)\n"
        "read(`{box}/a/B`)\n"
        "try fs.rename(`{box}/a/b`, `{box}/moved`)\n"
        "try fs.remove_dir(`{box}/moved/c`)\n"
        "try fs.remove(`{box}/a/é`)\n"
        "print(try fs.list_dir(box))\n"
        "print(try fs.list_dir(`{box}/a`))",
    )
    assert out == "[.hidden, B, a b, b, z, é]\n0\n[z]\n[a, moved]\n[.hidden, B, a b]\n"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="other systems refuse such names")
def test_a_name_that_is_not_utf8_is_not_hidden(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "fine").write_text("")
        Path(os.fsdecode(os.fsencode(box) + b"/bad\xff")).write_text("")

    out, _ = run(
        tmp_path,
        "match fs.list_dir(box):\n    Err(error) => print(`{error.code}: {error.message}`)\n    _ => print('never')",
        setup=setup,
    )
    assert out == "invalid_data: list_dir 'BOX': a name in the directory is not valid UTF-8\n"


def test_recursive_removal_never_follows_links(tmp_path: Path) -> None:
    def setup(box: Path) -> None:
        (box / "outside").mkdir()
        (box / "outside/keep").write_text("keep")
        deep = box / "tree/one/two/three"
        deep.mkdir(parents=True)
        for index in range(300):
            (deep / f"file {index}").write_text("")
        (box / "tree/to-dir").symlink_to(box / "outside")
        (box / "tree/one/to-file").symlink_to(box / "outside/keep")
        (box / "tree/one/up").symlink_to("..")
        (box / "tree/dangling").symlink_to("nowhere")
        (box / "alias").symlink_to("outside")

    def check(box: Path) -> None:
        assert sorted(path.name for path in box.iterdir()) == ["alias", "outside"]
        assert (box / "outside/keep").read_text() == "keep"

    out, _ = run(
        tmp_path,
        "show(fs.remove_dir(`{box}/alias`, recursive=true))\n"
        "show(fs.remove_dir(`{box}/alias/`, recursive=true))\n"
        "show(fs.remove_dir(`{box}/tree//`, recursive=true))",
        setup=setup,
        check=check,
    )
    assert [line.split(":")[0] for line in out.splitlines()] == ["not_directory", "not_directory", "ok"]


def test_main_prints_the_error_it_returns(tmp_path: Path) -> None:
    out, err = run(tmp_path, "print('before')\nprint(try fs.read_text(`{box}/none`))", status=1)
    assert out == "before\n"
    assert err == "io error [not_found]: read_text 'BOX/none': No such file or directory\n"


@pytest.mark.parametrize(
    "body",
    [
        "return Err(IoError { code: 'c', message: `m {box}` })",
        "try:\n    print(try fs.read_text('/nowhere'))\ncatch error:\n"
        "    return Err(IoError { code: 'c', message: `m {box}` })\nfinally:\n    print('done')",
        "for i in 0..3:\n    if i == 1:\n        return Err(IoError { code: 'c', message: `m {box}` })",
    ],
    ids=["return", "catch and finally", "loop"],
)
def test_every_way_out_of_main_reports_and_releases_the_error(tmp_path: Path, body: str) -> None:
    _, err = run(tmp_path, body, status=1)
    assert err == "io error [c]: m BOX\n"


def test_natives_work_as_values_and_in_pipes(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "try fs.write_text(`{box}/a`, 'text')\n"
        "let reader: Callable[string, Result[string, IoError]] & {Blocking} = fs.read_text\n"
        "print(try reader(`{box}/a`))\n"
        "print(try (`{box}/a` |> fs.read_text))\n"
        "let results = [fs.read_text(`{box}/a`), fs.read_text(`{box}/b`)]\n"
        "print(len(results))",
    )
    assert out == "text\ntext\n2\n"
