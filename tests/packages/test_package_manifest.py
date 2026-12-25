"""`[dependencies]` in `sigil.toml` and in a script's `# /// sigil` block, and edits by `sigil add` and `remove`."""

from __future__ import annotations

import tomllib

import pytest

from src.packages.manifest import edit_dependency, parse_manifest, script_block, toml_string
from src.packages.model import Dependency, PackageError
from src.packages.version import parse_range

# docs/examples/02-intermediate/21-packages/main.sl: [dependencies] entries and script blocks.
HEADER = '[package]\nname = "app"\nversion = "0.1.0"\n\n'


def dependencies(text: str) -> dict[str, Dependency]:
    return {dependency.name: dependency for dependency in parse_manifest(HEADER + text, "sigil.toml").dependencies}


def test_path_git_and_registry_dependencies() -> None:
    found = dependencies(
        "[dependencies]\n"
        'local = { path = "../local" }\n'
        'json = { git = "https://example.com/json.git", version = "^1.2" }\n'
        'pinned = { git = "file:///srv/pinned", tag = "v2.0.0" }\n'
        'exact = { git = "git@example.com:exact.git", rev = "abc123" }\n'
        'nested = { git = "https://example.com/all.git", folder = "libs/my text", version = "^1.2" }\n'
        'nested_tag = { git = "https://example.com/all.git", folder = "libs/a&b#c", tag = "v2" }\n'
        'later = "0.5.1"\n'
    )
    assert (found["local"].path, found["local"].line) == ("../local", 6)
    assert found["json"].git is not None and found["json"].version is not None
    assert (1, 9, 0) in found["json"].version
    assert found["json"].git_source == "git+https://example.com/json.git"
    assert found["pinned"].git_source == "git+file:///srv/pinned?tag=v2.0.0"
    assert found["exact"].git_source == "git+git@example.com:exact.git?rev=abc123"
    assert found["nested"].git_source == "git+https://example.com/all.git?folder=libs/my%20text"
    assert found["nested_tag"].git_source == "git+https://example.com/all.git?folder=libs/a%26b%23c&tag=v2"
    assert (found["later"].path, found["later"].git, found["later"].version) == (None, None, parse_range("0.5.1"))


def test_table_form_records_its_header_line() -> None:
    found = dependencies('[dependencies.local]\npath = "../local"\n')
    assert found["local"].line == 5


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ('"my-lib" = { path = "x" }', "must be an identifier"),
        ('std = { path = "x" }', "other than 'std'"),
        ("x = 1", "expected a version string"),
        ('x = { path = "a", tag = "v1" }', "takes only 'path'"),
        ('x = { path = "a", git = "/srv/a" }', "exactly one of 'path' and 'git'"),
        ('x = { branch = "main" }', "unknown key 'branch'"),
        ('x = { git = "/srv/a", tag = "v1", rev = "abc" }', "at most one"),
        ('x = { path = "a", folder = "b" }', "takes only 'path'"),
        ('x = { version = "1.0", folder = "b" }', "'folder' need 'git'"),
        ('x = { git = "/srv/a", folder = "" }', "non-empty string"),
        ('x = { git = "/srv/a", folder = "." }', "folder '.' must be a plain relative path"),
        ('x = { git = "/srv/a", folder = "../b" }', "folder '../b' must be a plain relative path"),
        ('x = { git = "/srv/a", folder = "b/../../c" }', "must be a plain relative path"),
        ('x = { git = "/srv/a", folder = "/b" }', "folder '/b' must be a plain relative path"),
        ('x = { git = "/srv/a", folder = "b/" }', "folder 'b/' must be a plain relative path"),
        ('x = { git = "/srv/a", folder = "b\\\\c" }', "must be a plain relative path"),
        ('x = { git = "/srv/a", folder = "b\\u0007" }', "has a control character"),
        ('x = { git = "--upload-pack=touch /tmp/pwned" }', "invalid git URL"),
        ('x = { git = "ext::sh -c touch% /tmp/pwned" }', "invalid git URL"),
        ('x = { git = "ext::helper" }', "invalid git URL"),
        ('x = { git = "ssh://[-o]/r" }', "invalid git URL"),
        ('x = { git = "https://[::1" }', "invalid git URL"),
        ('x = { git = "ssh://-oProxyCommand=x/r" }', "invalid git URL"),
        ('x = { git = "ssh://-oProxyCommand=x@example.com/r" }', "invalid git URL"),
        ('x = { git = "git@-oProxyCommand=x:r" }', "must be a URL or an absolute path"),
        ('x = { git = "ftp://example.com/x.git" }', "unsupported git URL scheme"),
        ('x = { git = "../relative" }', "must be a URL or an absolute path"),
        ('x = { git = "/srv/a", tag = "--force" }', "invalid tag"),
        ('x = { git = "/srv/a", version = "latest" }', "invalid version range"),
        ('x = { path = "" }', "non-empty string"),
    ],
)
def test_invalid_dependency_is_an_error(entry: str, message: str) -> None:
    with pytest.raises(PackageError, match=message) as raised:
        dependencies(f"[dependencies]\n{entry}\n")
    assert raised.value.line == 6
    assert raised.value.code == "E0343"


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://example.com/x.git", "is not encrypted; use https:// or ssh://"),
        ("HTTP://example.com/x.git", "is not encrypted"),
        ("git://example.com/x.git", "is not encrypted"),
        ("https://user:secret@example.com/x.git", "must not hold credentials"),
        ("https://token@example.com/x.git", "must not hold credentials"),
        ("ssh://git:secret@example.com/x.git", "must not hold credentials"),
        ("http://user:secret@example.com/x.git", "must not hold credentials"),
        ("git://user:secret@example.com/x.git", "must not hold credentials"),
        ("ftp://user:secret@example.com/x.git", "must not hold credentials"),
        ("git:secret@example.com:x.git", "must not hold credentials"),
        ("https://example.com/x.git?private_token=secret", "must not have a query or fragment"),
        ("https://example.com/x.git#secret", "must not have a query or fragment"),
        ("/srv/x?secret", "must not have a query or fragment"),
    ],
)
def test_insecure_git_url_is_refused(url: str, message: str) -> None:
    with pytest.raises(PackageError, match=message) as raised:
        dependencies(f'[dependencies]\nx = {{ git = "{url}" }}\n')
    assert (raised.value.line, raised.value.code) == (6, "E0345")
    assert "secret" not in str(raised.value)


