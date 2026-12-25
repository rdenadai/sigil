"""Native behaviour of `std.files.path`, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/22c-paths-and-names.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.files.programs import run
from tests.e2e.native_harness import E2E_SKIP

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def check_table(tmp_path: Path, table: dict[str, str]) -> None:
    """Print every expression in one program and compare each with its text."""
    out, _ = run(tmp_path, "".join(f"print({expression})\n" for expression in table), returns="None")
    assert dict(zip(table, out.splitlines(), strict=True)) == table


def test_paths_are_joined_and_taken_apart(tmp_path: Path) -> None:
    check_table(
        tmp_path,
        {
            "path.join('a', 'b')": "a/b",
            "path.join('a/', 'b')": "a/b",
            "path.join('a', '/b')": "/b",
            "path.join('', 'b')": "b",
            "path.join('a', '')": "a",
            "path.join('/', 'b')": "/b",
            "path.join_all(['a', 'b', 'c'])": "a/b/c",
            "path.join_all(['a', '/b', 'c'])": "/b/c",
            "path.join_all(['ação'])": "ação",
            "path.join_all([]) == ''": "true",
            "path.parts('/a/b')": "[/, a, b]",
            "path.parts('a//b/')": "[a, b]",
            "path.parts('./a/..')": "[., a, ..]",
            "path.parts('').len()": "0",
            "path.parent('/a/b')": "/a",
            "path.parent('/a')": "/",
            "path.parent('/')": "/",
            "path.parent('a/b/')": "a",
            "path.parent('a')": ".",
            "path.parent('')": ".",
            "path.is_absolute('/a')": "true",
            "path.is_absolute('a/b')": "false",
            "path.is_absolute('')": "false",
        },
    )


def test_names_have_a_stem_and_an_extension(tmp_path: Path) -> None:
    table = {
        "/a/b.tar.gz": ("b.tar.gz", "b.tar", ".gz", "/a/b.tar.md"),
        "a.txt": ("a.txt", "a", ".txt", "a.md"),
        "./a": ("a", "a", "", "./a.md"),
        "dir.d/a": ("a", "a", "", "dir.d/a.md"),
        "dir/": ("dir", "dir", "", "dir.md"),
        ".hidden": (".hidden", ".hidden", "", ".hidden.md"),
        ".hidden.txt": (".hidden.txt", ".hidden", ".txt", ".hidden.md"),
        "..a": ("..a", "..a", "", "..a.md"),
        "a.": ("a.", "a", ".", "a.md"),
        "é.ç": ("é.ç", "é", ".ç", "é.md"),
        "a/..": ("..", "..", "", "a/.."),
        ".": (".", ".", "", "."),
        "/": ("", "", "", "/"),
        "": ("", "", "", ""),
    }
    calls = "".join(
        f"print(`[{{path.name('{p}')}}] [{{path.stem('{p}')}}] [{{path.extension('{p}')}}] "
        f"[{{path.with_extension('{p}', '.md')}}]`)\n"
        for p in table
    )
    out, _ = run(
        tmp_path,
        calls + "print(path.with_extension('a/b.txt', ''))\nprint(path.with_extension('a/b.txt', 'md'))",
        returns="None",
    )
    assert out.splitlines() == [*(" ".join(f"[{part}]" for part in row) for row in table.values()), "a/b", "a/b.md"]


def test_paths_are_normalized_and_made_relative_by_their_text(tmp_path: Path) -> None:
    normal = {
        "a/./b/../c": "a/c",
        "a//b/": "a/b",
        "../../a/../b": "../../b",
        "/../a": "/a",
        "/..": "/",
        "a/..": ".",
        "a/../..": "..",
        "": ".",
        ".": ".",
        "/": "/",
    }
    relative = {
        ("/a/b/c", "/a"): "b/c",
        ("/a/b", "/a/c/d"): "../../b",
        ("/a", "/a/"): ".",
        ("a", "."): "a",
        (".", "a"): "..",
        ("", ""): ".",
        ("../a", "b"): "../../a",
        ("../a", "../b"): "../a",
        ("a/x/../b", "a"): "b",
        ("/", "/a"): "..",
        ("a", ".."): "none",
        ("a", "../b"): "none",
        ("/a", "a"): "none",
    }
    check_table(
        tmp_path,
        {f"path.normalize('{path}')": result for path, result in normal.items()}
        | {f"path.relative('{path}', '{base}') ?? 'none'": result for (path, base), result in relative.items()},
    )


def test_an_absolute_path_starts_at_the_current_directory(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        "print(try fs.current_dir())\nprint(try path.absolute('a/../b'))\nprint(try path.absolute(''))\n"
        "print(try path.absolute('/a'))",
    )
    assert out == "BOX\nBOX/a/../b\nBOX\n/a\n"


def test_a_current_directory_that_has_gone_is_an_error(tmp_path: Path) -> None:
    out, err = run(tmp_path, "try fs.remove_dir(box)\nprint(try path.absolute('a'))", status=1)
    assert (out, err) == ("", "io error [NotFound]: current_dir '.': No such file or directory\n")


def test_patterns_match_one_name(tmp_path: Path) -> None:
    table = {
        ("a.txt", "*.txt"): True,
        ("a.txt", "*.md"): False,
        ("a.txt", "a.txt"): True,
        ("a.txt", "a.tx"): False,
        ("a.txt", "a.txt*"): True,
        ("a.txt", "?.txt"): True,
        ("ab.txt", "?.txt"): False,
        ("ç", "?"): True,
        ("aXbXc", "a*b*c"): True,
        ("abcabd", "*abd"): True,
        ("aaaa", "*a*a*a*a*a*"): False,
        ("", ""): True,
        ("", "*"): True,
        ("", "?"): False,
        ("a", ""): False,
        ("b", "[abc]"): True,
        ("d", "[abc]"): False,
        ("d", "[!abc]"): True,
        ("a", "[!abc]"): False,
        ("7", "[0-9]"): True,
        ("x", "[0-9a-fx-z]"): True,
        ("é", "[à-ü]"): True,
        ("-", "[a-]"): True,
        ("]", "[]a]"): True,
        ("a", "[!]]"): True,
        ("*", "[*]"): True,
        ("a", "[*]"): False,
        ("[a", "[a"): True,
        ("[", "["): True,
        ("!", "[!]"): False,
        ("[!]", "[!]"): True,
        (".a", "*"): False,
        (".a", "?a"): False,
        (".a", "[.]a"): False,
        (".a", ".*"): True,
    }
    check_table(
        tmp_path,
        {f"path.matches('{name}', '{pattern}')": str(result).lower() for (name, pattern), result in table.items()},
    )
