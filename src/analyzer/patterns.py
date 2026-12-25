"""Semantic visitors for match patterns and arm-local narrowing."""

from __future__ import annotations

from src.analyzer.renamed_names import old_code_help
from src.analyzer.base import AnalyzerBase
from src.analyzer.comptime import merged_integer
from src.analyzer.symbols import ClassSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    ClassType,
    CollectionType,
    GenericType,
    INT8,
    INT32,
    INT64,
    NONE,
    OptionType,
    ResultType,
    RecordType,
    SemanticType,
    TupleType,
    UnknownType,
)
from src.analyzer.schema import TypeMismatchError
from src.analyzer.unary_ternary import signed_integer_literal
from src.analyzer.unions.coverage import missing_parts
from src.analyzer.unions.protocol_tests import hides_type
from src.parser.matching import has_bare_wildcard
from src.parser.schema import ASTNode, ASTType


def _why_open(missing: dict | None, subject: SemanticType) -> str | None:
    """Say why only a `_` can end a match, or None when its arms cover every value."""
    if missing is None:
        return "The arms combine too many patterns to check that they cover every value"
    if not missing:
        return None
    if hides_type(subject):
        return f"A value of protocol {subject} can hold other types"
    return f"Literals, ranges and lists of a fixed length do not cover every {subject}"


