"""Load and validate local and standard Sigil module dependencies."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.lexer import Lexer
from src.parser import ASTNode, ASTType, Parser
from src.parser.properties import DRAW_EFFECT
from src.analyzer.contracts.names import REFINEMENT_ERROR
from src.analyzer.core_protocols import named_by_module
from src.analyzer.schema import SemanticError

if TYPE_CHECKING:
    from src.packages.model import Resolution

MAX_MODULE_COUNT = 256
MAX_MODULE_GRAPH_BYTES = 100 * 1024 * 1024
MAX_MODULE_BYTES = 10 * 1024 * 1024
ENTRY_MODULE_KEY = "$entry"
# Package diagnostic codes (SEP-039), registered in SEP-034.
LOCAL_SHADOW = "E0339"
CONFLICT = "E0340"
UNDECLARED = "E0341"
NOT_FETCHED = "E0342"
INVALID = "E0343"
INSECURE_URL = "E0345"
STD_MODULE_ROOT = Path(__file__).resolve().parent / "std"
# For a program these do not exist, as the parts of a module, such as `std.chrono.date.zones`.
INTERNAL_MODULES = {"std.language.core", "std.formats.document"}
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
    ASTType.EXTERN_DECLARATION,
    ASTType.FUNCTION_DECLARATION,
    ASTType.IMPORT_STATEMENT,
    ASTType.LITERAL_DECLARATION,
    ASTType.MAIN_DECLARATION,
    ASTType.MODULE_DECLARATION,
    ASTType.PROTOCOL_DECLARATION,
    ASTType.RECORD_DECLARATION,
    ASTType.REFINEMENT_DECLARATION,
    ASTType.TYPE_ALIAS_DECLARATION,
    ASTType.ENUM_DECLARATION,
    ASTType.SAFE_MEMBER_EXPRESSION,
    ASTType.TERNARY_EXPRESSION,
    ASTType.UNARY_EXPRESSION,
    ASTType.TEST_DECLARATION,
    ASTType.VARIABLE_DECLARATION,
}


class ModuleGraphError(SemanticError):
    def __init__(
        self,
        message: str,
        filename: str,
        node: ASTNode | None = None,
        *,
        line: int | None = None,
        code: str | None = "E0387",
        help: str | None = None,
    ) -> None:
        token = node.token if node is not None else None
        super().__init__(
            message,
            line=getattr(token, "line", line),
            column=getattr(token, "column", None),
            code=code,
            help=help,
        )
        self.filename = filename


@dataclass(slots=True)
class ModuleUnit:
    name: str
    path: Path
    ast: dict[str, Any]
    dependencies: tuple[str, ...]
    filename: str
    digest: str = ""  # of the bytes that were parsed; empty for an entry whose caller does not give one


@dataclass(slots=True)
class ModuleGraph:
    root_name: str
    modules: dict[str, ModuleUnit]
    initialization_order: tuple[str, ...]
    # Whether the only module here is a part of a larger program, where its types have the name of the module.
    is_part: bool = False


def declaration_of(node: ASTNode) -> ASTNode:
    """The declaration under `export` and decorators."""
    while node.type == ASTType.DECORATOR or node.type == ASTType.EXPORT_DECLARATION and node.value == "declaration":
        node = node.children[0]
    return node


def _import_draw(ast: dict[str, Any]) -> None:
    """Import the effect of the explicit generators of a file's tests, which the file itself need not name."""
    body = ast.get("body", [])
    test = next((node for node in body if node.type == ASTType.TEST_DECLARATION and len(node.children) > 1), None)
    if test is not None:
        name = ASTNode(type=ASTType.IDENTIFIER, value=("Draw", DRAW_EFFECT), token=test.token)
        start = 1 if body[0].type == ASTType.MODULE_DECLARATION else 0
        body.insert(start, ASTNode(ASTType.IMPORT_STATEMENT, "std.language.testing", [name], test.token))


