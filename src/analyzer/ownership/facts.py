"""What the check knows about a `linear` or `affine` variable at a point of a function, and how it names a path."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from src.analyzer.symbols import VariableSymbol
from src.parser.schema import ASTNode, ASTType


@dataclass(eq=False, slots=True)
class Variable:
    name: str
    word: str
    node: ASTNode
    symbol: VariableSymbol
    # The function that declares it, and its place among the variables that are in scope.
    body: Body
    index: int
    # False once its scope ends, or after its first error, so that one mistake gives one message.
    live: bool = True
    # A class whose constructor got it, which does not finish it.
    given_to: str | None = None


# Two marks are the same only when they come from the same place, so they compare by identity.
@dataclass(eq=False, frozen=True, slots=True)
class End:
    """The variable was finished here."""

    node: ASTNode
    text: str


@dataclass(eq=False, frozen=True, slots=True)
class Hold:
    """A handler can run the code after this call twice, or never, so the variable cannot be used any more."""

    node: ASTNode
    text: str
    # How many `handle` of this function are around the one that takes the effect, after which the variable is free
    # again. Outside of all of them, it stays held.
    depth: int = -1


# A variable without an entry is alive. `None` in place of a state is a point that no path reaches.
State = dict[Variable, End | Hold]


@dataclass(frozen=True, slots=True)
class Path:
    """One way to reach the point where branches meet."""

    state: State | None
    node: ASTNode
    when: str


@dataclass(eq=False, slots=True)
class Body:
    """A function, whose variables no function inside of it can use."""

    name: str
    # The first variable that belongs to it.
    base: int


@dataclass(eq=False, slots=True)
class Loop:
    base: int
    breaks: list[Path] = field(default_factory=list)
    continues: list[State] = field(default_factory=list)
    # The first use of each outer variable, which the next turn repeats.
    used: dict[Variable, ASTNode] = field(default_factory=dict)


@dataclass(eq=False, slots=True)
class Try:
    base: int
    catches: bool
    cleans: bool
    failures: list[Path] = field(default_factory=list)
    # What leaves the statement, and has to go through its `finally` first.
    leaving: list[Leaving] = field(default_factory=list)


@dataclass(slots=True)
class Leaving:
    target: Body | Loop | Try
    path: Path
    is_continue: bool = False


# Positions: what the code around an expression does with its value.
USE = "use"
ALIAS = "alias"
# Written in a value that a pattern takes apart, and that nothing keeps.
PART = "part"


@dataclass(frozen=True, slots=True)
class Give:
    """The value goes to the caller or into another value, which finishes the variable."""

    text: str


STORE = Give("stored in another value")
RETURN = Give("returned")
Position = str | Give


def text_of(node: object, default: str = "this condition") -> str:
    """The source of a short condition, for a message."""
    if isinstance(node, ASTNode):
        if node.type == ASTType.IDENTIFIER:
            return f"`{node.value}`"
        if node.type == ASTType.CLASS_MEMBER_ACCESS and "junction_receiver_expression" not in node.metadata:
            parts, member = [str(node.value)], node
            while member.children and len(parts) < 4:
                member = member.children[0]
                parts.append(str(member.value))
            if not member.children:
                call = "()" if member.type == ASTType.CALL_EXPRESSION else ""
                return f"`{'.'.join(parts)}{call}`"
    return default


def pattern_text(pattern: ASTNode) -> str | None:
    """The source of a simple pattern."""
    if pattern.type == ASTType.WILDCARD_PATTERN:
        return "_"
    if pattern.type == ASTType.IDENTIFIER_PATTERN:
        return str(pattern.value)
    if pattern.type == ASTType.INTEGER_LITERAL:
        return str(pattern.value)
    if pattern.type == ASTType.NONE_LITERAL:
        return "None"
    if pattern.type == ASTType.BOOLEAN_LITERAL:
        return str(pattern.value).lower()
    if pattern.type == ASTType.RESULT_PATTERN and pattern.children:
        inner = pattern_text(pattern.children[0])
        return f"{pattern.value}({inner})" if inner else None
    return None


def bound_names(patterns: Iterable[object]) -> list[str]:
    names, pending = [], list(patterns)
    while pending:
        part = pending.pop()
        if isinstance(part, ASTNode):
            if part.type in {
                ASTType.IDENTIFIER,
                ASTType.IDENTIFIER_PATTERN,
                ASTType.BINDING_PATTERN,
                ASTType.REST_PATTERN,
            }:
                names.append(str(part.value))
            pending.extend(part.children)
        elif isinstance(part, (list, tuple)):
            pending.extend(part)
    return names


def binds_whole(pattern: ASTNode) -> bool:
    """Whether a pattern gives a second name to the value that it matches."""
    if pattern.type == ASTType.TYPE_PATTERN:
        return binds_whole(pattern.children[0])
    if pattern.type in {ASTType.IDENTIFIER, ASTType.IDENTIFIER_PATTERN, ASTType.BINDING_PATTERN}:
        return pattern.value != "_"
    return pattern.type == ASTType.OR_PATTERN and any(binds_whole(part) for part in pattern.children)