@pytest.mark.parametrize(
    "url",
    ["ext::secret@host", "secret@-host:r", "ssh://secret @host/r", "ssh://secret@-host/r", "ftp://secret@h/r"],
)
def test_invalid_git_url_message_hides_the_user_part(url: str) -> None:
    with pytest.raises(PackageError) as raised:
        dependencies(f'[dependencies]\nx = {{ git = "{url}" }}\n')
    assert "secret" not in str(raised.value)


@pytest.mark.parametrize(
    "url",
    ["https://example.com/x.git", "ssh://git@example.com/x.git", "git@example.com:x.git", "file:///srv/x", "/srv/x"],
)
def test_secure_git_url_is_accepted(url: str) -> None:
    assert dependencies(f'[dependencies]\nx = {{ git = "{url}" }}\n')["x"].git == url


def test_script_block_after_a_shebang() -> None:
    source = (
        "#!/usr/bin/env sigil\n"
        "# /// sigil\n"
        "# [dependencies]\n"
        '# local = { path = "lib" }\n'
        "# ///\n"
        "fn main():\n"
        "    print(1)\n"
    )
    text, first_line = script_block(source, "tool.sl") or ("", 0)
    assert first_line == 3
    manifest = parse_manifest(text, "tool.sl", script=True, first_line=first_line)
    assert manifest.name is None
    assert [(dependency.name, dependency.line) for dependency in manifest.dependencies] == [("local", 4)]


@pytest.mark.parametrize(
    "source",
    [
        "fn main():\n    print(1)\n",
        "fn main():\n    print(1)\n# /// sigil\n# [dependencies]\n# ///\n",
        "# a comment\n",
    ],
)
def test_no_script_block(source: str) -> None:
    assert script_block(source, "tool.sl") is None


def test_unclosed_script_block_is_an_error() -> None:
    with pytest.raises(PackageError, match="no closing") as raised:
        script_block("# /// sigil\n# [dependencies]\nfn main():\n    print(1)\n", "tool.sl")
    assert (raised.value.filename, raised.value.line) == ("tool.sl", 1)


def test_edit_adds_replaces_and_removes_entries() -> None:
    text = HEADER + '[dependencies]\nold = { path = "old" }\n\n[lint]\nx = 1\n'
    added = edit_dependency(text, "new", '{ path = "new" }')
    assert added == HEADER + '[dependencies]\nold = { path = "old" }\nnew = { path = "new" }\n\n[lint]\nx = 1\n'
    replaced = edit_dependency(added, "old", '{ path = "elsewhere" }')
    assert 'old = { path = "elsewhere" }\n' in replaced
    removed = edit_dependency(replaced, "old", None)
    assert "old" not in removed and tomllib.loads(removed)["lint"] == {"x": 1}


def test_edit_creates_the_section() -> None:
    assert (
        edit_dependency(HEADER.rstrip("\n"), "x", '{ path = "x" }') == HEADER + '[dependencies]\nx = { path = "x" }\n'
    )


def test_edit_refuses_table_form_and_unknown_names() -> None:
    with pytest.raises(ValueError, match="by hand"):
        edit_dependency(HEADER + '[dependencies.x]\npath = "x"\n', "x", None)
    with pytest.raises(ValueError, match="not a dependency"):
        edit_dependency(HEADER + "[dependencies]\n", "x", None)


@pytest.mark.parametrize(
    "text", ["plain", 'a "quote"', "back\\slash", "tab\there", "line\nbreak", "\x00\x1f\x7f", "ação"]
)
def test_toml_string_round_trips(text: str) -> None:
    assert tomllib.loads(f"value = {toml_string(text)}")["value"] == text


def test_second_script_block_is_an_error() -> None:
    source = "# /// sigil\n# [dependencies]\n# ///\n# /// sigil\n# [dependencies]\n# ///\nfn main():\n    print(1)\n"
    with pytest.raises(PackageError, match="only one") as raised:
        script_block(source, "tool.sl")
    assert raised.value.line == 4


def test_toml_error_in_a_script_block_has_its_file_line() -> None:
    source = "#!/usr/bin/env sigil\n# /// sigil\n# [dependencies]\n# x = {\n# ///\n"
    text, first_line = script_block(source, "tool.sl") or ("", 0)
    with pytest.raises(PackageError, match="cannot read script block") as raised:
        parse_manifest(text, "tool.sl", script=True, first_line=first_line)
    assert raised.value.line == 4
    assert "(at line" not in raised.value.message