def _import_matrix_error(ast: dict[str, Any]) -> None:
    """Import the error of the conversions of a matrix, which a file with matrices need not name."""
    body = ast.get("body", [])
    if ast.get("uses_matrix") and find_import(ast, "std.numbers.matrix") is None:
        name = ASTNode(type=ASTType.IDENTIFIER, value=("MatrixError", ".MatrixError"), token=body[0].token)
        start = 1 if body[0].type == ASTType.MODULE_DECLARATION else 0
        body.insert(start, ASTNode(ASTType.IMPORT_STATEMENT, "std.numbers.matrix", [name], body[0].token))


def _import_refinement_error(ast: dict[str, Any]) -> None:
    """Import the error of `Port.from(x)` into a file that declares a refinement type or names the error."""
    body = ast.get("body", [])
    nodes = [node.children[0] if node.type == ASTType.EXPORT_DECLARATION else node for node in body]
    names_it = ast.get("names_refinement_error") and "RefinementError" not in named_by_module(body)
    if names_it or any(node.type == ASTType.REFINEMENT_DECLARATION for node in nodes):
        names = [REFINEMENT_ERROR, *(["RefinementError"] if names_it else [])]
        start = 1 if body[0].type == ASTType.MODULE_DECLARATION else 0
        found = [
            ASTNode(type=ASTType.IDENTIFIER, value=("RefinementError", name), token=body[0].token) for name in names
        ]
        body.insert(start, ASTNode(ASTType.IMPORT_STATEMENT, "std.language.refinement", found, body[0].token))


