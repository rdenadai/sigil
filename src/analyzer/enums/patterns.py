"""Match patterns that select a variant, and coverage of the variants of an enum."""

from __future__ import annotations

from difflib import get_close_matches

from src.analyzer.base import AnalyzerBase
from src.analyzer.enums.declarations import has_fields
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, EnumSymbol, ModuleSymbol, RecordSymbol
from src.analyzer.types import EnumType, GenericType, SemanticType
from src.analyzer.type_parts import subject_members
from src.parser.schema import ASTNode, ASTType


def coverage_units(members: tuple[SemanticType, ...]) -> tuple[SemanticType, ...]:
    """Replace each enum with the variants that it can hold, which arms cover one by one."""
    return tuple(
        unit
        for member in members
        for unit in ([member.variant(name) for name in member.variants()] if isinstance(member, EnumType) else [member])
    )


def unit_labels(
    members: tuple[SemanticType, ...], *, qualified: bool
) -> dict[SemanticType, tuple[str, RecordSymbol, EnumType]]:
    """How messages write each variant, with its declaration and its enum."""
    labels: dict[SemanticType, tuple[str, RecordSymbol, EnumType]] = {}
    for member in members:
        if not isinstance(member, EnumType):
            continue
        for name, record in member.symbol.variants.items():
            written = f"{member.symbol.name}.{name}" if qualified else name
            labels[member.variant(name)] = (written, record, member)
    return labels


