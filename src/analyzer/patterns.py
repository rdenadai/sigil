"""Semantic visitors for match patterns and arm-local narrowing."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import ClassSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    ClassType,
    CollectionType,
    GenericType,
    INT8,
    INT32,
    INT64,
    OptionType,
    ResultType,
    RecordType,
    SemanticType,
    TupleType,
    UnknownType,
    common_type,
)
from src.analyzer.schema import TypeMismatchError
from src.parser.schema import ASTNode, ASTType


class PatternAnalyzerMixin(AnalyzerBase):
    """Match statement/expression visitors mixed into the analyzer facade."""

    def _predeclare_match_constants(self, node):
        wildcard = ASTNode(type=ASTType.WILDCARD_PATTERN)
        self._predeclare_destructuring_constants(wildcard, node.value)
        before = self._top_level_compile_time_values.copy()
        before_unknown = self._predeclare_unknown_names.copy()
        fallthrough = before.copy()
        fallthrough_unknown = before_unknown.copy()
        outcomes = []
        unknown = before_unknown.copy()
        for arm in node.children:
            self._top_level_compile_time_values.clear()
            self._top_level_compile_time_values.update(fallthrough)
            self._predeclare_unknown_names = fallthrough_unknown.copy()
            if len(arm.children) == 3:
                self._predeclare_destructuring_constants(wildcard, arm.children[1])
                guarded = self._top_level_compile_time_values.copy()
                pattern = arm.children[0]
                irrefutable = (
                    pattern.type == ASTType.TUPLE_PATTERN
                    and node.value.type == ASTType.TUPLE_LITERAL
                    and all(
                        child.type in {ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN, ASTType.REST_PATTERN}
                        for child in pattern.children
                    )
                    and (
                        len(pattern.children) == len(node.value.children)
                        if not pattern.children or pattern.children[-1].type != ASTType.REST_PATTERN
                        else len(pattern.children) - 1 <= len(node.value.children)
                    )
                )
                if irrefutable:
                    fallthrough = guarded
                    fallthrough_unknown = self._predeclare_unknown_names.copy()
                else:
                    changed = {
                        name
                        for name in fallthrough.keys() | guarded.keys()
                        if fallthrough.get(name) != guarded.get(name)
                    }
                    fallthrough = {name: number for name, number in fallthrough.items() if guarded.get(name) == number}
                    fallthrough_unknown.update(self._predeclare_unknown_names | changed)
                self._predeclare_destructuring_constants(wildcard, arm.children[2])
            else:
                self._predeclare_destructuring_constants(wildcard, arm.children[1])
            outcomes.append(self._top_level_compile_time_values.copy())
            unknown.update(self._predeclare_unknown_names)
        merged = {name: number for name, number in outcomes[0].items() if all(o.get(name) == number for o in outcomes)}
        unknown.update(before.keys() - merged.keys())
        unknown.difference_update(merged)
        self._top_level_compile_time_values.clear()
        self._top_level_compile_time_values.update(merged)
        self._predeclare_unknown_names = unknown

    def _visit_MatchExpression(self, node: ASTNode) -> ASTNode:
        return self._analyze_match(node, expression=True)

    def _visit_MatchStatement(self, node: ASTNode) -> ASTNode:
        self._analyze_match(node, expression=False)
        return node

    def _analyze_match(self, node: ASTNode, *, expression: bool) -> ASTNode:
        subject = self._safe_visit(node.value)
        subject_type = self._node_type(subject)
        result_types: list[SemanticType] = []
        previous_irrefutable = False
        written = self._written_constant_symbols(node.children)  # type: ignore[attr-defined]
        before = [symbol.compile_time_integer for symbol in written]
        fallthrough = before.copy()
        outcomes = []
        for arm in node.children:
            for symbol, value in zip(written, fallthrough, strict=True):
                symbol.compile_time_integer = value
            previous_scope = self.current_scope
            self._enter_scope()
            pattern = arm.children[0]
            if previous_irrefutable:
                self._raise_error("Match arm is unreachable after an irrefutable pattern", pattern)
            bindings = self._analyze_pattern(pattern, subject_type)
            for name, binding_type in bindings.items():
                self.current_scope.define(
                    name,
                    VariableSymbol(name, binding_type, is_mutable=False, is_initialized=True),
                )
            offset = 1
            if len(arm.children) == 3:
                guard = self._safe_visit(arm.children[1])
                if not isinstance(self._node_type(guard), UnknownType) and self._node_type(guard) != BOOL:
                    self._raise_error("Match guard requires bool", arm.children[1], TypeMismatchError, code="E0300")
                guarded = [symbol.compile_time_integer for symbol in written]
                if self._is_irrefutable_pattern(pattern):
                    fallthrough = guarded
                else:
                    fallthrough = [
                        original if original == changed else None
                        for original, changed in zip(fallthrough, guarded, strict=True)
                    ]
                offset = 2
            result = self._safe_visit(arm.children[offset])
            result_types.append(self._node_type(result))
            outcomes.append([symbol.compile_time_integer for symbol in written])
            self._leave_scope(previous_scope)
            previous_irrefutable = len(arm.children) == 2 and self._is_irrefutable_pattern(pattern)
        for index, symbol in enumerate(written):
            values = [outcome[index] for outcome in outcomes]
            symbol.compile_time_integer = values[0] if values and all(value == values[0] for value in values) else None
        if (
            node.children
            and node.children[-1].children[0].type != ASTType.WILDCARD_PATTERN
            and not previous_irrefutable
        ):
            self._raise_error("Final tuple pattern must be irrefutable", node.children[-1].children[0])
        if expression and result_types:
            result_type = result_types[0]
            for candidate in result_types[1:]:
                result_type = common_type(result_type, candidate)
            self._record_type(node, result_type)
        else:
            self._record_type(node, subject_type)
        return node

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
            for alternative in pattern.children:
                alternatives.append(self._analyze_pattern(alternative, subject_type))
            first = alternatives[0]
            if any(candidate != first for candidate in alternatives[1:]):
                self._raise_error("OR pattern alternatives must define the same bindings", pattern)
            return first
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
            if isinstance(subject_type, TupleType) and subject_type.variadic:
                if not rest or prefix != 1:
                    self._raise_error("Variadic tuple match requires one head and a rest", pattern, TypeMismatchError)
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
            left_type = self._node_type(self._safe_visit(left))
            right_type = self._node_type(self._safe_visit(right))
            if left_type != subject_type or right_type != subject_type:
                self._raise_error(
                    "Match range endpoints must match the integer subject type",
                    pattern,
                    TypeMismatchError,
                    code="E0300",
                )
            left_value = self._pattern_integer_value(left)
            right_value = self._pattern_integer_value(right)
            if left_value is None or right_value is None:
                self._raise_error("Match range endpoints must be integer constants", pattern, TypeMismatchError)
                return {}
            if left_value > right_value:
                self._raise_error("Match range start must not exceed its end", pattern, TypeMismatchError)
            return {}
        if pattern.type == ASTType.STRUCT_PATTERN:
            base = subject_type.base if isinstance(subject_type, GenericType) else subject_type
            record = self.current_scope.lookup(str(pattern.value))
            if isinstance(record, RecordSymbol) and isinstance(base, RecordType) and record.type == base:
                pattern.metadata["irrefutable_nominal"] = True
                pattern.metadata["irrefutable_record"] = True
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
                        self._raise_error(f"Record field '{name}' appears more than once", field)
                    seen.add(name)
                    attribute = record.fields.get(name)
                    if attribute is None:
                        self._raise_error(f"Unknown record field '{name}'", field)
                    field_type = self._substitute_type(attribute.type, substitutions)  # type: ignore[attr-defined]
                    self._merge_pattern_bindings(
                        record_bindings, self._analyze_pattern(field.children[0], field_type), field
                    )
                rest_type = self._record_rest_type(pattern, subject_type, record)  # type: ignore[attr-defined]
                if rest_type is not None:
                    rest = pattern.children[-1]
                    self._add_pattern_binding(record_bindings, str(rest.value), rest_type, rest)
                return record_bindings
            if not isinstance(subject_type, ClassType):
                self._raise_error("Struct pattern requires a class subject", pattern, TypeMismatchError, code="E0300")
            class_symbol = self.current_scope.lookup(subject_type.name) or self._lookup_symbol_by_codegen_name(
                subject_type.name
            )
            if not isinstance(class_symbol, ClassSymbol):
                self._raise_error(f"Unknown class '{subject_type.name}'", pattern)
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
                    self._raise_error("Record rest requires a record subject", field)
                field_name = str(field.value)
                if field_name in fields:
                    self._raise_error(f"Struct field '{field_name}' appears more than once", field)
                fields.add(field_name)
                attribute = self._find_attribute(class_symbol, field_name)
                if attribute is None:
                    self._raise_error(f"Unknown member '{field.value}' on '{class_symbol.name}'", field)
                    return {}
                self._validate_class_member_visibility(class_symbol, field_name, attribute, field, "attribute")  # type: ignore[attr-defined]
                self._merge_pattern_bindings(
                    struct_bindings,
                    self._analyze_pattern(field.children[0], attribute.type),
                    field,
                )
            return struct_bindings
        literal = self._safe_visit(pattern)
        literal_type = self._node_type(literal)
        if literal_type != subject_type and subject_type not in {UnknownType()}:
            self._raise_error("Match pattern type does not match subject", pattern, TypeMismatchError, code="E0300")
        return {}

    def _add_pattern_binding(
        self,
        bindings: dict[str, SemanticType],
        name: str,
        binding_type: SemanticType,
        node: ASTNode,
    ) -> None:
        if name in bindings:
            self._raise_error(f"Pattern name '{name}' is bound more than once", node)
        bindings[name] = binding_type

    def _merge_pattern_bindings(
        self,
        target: dict[str, SemanticType],
        source: dict[str, SemanticType],
        node: ASTNode,
    ) -> None:
        for name, binding_type in source.items():
            self._add_pattern_binding(target, name, binding_type, node)

    def _pattern_integer_value(self, pattern: ASTNode) -> int | None:
        if pattern.type != ASTType.INTEGER_LITERAL:
            return None
        try:
            return int(str(pattern.value).replace("_", ""), 0)
        except ValueError:
            return None

    def _is_irrefutable_pattern(self, pattern: ASTNode, *, nested_record: bool = False) -> bool:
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
            base = class_symbol.base_symbols.get(base_name) or self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol):
                attribute = self._find_attribute(base, name)
                if attribute is not None:
                    return attribute
        return None


__all__ = ["PatternAnalyzerMixin"]
