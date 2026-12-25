"""Read the `[dependencies]` of a `sigil.toml` or of a script's `# /// sigil` block, and edit them in place."""

from __future__ import annotations

import re
import stat
import tomllib
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from src.module_graph import INSECURE_URL, INVALID
from src.packages.model import Dependency, Manifest, PackageError, VerifySettings
from src.packages.version import VersionRange, parse_range

PROJECT_FILE = "sigil.toml"
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SECTION = re.compile(r"\s*\[\s*([^\]]*?)\s*\]\s*(#.*)?$")
_KEY = re.compile(r"""\s*(["']?)([A-Za-z0-9_-]+)\1\s*=""")
_USERINFO = re.compile(r"(?:[A-Za-z][A-Za-z0-9+.-]*://)?([^/@]*)@")
_SCP_URL = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*@[A-Za-z0-9][A-Za-z0-9.-]*:[^-].*")
_URL_SCHEMES = {"https", "ssh", "file"}
_INSECURE_SCHEMES = {"http", "git"}
_DEPENDENCY_KEYS = {"path", "git", "tag", "rev", "version", "registry", "folder"}
_SOLVER = re.compile(r"(z3|cvc5)( [0-9]+(\.[0-9]+)*)?")
_TOML_POSITION = re.compile(r" \((?:at line (?P<line>\d+), column (?P<column>\d+)|at end of document)\)$")
SCRIPT_START = "# /// sigil"
SCRIPT_END = "# ///"


def read_manifest(path: Path, display: str) -> Manifest:
    """Read the manifest of a path or git package; it must be a regular file, not a symlink.

    Unlike project discovery, which skips a manifest that another user owns, a package folder named on purpose
    is read whoever owns it.
    """
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise PackageError(f"'{display}' is not a regular file", display)
        text = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise PackageError(f"package has no manifest '{display}'", display) from None
    except (OSError, UnicodeError) as error:
        raise PackageError(f"cannot read '{display}': {error}", display) from None
    return parse_manifest(text, display)