class EnumPatternAnalyzerMixin(AnalyzerBase):
    """Resolves the names of variants before other patterns see them as bindings, records, or classes."""

    def _analyze_pattern(self, pattern: ASTNode, subject_type: SemanticType) -> dict[str, SemanticType]:
        if self._pattern_equalities and subject_type is not self._pattern_subject:  # type: ignore[attr-defined]
            subject_type = self._substitute_type(subject_type, self._pattern_equalities)  # type: ignore[attr-defined]
        if pattern.type not in {ASTType.IDENTIFIER_PATTERN, ASTType.STRUCT_PATTERN}:
            return super()._analyze_pattern(pattern, subject_type)  # type: ignore[misc]
        members = subject_members(subject_type) or (subject_type,)
        enums = [member for member in members if isinstance(member, EnumType)]
        selected = self._pattern_variant(pattern, enums, subject_type)
        if selected is None:
            return super()._analyze_pattern(pattern, subject_type)  # type: ignore[misc]
        enum, name = selected
        variant = enum.symbol.variants[name]
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            pattern.type = ASTType.STRUCT_PATTERN
            pattern.metadata["without_fields"] = True  # The pattern can be analyzed twice.
        elif not has_fields(variant) and "without_fields" not in pattern.metadata:
            self._raise_error(
                f"Variant '{variant.name}' has no fields", pattern, code="E0308", help=f"Write `{pattern.value}` alone"
            )
        for field in pattern.children:
            if field.type == ASTType.REST_PATTERN and field.value != "_":
                self._raise_error(
                    "A variant pattern cannot name the rest of the fields", field, code="E0376", help="Name each field"
                )
        pattern.metadata["enum_variant"] = name
        if subject_type != enum:
            pattern.metadata["union_select"] = enum
        self._record_type(pattern, enum)
        record = self._variant_type(enum, name, pattern)  # type: ignore[attr-defined]
        return self._analyze_record_pattern(pattern, record, variant)  # type: ignore[attr-defined]

    def _spelling_help(self, patterns: list[ASTNode]) -> str | None:
        """Explain the first name in ``patterns`` that binds a value of an enum and looks like a variant."""
        pending = patterns[::-1]
        while pending:
            pattern = pending.pop()
            pending.extend(reversed(pattern.children))
            if pattern.type != ASTType.IDENTIFIER_PATTERN or pattern.metadata.get("shorthand"):
                continue
            kind = self._node_type(pattern)
            variants = {
                name.lower(): name
                for member in subject_members(kind) or (kind,)
                if isinstance(member, EnumType)
                for name in member.symbol.variants
            }
            if close := get_close_matches(str(pattern.value).lower(), variants, 1):
                return (
                    f"`{pattern.value}` is not a variant, so it names every value: did you mean `{variants[close[0]]}`?"
                )
        return None

    def _require_field_pattern(self, pattern: ASTNode, name: str) -> None:
        """Reject `shapes.Point` alone: without braces, only a variant is a pattern."""
        if "without_fields" in pattern.metadata:
            self._raise_error(
                f"'{pattern.value}' is a type, not a variant",
                pattern,
                code="E0376",
                help=f"Match its fields with `{pattern.value} {{ ... }}`, or the type with `{name.lower()}: {pattern.value}`",
            )

    def _pattern_variant(
        self, pattern: ASTNode, enums: list[EnumType], subject_type: SemanticType
    ) -> tuple[EnumType, str] | None:
        """Return the enum and the variant that a pattern names, or None when it is another kind of pattern."""
        written = str(pattern.value)
        owner, _, name = written.rpartition(".")
        if owner:
            symbol = self.current_scope.lookup(written)
            if isinstance(symbol, ClassSymbol) or isinstance(symbol, RecordSymbol) and symbol.enum is None:
                self._require_field_pattern(pattern, name)
                return None
            if not isinstance(symbol, RecordSymbol) or symbol.enum is None:
                if isinstance(enum := self.current_scope.lookup(owner), EnumSymbol):
                    self._reject_unknown_variant(enum, name, pattern)  # type: ignore[attr-defined]
                kind = "type" if isinstance(self.current_scope.lookup(owner), ModuleSymbol) else "variant"
                self._raise_error(f"Unknown {kind} '{written}'", pattern, code="E0361")
            named = symbol.enum  # type: ignore[union-attr]
            candidates = [enum for enum in enums if enum.symbol is named]
            if not candidates:
                self._raise_error(
                    f"'{written}' is a variant of {named.name}, and the subject is {subject_type}",  # type: ignore[union-attr]
                    pattern,
                    TypeMismatchError,
                    code="E0300",
                )
        else:
            candidates = [enum for enum in enums if name in enum.symbol.variants]
            if not candidates:
                if enums == [subject_type] and pattern.type == ASTType.STRUCT_PATTERN:
                    self._reject_unknown_variant(enums[0].symbol, name, pattern)  # type: ignore[attr-defined]
                return None
            if pattern.type == ASTType.STRUCT_PATTERN and "without_fields" not in pattern.metadata:
                self._reject_shared_name(pattern, candidates[0], subject_type)
            elif pattern.metadata.get("shorthand"):
                self._raise_error(
                    f"'{name}' names the field and a variant of {candidates[0]}",
                    pattern,
                    TypeMismatchError,
                    code="E0324",
                    help=f"Write `{name}: other` to bind the field, "
                    f"or `{name}: {candidates[0].symbol.name}.{name}` to match the variant",
                )
        if len(candidates) > 1:
            self._raise_error(
                f"{written} could match more than one member of {subject_type}",
                pattern,
                TypeMismatchError,
                code="E0324",
                note=f"candidates are {', '.join(map(str, candidates))}",
                help=f"Annotate the pattern with the member, such as `...: {candidates[0]}`"
                if owner
                else f"Write `{candidates[0].symbol.name}.{name}`",
            )
        return candidates[0], name

    def _reject_shared_name(self, pattern: ASTNode, enum: EnumType, subject_type: SemanticType) -> None:
        """Reject `Rect { w }` when a union has both a variant `Rect` and a record or class `Rect`."""
        name = str(pattern.value)
        symbol = self.current_scope.lookup(name)
        if not isinstance(symbol, (RecordSymbol, ClassSymbol)):
            return
        member = next(
            (
                member
                for member in subject_members(subject_type) or ()
                if symbol.type == (member.base if isinstance(member, GenericType) else member)
            ),
            None,
        )
        if member is None:
            return
        fields = ", ".join(
            "..._" if field.type == ASTType.REST_PATTERN else str(field.value) for field in pattern.children
        )
        written = f"{name} {{ {fields} }}" if fields else f"{name} {{}}"
        variant = enum.symbol.variants[name]
        self._raise_error(
            f"{name} could match more than one member of {subject_type}",
            pattern,
            TypeMismatchError,
            code="E0324",
            note=f"candidates are the variant {variant.name} and {member}",
            help=f"Write `{enum.symbol.name}.{written}` for the variant, or `{written}: {member}`"
            if has_fields(variant)
            else f"Write `{written}: {member}`",
        )


__all__ = ["EnumPatternAnalyzerMixin", "coverage_units", "unit_labels"]
