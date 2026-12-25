"""Coverage of the parts of a value: `Err(Missing {})` and `Err(Broke {})` together cover `Err`.

The arms are rows of patterns, and each step splits the rows by the choices that one column of patterns names.
The choices that no row names are one step together, so a wide enum costs one step for each arm.

A variant with a result type also says what the type parameters around the match are. The other columns then lose the
variants that no value has together with it.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from src.analyzer.enums.patterns import coverage_units, unit_labels
from src.analyzer.type_parts import subject_members
from src.analyzer.types import (
    BOOL,
    NONE,
    EnumType,
    GenericType,
    ResultType,
    SemanticType,
    TupleType,
    substitute_type,
)
from src.analyzer.unions.members import selected_members
from src.parser.schema import ASTNode, ASTType

# Rows of alternatives, such as `(A | B, A | B, ...)`, can need a step for each combination. A match that needs more
# steps than this keeps the coverage that its arms have one by one, so it can need a final `_`.
MAXIMUM_STEPS = 20_000

type Choice = SemanticType | str
# An arm and its patterns for the columns that are still open. None matches every value.
type Row = tuple[int, tuple[ASTNode | None, ...]]
# What the variants in some patterns say of the type parameters around the match.
type Equalities = dict[str, SemanticType]


class TooManySteps(Exception):
    """The arms have too many combinations."""


@dataclass(slots=True)
class PatternCoverage:
    """What the arms of a match leave out, for each choice of the subject."""

    guarded: frozenset[int]
    equalities: list[Equalities]  # Those of each arm.
    missing: dict[Choice, str] = field(default_factory=dict)
    _known: dict[tuple, list[str] | None] = field(default_factory=dict)
    _choices: dict[SemanticType, dict[Choice, tuple[str, Equalities]]] = field(default_factory=dict)
    _steps: int = 0

    def find(self, rows: list[Row], kind: SemanticType) -> None:
        """Fill `missing` with a pattern for each choice that some value of it leaves to no arm."""
        for choice, columns, chosen, written in self._split(rows, 0, (kind,), {}, every=True):
            left_out = self._left_out(chosen, columns, self._choices[kind.wide or kind][choice][1])
            if left_out is not None:
                self.missing.setdefault(choice, written(left_out))

    def _left_out(self, rows: list[Row], columns: tuple[SemanticType, ...], known: Equalities) -> list[str] | None:
        """Return patterns for a value that no row matches, or None. The `known` types hold for the value."""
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
        if known:
            columns = tuple(substitute_type(kind, known) for kind in columns)
        key = (columns, *((arm, *map(id, patterns)) for arm, patterns in live))
        if key not in self._known:
            self._known[key] = self._explored(live, columns, known)
        return self._known[key]

    def _explored(self, live: list[Row], columns: tuple[SemanticType, ...], known: Equalities) -> list[str] | None:
        column = next((index for index, pattern in enumerate(live[0][1]) if pattern is not None), None)
        if column is None:
            return self._left_out(live[1:], columns, known) if live[0][0] in self.guarded else None
        example = None
        choices = self._choices_of(columns[column])
        for choice, inner, chosen, written in self._split(live, column, columns, known):
            said = choices[choice][1]
            if said:
                said = {name: substitute_type(kind, said) for name, kind in known.items()} | said
            left_out = self._left_out(chosen, (*columns[:column], *inner, *columns[column + 1 :]), said or known)
            if left_out is not None and example is None:
                end = column + len(inner)
                example = [*left_out[:column], written(left_out[column:end]), *left_out[end:]]
        return example

    def _choices_of(self, kind: SemanticType) -> dict[Choice, tuple[str, Equalities]]:
        if (kind := kind.wide or kind) not in self._choices:
            self._choices[kind] = _choices(kind)
        return self._choices[kind]

    def _split(
        self,
        rows: list[Row],
        column: int,
        columns: tuple[SemanticType, ...],
        known: Equalities,
        *,
        every: bool = False,
    ) -> Iterator[tuple]:
        """Yield each choice of the column with the columns of its parts, its rows, and how to write its pattern."""
        kind = columns[column].wide or columns[column]
        choices = self._choices_of(kind)
        named: dict[Choice, list[tuple[int, ASTNode | None]]] = {}
        everywhere: list[int] = []
        for position, (arm, patterns) in enumerate(rows):
            pattern = patterns[column]
            if pattern is None:
                everywhere.append(position)
                continue
            for choice, part in _selected(pattern, kind, (self.equalities[arm], known)):
                if choice in choices:  # An arm can also name a value that this type does not have.
                    named.setdefault(choice, []).append((position, part))
        others = [choice for choice in choices if choice not in named]
        if not every:
            others = _different(others, choices)
        for choice in [*named, *others]:
            written = named.get(choice, [])
            merged = sorted([*((position, None) for position in everywhere), *written], key=lambda item: item[0])
            yield from self._parts(
                choice, kind, [(rows[position], part) for position, part in merged], column, choices[choice][0]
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
        if isinstance(base, ResultType) or base == BOOL:
            yield (
                choice,
                (choice,),
                [replaced(row, (part,)) for row, part in rows],
                lambda parts: _shown(parts, parts[0], shown),
            )
        elif kind == BOOL:
            yield choice, (), [replaced(row, ()) for row, _ in rows], lambda _: shown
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
                lambda parts: _shown(parts, f"({', '.join(parts)}{', ..._' if base.variadic else ''})", shown),
            )
        elif patterns and all(part.type == ASTType.STRUCT_PATTERN for part in patterns):
            arguments = base.arguments if isinstance(base, GenericType) else ()
            bindings = dict(zip(patterns[0].metadata.get("type_parameters", ()), arguments, strict=False))
            fields = {
                str(item.value): substitute_type(item.metadata["field_type"], bindings)
                for part in patterns
                for item in part.children
                if item.type != ASTType.REST_PATTERN
            }
            name = str(patterns[0].value)

            def written(parts: list[str]) -> str:
                given = [f"{key}: {part}" for key, part in zip(fields, parts, strict=True) if part != "_"]
                return _shown(parts, f"{name} {{ {', '.join(given)} }}", shown)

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


def _choices(kind: SemanticType) -> dict[Choice, tuple[str, Equalities]]:
    """Return the choices of a type, each with a pattern for it and with what it says of the type parameters."""
    if isinstance(kind, ResultType):
        return {"Ok": ("Ok(_)", {}), "Err": ("Err(_)", {})}
    if kind == BOOL:
        return {"true": ("true", {}), "false": ("false", {})}
    members = subject_members(kind)
    if members is None and not isinstance(kind, EnumType):
        return {kind: ("_", {})}
    present = [member for member in members or (kind,) if member != NONE]
    labels = unit_labels(tuple(present), qualified=len(present) > 1)
    choices: dict[Choice, tuple[str, Equalities]] = {}
    for choice in coverage_units(members or (kind,)):
        if choice in labels:
            written, record, enum = labels[choice]
            solution = record.solve(enum.arguments) if enum.arguments else None
            choices[choice] = written, solution.equalities if solution else {}
        else:
            choices[choice] = "None" if choice == NONE else f"_: {choice}", {}
    return choices


def _different(others: list[Choice], choices: dict[Choice, tuple[str, Equalities]]) -> list[Choice]:
    """Return enough of the choices that no arm names: one that says nothing, or one for each thing that they say."""
    said: list[Equalities] = []
    different = []
    for choice in others:
        equalities = choices[choice][1]
        if not equalities:
            return [choice]
        if equalities not in said:
            said.append(equalities)
            different.append(choice)
    return different


def _shown(parts: list[str], written: str, whole: str) -> str:
    """Write a pattern with its parts, or the one for every value of the choice when all of them are `_`."""
    return whole if all(part == "_" for part in parts) else written


def _open(pattern: ASTNode) -> ASTNode | None:
    """Return the pattern without its names, or None when it matches every value."""
    while pattern.type == ASTType.BINDING_PATTERN:
        pattern = pattern.children[0]
    if pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
        return None
    if pattern.metadata.get("only_value"):  # `None` for a value of type None, as in `Ok(None)`.
        return None
    if pattern.type == ASTType.OR_PATTERN and any(_open(item) is None for item in pattern.children):
        return None
    return pattern


def _members_of(kind: SemanticType, selected: SemanticType, facts: tuple[Equalities, ...]) -> list[SemanticType]:
    """Return the members of a type that a pattern selects: it can write their types with what its arm knows."""

    def known(member: SemanticType) -> SemanticType:
        for equalities in facts:
            member = substitute_type(member, equalities)
        return member

    chosen = {known(member) for member in selected_members(selected)}
    return [member for member in subject_members(kind) or (kind,) if known(member) in chosen]


def _selected(
    pattern: ASTNode, kind: SemanticType, facts: tuple[Equalities, ...]
) -> Iterator[tuple[Choice, ASTNode | None]]:
    """Yield each choice that a pattern names, with the pattern for its parts."""
    opened = _open(pattern)
    if opened is None:
        for choice in _choices(kind):
            yield choice, None
        return
    pattern = opened
    if pattern.type == ASTType.OR_PATTERN:
        for item in pattern.children:
            yield from _selected(item, kind, facts)
        return
    if pattern.type == ASTType.RESULT_PATTERN and isinstance(kind, ResultType):
        yield str(pattern.value), pattern
        return
    if pattern.type == ASTType.BOOLEAN_LITERAL and kind == BOOL:
        yield str(pattern.value).lower(), pattern
        return
    if "option_absent" in pattern.metadata:
        yield NONE, None
        return
    if pattern.type == ASTType.TYPE_PATTERN:
        members = _members_of(kind, pattern.metadata["union_select"], facts)
        head = _open(pattern.children[0])
        if head is None:
            yield from ((choice, None) for choice in coverage_units(tuple(members)))
            return
        for member in members:
            if isinstance(member, ResultType):
                yield member, head
            else:
                yield from _selected(head, member, facts)
        return
    whole = pattern.type == ASTType.LIST_PATTERN and [item.type for item in pattern.children] == [ASTType.REST_PATTERN]
    selected = pattern.metadata.get("union_select")  # Also a record that a value of a protocol can hold.
    for member in [kind] if selected is None else _members_of(kind, selected, facts):
        if "enum_variant" in pattern.metadata and isinstance(member, EnumType):
            yield member.variant(pattern.metadata["enum_variant"]), pattern
        else:
            yield member, None if whole else pattern


def _filled(parts: list[ASTNode | None], width: int) -> tuple[ASTNode | None, ...]:
    return tuple([*parts, *[None] * width][:width])


def _fields(pattern: ASTNode | None, names: dict[str, SemanticType]) -> tuple[ASTNode | None, ...]:
    given = {str(item.value): _open(item.children[0]) for item in pattern.children if item.children} if pattern else {}
    return tuple(given.get(name) for name in names)


def missing_parts(arms: list[ASTNode], kind: SemanticType) -> dict[Choice, str] | None:
    """Return a pattern for each choice of a `kind` that the arms leave out, or None when it needs too many steps."""
    coverage = PatternCoverage(
        frozenset(index for index, arm in enumerate(arms) if len(arm.children) == 3),
        [arm.metadata.get("equalities") or {} for arm in arms],
    )
    rows: list[Row] = [(index, (_open(arm.children[0]),)) for index, arm in enumerate(arms)]
    if any(pattern is None and index not in coverage.guarded for index, (pattern,) in rows):
        return {}
    try:
        coverage.find(rows, kind)
    except TooManySteps:
        return None
    return coverage.missing


__all__ = ["missing_parts"]