def parse_manifest(text: str, display: str, *, script: bool = False, first_line: int = 1) -> Manifest:
    """Parse manifest text; `first_line` is where a script block's TOML starts in the script."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        message, line, column = _toml_error(str(error), text)
        # tomllib counts lines of `text`; the diagnostic counts lines of the file.
        line = None if line is None else line + first_line - 1
        what = "script block" if script else "project file"
        raise PackageError(f"cannot read {what}: {message}", display, line=line, column=column, code=None) from None
    name = version = members = members_line = None
    if not script and "workspace" in data:
        members, members_line = _workspace(data["workspace"], display, _lines(text, "workspace", first_line))
    # The root of a workspace needs no package of its own.
    if not script and (members is None or "package" in data):
        package = data.get("package")
        package = package if isinstance(package, dict) else {}
        name = package.get("name")
        if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name):
            line, column = _package_key(text, "name")
            raise PackageError("[package] name must be an identifier", display, line=line, column=column, code=None)
        version = package.get("version")
        if version is not None and not isinstance(version, str):
            line, column = _package_key(text, "version")
            raise PackageError("[package] version must be a string", display, line=line, column=column, code=None)
    registries = _registries(data.get("registries", {}), display, _lines(text, "registries", first_line))
    table = data.get("dependencies", {})
    if not isinstance(table, dict):
        raise PackageError("[dependencies] must be a table", display)
    lines = _lines(text, "dependencies", first_line)
    dependencies = tuple(
        _dependency(key, value, display, lines.get(key), registries) for key, value in sorted(table.items())
    )
    if members is not None and name is None and dependencies:
        raise PackageError("[dependencies] needs a [package]; declare them in a member", display)
    verify = None if script else _verify(data.get("verify"), display, _lines(text, "verify", first_line))
    return Manifest(name, version, dependencies, display, registries, members, members_line, verify)


def _verify(table: object, display: str, lines: dict[str, int]) -> VerifySettings | None:
    """Read `[verify]` (SEP-055)."""
    if table is None:
        return None
    if not isinstance(table, dict):
        raise PackageError("[verify] must be a table", display, code=None)
    for key, value in table.items():
        problem = None
        if key not in {"mode", "solver"}:
            problem = f"unknown [verify] key '{key}'; use mode or solver"
        elif key == "mode" and value != "strict":
            problem = '[verify] mode can only be "strict"'
        elif key == "solver" and not (isinstance(value, str) and _SOLVER.fullmatch(value)):
            problem = '[verify] solver must be "z3" or "cvc5", with a version if you like, as in "z3 4.13"'
        if problem is not None:
            raise PackageError(problem, display, line=lines.get(key), code=None)
    return VerifySettings("mode" in table, table.get("solver"))


def _workspace(table: object, display: str, lines: dict[str, int]) -> tuple[tuple[str, ...], int | None]:
    """Read `[workspace] members`, the folders of the packages that share the lock file."""
    line = lines.get("members")
    members = table.get("members") if isinstance(table, dict) else None
    if not isinstance(table, dict) or set(table) != {"members"} or not isinstance(members, list):
        raise PackageError("[workspace] has exactly the key 'members', a list of folders", display, line=line)
    problem = next(filter(None, map(member_path_problem, members)), None)
    if problem is None and len(set(members)) != len(members):
        problem = "a member is listed twice"
    if problem is not None:
        raise PackageError(f"[workspace] {problem}", display, line=line)
    return tuple(members), line


def member_path_problem(path: object) -> str | None:
    """Explain why an entry of `members` is not the relative path of a folder in the workspace."""
    if not isinstance(path, str) or not path:
        return "every member is the path of a folder"
    problem = _folder_problem(path, "member")
    if problem is None and any(char in path for char in "*?["):
        return f"member '{path}' cannot have a pattern; list each folder"
    return problem


def _folder_problem(path: str, label: str) -> str | None:
    """Explain why `path` is not the plain relative path of a folder."""
    if not path.isprintable():
        return f"{label} {path!r} has a control character"
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts or "\\" in path or str(pure) != path or path == ".":
        return f"{label} '{path}' must be a plain relative path such as 'libs/text'"
    return None


def _lines(text: str, section: str, first_line: int) -> dict[str, int]:
    return {key: line + first_line - 1 for key, line in _key_lines(text, section).items()}


def _registries(table: object, display: str, lines: dict[str, int]) -> dict[str, str]:
    """Read `[registries]`: each name maps to the git URL of an index."""
    if not isinstance(table, dict):
        raise PackageError("[registries] must be a table", display)
    for name, url in table.items():
        line = lines.get(name)
        if not _IDENTIFIER.fullmatch(name) or not isinstance(url, str) or not url:
            raise PackageError(f"registry '{name}' must be an identifier set to a git URL", display, line=line)
        problem = git_url_problem(url)
        if problem is not None:
            raise PackageError(f"registry '{name}': {problem[0]}", display, line=line, code=problem[1])
    return dict(table)


def _toml_error(error: str, text: str) -> tuple[str, int | None, int | None]:
    """Split a tomllib message from its position; Python 3.13 reports it only inside the message."""
    found = _TOML_POSITION.search(error)
    if found is None:
        return error, None, None
    if found["line"] is None:
        # The end of the document, counted the way tomllib counts positions.
        return error[: found.start()], text.count("\n") + 1, len(text) - text.rfind("\n")
    return error[: found.start()], int(found["line"]), int(found["column"])


def _package_key(text: str, key: str) -> tuple[int | None, int | None]:
    """Return where `key = ...` is written under `[package]`, or no location when it is absent or written inline."""
    section = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("["):
            header = _SECTION.match(stripped)
            section = header[1] if header else None
        elif section == "package" and re.match(rf"{key}\s*=", stripped):
            return number, line.index(key) + 1
    return None, None


def _dependency(name: str, value: object, display: str, line: int | None, registries: dict[str, str]) -> Dependency:
    def fail(message: str) -> PackageError:
        return PackageError(f"dependency '{name}': {message}", display, line=line)

    if not _IDENTIFIER.fullmatch(name) or name == "std":
        raise fail("a dependency key must be an identifier other than 'std'")
    if isinstance(value, str):
        return Dependency(name, version=_range(value, fail), line=line)
    if not isinstance(value, dict):
        raise fail('expected a version string or a table such as { path = "..." }')
    unknown = sorted(set(value) - _DEPENDENCY_KEYS)
    if unknown:
        raise fail(f"unknown key '{unknown[0]}'")
    if any(not isinstance(item, str) or not item for item in value.values()):
        raise fail("every value must be a non-empty string")
    if "path" not in value and "git" not in value:
        return _registry_dependency(name, value, line, registries, fail)
    if ("path" in value) == ("git" in value):
        raise fail("give exactly one of 'path' and 'git'")
    if "path" in value:
        if len(value) > 1:
            raise fail("a path dependency takes only 'path'")
        return Dependency(name, path=value["path"], line=line)
    if "registry" in value:
        raise fail("'registry' takes a version, not 'git'")
    if sum(key in value for key in ("tag", "rev", "version")) > 1:
        raise fail("give at most one of 'tag', 'rev', and 'version'")
    problem = git_url_problem(value["git"])
    if problem is not None:
        raise PackageError(f"dependency '{name}': {problem[0]}", display, line=line, code=problem[1])
    for key in ("tag", "rev"):
        if key in value and (value[key].startswith("-") or any(char.isspace() for char in value[key])):
            raise fail(f"invalid {key} '{value[key]}'")
    folder = value.get("folder")
    folder_problem = _folder_problem(folder, "folder") if folder is not None else None
    if folder_problem is not None:
        raise fail(folder_problem)
    return Dependency(
        name,
        git=value["git"],
        tag=value.get("tag"),
        rev=value.get("rev"),
        version=_range(value.get("version", "*"), fail),
        line=line,
        folder=folder,
    )


def _registry_dependency(
    name: str, value: dict[str, str], line: int | None, registries: dict[str, str], fail: Callable[[str], PackageError]
) -> Dependency:
    """`{ version = "1.2", registry = "name" }`: a version from a declared index; never a fallback to another."""
    if any(key in value for key in ("tag", "rev", "folder")):
        raise fail("'tag', 'rev', and 'folder' need 'git'")
    if "version" not in value:
        raise fail("give one of 'path', 'git', and 'version'")
    registry = value.get("registry")
    if registry is not None and registry not in registries:
        raise fail(f"registry '{registry}' is not declared in [registries]")
    index = registries[registry] if registry is not None else None
    return Dependency(name, version=_range(value["version"], fail), line=line, registry=registry, index=index)


def _range(text: str, fail: Callable[[str], PackageError]) -> VersionRange:
    try:
        return parse_range(text)
    except ValueError as error:
        raise fail(str(error)) from None


def git_url_problem(url: str) -> tuple[str, str] | None:
    """Explain why `url` may not be a git source, with its diagnostic code, or return None.

    Only https, ssh (also as `user@host:path`), file URLs and absolute paths pass. http and git send the code
    unencrypted and unauthenticated, so anyone on the path could swap it, and a password, token, query, or fragment
    in a URL would end up in `sigil.toml` or `sigil.lock`: all are E0345, checked first, and no message repeats the
    user part of a URL. A leading `-` would read as a git option and `::` selects a transport helper such as
    `ext::`, which runs commands.
    """
    shown = redact_url(url)
    user = _USERINFO.match(url)
    if user is not None and (":" in user[1] or url.lower().startswith(("https:", "http:"))):
        return "a git URL must not hold credentials; let git authenticate", INSECURE_URL
    if "?" in url or "#" in url:
        return "a git URL must not have a query or fragment, which can hold tokens", INSECURE_URL
    if url.startswith("-") or any(char.isspace() or ord(char) < 32 for char in url) or "::" in url:
        return f"invalid git URL '{shown}'", INVALID
    if "://" in url:
        try:
            parts = urlsplit(url)
            host, user_name = parts.hostname or "", parts.username or ""
        except ValueError:
            return f"invalid git URL '{shown}'", INVALID
        if parts.scheme in _INSECURE_SCHEMES:
            return f"git URL '{shown}' is not encrypted; use https:// or ssh://", INSECURE_URL
        if parts.scheme not in _URL_SCHEMES:
            return f"unsupported git URL scheme '{parts.scheme}'", INVALID
        # urlsplit finds a user part that the pattern above, which stops at the first `/`, may not.
        if parts.password is not None or (parts.scheme == "https" and parts.username is not None):
            return "a git URL must not hold credentials; let git authenticate", INSECURE_URL
        # ssh reads a host or user that starts with `-` as an option.
        if host.startswith("-") or user_name.startswith("-"):
            return f"invalid git URL '{shown}'", INVALID
        return None
    if Path(url).is_absolute() or _SCP_URL.fullmatch(url):
        return None
    return f"git dependency '{shown}' must be a URL or an absolute path", INVALID


def redact_url(url: str) -> str:
    """Hide everything before the last `@` of a URL's address, where a user name, password, or token sits."""
    scheme, separator, rest = url.partition("://")
    if not separator:
        scheme, rest = "", url
    return url if "@" not in rest else f"{scheme}{separator}***@{rest.rpartition('@')[2]}"


