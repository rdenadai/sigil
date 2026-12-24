"""What each module statement declares and reads, and where the `comptime` expressions of a module are.

It reads the syntax only: the evaluation runs before the analysis, because an array length can depend on its result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.analyzer.contracts.names import REFINEMENT_ERROR
from src.linter.rules import Rule
from src.linter.scopes import Binding, NameRules
from src.module_graph import ModuleUnit
from src.parser.schema import ASTNode, ASTType

_VARIABLES = {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
_NAMED_BY_VALUE = {
    ASTType.CLASS_DECLARATION,
    ASTType.RECORD_DECLARATION,
    ASTType.REFINEMENT_DECLARATION,
    ASTType.ENUM_DECLARATION,
    ASTType.EFFECT_DECLARATION,
    ASTType.LITERAL_DECLARATION,
}
_NAMED_BY_DECLARATION = {
    ASTType.FUNCTION_DECLARATION,
    ASTType.EXTERN_DECLARATION,
    ASTType.PROTOCOL_DECLARATION,
    *_VARIABLES,
}


@dataclass(eq=False, slots=True)
class Site:
    """One expression to evaluate, and the names that its operand reads."""

    node: ASTNode
    module: str
    names: set[str] = field(default_factory=set)
    members: set[str] = field(default_factory=set)
    # The `const` declarations of the functions around it, in the order of the source.
    constants: list[ASTNode] = field(default_factory=list)
    # A name of a function around it whose value only a run of the program gives.
    unknown: str | None = None
    # The names that the operand binds itself, as the parameters of a lambda.
    bound: set[str] = field(default_factory=set)
    # The `comptime` expressions inside of the operand, and of the constants that it reads.
    inner: list[ASTNode] = field(default_factory=list)

    @property
    def operand(self) -> ASTNode:
        return self.node.children[0] if self.node.type == ASTType.COMPTIME_EXPRESSION else self.node


@dataclass(eq=False, slots=True)
class Item:
    """A statement of a module that declares something."""

    node: ASTNode
    declared: tuple[str, ...]
    names: set[str] = field(default_factory=set)
    members: set[str] = field(default_factory=set)
    sites: list[Site] = field(default_factory=list)


def declaration_of(node: ASTNode) -> ASTNode:
    """The declaration under `export` and decorators."""
    while node.type == ASTType.DECORATOR or node.type == ASTType.EXPORT_DECLARATION and node.value == "declaration":
        node = node.children[0]
    return node


def _pattern_names(node: Any) -> list[str]:
    if not isinstance(node, ASTNode):
        return []
    names = [name for child in node.children for name in _pattern_names(child)]
    if node.type in {ASTType.IDENTIFIER, ASTType.IDENTIFIER_PATTERN, ASTType.BINDING_PATTERN, ASTType.REST_PATTERN}:
        names.append(str(node.value))
    return names


def declared_names(node: ASTNode) -> tuple[str, ...]:
    node = declaration_of(node)
    if node.type in _NAMED_BY_VALUE:
        return (str(node.value),)
    if node.type in _NAMED_BY_DECLARATION:
        return (node.value.name,)
    if node.type == ASTType.DESTRUCTURING_DECLARATION:
        return tuple(_pattern_names(node.children[-1]))
    return ()


class _Reader(NameRules):
    """Walk one module statement; a name that no scope inside of it binds is a name of the module."""

    def __init__(
        self, module: str, item: Item, wanted: frozenset[int], variables: frozenset[str] = frozenset()
    ) -> None:
        super().__init__([])
        # The names of the module that are variables.
        self.variables = variables
        self.module = module
        self.item = item
        self.wanted = wanted
        # The open sites, each with the number of scopes around it.
        self.open: list[tuple[Site, int]] = []

    def read(self, node: ASTNode) -> None:
        self.scopes.append({})
        self.statement(node)

    def report_unused(self, binding: Binding) -> None:
        pass

    def check_shadowing(self, name: str, node: ASTNode | None) -> None:
        pass

    def bind(self, name: str, node: ASTNode | None, rule: Rule | None, owner: ASTNode | None = None) -> None:
        for site, _ in self.open:
            site.bound.add(name)
        super().bind(name, node, rule, owner)

    def statement(self, node: Any, *, exported: bool = False) -> None:
        if len(self.scopes) > 1 and isinstance(node, ASTNode) and node.type == ASTType.FUNCTION_DECLARATION:
            self.bind(node.value.name, None, None)
        super().statement(node, exported=exported)

    def node(self, node: ASTNode) -> None:
        if node.type == ASTType.COMPTIME_EXPRESSION or id(node) in self.wanted:
            self.open.append((Site(node, self.module), len(self.scopes)))
            super().node(node)
            site, _ = self.open.pop()
            # A constant that another one reads was found after it.
            site.constants.sort(key=lambda item: (item.token.line, item.token.column) if item.token else (0, 0))
            self.item.sites.append(site)
            for outer, _ in self.open:
                outer.inner.append(node)
            return
        parameters = node.metadata.get("type_parameters") if node.type == ASTType.CLASS_DECLARATION else None
        if not parameters:
            super().node(node)
            return
        self.scopes.append({str(name): [Binding(str(name), None, None)] for name in parameters})
        super().node(node)
        self.scopes.pop()

    def function(self, node: ASTNode) -> None:
        declaration = getattr(node.value, "fn", node.value)
        names = getattr(declaration, "type_parameters", ())
        self.scopes.append({str(name): [Binding(str(name), None, None)] for name in names})
        super().function(node)
        self.scopes.pop()

    def members(self, nodes: list[Any]) -> None:
        for member in nodes:
            if isinstance(member, ASTNode) and isinstance(member.value, str):
                self.item.members.add(member.value)
                for site, _ in self.open:
                    site.members.add(member.value)
        super().members(nodes)

    def reference(self, name: str) -> None:
        first, *others = name.split(".")
        self.item.members.update(others)
        depth = next((index for index in reversed(range(len(self.scopes))) if first in self.scopes[index]), 0)
        if depth == 0:
            self.item.names.add(first)
        for site, around in self.open:
            site.members.update(others)
            if depth == 0:
                site.names.add(first)
            elif depth < around:
                self.local(site, first, depth)
        if first in {"self", "super"}:
            for site, _ in self.open:
                site.unknown = site.unknown or first

    def type_reference(self, name: str) -> None:
        # `const B = comptime f()` does not need itself when `f` matches a variant `B { x }`.
        if name not in self.variables:
            self.reference(name)

    def local(self, site: Site, name: str, depth: int) -> None:
        """Read a name of a function around a site: a `const` comes along, another name has no value yet."""
        declaration = self.scopes[depth][name][-1].node
        if declaration is None or declaration.type != ASTType.CONSTANT_DECLARATION or name in site.bound:
            site.unknown = site.unknown or name
            return
        if any(known is declaration for known in site.constants):
            return
        site.constants.append(declaration)
        # Read its initializer as a part of the operand, in the scopes that it saw.
        inner = _Reader(self.module, Item(declaration, ()), frozenset(), self.variables)
        inner.scopes = [*self.scopes[:depth], {key: found for key, found in self.scopes[depth].items() if key != name}]
        inner.open = [(site, depth + 1)]
        inner.walk_fields(declaration.value)
        inner.walk(declaration.children)


@dataclass(slots=True)
class ModuleNames:
    """The names of a module: what its statements declare, and what it imports."""

    unit: ModuleUnit
    items: dict[str, Item] = field(default_factory=dict)
    # A name to the module that it comes from and its name there; None for a whole module.
    imports: dict[str, list[tuple[str, str | None]]] = field(default_factory=dict)
    sites: list[Site] = field(default_factory=list)


def read_expression(module: str, expression: ASTNode) -> Site:
    """The site of an expression that is not in the program, whose names are those of a module."""
    item = Item(ASTNode(ASTType.COMPTIME_EXPRESSION, None, [expression], expression.token), ())
    _Reader(module, item, frozenset()).read(item.node)
    return item.sites[-1]


def read_module(unit: ModuleUnit, wanted: frozenset[int] = frozenset()) -> ModuleNames:
    """Read a module; `wanted` are the ids of calls to evaluate besides its `comptime` expressions."""
    names = ModuleNames(unit)
    variables = frozenset(
        name
        for node in unit.ast.get("body", [])
        if declaration_of(node).type in {*_VARIABLES, ASTType.DESTRUCTURING_DECLARATION}
        for name in declared_names(node)
    )
    for node in unit.ast.get("body", []):
        if node.type == ASTType.IMPORT_STATEMENT:
            if node.children:
                for imported in node.children:
                    original, alias = imported.value
                    names.imports.setdefault(alias, []).append((str(node.value), original))
            else:
                alias = node.metadata.get("alias") or str(node.value).split(".")[0]
                names.imports.setdefault(alias, []).append((str(node.value), None))
            continue
        item = Item(node, declared_names(node))
        _Reader(unit.name, item, wanted, variables).read(node)
        if declaration_of(node).type == ASTType.REFINEMENT_DECLARATION:
            item.names.add(REFINEMENT_ERROR)  # The error of `Port.from(x)`, which no source names.
        names.items.update(dict.fromkeys(item.declared, item))
        names.sites += item.sites
    return names