class PatternAnalyzerMixin(AnalyzerBase):
    """Match statement/expression visitors mixed into the analyzer facade."""

    def _visit_MatchExpression(self, node: ASTNode) -> ASTNode:
        return self._analyze_match(node, expression=True)

    def _visit_MatchStatement(self, node: ASTNode) -> ASTNode:
        self._analyze_match(node, expression=False)
        return node

    def _analyze_match(self, node: ASTNode, *, expression: bool) -> ASTNode:
        subject = self._visit_match_subject(node)  # type: ignore[attr-defined]
        subject_type = self._node_type(subject)
        result_types: list[SemanticType] = []
        previous_irrefutable = False
        written = self._written_constant_symbols(node.children)  # type: ignore[attr-defined]
        before = [symbol.compile_time_integer for symbol in written]
        fallthrough = before.copy()
        outcomes = []
        coverage = self._start_member_coverage(subject_type)  # type: ignore[attr-defined]
        start = len(self._ended_regions())  # type: ignore[attr-defined]
        ended: set[tuple[str, int]] = set()
        for index, arm in enumerate(node.children):
            for symbol, value in zip(written, fallthrough, strict=True):
                self._set_compile_time_integer(symbol, value)
            previous_scope = self.current_scope
            self._enter_scope()
            pattern = arm.children[0]
            if previous_irrefutable and coverage is None:
                self._raise_error(
                    "Match arm is unreachable after an irrefutable pattern",
                    pattern,
                    code="E0321",
                    help=self._spelling_help([earlier.children[0] for earlier in node.children[:index]]),  # type: ignore[attr-defined]
                )
            bindings = self._analyze_arm_pattern(arm, subject_type)  # type: ignore[attr-defined]
            self._reject_names_of_none(self._destructuring_sources(pattern, subject))  # type: ignore[attr-defined]
            if coverage is not None:
                self._cover_match_arm(coverage, arm)  # type: ignore[attr-defined]
            with self._under_equalities(arm):  # type: ignore[attr-defined]
                for name, binding_type in bindings.items():
                    self.current_scope.define(
                        name,
                        VariableSymbol(name, binding_type, is_mutable=False, is_initialized=True),
                    )
                if len(arm.children) == 3:
                    guard = self._visit_expecting(arm.children[1], None)
                    if not isinstance(self._node_type(guard), UnknownType) and not (
                        self._node_type(guard) == BOOL or self._junction_contains_only_bools(self._node_type(guard))  # type: ignore[attr-defined]
                    ):
                        self._raise_error("Match guard requires bool", arm.children[1], TypeMismatchError, code="E0300")
                    guarded = [symbol.compile_time_integer for symbol in written]
                    if self._is_irrefutable_pattern(pattern):
                        fallthrough = guarded
                    else:
                        fallthrough = [
                            merged_integer(original, changed)
                            for original, changed in zip(fallthrough, guarded, strict=True)
                        ]
                    # What a guard assigns holds in the arms after it too.
                    arm.metadata["narrow_after"] = [(name, None) for name, _ in sorted(self._ended_since(start))]  # type: ignore[attr-defined]
                    start = len(self._ended_regions())  # type: ignore[attr-defined]
                # The value of the arm runs only when its guard is true.
                facts = self._narrowing_facts(arm.children[1])[0] if len(arm.children) == 3 else {}  # type: ignore[attr-defined]
                result = self._visit_narrowed(  # type: ignore[attr-defined]
                    arm.children[-1],
                    facts,
                    lambda: self._visit_arm_value(node, arm),  # type: ignore[attr-defined]
                )
                result_types.append(self._node_type(result))
            outcomes.append([symbol.compile_time_integer for symbol in written])
            self._leave_scope(previous_scope)
            left = self._leave_path(start)  # type: ignore[attr-defined]
            if self._falls_through(arm.children[-1:]):  # type: ignore[attr-defined]
                ended |= left
            previous_irrefutable = len(arm.children) == 2 and self._is_irrefutable_pattern(pattern)
        self._join_paths(ended)  # type: ignore[attr-defined]
        self._mark_direct_elements(subject, [arm.children[0] for arm in node.children])  # type: ignore[attr-defined]
        for index, symbol in enumerate(written):
            values = [outcome[index] for outcome in outcomes]
            self._set_compile_time_integer(symbol, merged_integer(*values))
        if coverage is not None:
            self._finish_member_coverage(coverage, node, subject_type)  # type: ignore[attr-defined]
        elif not isinstance(subject_type, UnknownType) and "method_value" not in node.metadata:
            missing = missing_parts(node.children, subject_type)
            result_arms = {
                arm.children[0].value
                for arm in node.children
                if len(arm.children) == 2
                and arm.children[0].type == ASTType.RESULT_PATTERN
                and self._is_irrefutable_pattern(arm.children[0].children[0])
            }
            whole = missing == {} and node.children[-1].children[0].type != ASTType.IDENTIFIER_PATTERN
            if not whole and (not isinstance(subject_type, ResultType) or result_arms != {"Ok", "Err"}):
                self._reject_missing_cases(missing or {}, node, subject_type)  # type: ignore[attr-defined]
                self._check_final_catch_all(node, previous_irrefutable, _why_open(missing, subject_type))
        if expression and any(arm.metadata.get("equalities") for arm in node.children):
            self._type_unjoined_arms(node, result_types)  # type: ignore[attr-defined]
        elif expression and result_types:
            arms = [arm.children[-1] for arm in node.children]
            self._reject_class_equality(node, result_types)  # type: ignore[attr-defined]
            result_type = self._join_arms(arms, result_types)  # type: ignore[attr-defined]
            if self._expected_expression_type is None:
                self._reject_none_union_member(result_type, node)
            if self._expected_expression_type is None and all(arm.type == ASTType.NONE_LITERAL for arm in arms):
                self._raise_error("Every arm of the match is None", node, TypeMismatchError, code="E0373")
            self._record_type(node, result_type)
            for arm in arms:
                self._convert_storage(arm, result_type)
        else:
            self._record_type(node, subject_type)
            node.metadata["direct_elements"] = subject.metadata.get("direct_elements", 0)
        if expression:
            self._reject_escaping_part(node, "the match", self._node_type(node))  # type: ignore[attr-defined]
        return node

    def _check_final_catch_all(self, node: ASTNode, previous_irrefutable: bool, note: str | None) -> None:
        """Require a final catch-all arm: one with a bare ``_``, an irrefutable tuple, or a rest-only list."""
        if not node.children:
            return
        final_arm = node.children[-1]
        final = final_arm.children[0]
        wildcard = has_bare_wildcard(final)
        while final.type == ASTType.BINDING_PATTERN:
            final = final.children[0]
        list_rest = (
            final.type == ASTType.LIST_PATTERN
            and len(final.children) == 1
            and final.children[0].type == ASTType.REST_PATTERN
        )
        if not wildcard and final.type != ASTType.TUPLE_PATTERN and not list_rest:
            self._raise_error("Match block must end with a bare '_' wildcard arm", node, code="E0376", note=note)
        elif len(final_arm.children) == 3:
            self._raise_error(
                "Match wildcard '_' must be unguarded to act as the catch-all arm", node, code="E0376", note=note
            )
        elif not wildcard and not previous_irrefutable:
            self._raise_error("Final tuple pattern must be irrefutable", final_arm.children[0], code="E0376", note=note)

    def _analyze_pattern(self, pattern: ASTNode, subject_type: SemanticType) -> dict[str, SemanticType]:
        if pattern.type == ASTType.RESULT_PATTERN:
            if not isinstance(subject_type, ResultType):
                self._raise_error("Result pattern requires a Result value", pattern, TypeMismatchError, code="E0300")
                return {}
            payload_type = subject_type.success if pattern.value == "Ok" else subject_type.error
            self._record_type(pattern, subject_type)
            return self._analyze_pattern(pattern.children[0], payload_type)
        if pattern.type == ASTType.WILDCARD_PATTERN:
            return {}
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            self._record_type(pattern, subject_type)
            return {str(pattern.value): subject_type}
        if pattern.type == ASTType.BINDING_PATTERN:
            bindings = self._analyze_pattern(pattern.children[0], subject_type)
            self._add_pattern_binding(bindings, str(pattern.value), subject_type, pattern)
            self._record_type(pattern, subject_type)
            return bindings
        if pattern.type == ASTType.OR_PATTERN:
            alternatives: list[dict[str, SemanticType]] = []
            with self._equalities_of_alternatives() as separate:  # type: ignore[attr-defined]
                for alternative in pattern.children:
                    with separate(alternative):
                        alternatives.append(self._analyze_pattern(alternative, subject_type))
            first = alternatives[0]
            if any(candidate != first for candidate in alternatives[1:]):
                self._raise_error(
                    "OR pattern alternatives must define the same bindings",
                    pattern,
                    code="E0376",
                    help=self._spelling_help(pattern.children),  # type: ignore[attr-defined]
                )
            return first
        # The rest of a refined tuple or record did not pass the check, and a literal has the base type.
        subject_type = subject_type.wide or subject_type
        if pattern.type == ASTType.LIST_PATTERN:
            if not isinstance(subject_type, CollectionType) or not subject_type.name.startswith("list["):
                self._raise_error("List pattern requires a list subject", pattern, TypeMismatchError, code="E0300")
                return {}
            self._record_type(pattern, subject_type)
            list_bindings: dict[str, SemanticType] = {}
            for child in pattern.children:
                if child.type == ASTType.REST_PATTERN:
                    self._record_type(child, subject_type)
                    if child.value != "_":
                        self._add_pattern_binding(list_bindings, str(child.value), subject_type, child)
                else:
                    self._merge_pattern_bindings(
                        list_bindings, self._analyze_pattern(child, subject_type.element), child
                    )
            return list_bindings
        if pattern.type == ASTType.TUPLE_PATTERN:
            rest = bool(pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN)
            prefix = len(pattern.children) - int(rest)
            if isinstance(subject_type, TupleType) and subject_type.variadic and rest and prefix == 0:
                whole = pattern.children[0]
                self._record_type(whole, subject_type)
                return {} if whole.value == "_" else {str(whole.value): subject_type}
            if isinstance(subject_type, TupleType) and subject_type.variadic:
                if not rest or prefix != 1:
                    self._raise_error(
                        "Variadic tuple match requires one head and a rest", pattern, TypeMismatchError, code="E0376"
                    )
                    return {}
                bindings = self._analyze_pattern(pattern.children[0], subject_type.elements[0])
                tail = pattern.children[-1]
                optional_tail_type = OptionType(subject_type)
                self._record_type(tail, optional_tail_type)
                if tail.value != "_":
                    self._add_pattern_binding(bindings, str(tail.value), optional_tail_type, tail)
                return bindings
            if not isinstance(subject_type, TupleType) or (
                len(subject_type.elements) < prefix if rest else len(subject_type.elements) != prefix
            ):
                self._raise_error(
                    "Tuple pattern does not match subject tuple", pattern, TypeMismatchError, code="E0300"
                )
                return {}
            tuple_bindings: dict[str, SemanticType] = {}
            for child, child_type in zip(pattern.children[:prefix], subject_type.elements[:prefix], strict=True):
                self._merge_pattern_bindings(tuple_bindings, self._analyze_pattern(child, child_type), child)
            if rest:
                child = pattern.children[-1]
                tail_type = TupleType(subject_type.elements[prefix:])
                self._record_type(child, tail_type)
                if child.value != "_":
                    self._add_pattern_binding(tuple_bindings, str(child.value), tail_type, child)
            return tuple_bindings
        if pattern.type == ASTType.RANGE_PATTERN:
            if subject_type not in {INT8, INT32, INT64}:
                self._raise_error("Range pattern requires an integer subject", pattern, TypeMismatchError, code="E0300")
            left, right = pattern.children
            left_type = self._pattern_literal_type(left, subject_type)
            right_type = self._pattern_literal_type(right, subject_type)
            if left_type != subject_type or right_type != subject_type:
                self._raise_error(
                    "Match range endpoints must match the integer subject type",
                    pattern,
                    TypeMismatchError,
                    code="E0300",
                )
            left_value = signed_integer_literal(left)
            right_value = signed_integer_literal(right)
            if left_value is None or right_value is None:
                self._raise_error(
                    "Match range endpoints must be integer constants", pattern, TypeMismatchError, code="E0376"
                )
                return {}
            if left_value > right_value:
                self._raise_error("Match range start must not exceed its end", pattern, TypeMismatchError, code="E0376")
            return {}
        if pattern.type == ASTType.STRUCT_PATTERN:
            base = subject_type.base if isinstance(subject_type, GenericType) else subject_type
            record = self.current_scope.lookup(str(pattern.value))
            if isinstance(record, RecordSymbol) and isinstance(base, RecordType) and record.type == base:
                return self._analyze_record_pattern(pattern, subject_type, record)
            if not isinstance(subject_type, ClassType):
                self._raise_error("Struct pattern requires a class subject", pattern, TypeMismatchError, code="E0300")
            class_symbol = self._type_symbol(subject_type)
            if not isinstance(class_symbol, ClassSymbol):
                self._raise_error(f"Unknown class '{subject_type.name}'", pattern, code="E0361")
                return {}
            if self.current_scope.lookup(str(pattern.value)) is not class_symbol:
                self._raise_error(
                    "Struct pattern type does not match subject", pattern, TypeMismatchError, code="E0300"
                )
            pattern.metadata["irrefutable_nominal"] = True
            struct_bindings: dict[str, SemanticType] = {}
            fields: set[str] = set()
            for field in pattern.children:
                if field.type == ASTType.REST_PATTERN:
                    self._raise_error("Record rest requires a record subject", field, code="E0376")
                field_name = str(field.value)
                if field_name in fields:
                    self._raise_error(f"Struct field '{field_name}' appears more than once", field, code="E0360")
                fields.add(field_name)
                attribute = self._find_attribute(class_symbol, field_name)
                if attribute is None:
                    self._raise_error(f"Unknown member '{field.value}' on '{class_symbol.name}'", field, code="E0362")
                    return {}
                self._validate_class_member_visibility(class_symbol, field_name, attribute, field, "attribute")  # type: ignore[attr-defined]
                field_type = self._member_type(class_symbol, subject_type, field_name)  # type: ignore[attr-defined]
                field.metadata["field_type"] = field_type
                self._merge_pattern_bindings(
                    struct_bindings, self._analyze_pattern(field.children[0], field_type), field
                )
            return struct_bindings
        literal_type = self._pattern_literal_type(pattern, subject_type)
        if literal_type != subject_type and subject_type not in {UnknownType()}:
            self._raise_error("Match pattern type does not match subject", pattern, TypeMismatchError, code="E0300")
        pattern.metadata["only_value"] = subject_type == NONE
        return {}

    def _analyze_record_pattern(
        self, pattern: ASTNode, subject_type: SemanticType, record: RecordSymbol
    ) -> dict[str, SemanticType]:
        pattern.metadata["irrefutable_nominal"] = True
        pattern.metadata["irrefutable_record"] = True
        pattern.metadata["type_parameters"] = record.type_parameters
        substitutions = (
            dict(zip(record.type_parameters, subject_type.arguments, strict=True))
            if isinstance(subject_type, GenericType)
            else {}
        )
        record_bindings: dict[str, SemanticType] = {}
        seen = set()
        for field in pattern.children:
            if field.type == ASTType.REST_PATTERN:
                continue
            name = str(field.value)
            if name in seen:
                self._raise_error(f"{record.noun} field '{name}' appears more than once", field, code="E0360")
            seen.add(name)
            attribute = self._record_field(record, name)  # type: ignore[attr-defined]
            if attribute is None:
                self._raise_error(
                    f"Unknown {record.noun.lower()} field '{name}'",
                    field,
                    code="E0308",
                    note=f"{record.noun} '{record.name}' does not declare a field named '{name}'",
                    help=old_code_help(record, field) or f"Use one of the {record.noun.lower()}'s declared fields",
                )
            field_type = self._substitute_type(attribute.type, substitutions)  # type: ignore[attr-defined]
            field.metadata["field_type"] = attribute.type  # The coverage has its own substitutions.
            self._merge_pattern_bindings(record_bindings, self._analyze_pattern(field.children[0], field_type), field)
        rest_type = self._record_rest_type(pattern, subject_type, record)  # type: ignore[attr-defined]
        if rest_type is not None:
            rest = pattern.children[-1]
            self._add_pattern_binding(record_bindings, str(rest.value), rest_type, rest)
        return record_bindings

    def _pattern_literal_type(self, pattern: ASTNode, subject_type: SemanticType) -> SemanticType:
        """Visit a literal pattern; a numeric literal takes the subject's type as it would as an operand."""
        self._safe_visit(pattern)
        self._adopt_operand_type(pattern, subject_type)  # type: ignore[attr-defined]
        return self._node_type(pattern)

    def _add_pattern_binding(
        self,
        bindings: dict[str, SemanticType],
        name: str,
        binding_type: SemanticType,
        node: ASTNode,
    ) -> None:
        if name in bindings:
            self._raise_error(f"Pattern name '{name}' is bound more than once", node, code="E0360")
        bindings[name] = binding_type

    def _merge_pattern_bindings(
        self,
        target: dict[str, SemanticType],
        source: dict[str, SemanticType],
        node: ASTNode,
    ) -> None:
        for name, binding_type in source.items():
            self._add_pattern_binding(target, name, binding_type, node)

    def _is_irrefutable_pattern(self, pattern: ASTNode, *, nested_record: bool = False, selected: bool = False) -> bool:
        """Tell whether a pattern matches each value; `selected`: each value of the member that it selects."""
        if "union_select" in pattern.metadata and not selected:
            return False
        if pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
            return True
        if pattern.type == ASTType.BINDING_PATTERN:
            return self._is_irrefutable_pattern(pattern.children[0], nested_record=nested_record)
        if pattern.type == ASTType.TUPLE_PATTERN:
            allow_nominal = nested_record or any(child.type == ASTType.REST_PATTERN for child in pattern.children)

            def record_pattern(child):
                while child.type == ASTType.BINDING_PATTERN:
                    child = child.children[0]
                return bool(child.metadata.get("irrefutable_record"))

            return all(
                self._is_irrefutable_pattern(child, nested_record=allow_nominal or record_pattern(child))
                for child in pattern.children
            )
        if "enum_variant" in pattern.metadata:
            return False
        if nested_record and pattern.type == ASTType.STRUCT_PATTERN and pattern.metadata.get("irrefutable_nominal"):
            return all(
                field.type == ASTType.REST_PATTERN
                or self._is_irrefutable_pattern(field.children[0], nested_record=True)
                for field in pattern.children
            )
        if pattern.type == ASTType.LIST_PATTERN:
            return len(pattern.children) == 1 and pattern.children[0].type == ASTType.REST_PATTERN
        if pattern.type == ASTType.OR_PATTERN:
            checks = (self._is_irrefutable_pattern(child, nested_record=nested_record) for child in pattern.children)
            return any(checks) if nested_record else all(checks)
        return False

    def _find_attribute(self, class_symbol: ClassSymbol, name: str):
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return attribute
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.owner(base_name)
            if isinstance(base, ClassSymbol):
                attribute = self._find_attribute(base, name)
                if attribute is not None:
                    return attribute
        return None


__all__ = ["PatternAnalyzerMixin"]
