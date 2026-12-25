"""The package subcommands of `sigil`: `new`, `fetch`, `add`, `remove`, `update`, `tree`, and `publish`."""

from __future__ import annotations

import os
import sys
from argparse import ArgumentParser, Namespace, _SubParsersAction
from collections.abc import Collection
from pathlib import Path

from src import diagnostics
from src.cli.project import find_project
from src.module_graph import ModuleGraphError
from src.packages.context import DependencyContext, context_for, sync
from src.packages.git import GitError
from src.packages.lock import replace_text
from src.packages.manifest import PROJECT_FILE, edit_dependency, parse_manifest, toml_string
from src.packages.model import Manifest, Resolution
from src.packages.workspace import Member

PACKAGE_COMMANDS = ("new", "fetch", "add", "remove", "update", "tree", "publish")
NEW_MAIN = "fn main() -> None:\n    print('hello, world')\n"


def add_package_commands(commands: _SubParsersAction[ArgumentParser]) -> None:
    target_help = "Project folder or script (default: the current folder)"
    new = commands.add_parser("new", help="Create a project folder with sigil.toml and main.sl")
    new.add_argument("folder", type=Path, help="Folder to create; its name is the package name")

    fetch = commands.add_parser("fetch", help="Fetch the locked dependencies; resolve the ones not locked yet")
    fetch.add_argument("target", nargs="?", type=Path, default=Path("."), help=target_help)
    fetch.add_argument(
        "--locked", action="store_true", help="Fail when the lock file is missing or needs a change (for CI)"
    )

    add = commands.add_parser(
        "add", help="Add a dependency to sigil.toml and fetch it; without --path or --git, from a registry index"
    )
    add.add_argument("name", help="Dependency key; it must match the package name")
    source = add.add_mutually_exclusive_group()
    source.add_argument("--path", help="Folder of a local package")
    source.add_argument("--git", help="URL of a git repository")
    source.add_argument("--registry", help="Name of a registry in [registries] (default: the default index)")
    reference = add.add_mutually_exclusive_group()
    reference.add_argument("--tag", help="With --git, use this tag")
    reference.add_argument("--rev", help="With --git, use this revision")
    reference.add_argument("--version", help="A version range; with --git, matched against vX.Y.Z tags")

    add.add_argument("--folder", help="With --git, the folder of the package in the repository")

    remove = commands.add_parser("remove", help="Remove a dependency from sigil.toml")
    remove.add_argument("name", help="Dependency key")

    update = commands.add_parser("update", help="Resolve dependencies again, ignoring the locked versions")
    update.add_argument("packages", nargs="*", help="Update only these packages")
    update.add_argument("--target", type=Path, default=Path("."), help=target_help)

    tree = commands.add_parser("tree", help="Print the dependency tree")
    tree.add_argument("target", nargs="?", type=Path, default=Path("."), help=target_help)

    publish = commands.add_parser("publish", help="Add the tagged version of a project to a registry index clone")
    publish.add_argument("target", nargs="?", type=Path, default=Path("."), help="Project folder (default: .)")
    publish.add_argument(
        "--index", default="default", help="Path of an index clone, or a registry name (default: the default index)"
    )
    publish.add_argument("--git", help="Package URL written in the index (default: the origin remote)")
    publish.add_argument("--test", action="store_true", help="Run the package's tests first")
    withdraw = publish.add_mutually_exclusive_group()
    withdraw.add_argument("--yank", metavar="VERSION", help="Withdraw a published version instead")
    withdraw.add_argument("--unyank", metavar="VERSION", help="Offer a withdrawn version again")


def run_package_command(args: Namespace) -> int:
    try:
        if args.command == "new":
            return _new(args.folder)
        if args.command == "publish":
            from src.packages.publish import publish

            return publish(args)
        if args.command in {"add", "remove"}:
            return _edit(args)
        context = _context(args.target)
        if context is None:
            print(f"Error: no {PROJECT_FILE} or '# /// sigil' script block at '{args.target}'", file=sys.stderr)
            return 1
        refresh: Collection[str] | None = ()
        if args.command == "update":
            refresh = args.packages or None
        fetches = args.command == "fetch"
        resolution = sync(context, refresh=refresh, verify_lock=fetches, locked_only=fetches and args.locked)
        unknown = sorted(set(refresh or ()) - set(resolution.packages))
        if unknown:
            print(f"Error: '{unknown[0]}' is not a dependency", file=sys.stderr)
            return 1
        if args.command == "tree":
            shown = (
                context.members() if context.manifest.members is not None else [Member(context.base, context.manifest)]
            )
            print("".join(_tree(member.manifest, resolution) for member in shown), end="")
    except (ModuleGraphError, GitError, OSError, KeyboardInterrupt) as error:
        return _report(error)
    return 0


