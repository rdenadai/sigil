"""Match patterns on union and Option subjects: member selection and per-member coverage."""

from __future__ import annotations

from src.analyzer.enums.patterns import coverage_units, unit_labels
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, RecordSymbol, source_names
from src.analyzer.types import (
    INT8,
    INT32,
    INT64,
    NONE,
    CollectionType,
    EnumType,
    GenericType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    UnknownType,
    can_assign,
    union_member_for_value,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.analyzer.unions.coverage import missing_parts
from src.analyzer.unions.examples import PatternExampleMixin
from src.analyzer.unions.protocol_tests import hides_type
from src.analyzer.unions.members import (
    display_member,
    selected_members,
    subject_members,
)
from src.parser.schema import ASTNode, ASTType

# Patterns that name their member themselves; the rest bind or ignore the whole subject.
_SELECTING_PATTERNS = {
    ASTType.STRUCT_PATTERN,
    ASTType.TUPLE_PATTERN,
    ASTType.LIST_PATTERN,
    ASTType.RANGE_PATTERN,
    ASTType.RESULT_PATTERN,
}
_SHAPE_NAMES: dict[object, str] = {
    ASTType.TUPLE_PATTERN: "tuple",
    ASTType.LIST_PATTERN: "list",
    ASTType.RESULT_PATTERN: "Result",
}


class UnionPatternAnalyzerMixin(PatternExampleMixin):
    """Type patterns, member selection, and coverage for ``match`` on unions and Options."""

    def _analyze_pattern(self, pattern: ASTNode, subject_type: SemanticType) -> dict[str, SemanticType]:
        members = subject_members(subject_type)
        if pattern.type == ASTType.TYPE_PATTERN:
            if members is None and not hides_type(subject_type):
                self._require_member_subject(subject_type, pattern)
            selected = self._resolve_member_type(pattern.metadata["pattern_type"], subject_type, pattern)
            pattern.metadata["union_select"] = selected
            self._record_type(pattern, subject_type)
            return self._analyze_pattern(pattern.children[0], selected)
        if pattern.type == ASTType.STRUCT_PATTERN and hides_type(subject_type):
            selected = self._held_pattern_type(pattern, subject_type)
            pattern.metadata["union_select"] = selected
            return super()._analyze_pattern(pattern, selected)  # type: ignore[misc]
        if members is None or pattern.type in {
            ASTType.WILDCARD_PATTERN,
            ASTType.IDENTIFIER_PATTERN,
            ASTType.BINDING_PATTERN,
            ASTType.OR_PATTERN,
        }:
            return super()._analyze_pattern(pattern, subject_type)  # type: ignore[misc]
        present = tuple(member for member in members if member != NONE)
        if pattern.type == ASTType.NONE_LITERAL:
            if isinstance(subject_type, UnionType):
                self._reject_none_test_on_union(subject_type, pattern)
            pattern.metadata["option_absent"] = True
            self._record_type(pattern, subject_type)
            return {}
        if pattern.type == ASTType.RANGE_PATTERN:
            return self._analyze_member_range(pattern, subject_type, present)
        if pattern.type in _SELECTING_PATTERNS:
            member = self._shape_member(pattern, subject_type, present)
            pattern.metadata["union_select"] = member
            return super()._analyze_pattern(pattern, member)  # type: ignore[misc]
        return self._analyze_member_literal(pattern, subject_type, present)

    def _analyze_member_literal(
        self, pattern: ASTNode, subject_type: SemanticType, present: tuple[SemanticType, ...]
    ) -> dict[str, SemanticType]:
        literal_type = self._node_type(self._safe_visit(pattern))
        if isinstance(literal_type, UnknownType):
            return {}
        member = union_member_for_value(literal_type, UnionType(present)) or self._int8_member(present, pattern)
        if member is None or member in {INT8, INT32, INT64} and literal_type not in {INT8, INT32, INT64}:
            self._raise_error(
                f"No member of {subject_type} holds a {literal_type} literal",
                pattern,
                TypeMismatchError,
                code="E0322",
                note=f"members are {', '.join(map(display_member, subject_members(subject_type) or ()))}",
                help="Match a literal of one of the members",
            )
        if member != literal_type:
            self._adopt_operand_type(pattern, member)  # type: ignore[attr-defined]
        pattern.metadata["union_select"] = member
        return {}

    @staticmethod
    def _int8_member(present: tuple[SemanticType, ...], *literals: ASTNode) -> SemanticType | None:
        """`int8` when it is a member that holds these numbers. No wider member took them before."""
        numbers = [signed_integer_literal(literal) for literal in literals]
        fits = all(number is not None and -128 <= number <= 127 for number in numbers)
        return INT8 if INT8 in present and fits else None

    def _analyze_member_range(
        self, pattern: ASTNode, subject_type: SemanticType, present: tuple[SemanticType, ...]
    ) -> dict[str, SemanticType]:
        left, right = pattern.children
        endpoint_types = {self._node_type(self._safe_visit(left)), self._node_type(self._safe_visit(right))}
        integers = [member for member in (INT32, INT64, INT8) if member in present]
        member: SemanticType | None = next(
            (kind for kind in integers if all(can_assign(kind, endpoint) for endpoint in endpoint_types)), None
        )
        if member is None:
            member = self._int8_member(present, left, right)
        if member is None:
            self._raise_error(
                f"No integer member of {subject_type} holds this range",
                pattern,
                TypeMismatchError,
                code="E0322",
                help="Match a range on an integer member",
            )
        left_value, right_value = signed_integer_literal(left), signed_integer_literal(right)
        if left_value is None or right_value is None:
            self._raise_error(
                "Match range endpoints must be integer constants", pattern, TypeMismatchError, code="E0376"
            )
        if left_value > right_value:  # type: ignore[operator]
            self._raise_error("Match range start must not exceed its end", pattern, TypeMismatchError, code="E0376")
        for endpoint in (left, right):
            self._adopt_operand_type(endpoint, member)  # type: ignore[attr-defined]
        pattern.metadata["union_select"] = member
        return {}

    def _shape_member(
        self, pattern: ASTNode, subject_type: SemanticType, present: tuple[SemanticType, ...]
    ) -> SemanticType:
        """Select the only member a record, class, tuple, or list pattern can match."""
        if pattern.type == ASTType.STRUCT_PATTERN:
            symbol = self.current_scope.lookup(str(pattern.value))
            if not isinstance(symbol, (RecordSymbol, ClassSymbol)):
                self._raise_error(f"Unknown record or class '{pattern.value}'", pattern, code="E0361")
            candidates = [
                member
                for member in present
                if member == symbol.type or isinstance(member, GenericType) and member.base == symbol.type
            ]
            shape = str(pattern.value)
        else:
            candidates = [member for member in present if self._shape_fits(pattern, member)]
            shape = f"a {_SHAPE_NAMES[pattern.type]} pattern"
        if not candidates:
            self._raise_error(
                f"{shape} matches no member of {subject_type}",
                pattern,
                TypeMismatchError,
                code="E0322",
                note=f"members are {', '.join(map(display_member, subject_members(subject_type) or ()))}",
                help="Match one of the members",
            )
        if len(candidates) > 1:
            self._raise_error(
                f"{shape} could match more than one member of {subject_type}",
                pattern,
                TypeMismatchError,
                code="E0324",
                note=f"candidates are {', '.join(map(str, candidates))}",
                help=f"Annotate the pattern with the member, such as `...: {candidates[0]}`",
            )
        return candidates[0]

    @staticmethod
    def _shape_fits(pattern: ASTNode, member: SemanticType) -> bool:
        if pattern.type == ASTType.LIST_PATTERN:
            return isinstance(member, CollectionType) and member.name.startswith("list[")
        if pattern.type == ASTType.RESULT_PATTERN:
            return isinstance(member, ResultType)
        if not isinstance(member, TupleType):
            return False
        rest = bool(pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN)
        prefix = len(pattern.children) - int(rest)
        if member.variadic:
            return rest and prefix <= 1
        return len(member.elements) >= prefix if rest else len(member.elements) == prefix

    def _pattern_coverage(
        self, pattern: ASTNode, members: tuple[SemanticType, ...]
    ) -> tuple[frozenset[SemanticType], frozenset[SemanticType]]:
        """Return the members a pattern can select and the members it matches irrefutably."""
        everything = frozenset(members)
        if pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN}:
            return everything, everything
        if pattern.type == ASTType.BINDING_PATTERN:
            return self._pattern_coverage(pattern.children[0], members)
        if pattern.type == ASTType.OR_PATTERN:
            selects: frozenset[SemanticType] = frozenset()
            covers: frozenset[SemanticType] = frozenset()
            for alternative in pattern.children:
                alternative_selects, alternative_covers = self._pattern_coverage(alternative, members)
                selects, covers = selects | alternative_selects, covers | alternative_covers
            return selects, covers
        if pattern.metadata.get("option_absent"):
            return frozenset({NONE}), frozenset({NONE})
        variant = pattern.metadata.get("enum_variant")
        if variant is not None:
            unit = frozenset({self._node_type(pattern).variant(variant)})  # type: ignore[attr-defined]
            whole = all(
                field.type == ASTType.REST_PATTERN
                or self._is_irrefutable_pattern(field.children[0], nested_record=True)  # type: ignore[attr-defined]
                for field in pattern.children
            )
            return unit, unit if whole else frozenset()
        selected = pattern.metadata.get("union_select")
        if selected is None:
            return frozenset(), frozenset()
        chosen = frozenset(coverage_units(selected_members(selected)))
        head = pattern.children[0] if pattern.type == ASTType.TYPE_PATTERN else pattern
        if "enum_variant" in head.metadata:
            return self._pattern_coverage(head, members)
        irrefutable = head.type in {ASTType.STRUCT_PATTERN, ASTType.TUPLE_PATTERN, ASTType.LIST_PATTERN} or (
            pattern.type == ASTType.TYPE_PATTERN
        )
        if irrefutable:
            irrefutable = self._is_irrefutable_pattern(head, nested_record=True, selected=True)  # type: ignore[attr-defined]
        return chosen, chosen if irrefutable else frozenset()

    def _start_member_coverage(self, subject_type: SemanticType) -> dict | None:
        members = subject_members(subject_type)
        if members is None:
            if not isinstance(subject_type, EnumType):
                return None
            members = (subject_type,)
        labels = unit_labels(members, qualified=members[0] != subject_type)
        return {"members": coverage_units(members), "covered": frozenset(), "labels": labels, "patterns": []}

    def _cover_match_arm(self, coverage: dict, arm: ASTNode) -> None:
        pattern = arm.children[0]
        selects, covers = self._pattern_coverage(pattern, coverage["members"])
        if selects and selects <= coverage["covered"]:
            kind = "variant" if selects <= coverage["labels"].keys() else "member"
            advice = self._spelling_help(coverage["patterns"])  # type: ignore[attr-defined]
            if advice is None and "name" in coverage and "enum_variant" in pattern.metadata:
                advice = f"`{coverage['name']}` is not a variant, so it names every value: check its spelling"
            try:
                self._raise_error(
                    f"Match arm can never match: earlier arms cover every {kind} it selects",
                    pattern,
                    TypeMismatchError,
                    code="E0321",
                    help=advice or f"Remove the arm, or move it before the arms that cover its {kind}s",
                )
            except SemanticError as error:
                # Keep analyzing the arm so its own errors are reported too.
                self._record_semantic_error(pattern, error)
        if len(arm.children) == 2:
            coverage["covered"] = coverage["covered"] | covers
            coverage["patterns"].append(pattern)
            if pattern.type == ASTType.IDENTIFIER_PATTERN:
                coverage["name"] = pattern.value

    def _finish_member_coverage(self, coverage: dict, node: ASTNode, subject_type: SemanticType) -> None:
        parts = missing_parts(node.children, subject_type)
        missing = [
            member
            for member in coverage["members"]
            if member not in coverage["covered"] and (parts is None or member in parts)
        ]
        if not missing:
            node.metadata["covers_all_members"] = True
            return
        labels = coverage["labels"]
        kind = "variant" if isinstance(subject_type, EnumType) else "member"
        written = [labels[member][0] if member in labels else display_member(member) for member in missing]
        if len(set(written)) < len(written):  # Variants of `G[int32]` and of `G[string]` in one union.
            written = [
                f"{labels[member][0]}: {labels[member][2]}" if member in labels else str(member) for member in missing
            ]
        elif parts is not None:  # A pattern with parts says what the arms leave out of the member.
            cases = [
                name if parts[member].startswith("_") or name.endswith(parts[member]) else source_names(parts[member])
                for member, name in zip(missing, written, strict=True)
            ]
            if cases[0] != written[0]:
                self._reject_missing(kind, cases, node, subject_type)
            written = cases
        self._reject_missing(
            kind, written, node, subject_type, self._arm_example(missing[0], coverage, node, subject_type)
        )

    def _reject_missing_cases(self, missing: dict, node: ASTNode, subject_type: SemanticType) -> None:
        """Reject a match that leaves out a value that a pattern can name."""
        cases = [source_names(pattern) for pattern in missing.values() if pattern != "_"]
        if cases:
            self._reject_missing("case", cases, node, subject_type)

    def _reject_missing(
        self, kind: str, written: list[str], node: ASTNode, subject_type: SemanticType, example: str | None = None
    ) -> None:
        if example is None and self._accepted_pattern(written[0], node, subject_type) is not None:
            example = written[0]
        self._raise_error(
            f"match does not cover every {kind} of {subject_type}",
            node,
            TypeMismatchError,
            code="E0320",
            note=f"missing {kind}{'s' if len(written) > 1 else ''}: {', '.join(written)}",
            help=f"Add an arm such as `{example} => ...`, or a final `_` arm" if example else "Add a final `_` arm",
        )


__all__ = ["UnionPatternAnalyzerMixin"]
