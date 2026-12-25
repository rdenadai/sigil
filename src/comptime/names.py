"""What each module statement declares and reads, and where the `comptime` expressions of a module are.

It reads the syntax only: the evaluation runs before the analysis, because an array length can depend on its result.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, fields, replace
from enum import Enum
from itertools import takewhile
from typing import Any

from src.analyzer.contracts.names import REFINEMENT_ERROR
from src.linter.scopes import Binding, NameRules
from src.lexer.token import Token
from src.module_graph import ModuleUnit
from src.parser.decorators.statements import DERIVE
from src.parser.schema import ASTNode, ASTType

_VARIABLES = {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
_NAMED_BY_VALUE = {
    ASTType.CLASS_DECLARATION,
    ASTType.RECORD_DECLARATION,
    ASTType.REFINEMENT_DECLARATION,
    ASTType.ENUM_DECLARATION,
    ASTType.EFFECT_DECLARATION,
}
_NAMED_BY_DECLARATION = {
    ASTType.FUNCTION_DECLARATION,
    ASTType.EXTERN_DECLARATION,
    ASTType.PROTOCOL_DECLARATION,
    *_VARIABLES,
}
# Before the suffix of a numeric literal, which a variable or a function can have as its name, too.
LITERAL = "literal "
_MEMBERS = {ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}
# The parts of a node or of a declaration that hold types, and those that hold text or the names of its own.
_TYPES = frozenset(
    "type_name declared_type return_type_name return_type_node type_parameter_bounds effects parents "
    "bases base_type_arguments base type_arguments pattern_type result_type".split()
    + [DERIVE]
)
_TEXTS = frozenset({"type_parameters", "source_text"})


@dataclass(eq=False, slots=True)
class Site:
    """One expression to evaluate, and the names that its operand reads."""

    node: ASTNode
    module: str
    names: set[str] = field(default_factory=set)
    # What it reads in the names, as `app.math.sum`.
    members: set[str] = field(default_factory=set)
    # The `const` declarations of the functions around it, in the order of the source.
    constants: list[ASTNode] = field(default_factory=list)
    # A name of a function around it whose value only a run of the program gives.
    unknown: str | None = None
    # The nodes of the operand and of those constants that read one of them, by their ids.
    reads: dict[int, ASTNode] = field(default_factory=dict)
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
    if node.type == ASTType.LITERAL_DECLARATION:
        return (f"{LITERAL}{node.value}",)
    if node.type in _NAMED_BY_VALUE:
        return (str(node.value),)
    if node.type in _NAMED_BY_DECLARATION:
        return (node.value.name,)
    if node.type == ASTType.DESTRUCTURING_DECLARATION:
        return tuple(_pattern_names(node.children[-1]))
    return ()


@dataclass(slots=True)
class ModuleNames:
    """The names of a module: what its statements declare, and what it imports."""

    unit: ModuleUnit
    items: dict[str, Item] = field(default_factory=dict)
    # A name to the module that it comes from and its name there. For a whole module, None and its name in this module.
    imports: dict[str, list[tuple[str, str | None, str]]] = field(default_factory=dict)
    sites: list[Site] = field(default_factory=list)
    # The names that are variables, and the others.
    variables: set[str] = field(default_factory=set)
    types: set[str] = field(default_factory=set)
    # The variants of every enum of the program.
    variants: frozenset[str] = frozenset()


def _type_parameters(node: ASTNode) -> tuple[str, ...]:
    """The names that a declaration, apart from a function, gives to types inside of it."""
    if node.type != ASTType.PROTOCOL_DECLARATION:
        return tuple(node.metadata.get("type_parameters") or ()) if node.type in _NAMED_BY_VALUE else ()
    associated = (child.value.name for child in node.children if child.type == ASTType.PROTOCOL_ASSOCIATED_TYPE)
    return (*node.value.type_parameters, *associated)


def _member_path(members: list[Any]) -> Iterator[str]:
    """The names after the first one in `a.b.c`, up to a call."""
    while members and isinstance(member := members[0], ASTNode) and member.type in _MEMBERS:
        yield str(member.value)
        members = member.children if member.type == ASTType.CLASS_MEMBER_ACCESS else []


class _Reader(NameRules):
    """Walk one module statement; a name that no scope inside of it binds is a name of the module.

    A type parameter is a binding that has its declaration as `owner`.
    """

    def __init__(self, module: ModuleNames, item: Item, wanted: frozenset[int] = frozenset()) -> None:
        super().__init__([])
        self.module = module
        self.item = item
        self.wanted = wanted
        # The open sites, each with the number of scopes around it.
        self.open: list[tuple[Site, int]] = []
        # The node whose value is read next.
        self.at: ASTNode | None = None

    def read(self, node: ASTNode) -> None:
        self.scopes.append({})
        self.statement(node)

    def report_unused(self, binding: Binding) -> None:
        pass

    def check_shadowing(self, name: str, node: ASTNode | None) -> None:
        pass

    @staticmethod
    def plain_write(node: ASTNode) -> bool:
        return False  # An operand needs the variables that it writes, too.

    # The walk.

    def statement(self, node: Any, *, exported: bool = False) -> None:
        if len(self.scopes) > 1 and isinstance(node, ASTNode) and node.type == ASTType.FUNCTION_DECLARATION:
            self.bind(node.value.name, None, None)
        super().statement(node, exported=exported)

    def walk(self, value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                self.part(key, item)
        elif not isinstance(value, (Enum, Token)):  # An operator or a built-in type has no name of a program.
            super().walk(value)

    def walk_fields(self, value: Any) -> None:
        for part in fields(value):
            if part.name != "name":
                self.part(part.name, getattr(value, part.name))

    def part(self, name: str, value: Any) -> None:
        """Read a named part of a node or of a declaration."""
        if name in _TYPES:
            self.type_part(value)
        elif name not in _TEXTS:
            self.walk(value)

    def type_part(self, value: Any) -> None:
        if isinstance(value, (list, tuple)):
            for item in value:
                self.type_part(item)
        elif isinstance(value, ASTNode) and value.type == ASTType.IDENTIFIER and type(value.value) is str:
            # A constant can be the length of an array.
            if self.type_depth(value.value) is None and value.value not in self.module.types:
                self.node(value)
            else:
                self.type_reference(value.value)
        elif type(value) is str:
            self.type_reference(value)
        else:
            self.walk(value)

    def node(self, node: ASTNode) -> None:
        if node.type == ASTType.COMPTIME_EXPRESSION or id(node) in self.wanted:
            self.open.append((Site(node, self.module.unit.name), len(self.scopes)))
            self.plain_node(node)
            site, _ = self.open.pop()
            # A constant that another one reads was found after it.
            site.constants.sort(key=lambda item: (item.token.line, item.token.column) if item.token else (0, 0))
            self.item.sites.append(site)
            for outer, _ in self.open:
                outer.inner.append(node)
            return
        parameters = _type_parameters(node)
        if parameters:
            self.scopes.append({name: [Binding(name, None, None, node)] for name in parameters})
        self.plain_node(node)
        if parameters:
            self.scopes.pop()

    def plain_node(self, node: ASTNode) -> None:
        self.at = node
        if node.type == ASTType.GENERIC_TYPE:
            self.type_part(node.value)
            self.walk(node.metadata)
            self.type_part(node.children)
        elif node.type == ASTType.RECORD_LITERAL:
            self.type_reference(node.value)
            self.walk(node.metadata)
            self.block(node.children)
        elif node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            self.of_module(f"{LITERAL}{node.value}")
            self.block(node.children)
        else:
            if node.type == ASTType.CLASS_MEMBER_ACCESS and self.binding(str(node.value))[0] == 0:
                self.member(".".join([str(node.value), *_member_path(node.children)]))
            super().node(node)

    def function(self, node: ASTNode) -> None:
        declaration = getattr(node.value, "fn", node.value)
        parameters = declaration.type_parameters
        self.scopes.append({name: [Binding(name, None, None, node)] for name in parameters})
        self.walk_fields(replace(declaration, params=[]))
        self.walk({key: value for key, value in node.metadata.items() if key != "contract"})
        self.scopes.append({})
        for parameter in declaration.params:
            self.walk_fields(parameter)  # A default can read the parameters before it.
            self.bind(parameter.name, None, None)
        self.contract(node, ["result"])
        self.block(node.children)
        del self.scopes[-2:]

    # The names.

    def binding(self, name: str) -> tuple[int, int | None]:
        """The scope that binds a name, 0 for the module, and a scope inside of it with a pattern that may bind it.

        The name of a variant alone, as in `B => 1`, looks like a new name in the syntax.
        """
        unsure = None
        for depth in range(len(self.scopes) - 1, 0, -1):
            if name not in self.scopes[depth]:
                continue
            pattern = self.scopes[depth][name][-1].node
            if (
                pattern is None
                or pattern.type != ASTType.IDENTIFIER_PATTERN
                or name not in self.module.variants
                or pattern.metadata.get("shorthand")
            ):
                return depth, unsure
            unsure = unsure or depth
        return 0, unsure

    def type_depth(self, name: str) -> int | None:
        """The scope of a type parameter."""
        depths = range(len(self.scopes) - 1, 0, -1)
        return next(
            (depth for depth in depths if name in self.scopes[depth] and self.scopes[depth][name][-1].owner), None
        )

    def of_module(self, name: str) -> None:
        self.item.names.add(name)
        for site, _ in self.open:
            site.names.add(name)

    def member(self, path: str) -> None:
        self.item.members.add(path)
        for site, _ in self.open:
            site.members.add(path)

    def reference(self, name: str) -> None:
        first = name.split(".")[0]
        node, self.at = self.at, None
        depth, unsure = self.binding(first)
        if depth == 0:
            self.of_module(first)
            if first != name:
                self.member(name)
        for site, around in self.open:
            if unsure is not None and (unsure < around or 0 < depth < around and self.constant(first, depth)):
                site.unknown = site.unknown or first
            elif unsure is None and 0 < depth < around:
                self.local(site, first, depth, node)
            if first in {"self", "super"}:
                site.unknown = site.unknown or first

    def type_reference(self, name: str) -> None:
        """Read a name that is never a variable, so a variable of the same name is another thing."""
        first = name.split(".")[0]
        if (depth := self.type_depth(first)) is not None:
            for site, around in self.open:
                if depth < around:
                    site.unknown = site.unknown or first
        elif first not in self.module.variables:
            self.of_module(first)
            if first != name:
                self.member(name)

    def constant(self, name: str, depth: int) -> ASTNode | None:
        """The declaration of a local `const`."""
        declaration = self.scopes[depth][name][-1].node
        return declaration if declaration and declaration.type == ASTType.CONSTANT_DECLARATION else None

    def local(self, site: Site, name: str, depth: int, node: ASTNode | None) -> None:
        """Read a name of a function around a site: a `const` comes along, another name has no value yet."""
        declaration = self.constant(name, depth)
        if declaration is None or node is None:
            site.unknown = site.unknown or name
            return
        site.reads[id(node)] = declaration
        if any(known is declaration for known in site.constants):
            return
        site.constants.append(declaration)
        # Read its initializer as a part of the operand, in the scopes that it saw.
        inner = _Reader(self.module, Item(declaration, ()))
        before = dict(takewhile(lambda entry: entry[0] != name, self.scopes[depth].items()))
        inner.scopes = [*self.scopes[:depth], before]
        inner.open = [(site, depth + 1)]
        inner.walk_fields(declaration.value)
        inner.walk(declaration.children)


def read_expression(module: ModuleNames, expression: ASTNode, constant: ASTNode | None = None) -> Site:
    """The site of an expression that is not in the program, whose names are those of a module and of a constant."""
    item = Item(ASTNode(ASTType.COMPTIME_EXPRESSION, None, [expression], expression.token), ())
    reader = _Reader(module, item)
    reader.scopes.append({})
    if constant is not None:
        reader.scopes.append({constant.value.name: [Binding(constant.value.name, constant, None)]})
    reader.node(item.node)
    return item.sites[-1]


def variants_of(units: Iterable[ModuleUnit]) -> frozenset[str]:
    """The names of the variants of every enum of some modules."""
    declarations = (declaration_of(node) for unit in units for node in unit.ast.get("body", []))
    return frozenset(
        str(variant.value).rpartition(".")[2]
        for node in declarations
        if node.type == ASTType.ENUM_DECLARATION
        for variant in node.children
    )


def read_module(
    unit: ModuleUnit, wanted: frozenset[int] = frozenset(), variants: frozenset[str] = frozenset()
) -> ModuleNames:
    """Read a module; `wanted` are the ids of calls to evaluate besides its `comptime` expressions."""
    names = ModuleNames(unit, variants=variants)
    statements = []
    for node in unit.ast.get("body", []):
        if node.type != ASTType.IMPORT_STATEMENT:
            declared = declared_names(node)
            is_variable = declaration_of(node).type in {*_VARIABLES, ASTType.DESTRUCTURING_DECLARATION}
            (names.variables if is_variable else names.types).update(declared)
            statements.append((node, declared))
        elif node.children:
            for imported in node.children:
                original, alias = imported.value
                names.imports.setdefault(alias, []).append((str(node.value), original, alias))
        else:
            path = node.metadata.get("alias") or str(node.value)
            names.imports.setdefault(module_alias(node), []).append((str(node.value), None, path))
    for node, declared in statements:
        item = Item(node, declared)
        _Reader(names, item, wanted).read(node)
        if declaration_of(node).type == ASTType.REFINEMENT_DECLARATION:
            item.names.add(REFINEMENT_ERROR)  # The error of `Port.from(x)`, which no source names.
        names.items.update(dict.fromkeys(item.declared, item))
        names.sites += item.sites
    return names


def module_alias(node: ASTNode) -> str:
    """The name that `import a.b` or `import a.b as c` gives to a module."""
    return node.metadata.get("alias") or str(node.value).split(".")[0]
