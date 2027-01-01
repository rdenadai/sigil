"""Imports of packages through `--check`: the first part of an import names a dependency."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.packages.commands import check_json, sigil
from tests.packages.conftest import write_files

# docs/examples/02-intermediate/21-packages/main.sl: imports name a dependency, and its folder is a source root.
GREET = {
    "greet/sigil.toml": '[package]\nname = "greet"\nversion = "0.2.0"\n',
    "greet/words.sl": "import greet.style\n\nexport fn hello() -> string:\n    return greet.style.loud('hello')\n",
    "greet/style.sl": "module greet.style\n\nexport fn loud(text: string) -> string:\n    return text\n",
}


def project(tmp_path: Path, dependencies: str, main: str, files: dict[str, str] | None = None) -> Path:
    manifest = f'[package]\nname = "app"\nversion = "0.1.0"\n\n[dependencies]\n{dependencies}'
    write_files(tmp_path, {**GREET, "app/sigil.toml": manifest, "app/main.sl": main, **(files or {})})
    return tmp_path / "app/main.sl"


def check(entry: Path, capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    assert check_json(entry) == 0
    return json.loads(capsys.readouterr().out)["diagnostics"]


def codes(diagnostics: list[dict[str, object]]) -> list[object]:
    return [diagnostic["code"] for diagnostic in diagnostics]


USE_GREET = "import greet.words\n\nfn main() -> None:\n    print(greet.words.hello())\n"


def test_path_dependency_is_an_extra_source_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'greet = { path = "../greet" }\n', USE_GREET)
    assert check(entry, capsys) == []


def test_check_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str], cache: Path) -> None:
    entry = project(tmp_path, 'greet = { path = "../greet" }\n', USE_GREET)
    before = sorted(tmp_path.rglob("*"))
    check(entry, capsys)
    assert sorted(tmp_path.rglob("*")) == before
    assert not cache.exists()


def test_local_folder_named_like_a_dependency(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'greet = { path = "../greet" }\n', USE_GREET, {"app/greet/words.sl": ""})
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0339"
    assert diagnostic["message"] == "local 'greet' has the name of the dependency 'greet'"
    assert (diagnostic["file"], diagnostic["line"]) == ("main.sl", 1)


def test_program_cannot_import_an_indirect_dependency(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = {
        "wrap/sigil.toml": '[package]\nname = "wrap"\n\n[dependencies]\ngreet = { path = "../greet" }\n',
        "wrap/api.sl": "import greet.words\n\nexport fn hi() -> string:\n    return greet.words.hello()\n",
    }
    main = "import wrap.api\nimport greet.words\n\nfn main() -> None:\n    print(wrap.api.hi())\n"
    entry = project(tmp_path, 'wrap = { path = "../wrap" }\n', main, files)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0341"
    assert diagnostic["message"] == "'greet' is not a dependency of this program"
    assert diagnostic["line"] == 2


def test_package_imports_only_itself_std_and_its_dependencies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {"greet/words.sl": "import style\n\nexport fn hello() -> string:\n    return 'hi'\n", "greet/style.sl": ""}
    entry = project(tmp_path, 'greet = { path = "../greet" }\n', USE_GREET, files)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0341"
    assert diagnostic["message"] == "package 'greet' cannot import 'style': 'style' is not one of its dependencies"
    assert diagnostic["file"] == "<greet>/words.sl"


def test_package_module_declaration_must_match(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = {"greet/style.sl": "module style\n\nexport fn loud(text: string) -> string:\n    return text\n"}
    entry = project(tmp_path, 'greet = { path = "../greet" }\n', USE_GREET, files)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["message"] == "module declaration 'style' does not match path 'greet.style'"


def test_package_itself_is_not_a_module(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'greet = { path = "../greet" }\n', "import greet\n\nfn main() -> None:\n    print(1)\n")
    [diagnostic] = check(entry, capsys)
    assert "'greet' is a package, not a module" in str(diagnostic["message"])


def test_missing_module_of_a_package(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(
        tmp_path, 'greet = { path = "../greet" }\n', "import greet.nope\n\nfn main() -> None:\n    print(1)\n"
    )
    [diagnostic] = check(entry, capsys)
    assert diagnostic["message"] == "module 'greet.nope' not found at '<greet>/nope.sl'"


def test_unfetched_git_dependency_says_how_to_fetch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], cache: Path
) -> None:
    entry = project(
        tmp_path,
        'greet = { git = "https://example.invalid/greet.git" }\n',
        USE_GREET,
    )
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0342"
    assert diagnostic["message"] == "package 'greet' has no matching lock entry; run `sigil fetch`"
    assert not cache.exists() and not (tmp_path / "app/sigil.lock").exists()


def test_registry_dependency_without_an_index_asks_for_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'greet = "0.2.0"\n', USE_GREET)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0342"
    assert "no default package index is configured" in str(diagnostic["message"])
    assert "sigil/config.toml" in str(diagnostic["message"])


def test_unused_unavailable_dependency_is_fine(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'json = "0.5.1"\n', "fn main() -> None:\n    print(1)\n")
    assert check(entry, capsys) == []


def test_two_sources_for_one_package_conflict(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = {
        "other/greet/sigil.toml": '[package]\nname = "greet"\n',
        "wrap/sigil.toml": '[package]\nname = "wrap"\n\n[dependencies]\ngreet = { path = "../other/greet" }\n',
    }
    entry = project(tmp_path, 'greet = { path = "../greet" }\nwrap = { path = "../wrap" }\n', USE_GREET, files)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0340"
    assert diagnostic["message"] == (
        "version conflict for package 'greet': this requires path+../other/greet, "
        "but another requirement chose 0.2.0 from path+../greet"
    )
    assert (diagnostic["file"], diagnostic["line"]) == ("../wrap/sigil.toml", 5)


def test_dependency_key_must_match_package_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'hello = { path = "../greet" }\n', USE_GREET)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0343"
    assert diagnostic["message"] == "dependency 'hello' names the package 'greet'; the key must match"
    assert (diagnostic["file"], diagnostic["line"]) == (str(tmp_path / "app/sigil.toml"), 6)


def test_missing_path_dependency(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'gone = { path = "../gone" }\n', USE_GREET)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["message"] == "path dependency 'gone' not found at '../gone'"


def test_script_block_declares_dependencies(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_files(tmp_path, GREET)
    script = tmp_path / "tool.sl"
    script.write_text(
        '#!/usr/bin/env sigil\n# /// sigil\n# [dependencies]\n# greet = { path = "greet" }\n# ///\n' + USE_GREET
    )
    assert check(script, capsys) == []


def test_script_block_inside_a_project_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, "", "# /// sigil\n# [dependencies]\n# ///\nfn main() -> None:\n    print(1)\n")
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0343"
    assert diagnostic["line"] == 1


WRAP = {
    "wrap/sigil.toml": '[package]\nname = "wrap"\n\n[dependencies]\ngreet = { path = "../greet" }\n',
    "wrap/api.sl": "import greet.words\n\nexport fn hi() -> string:\n    return greet.words.hello()\n",
}


def test_local_module_wins_over_an_undeclared_package(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    local = {"app/greet.sl": "export fn mine() -> string:\n    return 'mine'\n", **WRAP}
    main = "import wrap.api\nimport greet\n\nfn main() -> None:\n    print(wrap.api.hi())\n    print(greet.mine())\n"
    entry = project(tmp_path, 'wrap = { path = "../wrap" }\n', main, local)
    assert check(entry, capsys) == []


def test_one_name_cannot_be_local_and_in_a_package(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    local = {"app/greet/words.sl": "export fn hello() -> string:\n    return 'mine'\n", **WRAP}
    main = "import greet.words\nimport wrap.api\n\nfn main() -> None:\n    print(wrap.api.hi())\n"
    entry = project(tmp_path, 'wrap = { path = "../wrap" }\n', main, local)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0339"
    assert diagnostic["message"] == "module 'greet.words' names both a local module and a module of package 'greet'"
    assert diagnostic["file"] == "<wrap>/api.sl"


def test_unparsable_git_url_is_a_diagnostic(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = project(tmp_path, 'greet = { git = "ssh://[-o]/r" }\n', USE_GREET)
    [diagnostic] = check(entry, capsys)
    assert diagnostic["code"] == "E0343"
    assert diagnostic["message"] == "dependency 'greet': invalid git URL 'ssh://[-o]/r'"


def test_project_manifest_is_read_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = project(tmp_path, 'greet = { path = "../greet" }\n', USE_GREET)
    manifest = tmp_path / "app/sigil.toml"
    binary = os.environ.get("SIGIL_STANDALONE_PACKAGES")
    if binary is not None:
        tracer = shutil.which("strace")
        if tracer is None:
            pytest.skip("native manifest open counting requires strace")
        report = tmp_path / "opens.log"
        observed = subprocess.run(
            [
                tracer,
                "-f",
                "-o",
                report,
                "-e",
                "trace=open,openat,openat2",
                "-P",
                manifest,
                binary,
                "check",
                "--format=json",
                entry,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert observed.returncode == 0, observed.stderr
        assert json.loads(observed.stdout)["diagnostics"] == []
        assert sum("O_RDONLY" in line and " = -1" not in line for line in report.read_text().splitlines()) == 1
        return
    reads: list[Path] = []
    read_bytes = Path.read_bytes

    def counting(path: Path) -> bytes:
        if path == manifest:
            reads.append(path)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", counting)
    assert check(entry, capsys) == []
    assert len(reads) == 1


SELF = {
    "sigil.toml": '[package]\nname = "text"\nversion = "1.0.0"\n',
    "frame.sl": "module text.frame\n\nexport fn wrap(line: string) -> string:\n    return `[{line}]`\n",
    "banner.sl": "module text.banner\n\nimport text.frame\n\nexport let title = text.frame.wrap('a')\n",
}


def self_errors(entry: Path, capsys: pytest.CaptureFixture[str]) -> list[tuple[str, str]]:
    capsys.readouterr()
    assert check_json(entry) == 0
    return [(item["file"], item["message"]) for item in json.loads(capsys.readouterr().out)["diagnostics"]]


def test_a_module_of_a_package_compiles_on_its_own(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_files(tmp_path, SELF)
    assert self_errors(tmp_path / "banner.sl", capsys) == []
    write_files(tmp_path, {"tests/banner_test.sl": "import text.banner\n\ntest 'title':\n    assert_eq(1, 1)\n"})
    assert self_errors(tmp_path / "tests/banner_test.sl", capsys) == []
    write_files(tmp_path, {"frame.sl": "module text.frame\n\nexport let wrap: int32 = 'a'\n"})
    assert self_errors(tmp_path / "banner.sl", capsys)[0][0] == "frame.sl"
    write_files(tmp_path, {"banner.sl": "module text.other\n"})
    [(_, message)] = self_errors(tmp_path / "banner.sl", capsys)
    assert message == "module declaration 'text.other' does not match path 'banner'"


def test_a_local_folder_with_the_name_of_the_package_comes_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_files(tmp_path, {**SELF, "text/frame.sl": "module text.frame\n\nexport let nearby = 1\n"})
    write_files(tmp_path, {"main.sl": "from text.frame import nearby\n\nprint(nearby)\n"})
    assert self_errors(tmp_path / "main.sl", capsys) == []


def test_lint_finds_the_packages_of_a_project(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_files(tmp_path / "text", SELF)
    write_files(
        tmp_path / "app",
        {
            "sigil.toml": '[package]\nname = "app"\n[dependencies]\ntext = { path = "../text" }\n',
            "main.sl": "import text.banner\n\nprint(text.banner.title)\n",
        },
    )
    assert sigil(["lint", str(tmp_path)]) == 0
    assert "not linted" not in capsys.readouterr().out


@pytest.mark.parametrize("direct", [True, False])
def test_a_dependency_cannot_have_the_name_of_the_program(
    tmp_path: Path, direct: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    # The program's own folder must not take the place of the package that the lock file pins.
    write_files(
        tmp_path / "other", {"sigil.toml": '[package]\nname = "app"\n', "tool.sl": "export let from_other = 1\n"}
    )
    write_files(
        tmp_path / "lib", {"sigil.toml": '[package]\nname = "lib"\n[dependencies]\napp = { path = "../other" }\n'}
    )
    write_files(tmp_path / "lib", {"use.sl": "import app.tool\n\nexport let value = 1\n"})
    dependency = 'app = { path = "../other" }' if direct else 'lib = { path = "../lib" }'
    manifest = f'[package]\nname = "app"\n[dependencies]\n{dependency}\n'
    main = "import app.tool\n" if direct else "import lib.use\n"
    write_files(tmp_path / "app", {"sigil.toml": manifest, "main.sl": main, "tool.sl": "export let own = 1\n"})
    [(file, message)] = self_errors(tmp_path / "app/main.sl", capsys)
    assert message.startswith("version conflict for package 'app': this requires path+../other, but the package at")
    assert sigil(["fetch", str(tmp_path / "app")]) == 1
    assert "E0340" in capsys.readouterr().err
    assert not (tmp_path / "app/sigil.lock").exists()


def test_a_package_can_come_back_through_its_dependency(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_files(
        tmp_path,
        {
            "app/sigil.toml": '[package]\nname = "app"\n[dependencies]\nlib = { path = "../lib" }\n',
            "app/main.sl": "import lib.use\n\nprint(lib.use.value)\n",
            "app/base.sl": "export let one = 1\n",
            "lib/sigil.toml": '[package]\nname = "lib"\n[dependencies]\napp = { path = "../app" }\n',
            "lib/use.sl": "import app.base\n\nexport let value = app.base.one\n",
        },
    )
    assert self_errors(tmp_path / "app/main.sl", capsys) == []
