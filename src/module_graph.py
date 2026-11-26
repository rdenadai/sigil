"""Load and validate local Sigil module dependencies."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.lexer import Lexer
from src.parser import ASTNode, ASTType, Parser
from src.analyzer.schema import SemanticError

MAX_MODULE_COUNT = 256
MAX_MODULE_GRAPH_BYTES = 100 * 1024 * 1024
MAX_MODULE_BYTES = 10 * 1024 * 1024
ENTRY_MODULE_KEY = "$entry"
MODULE_INITIALIZER_STATEMENTS = {
    ASTType.ASSIGNMENT_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.CLASS_DECLARATION,
    ASTType.CLASS_MEMBER_ACCESS,
    ASTType.COALESCE_EXPRESSION,
    ASTType.CONSTANT_DECLARATION,
    ASTType.DECORATOR,
    ASTType.EFFECT_DECLARATION,
    ASTType.DESTRUCTURING_DECLARATION,
    ASTType.DESTRUCTURING_ASSIGNMENT,
    ASTType.EXPORT_DECLARATION,
    ASTType.FUNCTION_DECLARATION,
    ASTType.IMPORT_STATEMENT,
    ASTType.LITERAL_DECLARATION,
    ASTType.MAIN_DECLARATION,
    ASTType.MODULE_DECLARATION,
    ASTType.PROTOCOL_DECLARATION,
    ASTType.RECORD_DECLARATION,
    ASTType.SAFE_MEMBER_EXPRESSION,
    ASTType.TERNARY_EXPRESSION,
    ASTType.UNARY_EXPRESSION,
    ASTType.VARIABLE_DECLARATION,
}


class ModuleGraphError(SemanticError):
    def __init__(self, message: str, filename: str, node: ASTNode | None = None) -> None:
        token = node.token if node is not None else None
        super().__init__(
            message,
            line=getattr(token, "line", None),
            column=getattr(token, "column", None),
        )
        self.filename = filename


@dataclass(slots=True)
class ModuleUnit:
    name: str
    path: Path
    ast: dict[str, Any]
    dependencies: tuple[str, ...]


@dataclass(slots=True)
class ModuleGraph:
    root_name: str
    modules: dict[str, ModuleUnit]
    initialization_order: tuple[str, ...]


def _opened_file_path(file_descriptor: int) -> Path | None:
    if os.name == "nt":
        import ctypes
        import msvcrt

        get_final_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW  # type: ignore[attr-defined]
        get_final_path.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32)
        get_final_path.restype = ctypes.c_uint32
        buffer = ctypes.create_unicode_buffer(32768)
        length = get_final_path(msvcrt.get_osfhandle(file_descriptor), buffer, len(buffer), 0)  # type: ignore[attr-defined]
        if length == 0 or length >= len(buffer):
            raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
        name = buffer.value
        if name.startswith("\\\\?\\UNC\\"):
            name = "\\\\" + name[8:]
        elif name.startswith("\\\\?\\"):
            name = name[4:]
        return Path(name).resolve(strict=True)
    descriptor_path = Path(f"/proc/self/fd/{file_descriptor}")
    if descriptor_path.exists():
        return Path(os.readlink(descriptor_path)).resolve(strict=True)
    return None


def read_module_bytes(root: Path, path: Path, size_limit: int) -> bytes:
    relative_path = path.relative_to(root)
    if (
        os.name == "posix"
        and hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_DIRECTORY")
        and os.open in os.supports_dir_fd
    ):
        directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in relative_path.parts[:-1]:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
                os.close(directory_fd)
                directory_fd = next_fd
            file_fd = os.open(
                relative_path.parts[-1],
                os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
                dir_fd=directory_fd,
            )
            try:
                file_stat = os.fstat(file_fd)
                if not stat.S_ISREG(file_stat.st_mode):
                    raise OSError("module is not a regular file")
                if file_stat.st_size > size_limit:
                    raise OverflowError("module exceeds the source size limit")
                with os.fdopen(file_fd, "rb") as source:
                    file_fd = -1
                    contents = source.read(size_limit + 1)
            finally:
                if file_fd >= 0:
                    os.close(file_fd)
        finally:
            os.close(directory_fd)
    else:
        current = root
        directories: list[tuple[Path, tuple[int, int]]] = []
        for part in relative_path.parts[:-1]:
            current = current / part
            directory_stat = current.lstat()
            if stat.S_ISLNK(directory_stat.st_mode) or not stat.S_ISDIR(directory_stat.st_mode):
                raise OSError("module path must contain only regular directories")
            if getattr(current, "is_junction", lambda: False)():
                raise OSError("module path cannot contain junctions")
            if not current.resolve(strict=True).is_relative_to(root):
                raise OSError("module path resolves outside the source root")
            directories.append((current, (directory_stat.st_dev, directory_stat.st_ino)))
        before = path.lstat()
        if (
            stat.S_ISLNK(before.st_mode)
            or getattr(path, "is_junction", lambda: False)()
            or not stat.S_ISREG(before.st_mode)
        ):
            raise OSError("module must be a regular non-symlink file")
        file_fd = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
        try:
            source = os.fdopen(file_fd, "rb")
            file_fd = -1
            with source:
                opened = os.fstat(source.fileno())
                opened_path = _opened_file_path(source.fileno())
                if opened_path is None or not opened_path.is_relative_to(root):
                    raise OSError("cannot verify module stays under the source root")
                if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
                    raise OSError("module changed during path validation")
                if opened.st_size > size_limit:
                    raise OverflowError("module exceeds the source size limit")
                contents = source.read(size_limit + 1)
        finally:
            if file_fd >= 0:
                os.close(file_fd)
        after = path.lstat()
        if stat.S_ISLNK(after.st_mode) or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino):
            raise OSError("module changed during path validation")
        for directory, identity in directories:
            after_directory = directory.lstat()
            if (
                stat.S_ISLNK(after_directory.st_mode)
                or getattr(directory, "is_junction", lambda: False)()
                or not stat.S_ISDIR(after_directory.st_mode)
                or (after_directory.st_dev, after_directory.st_ino) != identity
            ):
                raise OSError("module path changed during validation")
        if not path.resolve(strict=True).is_relative_to(root):
            raise OSError("module path resolves outside the source root")
    if len(contents) > size_limit:
        raise OverflowError("module exceeds the source size limit")
    return contents


def load_module_graph(
    entry_path: Path,
    entry_ast: dict[str, Any],
    max_bytes: int = 10 * 1024 * 1024,
    max_graph_bytes: int = MAX_MODULE_GRAPH_BYTES,
    max_modules: int = MAX_MODULE_COUNT,
    *,
    entry_size: int | None = None,
) -> ModuleGraph:
    """Load local imports and return modules in dependency initialization order."""
    max_bytes = min(max_bytes, MAX_MODULE_BYTES)
    max_graph_bytes = min(max_graph_bytes, MAX_MODULE_GRAPH_BYTES)
    max_modules = min(max_modules, MAX_MODULE_COUNT)
    root = entry_path.parent.resolve()
    entry = root / entry_path.name
    if entry.is_symlink():
        raise ModuleGraphError("entry module cannot be a symlink", entry.name)
    root_name = ENTRY_MODULE_KEY
    modules: dict[str, ModuleUnit] = {}
    paths: dict[Path, str] = {entry: root_name}
    try:
        total_source_bytes = entry.stat().st_size if entry_size is None else entry_size
    except OSError as error:
        raise ModuleGraphError(f"cannot inspect entry module: {error}", entry.name) from None
    if total_source_bytes > max_bytes:
        raise ModuleGraphError("entry module exceeds the source size limit", entry.name)
    if total_source_bytes > max_graph_bytes:
        raise ModuleGraphError("total module source exceeds the graph size limit", entry.name)
    if max_modules < 1:
        raise ModuleGraphError("module count exceeds the graph limit", entry.name)

    def relative_name(path: Path) -> str:
        return path.relative_to(root).as_posix()

    def imports_in(ast: dict[str, Any], path: Path) -> tuple[str, ...]:
        dependencies: list[str] = []

        def find_nested_module_construct(node: ASTNode, types: set[ASTType]) -> ASTNode | None:
            pending = [node]
            while pending:
                current = pending.pop()
                if current.type in types:
                    return current
                pending.extend(child for child in current.children if isinstance(child, ASTNode))
            return None

        for node in ast.get("body", []):
            if node.type == ASTType.IMPORT_STATEMENT:
                dependencies.append(str(node.value))
                continue
            if node.type == ASTType.MODULE_DECLARATION:
                continue
            candidates = node.children if node.type == ASTType.EXPORT_DECLARATION else [node]
            for candidate in candidates:
                if not isinstance(candidate, ASTNode):
                    continue
                found = find_nested_module_construct(
                    candidate,
                    {ASTType.IMPORT_STATEMENT, ASTType.MODULE_DECLARATION, ASTType.EXPORT_DECLARATION},
                )
                if found is not None:
                    if found.type == ASTType.IMPORT_STATEMENT:
                        message = "imports are only allowed at module scope"
                    elif found.type == ASTType.MODULE_DECLARATION:
                        message = "module declarations are only allowed at module scope"
                    else:
                        message = "exports are only allowed at module scope"
                    raise ModuleGraphError(message, relative_name(path), found)
        return tuple(dict.fromkeys(dependencies))

    def validate_module_declaration(ast: dict[str, Any], path: Path, expected_name: str) -> None:
        declarations = [node for node in ast.get("body", []) if node.type == ASTType.MODULE_DECLARATION]
        if len(declarations) > 1:
            raise ModuleGraphError(
                "a module can contain only one module declaration", relative_name(path), declarations[1]
            )
        for node in ast.get("body", []):
            if node.type != ASTType.MODULE_DECLARATION:
                found = find_nested_module(node)
                if found is not None:
                    raise ModuleGraphError(
                        "module declarations are only allowed at module scope", relative_name(path), found
                    )
        if declarations and declarations[0].value != expected_name:
            raise ModuleGraphError(
                f"module declaration '{declarations[0].value}' does not match path '{expected_name}'",
                relative_name(path),
                declarations[0],
            )

    def find_nested_module(node: ASTNode) -> ASTNode | None:
        pending = [node]
        while pending:
            current = pending.pop()
            if current.type == ASTType.MODULE_DECLARATION:
                return current
            pending.extend(child for child in current.children if isinstance(child, ASTNode))
        return None

    def resolve_path(module_name: str, importer: ModuleUnit | None, node: ASTNode | None) -> Path:
        current = root
        parts = module_name.split(".")
        for index, part in enumerate(parts):
            current /= part
            if index < len(parts) - 1 and (current.is_symlink() or getattr(current, "is_junction", lambda: False)()):
                raise ModuleGraphError(
                    "module paths cannot contain symlinks",
                    relative_name(importer.path) if importer else entry.name,
                    node,
                )
        candidate = current.with_suffix(".sl")
        if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
            raise ModuleGraphError(
                "module files cannot be symlinks", relative_name(importer.path) if importer else entry.name, node
            )
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError:
            raise ModuleGraphError(
                f"module '{module_name}' not found at '{relative_name(candidate)}'",
                relative_name(importer.path) if importer else entry.name,
                node,
            ) from None
        except OSError as error:
            raise ModuleGraphError(
                f"cannot resolve module '{module_name}': {error}",
                relative_name(importer.path) if importer else entry.name,
                node,
            ) from None
        if not resolved.is_relative_to(root):
            raise ModuleGraphError(
                f"module '{module_name}' resolves outside the source root",
                relative_name(importer.path) if importer else entry.name,
                node,
            )
        if not resolved.is_file():
            raise ModuleGraphError(
                f"module '{module_name}' is not a regular file",
                relative_name(importer.path) if importer else entry.name,
                node,
            )
        try:
            size = resolved.stat().st_size
        except OSError as error:
            raise ModuleGraphError(
                f"cannot inspect module: {error}",
                relative_name(importer.path) if importer else entry.name,
                node,
            ) from None
        if size > max_bytes:
            raise ModuleGraphError(
                f"module '{module_name}' exceeds the source size limit",
                relative_name(importer.path) if importer else entry.name,
                node,
            )
        return resolved

    def read_module(path: Path, size_limit: int) -> bytes:
        return read_module_bytes(root, path, size_limit)

    def parse_module(path: Path, size_limit: int, *, graph_limited: bool = False) -> tuple[dict[str, Any], int]:
        try:
            contents = read_module(path, size_limit)
            source = contents.decode("utf-8")
        except OverflowError:
            message = (
                "total module source exceeds the graph size limit"
                if graph_limited
                else "module exceeds the source size limit"
            )
            raise ModuleGraphError(message, relative_name(path)) from None
        except (OSError, UnicodeError) as error:
            raise ModuleGraphError(f"cannot read module: {error}", relative_name(path)) from None
        try:
            tokens = Lexer(filename=relative_name(path), lines=source.splitlines()).tokenize()
        except ExceptionGroup as error:
            attach_filename(error, relative_name(path))
            raise
        try:
            return Parser(tokens).parse(), len(contents)
        except ExceptionGroup as error:
            attach_filename(error, relative_name(path))
            raise

    def load(name: str, path: Path, ast: dict[str, Any]) -> None:
        nonlocal total_source_bytes
        if name in modules:
            return
        if len(modules) >= max_modules:
            raise ModuleGraphError("module count exceeds the graph limit", relative_name(path))
        if path != entry and any(node.type == ASTType.MAIN_DECLARATION for node in ast.get("body", [])):
            main_node = next(node for node in ast["body"] if node.type == ASTType.MAIN_DECLARATION)
            raise ModuleGraphError("only the entry module can declare main", relative_name(path), main_node)
        expected_name = entry.stem if path == entry else name
        validate_module_declaration(ast, path, expected_name)
        for statement in ast.get("body", []):
            if statement.type not in MODULE_INITIALIZER_STATEMENTS:
                raise ModuleGraphError(
                    f"Top-level {statement.type.value} is not supported during module initialization",
                    relative_name(path),
                    statement,
                )
        dependencies = imports_in(ast, path)
        unit = ModuleUnit(name, path, ast, dependencies)
        modules[name] = unit
        for dependency in dependencies:
            dependency_path = resolve_path(dependency, unit, find_import(ast, dependency))
            if dependency_path in paths:
                dependency_name = paths[dependency_path]
                if dependency_name != dependency:
                    raise ModuleGraphError(
                        f"module path '{dependency}' aliases an already loaded module '{dependency_name}'",
                        relative_name(unit.path),
                        find_import(ast, dependency),
                    )
            else:
                dependency_name = dependency
                paths[dependency_path] = dependency_name
            if dependency_name in modules:
                continue
            remaining_bytes = max_graph_bytes - total_source_bytes
            if remaining_bytes < 0:
                raise ModuleGraphError(
                    "total module source exceeds the graph size limit",
                    relative_name(unit.path),
                    find_import(ast, dependency),
                )
            dependency_ast, dependency_size = parse_module(
                dependency_path,
                min(max_bytes, remaining_bytes),
                graph_limited=remaining_bytes < max_bytes,
            )
            total_source_bytes += dependency_size
            load(dependency_name, dependency_path, dependency_ast)

    load(root_name, entry, entry_ast)

    order: list[str] = []
    active: list[str] = []
    complete: set[str] = set()

    def visit(name: str) -> None:
        if name in complete:
            return
        if name in active:
            start = active.index(name)
            cycle = active[start:] + [name]
            unit = modules[active[-1]]
            raise ModuleGraphError(f"cyclic module imports: {' -> '.join(cycle)}", relative_name(unit.path))
        active.append(name)
        for dependency in modules[name].dependencies:
            dependency_path = resolve_path(dependency, modules[name], find_import(modules[name].ast, dependency))
            visit(paths[dependency_path])
        active.pop()
        complete.add(name)
        order.append(name)

    visit(root_name)
    return ModuleGraph(root_name, modules, tuple(order))


def find_import(ast: dict[str, Any], module_name: str) -> ASTNode | None:
    for node in ast.get("body", []):
        if node.type == ASTType.IMPORT_STATEMENT and node.value == module_name:
            return node
    return None


def attach_filename(error: BaseException, filename: str) -> None:
    if isinstance(error, BaseExceptionGroup):
        for nested in error.exceptions:
            attach_filename(nested, filename)
    else:
        setattr(error, "filename", filename)


__all__ = [
    "MAX_MODULE_BYTES",
    "MAX_MODULE_COUNT",
    "MAX_MODULE_GRAPH_BYTES",
    "ModuleGraph",
    "ModuleGraphError",
    "ModuleUnit",
    "attach_filename",
    "load_module_graph",
    "read_module_bytes",
]