def _is_hint_file(path: Path, *, follow_symlinks: bool = True) -> bool:
    """File checks used only to enrich a missing-module diagnostic."""
    try:
        return path.is_file(follow_symlinks=follow_symlinks)
    except OSError:
        return False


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
    entry_digest: str = "",
    root: Path | None = None,
    entry_filename: str | None = None,
    display: Callable[[Path], str] | None = None,
    packages: Resolution | None = None,
    paths_by_name: dict[str, Path] | None = None,
    parse_dependency: Callable[[Path, bytes, str], dict[str, Any]] | None = None,
) -> ModuleGraph:
    """Load imports and return modules in dependency initialization order.

    Local imports resolve from `root`: the entry's folder by default, or the folder of a project's `sigil.toml`.
    A local module is named by its path from `root`, or by `display(path)` when it is given.
    The first part of an import that names one of `packages` resolves in that package's folder instead.
    `paths_by_name` gets the file of every name, also when the loading fails, for the source lines of errors.
    """
    max_bytes = min(max_bytes, MAX_MODULE_BYTES)
    max_graph_bytes = min(max_graph_bytes, MAX_MODULE_GRAPH_BYTES)
    max_modules = min(max_modules, MAX_MODULE_COUNT)
    entry = entry_path.parent.resolve() / entry_path.name
    root = entry.parent if root is None else root.resolve()
    entry_filename = entry_filename or entry.name
    if entry.is_symlink():
        raise ModuleGraphError("entry module cannot be a symlink", entry_filename)
    if not entry.is_relative_to(root):
        raise ModuleGraphError("entry module is outside the module root", entry_filename)
    # An entry in a project folder is named by its path, like an imported module.
    entry_name = ".".join(entry.relative_to(root).with_suffix("").parts)
    root_name = ENTRY_MODULE_KEY
    modules: dict[str, ModuleUnit] = {}
    paths: dict[Path, str] = {entry: root_name}
    try:
        total_source_bytes = entry.stat().st_size if entry_size is None else entry_size
    except OSError as error:
        raise ModuleGraphError(f"cannot inspect entry module: {error}", entry_filename) from None
    if total_source_bytes > max_bytes:
        raise ModuleGraphError("entry module exceeds the source size limit", entry_filename)
    if total_source_bytes > max_graph_bytes:
        raise ModuleGraphError("total module source exceeds the graph size limit", entry_filename)
    if max_modules < 1:
        raise ModuleGraphError("module count exceeds the graph limit", entry_filename)

    # The package of each module name met so far; None for the program's own modules and standard modules.
    owners: dict[str, str | None] = {root_name: None}

    def package_of(name: str) -> str | None:
        return owners.get(name)

    def source_root(name: str) -> Path:
        package = package_of(name)
        if package is not None:
            package_root = packages.packages[package].root if packages is not None else None
            assert package_root is not None
            return package_root
        return STD_MODULE_ROOT if name.startswith("std.") else root

    def relative_name(name: str, path: Path) -> str:
        shown = path.relative_to(source_root(name)).as_posix()
        prefix = "std" if name.startswith("std.") else package_of(name)
        if prefix is not None and not (packages is not None and prefix == packages.program):
            shown = f"<{prefix}>/{shown}"
        elif display is not None:
            shown = display(path)
        if paths_by_name is not None:
            paths_by_name[shown] = path
        return shown

    def check_package_import(module_name: str, importer: ModuleUnit, node: ASTNode | None) -> str | None:
        """Apply the import rules of packages; return the package that holds `module_name`, or None."""
        if packages is None:
            return None
        first = module_name.split(".")[0]
        owner = package_of(importer.name)
        if owner is not None:
            if first != owner and first not in packages.packages[owner].dependencies:
                raise ModuleGraphError(
                    f"package '{owner}' cannot import '{module_name}': '{first}' is not one of its dependencies",
                    importer.filename,
                    node,
                    code=UNDECLARED,
                    help=f"a module of '{owner}' imports its own modules as '{owner}.<module>'",
                )
        elif first in packages.dependencies:
            for local in (root / first, root / f"{first}.sl"):
                # A path dependency may live in the folder of its own name; nothing else may take that name.
                if os.path.lexists(local) and local.resolve() != packages.packages[first].root:
                    raise ModuleGraphError(
                        f"local '{local.relative_to(root).as_posix()}' has the name of the dependency '{first}'",
                        importer.filename,
                        node,
                        code=LOCAL_SHADOW,
                        help="rename the local module or the dependency key",
                    )
        elif first not in packages.packages or any(
            os.path.lexists(local) for local in (root / first, root / f"{first}.sl")
        ):
            return None
        elif first != packages.program:
            # A dependency of a dependency is not importable here, but a local module of that name still is.
            raise ModuleGraphError(
                f"'{first}' is not a dependency of this program",
                importer.filename,
                node,
                code=UNDECLARED,
                help=f"add '{first}' to [dependencies]",
            )
        package = packages.packages[first]
        if package.root is None:
            raise ModuleGraphError(
                package.missing or f"package '{first}' is not available", importer.filename, node, code=NOT_FETCHED
            )
        if module_name == first:
            raise ModuleGraphError(
                f"'{first}' is a package, not a module; import one of its modules, such as '{first}.<module>'",
                importer.filename,
                node,
            )
        return first

    def imports_in(ast: dict[str, Any], filename: str) -> tuple[str, ...]:
        _import_draw(ast)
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
                    raise ModuleGraphError(message, filename, found)
        return tuple(dict.fromkeys(dependencies))

    def validate_module_declaration(ast: dict[str, Any], filename: str, expected_name: str, *, standard: bool) -> None:
        declarations = [node for node in ast.get("body", []) if node.type == ASTType.MODULE_DECLARATION]
        if standard and not declarations:
            raise ModuleGraphError(f"standard module must declare 'module {expected_name}'", filename)
        if len(declarations) > 1:
            raise ModuleGraphError("a module can contain only one module declaration", filename, declarations[1])
        for node in ast.get("body", []):
            if node.type != ASTType.MODULE_DECLARATION:
                found = find_nested_module(node)
                if found is not None:
                    raise ModuleGraphError("module declarations are only allowed at module scope", filename, found)
        if declarations and declarations[0].value != expected_name:
            raise ModuleGraphError(
                f"module declaration '{declarations[0].value}' does not match path '{expected_name}'",
                filename,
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

    def resolve_path(module_name: str, importer: ModuleUnit, node: ASTNode | None) -> Path:
        filename = importer.filename
        if module_name == "std":
            raise ModuleGraphError(
                "'std' is not a module; import a standard module such as 'std.numbers.math'", filename, node
            )
        if module_name == "std.language.core":
            raise ModuleGraphError(
                "every module sees the protocols of 'std.language.core'; remove the import", filename, node
            )
        standard = module_name.startswith("std.")
        if importer.name.startswith("std.") and not standard:
            raise ModuleGraphError(
                f"standard module '{importer.name}' cannot import local '{module_name}'", filename, node
            )
        package = None if standard else check_package_import(module_name, importer, node)
        # The analyzer finds modules by name, so one name cannot hold a local module and a package module.
        if owners.setdefault(module_name, package) != package:
            raise ModuleGraphError(
                f"module '{module_name}' names both a local module and a module of package '{module_name.split('.')[0]}'",
                filename,
                node,
                code=LOCAL_SHADOW,
                help="rename the local module",
            )
        module_root = source_root(module_name)
        parts = module_name.split(".")
        if standard or package is not None:
            parts = parts[1:]
        candidate = module_root.joinpath(*parts).with_suffix(".sl")
        try:
            current = module_root
            for part in parts[:-1]:
                current /= part
                if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
                    raise ModuleGraphError("module paths cannot contain symlinks", filename, node)
            if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
                raise ModuleGraphError("module files cannot be symlinks", filename, node)
            if standard and not importer.name.startswith("std."):
                if len(parts) > 2 or module_name in INTERNAL_MODULES:
                    raise FileNotFoundError
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError:
            if standard:
                local = Path("std", *parts).with_suffix(".sl")
                if _is_hint_file(root / local):
                    detail = f"; local '{local.as_posix()}' is not searched because 'std' is reserved"
                else:
                    domain = parts[0] if (module_root / parts[0]).is_dir() else "*"
                    names = (
                        "std." + ".".join(path.relative_to(module_root).with_suffix("").parts)
                        for path in module_root.glob(f"{domain}/*.sl")
                        if _is_hint_file(path, follow_symlinks=False)
                    )
                    available = sorted(name for name in names if name not in INTERNAL_MODULES)
                    detail = f"; available: {', '.join(available)}" if available else ""
                    if len(parts) == 1 and domain != "*":
                        raise ModuleGraphError(
                            f"'{module_name}' is a domain, not a module{detail}", filename, node
                        ) from None
                message = f"unknown standard module '{module_name}'{detail}"
            else:
                message = f"module '{module_name}' not found at '{relative_name(module_name, candidate)}'"
            raise ModuleGraphError(message, filename, node) from None
        except OSError as error:
            detail = (error.strerror or "path inspection failed") if standard else str(error)
            raise ModuleGraphError(f"cannot resolve module '{module_name}': {detail}", filename, node) from None
        if not resolved.is_relative_to(module_root):
            raise ModuleGraphError(
                f"module '{module_name}' resolves outside the source root",
                filename,
                node,
            )
        try:
            file_status = resolved.stat()
        except OSError as error:
            detail = (error.strerror or "file inspection failed") if standard else str(error)
            raise ModuleGraphError(f"cannot inspect module: {detail}", filename, node) from None
        if not stat.S_ISREG(file_status.st_mode):
            raise ModuleGraphError(
                f"module '{module_name}' is not a regular file",
                filename,
                node,
            )
        if file_status.st_size > max_bytes:
            raise ModuleGraphError(
                f"module '{module_name}' exceeds the source size limit",
                filename,
                node,
            )
        return resolved

    def parse_module(
        name: str, path: Path, size_limit: int, *, graph_limited: bool = False
    ) -> tuple[dict[str, Any], int, str]:
        filename = relative_name(name, path)
        try:
            contents = read_module_bytes(source_root(name), path, size_limit)
            source = contents.decode("utf-8")
        except OverflowError:
            message = (
                "total module source exceeds the graph size limit"
                if graph_limited
                else "module exceeds the source size limit"
            )
            raise ModuleGraphError(message, filename) from None
        except (OSError, UnicodeError) as error:
            detail = error.strerror if name.startswith("std.") and isinstance(error, OSError) else str(error)
            raise ModuleGraphError(f"cannot read module: {detail or 'file validation failed'}", filename) from None
        if parse_dependency is not None:
            try:
                ast = parse_dependency(path, contents, filename)
            except ExceptionGroup as error:
                attach_filename(error, filename)
                raise
            return ast, len(contents), sha256(contents).hexdigest()
        try:
            lines = source.splitlines()
            tokens = Lexer(filename=filename, lines=lines).tokenize()
        except ExceptionGroup as error:
            attach_filename(error, filename)
            raise
        try:
            return Parser(tokens, lines).parse(), len(contents), sha256(contents).hexdigest()
        except ExceptionGroup as error:
            attach_filename(error, filename)
            raise

    def load(name: str, path: Path, ast: dict[str, Any], digest: str) -> None:
        nonlocal total_source_bytes
        if name in modules:
            return
        filename = entry_filename if path == entry else relative_name(name, path)
        if len(modules) >= max_modules:
            raise ModuleGraphError("module count exceeds the graph limit", filename)
        if path != entry and any(node.type == ASTType.MAIN_DECLARATION for node in ast.get("body", [])):
            main_node = next(node for node in ast["body"] if node.type == ASTType.MAIN_DECLARATION)
            raise ModuleGraphError("only the entry module can declare main", filename, main_node)
        expected_name = entry_name if path == entry else name
        if path == entry and packages is not None and packages.program is not None:
            # A module of a package may be compiled on its own, and declares the name that its users import.
            public_name = f"{packages.program}.{entry_name}"
            if any(node.type == ASTType.MODULE_DECLARATION and node.value == public_name for node in ast["body"]):
                expected_name = public_name
        validate_module_declaration(ast, filename, expected_name, standard=name.startswith("std."))
        for statement in ast.get("body", []):
            if statement.type not in MODULE_INITIALIZER_STATEMENTS:
                raise ModuleGraphError(
                    f"Top-level {statement.type.value} is not supported during module initialization",
                    filename,
                    statement,
                    help="Put it in a function; the program starts at `fn main()`",
                )
        _import_refinement_error(ast)
        if not name.startswith("std."):
            _import_matrix_error(ast)
        dependencies = imports_in(ast, filename)
        unit = ModuleUnit(name, path, ast, dependencies, filename, digest)
        modules[name] = unit
        for dependency in dependencies:
            dependency_path = resolve_path(dependency, unit, find_import(ast, dependency))
            if dependency_path in paths:
                dependency_name = paths[dependency_path]
                if dependency_name == ENTRY_MODULE_KEY:
                    raise ModuleGraphError(
                        f"module path '{dependency}' refers to the entry module "
                        f"'{modules[dependency_name].filename}', which cannot be imported",
                        unit.filename,
                        find_import(ast, dependency),
                    )
                if dependency_name != dependency:
                    raise ModuleGraphError(
                        f"module path '{dependency}' aliases an already loaded module '{dependency_name}'",
                        unit.filename,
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
                    unit.filename,
                    find_import(ast, dependency),
                )
            dependency_ast, dependency_size, dependency_digest = parse_module(
                dependency_name,
                dependency_path,
                min(max_bytes, remaining_bytes),
                graph_limited=remaining_bytes < max_bytes,
            )
            total_source_bytes += dependency_size
            load(dependency_name, dependency_path, dependency_ast, dependency_digest)

    load(root_name, entry, entry_ast, entry_digest)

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
            raise ModuleGraphError(f"cyclic module imports: {' -> '.join(cycle)}", unit.filename)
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
    "CONFLICT",
    "INSECURE_URL",
    "INVALID",
    "LOCAL_SHADOW",
    "MAX_MODULE_BYTES",
    "MAX_MODULE_COUNT",
    "MAX_MODULE_GRAPH_BYTES",
    "ModuleGraph",
    "ModuleGraphError",
    "ModuleUnit",
    "NOT_FETCHED",
    "UNDECLARED",
    "attach_filename",
    "load_module_graph",
    "read_module_bytes",
]
