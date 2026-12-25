"""The rule reference-cycle (L0502): one function makes two objects refer to each other, so neither is ever freed.

It follows the writes of a function in their order. A write in a branch does not count after it, and a new value for a
variable or a field ends what was known, so the rule rather misses a cycle than reports a false one.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from src.analyzer.symbols import is_value_class, source_names
from src.analyzer.types import ClassType, GenericType, OptionType, SemanticType
from src.linter.rules import REFERENCE_CYCLE, LintDiagnostic
from src.linter.scopes import FUNCTION_TYPES
from src.parser.schema import ASTNode, ASTType
from src.specialization.nodes import walk_protected_nodes

# What may not run, or runs with other values the next time.
_BRANCHES = {
    ASTType.IF_STATEMENT,
    ASTType.ELSE_IF_STATEMENT,
    ASTType.ELSE_STATEMENT,
    ASTType.LOOP_STATEMENT,
    ASTType.FOR_STATEMENT,
    ASTType.MATCH_ARM,
    ASTType.CATCH_CLAUSE,
    ASTType.HANDLER_CLAUSE,
}
_NEW_NAMES = {ASTType.IDENTIFIER_PATTERN, ASTType.BINDING_PATTERN, ASTType.REST_PATTERN}
_DECLARATIONS = {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
_ADDING = {"list.append", "list.insert", "list.set", "set.add", "map.set"}
_REMOVING = {"remove", "pop", "discard", "clear", "set", "replace"}


@dataclass(frozen=True)
class _Reference:
    """A field of the object in the variable `owner`, or a collection in that field, got the one in `target`."""

    owner: str
    name: str
    target: str
    member: ASTNode = field(compare=False)
    in_collection: bool
    # The type for the field that would end the cycle.
    weak: str


def cycle_findings(analyzed: list[ASTNode], types: dict[int, SemanticType]) -> list[LintDiagnostic]:
    found: dict[tuple[int | None, int | None], LintDiagnostic] = {}
    for node in walk_protected_nodes(analyzed):
        if node.type in FUNCTION_TYPES:
            for finding in _Function(types).findings(node):
                found.setdefault((finding.line, finding.column), finding)
    return list(found.values())


class _Function:
    def __init__(self, types: dict[int, SemanticType]) -> None:
        self.types = types
        self.known: set[_Reference] = set()
        self.cycles: list[tuple[_Reference, _Reference]] = []

    def findings(self, function: ASTNode) -> list[LintDiagnostic]:
        self.visit_all(function.children)
        return [_diagnostic(first, second) for first, second in self.cycles]

    def visit_all(self, nodes: list[Any]) -> None:
        for node in nodes:
            if isinstance(node, ASTNode) and node.type not in FUNCTION_TYPES:
                self.visit(node)

    def visit(self, node: ASTNode) -> None:
        if node.type in _BRANCHES:
            before = set(self.known)
            if node.type == ASTType.FOR_STATEMENT:
                self.forget(str(target.value) for target in node.value if isinstance(target, ASTNode))
            self.visit_all(node.children)
            # What the branch ended has ended, and what it added may not be there.
            self.known &= before
            return
        if node.type == ASTType.ASSIGNMENT_EXPRESSION and len(node.children) == 2:
            self.assign(node)
            return
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            self.member(node)
            return
        self.visit_all(node.children)
        if node.type in _DECLARATIONS:
            self.forget([node.value.name])
        elif node.type in _NEW_NAMES:
            self.forget([str(node.value)])
        elif node.type == ASTType.DESTRUCTURING_ASSIGNMENT:
            self.forget(
                str(part.value) for part in walk_protected_nodes(node.children) if part.type == ASTType.IDENTIFIER
            )

    def forget(self, names: Iterable[str]) -> None:
        """The variables get other objects; the cycles they made stay."""
        gone = set(names)
        self.known = {known for known in self.known if known.owner not in gone and known.target not in gone}

    def assign(self, node: ASTNode) -> None:
        place, value = node.children
        self.visit_all([value])
        if place.type == ASTType.IDENTIFIER:
            self.forget([place.value])
            return
        chain = _chain(place)
        if len(chain) != 1:
            self.visit_all([place])
            return
        self.release(str(place.value), str(chain[0].value))
        self.refer(place, chain[0], value, in_collection=False)

    def member(self, node: ASTNode) -> None:
        chain = _chain(node)
        # The members in between are no variables, so only what the last one was called with is visited.
        self.visit_all(chain[-1].children if chain else node.children)
        if len(chain) != 2 or chain[1].type != ASTType.CALL_EXPRESSION:
            return
        member, call = chain
        adds = call.metadata.get("builtin_member") in _ADDING
        # `set` puts one element in the place of another, which may be the one that made the cycle.
        if str(call.value) in _REMOVING:
            self.release(str(node.value), str(member.value))
        for argument in call.children if adds else ():
            self.refer(node, member, argument, in_collection=True)

    def release(self, owner: str, name: str) -> None:
        """The field no longer refers to what it did, so a cycle through it was only there for a while."""
        ended = {known for known in self.known if (known.owner, known.name) == (owner, name)}
        self.known -= ended
        self.cycles = [cycle for cycle in self.cycles if ended.isdisjoint(cycle)]

    def refer(self, place: ASTNode, member: ASTNode, value: Any, *, in_collection: bool) -> None:
        if not isinstance(value, ASTNode) or value.type != ASTType.IDENTIFIER:
            return
        kind = _object_type(self.types.get(id(value)))
        if kind is None:
            return
        declared = None if in_collection else _object_type(self.types.get(id(member)))
        reference = _Reference(
            str(place.value), str(member.value), str(value.value), place, in_collection, _text(declared or kind)
        )
        self.known.add(reference)
        for known in self.known:
            if (known.owner, known.target) == (reference.target, reference.owner):
                self.cycles.append((known, reference))
                break


def _chain(place: ASTNode) -> list[ASTNode]:
    """The members of `variable.a.b`, without the variable; empty when it starts with another expression."""
    members = []
    node = place
    if node.type != ASTType.CLASS_MEMBER_ACCESS or not isinstance(node.value, str):
        return []
    while node.type == ASTType.CLASS_MEMBER_ACCESS and node.children:
        node = node.children[0]
        members.append(node)
    return members


def _object_type(kind: SemanticType | None) -> SemanticType | None:
    """The class of a value that shares its object, or None for any other value."""
    if isinstance(kind, OptionType):
        kind = kind.inner
    base = kind.base if isinstance(kind, GenericType) else kind
    return kind if isinstance(base, ClassType) and not is_value_class(base.name) else None


def _text(kind: SemanticType) -> str:
    return source_names(str(kind))


def _diagnostic(first: _Reference, second: _Reference) -> LintDiagnostic:
    # A field is easier to change than a collection, and the message points at the second write.
    changed = first if second.in_collection and not first.in_collection else second
    if changed.in_collection:
        help_text = (
            f"Let `{changed.name}` hold values of the type `Weak[{changed.weak}]`, and add `Weak({changed.target})`"
        )
    else:
        help_text = (
            f"Give `{changed.name}` the type `Weak[{changed.weak}]`, "
            f"and write `{changed.owner}.{changed.name} := Weak({changed.target})`"
        )
    message = (
        f"`{second.owner}` refers to itself, so it is never freed"
        if second.owner == second.target
        else f"`{second.owner}` and `{second.target}` refer to each other, so neither is ever freed"
    )
    start, end = second.member.token, second.member.children[0].token
    line, column = (start.line, start.column) if start is not None else (None, None)
    same_line = start is not None and end is not None and end.line == start.line
    return LintDiagnostic(
        message,
        REFERENCE_CYCLE,
        line,
        column,
        end.end_column if same_line and end is not None else None,
        help=help_text,
    )