def _key_lines(text: str, table: str) -> dict[str, int]:
    """Return the 1-based line of each key of a table such as `[dependencies]`, for diagnostics."""
    found: dict[str, int] = {}
    section = None
    for number, line in enumerate(text.splitlines(), 1):
        header = _SECTION.match(line)
        if header is not None:
            section = header[1].replace(" ", "")
            if section.startswith(f"{table}."):
                found.setdefault(section.removeprefix(f"{table}.").strip("\"'"), number)
            continue
        key = _KEY.match(line)
        if section == table and key is not None:
            found.setdefault(key[2], number)
    return found


def script_block(source: str, display: str) -> tuple[str, int] | None:
    """Return the TOML of a `# /// sigil` block at the top of a script and its first line, or None.

    The block may follow a shebang, blank lines, and comments. Each line inside it starts with `#`.
    """
    lines = source.splitlines()
    for start, line in enumerate(lines):
        if line.rstrip() == SCRIPT_START:
            break
        if line.strip() and not line.lstrip().startswith("#"):
            return None
    else:
        return None
    body: list[str] = []
    for end, line in enumerate(lines[start + 1 :], start + 1):
        if line.rstrip() == SCRIPT_END:
            for later, other in enumerate(lines[end + 1 :], end + 2):
                if other.rstrip() == SCRIPT_START:
                    raise PackageError(f"a script can have only one '{SCRIPT_START}' block", display, line=later)
            return "\n".join(body) + "\n", start + 2
        if line != "#" and not line.startswith("# "):
            break
        body.append(line[2:])
    raise PackageError(f"'{SCRIPT_START}' block has no closing '{SCRIPT_END}' line", display, line=start + 1)