def prepare(target: Path) -> int:
    """Before `build`, `run`, or `test`: fetch what the lock names and lock what is new. Return 1 on errors."""
    try:
        context = _context(target)
        if context is not None and (
            context.workspace is not None or context.manifest.dependencies or context.lock_path.exists()
        ):
            sync(context)
    except (ModuleGraphError, OSError, KeyboardInterrupt) as error:
        return _report(error)
    return 0


def _context(target: Path) -> DependencyContext | None:
    project = find_project(target)
    if project is not None:
        return context_for(target, project, None)
    if target.suffix.lower() == ".sl" and target.is_file() and not target.is_symlink():
        source = target.read_bytes().decode("utf-8", errors="replace")
        return context_for(target.absolute(), None, source)
    return None


def _edit(args: Namespace) -> int:
    project = find_project(Path.cwd())
    if project is None:
        print(f"Error: no {PROJECT_FILE} in this folder or above", file=sys.stderr)
        return 1
    manifest_path = project.root / PROJECT_FILE
    original = manifest_path.read_bytes().decode("utf-8")
    value = None if args.command == "remove" else _inline_table(args, project.root)
    try:
        edited = edit_dependency(original, args.name, value)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    declared = {dependency.name for dependency in parse_manifest(edited, PROJECT_FILE).dependencies}
    if (args.name in declared) != (value is not None):
        print(f"Error: cannot edit {PROJECT_FILE}; edit it by hand", file=sys.stderr)
        return 1
    replace_text(manifest_path, edited)
    try:
        context = _context(manifest_path)
        assert context is not None
        sync(context)
    except BaseException:
        replace_text(manifest_path, original)  # A dependency that cannot resolve, or an interrupted add, is undone.
        raise
    return 0


def _new(folder: Path) -> int:
    name = folder.name
    if not name.isidentifier() or not name.isascii():
        print(f"Error: '{name}' is not a package name; use an identifier such as my_app", file=sys.stderr)
        return 1
    if folder.exists() or folder.is_symlink():
        print(f"Error: '{folder}' already exists", file=sys.stderr)
        return 1
    folder.mkdir(parents=True)
    (folder / PROJECT_FILE).write_text(f'[package]\nname = "{name}"\nversion = "0.1.0"\n', encoding="utf-8")
    (folder / "main.sl").write_text(NEW_MAIN, encoding="utf-8")
    # The build folder sits next to each compiled file; sigil.lock is meant to be committed.
    (folder / ".gitignore").write_text("build/\n", encoding="utf-8")
    print(f"Created package '{name}' in {folder}")
    return 0


def _inline_table(args: Namespace, root: Path) -> str:
    if args.path is not None:
        if args.tag or args.rev or args.version or args.folder:
            raise SystemExit("Error: --tag, --rev, --version, and --folder do not apply to --path")
        # The command line path starts from the working folder, the manifest's from the project folder.
        path = Path(os.path.relpath(Path.cwd() / args.path, root)).as_posix()
        return f"{{ path = {toml_string(path)} }}"
    if args.git is None:
        if args.tag or args.rev or args.folder:
            raise SystemExit("Error: --tag, --rev, and --folder need --git")
        version = toml_string(args.version or "*")
        return (
            version if args.registry is None else f"{{ version = {version}, registry = {toml_string(args.registry)} }}"
        )
    fields = [f"git = {toml_string(args.git)}"]
    for key in ("folder", "tag", "rev", "version"):
        if getattr(args, key) is not None:
            fields.append(f"{key} = {toml_string(getattr(args, key))}")
    return "{ " + ", ".join(fields) + " }"


def _tree(manifest: Manifest, resolution: Resolution) -> str:
    lines = [" ".join(part for part in (manifest.name or manifest.display, manifest.version) if part)]
    shown: set[str] = set()

    def walk(names: Collection[str], depth: int) -> None:
        for name in names:
            package = resolution.packages[name]
            label = " ".join(part for part in (name, package.version, f"({_origin(package.source)})") if part)
            repeated = name in shown
            lines.append("  " * depth + label + (" (*)" if repeated and package.dependencies else ""))
            if not repeated:
                shown.add(name)
                walk(package.dependencies, depth + 1)

    walk([dependency.name for dependency in manifest.dependencies], 1)
    return "\n".join(lines) + "\n"


def _origin(source: str) -> str:
    """Where a package comes from; a registry package names its index rather than the index commit."""
    if source.startswith("registry+"):
        return f"index {source.removeprefix('registry+').rpartition('#')[0]}"
    return source


def _report(error: BaseException) -> int:
    """Print an error without a traceback; return the exit status."""
    if isinstance(error, KeyboardInterrupt):
        print("Interrupted", file=sys.stderr)
        return 130
    if isinstance(error, ModuleGraphError):
        sys.stderr.write(diagnostics.render_text([error], file=error.filename))
    else:
        print(f"Error: {error}", file=sys.stderr)
    return 1
