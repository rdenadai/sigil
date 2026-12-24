"""The part of a program that some `comptime` expressions need, as a program of its own.

A slice has the declarations that the operands reach by name, and a constant for each operand. Nothing else of the
program is in it, so an unrelated error does not stop an evaluation, and a `comptime` value never needs itself.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, fields, is_dataclass, replace
from hashlib import sha256
from typing import Any

from src.comptime.names import Item, ModuleNames, Site, declaration_of
from src.lexer.token import Token, TokenAnnotationTypes
from src.module_graph import ModuleGraph
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

# No name of a program has a `$`.
PROBE = "$comptime."
_FIRST_MEMBER = {ASTType.CLASS_MEMBER_ACCESS: 0, ASTType.SAFE_MEMBER_EXPRESSION: 1}
_READS = {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}


def clone(value: Any, copies: dict[int, ASTNode] | None = None) -> Any:
    """Copy a syntax tree. The analysis writes into the nodes, so a slice must not share them with the program.

    `copies` maps the id of each node to its copy: a node in two places, as the target of a loop, stays one node.
    """
    copies = {} if copies is None else copies
    if isinstance(value, ASTNode):
        if (copy := copies.get(id(value))) is None:
            copy = copies[id(value)] = ASTNode(value.type, token=value.token)
            copy.value = clone(value.value, copies)
            copy.children = clone(value.children, copies)
            copy.metadata = clone(value.metadata, copies)
        return copy
    if isinstance(value, (list, tuple)):
        return type(value)(clone(item, copies) for item in value)
    if isinstance(value, dict):
        return {key: clone(item, copies) for key, item in value.items()}
    if is_dataclass(value) and not isinstance(value, (type, Token)):
        return replace(value, **{part.name: clone(getattr(value, part.name), copies) for part in fields(value)})
    return value


def _shape(value: Any, parts: list[str]) -> None:
    """Write a syntax tree without the places of its tokens, which do not change what it computes."""
    if isinstance(value, ASTNode):
        parts.append(f"({value.type!s}")
        for part in (value.value, value.children, value.metadata):
            _shape(part, parts)
        parts.append(")")
    elif isinstance(value, (list, tuple)):
        parts.append("[")
        for item in value:
            _shape(item, parts)
        parts.append("]")
    elif isinstance(value, dict):
        for key, item in value.items():
            parts.append(f"{key!r}:")
            _shape(item, parts)
    elif is_dataclass(value) and not isinstance(value, (type, Token)):
        for part in fields(value):
            _shape(getattr(value, part.name), parts)
    elif not isinstance(value, Token):
        parts.append(repr(value))


@dataclass(slots=True)
class Slice:
    """The declarations that some sites need, by module, and what each module imports for them."""

    modules: dict[str, ModuleNames]
    items: dict[str, dict[int, Item]] = field(default_factory=dict)
    names: dict[str, set[str]] = field(default_factory=dict)
    members: dict[str, set[str]] = field(default_factory=dict)

    def sites(self) -> Iterable[Site]:
        """The `comptime` expressions inside the declarations, which need a value first."""
        for items in self.items.values():
            for item in items.values():
                yield from item.sites

    def constants(self) -> Iterable[tuple[str, str]]:
        """The module and the name of each module variable that an operand can read."""
        for module, items in self.items.items():
            for item in items.values():
                if declaration_of(item.node).type in {ASTType.CONSTANT_DECLARATION, ASTType.DESTRUCTURING_DECLARATION}:
                    yield from ((module, name) for name in item.declared)

    def variable(self) -> str | None:
        """A module `let` among the declarations."""
        for items in self.items.values():
            for item in items.values():
                node = declaration_of(item.node)
                if node.type == ASTType.VARIABLE_DECLARATION or (
                    node.type == ASTType.DESTRUCTURING_DECLARATION and not node.metadata.get("is_const")
                ):
                    return item.declared[0]
        return None

    def c_function(self) -> str | None:
        """A C function among the declarations."""
        items = (item for items in self.items.values() for item in items.values())
        return next(
            (item.declared[0] for item in items if declaration_of(item.node).type == ASTType.EXTERN_DECLARATION), None
        )

    def program(self, graph: ModuleGraph, sites: Sequence[Site]) -> ModuleGraph:
        """The slice as a module graph that holds the value of site `n` in the constant `$comptime.n`."""
        units = {}
        for name in graph.initialization_order:
            unit = graph.modules[name]
            standard = name.startswith("std.")
            if name not in self.items and name != graph.root_name:
                continue
            copies: dict[int, ASTNode] = {}
            body = [
                clone(node, copies)
                for statement in unit.ast.get("body", [])
                if (node := statement if standard else self._kept(name, statement)) is not None
            ]
            for index, site in enumerate(sites):
                if site.module == name:
                    body += probe(site, index)
            ast = {key: value for key, value in unit.ast.items() if key not in {"body", "uses_comptime"}}
            ast["comptime_values"] = bool(unit.ast.get("uses_comptime"))
            # The declarations with a contract are listed besides the body, too.
            ast["contracts"] = [copies[id(node)] for node in unit.ast.get("contracts", ()) if id(node) in copies]
            units[name] = replace(unit, ast={**ast, "body": body}, digest="")
        order = tuple(units)
        return ModuleGraph(graph.root_name, units, order, is_part=graph.is_part or len(graph.modules) > 1)

    def _kept(self, module: str, node: ASTNode) -> ASTNode | None:
        names = self.names.get(module, set())
        if node.type == ASTType.MODULE_DECLARATION:
            return node
        if node.type == ASTType.IMPORT_STATEMENT:
            if not node.children:
                alias = node.metadata.get("alias") or str(node.value).split(".")[0]
                return node if alias in names and str(node.value) in self.items else None
            children = [child for child in node.children if child.value[1] in names]
            return replace(node, children=children) if children else None
        if node.type == ASTType.EXPORT_DECLARATION and node.value == "names":
            children = [child for child in node.children if child.value in names]
            return replace(node, children=children) if children else None
        return node if any(item.node is node for item in self.items.get(module, {}).values()) else None

    def digest(self, graph: ModuleGraph, site: Site) -> str:
        """Identify what the value of the only site of this slice depends on, apart from the compiler."""
        program = self.program(graph, [site])
        parts = [str(program.is_part)]
        for name, unit in program.modules.items():
            parts.append(name)
            _shape(unit.ast["body"], parts)
        return sha256("\0".join(parts).encode()).hexdigest()


def probe(site: Site, index: int) -> list[ASTNode]:
    """The declarations that hold the value of a site, and the local constants that it reads, in a module."""
    renamed = {node.value.name: f"{PROBE}{index}.{node.value.name}" for node in site.constants}
    nodes = []
    for constant in site.constants:
        node = clone(constant)
        node.value.name = renamed[node.value.name]
        node.children = [_renamed(child, renamed) for child in node.children]
        nodes.append(node)
    declaration = ASTDeclaration(f"{PROBE}{index}", TokenAnnotationTypes.NONE)
    operand = _renamed(clone(site.operand), renamed)
    return [*nodes, ASTNode(ASTType.CONSTANT_DECLARATION, declaration, [operand], site.node.token)]


def _renamed(value: Any, names: dict[str, str], *, member: bool = False) -> Any:
    """Rename the local constants that a copied tree reads. The tree binds none of these names itself."""
    if not names:
        return value
    if isinstance(value, ASTNode):
        if value.type in _READS and isinstance(value.value, str):
            value.value = value.value if member else names.get(value.value, value.value)
        else:
            value.value = _renamed(value.value, names)
        # The name of a member is no variable, but the arguments of a method are read.
        first = _FIRST_MEMBER.get(ASTType(value.type), len(value.children))
        value.children = [_renamed(child, names, member=index >= first) for index, child in enumerate(value.children)]
        value.metadata = _renamed(value.metadata, names)
    elif isinstance(value, (list, tuple)):
        return type(value)(_renamed(item, names) for item in value)
    elif isinstance(value, dict):
        return {key: _renamed(item, names) for key, item in value.items()}
    elif is_dataclass(value) and not isinstance(value, (type, Token)):
        parts = {part.name: getattr(value, part.name) for part in fields(value)}
        return replace(value, **{name: _renamed(part, names) for name, part in parts.items()})
    return value


def slice_of(modules: dict[str, ModuleNames], sites: Iterable[Site]) -> Slice:
    """Follow the names of some operands to every declaration that they reach."""
    found = Slice(modules)
    pending: list[tuple[str, set[str]]] = []

    def need(module: str, names: Iterable[str], members: Iterable[str]) -> None:
        found.items.setdefault(module, {})
        known = found.names.setdefault(module, set())
        new_members = set(members) - found.members.setdefault(module, set())
        found.members[module] |= new_members
        new = set(names) - known
        known |= new
        if new:
            pending.append((module, new))
        if new_members:
            pending.append((module, known.copy()))

    for site in sites:
        need(site.module, site.names, site.members)
    while pending:
        module, names = pending.pop()
        read = modules.get(module)
        if read is None:
            continue
        if module.startswith("std."):
            # A standard module is taken whole: it has no `comptime`, and its own names are not followed.
            for dependency in read.unit.dependencies:
                need(dependency, {"*"}, ())
            continue
        if "Matrix" in names and read.unit.ast.get("uses_matrix"):
            names |= {alias for alias in read.imports if alias.startswith(".")}
            found.names[module] |= names
        for name in names:
            if (item := read.items.get(name)) is not None and id(item) not in found.items[module]:
                found.items[module][id(item)] = item
                need(module, {*item.names, *item.declared}, item.members)
            for source, original in read.imports.get(name, ()):
                target = modules.get(source)
                if target is None:
                    continue
                if source.startswith("std."):
                    need(source, {"*"}, ())
                elif original is not None:
                    need(source, {original}, ())
                else:
                    need(source, found.members[module] & (target.items.keys() | target.imports.keys()), ())
    return found


__all__ = ["PROBE", "Slice", "clone", "slice_of"]