def edit_dependency(text: str, name: str, value: str | None) -> str:
    """Set (or with None, remove) the `name = value` line of `[dependencies]`, keeping the rest of the text."""
    lines = text.splitlines(keepends=True)
    headers = [(index, _SECTION.match(line)) for index, line in enumerate(lines)]
    sections = [(index, match[1].replace(" ", "")) for index, match in headers if match is not None]
    if any(section == f"dependencies.{name}" for _, section in sections):
        raise ValueError(f"'{name}' is declared as a [dependencies.{name}] table; edit sigil.toml by hand")
    start = next((index for index, section in sections if section == "dependencies"), None)
    if start is None:
        if value is None:
            raise ValueError(f"'{name}' is not a dependency")
        prefix = text if not text or text.endswith("\n") else text + "\n"
        return f"{prefix}{'\n' if prefix.strip() else ''}[dependencies]\n{name} = {value}\n"
    end = next((index for index, _ in sections if index > start), len(lines))
    entry = next((index for index in range(start + 1, end) if _key_is(lines[index], name)), None)
    if value is None:
        if entry is None:
            raise ValueError(f"'{name}' is not a dependency")
        del lines[entry]
    elif entry is not None:
        lines[entry] = f"{name} = {value}\n"
    else:
        last = max((index for index in range(start, end) if lines[index].strip()), default=start)
        if not lines[last].endswith("\n"):
            lines[last] += "\n"
        lines.insert(last + 1, f"{name} = {value}\n")
    return "".join(lines)


def _key_is(line: str, name: str) -> bool:
    key = _KEY.match(line)
    return key is not None and key[2] == name


def toml_string(text: str) -> str:
    """Quote `text` as a TOML basic string."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return (
        '"' + "".join(char if ord(char) >= 32 and ord(char) != 127 else f"\\u{ord(char):04x}" for char in escaped) + '"'
    )
