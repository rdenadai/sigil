"""Coverage of the parts of a value: `Err(Missing {})` and `Err(Broke {})` together cover `Err`.

The arms are rows of patterns, and each step splits the rows by the choices that one column of patterns names.
A choice that no row names is one step for all such choices, so a wide enum costs one step for each arm.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import islice

from src.analyzer.enums.patterns import coverage_units, unit_labels
from src.analyzer.type_parts import subject_members
from src.analyzer.types import NONE, EnumType, ResultType, SemanticType, TupleType
from src.analyzer.unions.members import selected_members
from src.parser.schema import ASTNode, ASTType

# Rows of alternatives, such as `(A | B, A | B, ...)`, can need a step for each combination. A match that needs more
# steps than this keeps the coverage that its arms have one by one, so it can need a final `_`.
MAXIMUM_STEPS = 20_000

type Choice = SemanticType | str
# An arm and its patterns for the columns that are still open. None matches every value.
type Row = tuple[int, tuple[ASTNode | None, ...]]


class TooManySteps(Exception):
    """The arms have too many combinations."""


@dataclass(slots=True)
class PatternCoverage:
    """What the arms of a match leave out, for each choice of the subject, and which arms can run."""

    guarded: frozenset[int]
    missing: dict[Choice, str] = field(default_factory=dict)
    reached: set[int] = field(default_factory=set)
    _known: dict[tuple, list[str] | None] = field(default_factory=dict)
    _choices: dict[SemanticType, dict[Choice, str]] = field(default_factory=dict)
    _steps: int = 0

    def find(self, rows: list[Row], kind: SemanticType) -> None:
        """Fill `missing` with a pattern for each choice that some value of it leaves to no arm."""
        for choice, columns, chosen, written in self._split(rows, 0, (kind,), every=True):
            left_out = self._left_out(chosen, columns)
            if left_out is not None:
                self.missing.setdefault(choice, written(left_out))

    def _left_out(self, rows: list[Row], columns: tuple[SemanticType, ...]) -> list[str] | None:
        """Return patterns for a value that no row matches, or None."""
        self._steps += 1 + len(rows)
        if self._steps > MAXIMUM_STEPS:
            raise TooManySteps
        live = []
        for row in rows:
            live.append(row)
            if row[0] not in self.guarded and all(pattern is None for pattern in row[1]):
                break  # The rows after this one never run.
        else:
            if not rows:
                return ["_"] * len(columns)
        key = tuple((arm, *map(id, patterns)) for arm, patterns in live)
        if key not in self._known:
            self._known[key] = self._explored(live, columns)
        return self._known[key]

    def _explored(self, live: list[Row], columns: tuple[SemanticType, ...]) -> list[str] | None:
        column = next((index for index, pattern in enumerate(live[0][1]) if pattern is not None), None)
        if column is None:
            self.reached.add(live[0][0])
            return self._left_out(live[1:], columns) if live[0][0] in self.guarded else None
        example = None
        for _, inner, chosen, written in self._split(live, column, columns):
            left_out = self._left_out(chosen, (*columns[:column], *inner, *columns[column + 1 :]))
            if left_out is not None and example is None:
                end = column + len(inner)
                example = [*left_out[:column], written(left_out[column:end]), *left_out[end:]]
        return example

    def _split(
        self, rows: list[Row], column: int, columns: tuple[SemanticType, ...], *, every: bool = False
    ) -> Iterator[tuple]:
        """Yield each choice of the column with the columns of its parts, its rows, and how to write its pattern."""
        kind = columns[column].wide or columns[column]
        choices = self._choices.get(kind)
        if choices is None:
            choices = self._choices[kind] = _choices(kind)
        named: dict[Choice, list[tuple[int, ASTNode | None]]] = {}
        everywhere: list[int] = []
        for position, (arm, patterns) in enumerate(rows):
            pattern = patterns[column]
            if pattern is None:
                everywhere.append(position)
                continue
            for choice, part in _selected(pattern, kind):
                if choice in choices:
                    named.setdefault(choice, []).append((position, part))
                else:
                    self.reached.add(arm)  # An arm for a value that this type does not describe.
        others = (choice for choice in choices if choice not in named)
        for choice in [*named, *(others if every else islice(others, 1))]:
            written = named.get(choice, [])
            merged = sorted([*((position, None) for position in everywhere), *written], key=lambda item: item[0])
            yield from self._parts(
                choice, kind, [(rows[position], part) for position, part in merged], column, choices[choice]
            )

    @staticmethod
    def _parts(
        choice: Choice, kind: SemanticType, rows: list[tuple[Row, ASTNode | None]], column: int, shown: str
    ) -> Iterator[tuple]:
        """Yield the choice with the columns of its parts, or once for each literal when it has no parts."""

        def replaced(row: Row, parts: tuple[ASTNode | None, ...]) -> Row:
            return row[0], (*row[1][:column], *parts, *row[1][column + 1 :])

        patterns = [part for _, part in rows if part is not None]
        base = choice if isinstance(choice, str) else choice.wide or choice
        if isinstance(base, ResultType):
            yield choice, (choice,), [replaced(row, (part,)) for row, part in rows], lambda parts: parts[0]
        elif isinstance(choice, str):
            assert isinstance(kind, ResultType)
            yield (
                choice,
                (kind.success if choice == "Ok" else kind.error,),
                [replaced(row, (_open(part.children[0]) if part else None,)) for row, part in rows],
                lambda parts: f"{choice}({parts[0]})",
            )
        elif isinstance(base, TupleType) and patterns:
            columns = base.elements
            yield (
                choice,
                columns,
                [
                    replaced(row, _filled([_open(item) for item in part.children] if part else [], len(columns)))
                    for row, part in rows
                ],
                lambda parts: f"({', '.join(parts)}{', ..._' if base.variadic else ''})",
            )
        elif patterns and all(part.type == ASTType.STRUCT_PATTERN for part in patterns):
            fields = {
                str(item.value): item.metadata["field_type"]
                for part in patterns
                for item in part.children
                if item.type != ASTType.REST_PATTERN
            }
            name = str(patterns[0].value)

            def written(parts: list[str]) -> str:
                shown = [f"{key}: {part}" for key, part in zip(fields, parts, strict=True) if part != "_"]
                rest = ["..._"] if len(shown) < len(fields) else []
                return f"{name} {{ {', '.join([*shown, *rest])} }}" if shown else name

            yield (
                choice,
                tuple(fields.values()),
                [replaced(row, _fields(part, fields)) for row, part in rows],
                written,
            )
        else:
            everywhere = [(index, replaced(row, ())) for index, (row, part) in enumerate(rows) if part is None]
            for index, (row, part) in enumerate(rows):
                if part is not None:  # Two literals can be equal, so only a pattern for every value hides one.
                    chosen = [other for place, other in everywhere if place < index]
                    chosen.append(replaced(row, ()))
                    chosen.extend(other for place, other in everywhere if place > index)
                    yield choice, (), chosen, lambda _: shown
            yield choice, (), [row for _, row in everywhere], lambda _: shown


def _choices(kind: SemanticType) -> dict[Choice, str]:
    """Return the choices of a type, each with a pattern for it."""
    if isinstance(kind, ResultType):
        return {"Ok": "Ok(_)", "Err": "Err(_)"}
    members = subject_members(kind)
    if members is None and not isinstance(kind, EnumType):
        return {kind: "_"}
    present = [member for member in members or (kind,) if member != NONE]
    labels = unit_labels(tuple(present), qualified=len(present) > 1)
    return {
        choice: labels[choice][0] if choice in labels else "None" if choice == NONE else f"_: {choice}"
        for choice in coverage_units(members or (kind,))
    }


def _open(pattern: ASTNode) -> ASTNode | None:
    """Return the pattern without its names, or None when it matches every value."""
    while pattern.type == ASTType.BINDING_PATTERN:
        pattern = pattern.children[0]
    if pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
        return None
    if pattern.type == ASTType.OR_PATTERN and any(_open(item) is None for item in pattern.children):
        return None
    return pattern


def _selected(pattern: ASTNode, kind: SemanticType) -> Iterator[tuple[Choice, ASTNode | None]]:
    """Yield each choice that a pattern names, with the pattern for its parts."""
    opened = _open(pattern)
    if opened is None:
        for choice in _choices(kind):
            yield choice, None
        return
    pattern = opened
    if pattern.type == ASTType.OR_PATTERN:
        for item in pattern.children:
            yield from _selected(item, kind)
        return
    if pattern.type == ASTType.RESULT_PATTERN and isinstance(kind, ResultType):
        yield str(pattern.value), pattern
        return
    if "option_absent" in pattern.metadata:
        yield NONE, None
        return
    if pattern.type == ASTType.TYPE_PATTERN:
        selected = pattern.metadata["union_select"]
        head = _open(pattern.children[0])
        if head is None:
            yield from ((choice, None) for choice in coverage_units(selected_members(selected)))
        elif isinstance(selected, ResultType):
            yield selected, head
        else:
            yield from _selected(head, selected)
        return
    member = kind if subject_members(kind) is None else pattern.metadata.get("union_select", kind)
    if "enum_variant" in pattern.metadata and isinstance(member, EnumType):
        yield member.variant(pattern.metadata["enum_variant"]), pattern
    else:
        whole = pattern.type == ASTType.LIST_PATTERN and [item.type for item in pattern.children] == [
            ASTType.REST_PATTERN
        ]
        yield member, None if whole else pattern


def _filled(parts: list[ASTNode | None], width: int) -> tuple[ASTNode | None, ...]:
    return tuple([*parts, *[None] * width][:width])


def _fields(pattern: ASTNode | None, names: dict[str, SemanticType]) -> tuple[ASTNode | None, ...]:
    given = {str(item.value): _open(item.children[0]) for item in pattern.children if item.children} if pattern else {}
    return tuple(given.get(name) for name in names)


def pattern_coverage(arms: list[ASTNode], kind: SemanticType) -> PatternCoverage | None:
    """Return the coverage of the arms of a match on a `kind`, or None when it needs too many steps."""
    coverage = PatternCoverage(frozenset(index for index, arm in enumerate(arms) if len(arm.children) == 3))
    try:
        coverage.find([(index, (_open(arm.children[0]),)) for index, arm in enumerate(arms)], kind)
    except TooManySteps:
        return None
    return coverage


__all__ = ["pattern_coverage"]
