"""Junction types, literals, contextual typing and assignability."""

from __future__ import annotations

from typing import Any

from src.analyzer.expressions.comparisons import membership_targets
from src.analyzer.expressions.literal_operands import literal_chain
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol
from src.analyzer.type_parts import holds_refinement
from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    ClassType,
    CollectionType,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    FunctionType,
    GenericType,
    INT8,
    INT32,
    INT64,
    IteratorType,
    NONE,
    JunctionType,
    MapType,
    OptionType,
    ProtocolType,
    ResultType,
    RecordType,
    SemanticType,
    TO_BASE,
    TupleType,
    UnionType,
    UnknownType,
    can_assign,
    substitute_type,
    takes_junction,
)
from src.parser.schema import ASTNode, ASTType


# The number types that cannot hold every `int32`, or every `int64`, and still take a literal that fits.
_LITERAL_PLACES = {INT8, INT32, FLOAT32}
_LITERAL_TYPES = _LITERAL_PLACES | {INT64, FLOAT64}


class JunctionLiteralAnalyzerMixin:
    def _type_from_ast(self: Any, node: ASTNode) -> SemanticType:
        if node.type == ASTType.JUNCTION_TYPE:
            members = tuple(self._type_from_ast(child) for child in node.children)
            return JunctionType(self._junction_mode(node.value), members)
        return super()._type_from_ast(node)  # type: ignore[misc]

    def _visit_JunctionLiteral(self: Any, node: ASTNode) -> ASTNode:
        mode = self._junction_mode(node.value)
        contextual = getattr(self, "_junction_expression_contexts", {}).get(id(node))
        expected = contextual or self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        place = expected
        if isinstance(expected, JunctionType) and holds_refinement(expected):
            place, expected = (
                expected,
                substitute_type(expected, TO_BASE),
            )  # The place checks it, as for a list literal.
        expected_junction = expected if isinstance(expected, JunctionType) else None
        expected_has_type_parameters = (
            self._contains_type_parameter(expected_junction) if expected_junction is not None else False
        )
        if expected_junction is not None and expected_junction.mode != mode:
            self._raise_error(
                f"Cannot initialize {expected_junction.mode} junction with {mode} constructor",
                node,
                TypeMismatchError,
                code="E0373",
            )
        if not node.children:
            if expected_junction is None:
                self._raise_error(
                    f"Empty {mode} junction requires an expected type", node, TypeMismatchError, code="E0373"
                )
            node.metadata["junction_resolved_member_types"] = ()
            return self._record_type(node, expected_junction) and node

        member_types: list[SemanticType] = []
        resolved_member_types: list[SemanticType] = []
        for child in node.children:
            previous_expected = self._expected_expression_type
            if (
                expected_junction is not None
                and len(expected_junction.members) == 1
                and not expected_has_type_parameters
            ):
                self._expected_expression_type = expected_junction.members[0]
            elif (
                expected_junction is not None
                and not expected_has_type_parameters
                and child.type == ASTType.JUNCTION_LITERAL
            ):
                compatible = [
                    member
                    for member in expected_junction.members
                    if isinstance(member, JunctionType) and member.mode == self._junction_mode(child.value)
                ]
                if len(compatible) == 1:
                    self._expected_expression_type = compatible[0]
            try:
                visited = self._safe_visit(child)
            finally:
                self._expected_expression_type = previous_expected
            member_type = self._node_type(visited)
            self._require_known(member_type)
            if isinstance(member_type, UnknownType):
                self._raise_error(
                    f"Cannot infer junction member type: {member_type.reason}", child, TypeMismatchError, code="E0373"
                )
            if expected_junction is not None and isinstance(member_type, UnionType):
                for allowed in () if expected_has_type_parameters else expected_junction.members:
                    if not self._junction_contains_union(allowed) and self._junction_member_assignable(
                        allowed, member_type, child
                    ):
                        # The junction holds the value without its tag.
                        self._convert_storage(visited, allowed)
                        member_type = self._node_type(visited)
                        break
            if self._junction_contains_union(member_type):
                misfit = self._union_misfit
                self._raise_error(
                    f"{member_type} is not supported as a junction member",
                    child,
                    TypeMismatchError,
                    code="E0382",
                    note=f"{misfit[2]}, a member of {member_type}, does not convert to {misfit[0]}"
                    if expected_junction is not None and misfit is not None and misfit[1] == member_type
                    else None,
                )
            if expected_junction is not None and not expected_has_type_parameters:
                resolved_type = next(
                    (
                        allowed
                        for allowed in expected_junction.members
                        if self._junction_member_assignable(allowed, member_type, child)
                        and (
                            member_type == NONE
                            and isinstance(allowed, OptionType)
                            or isinstance(member_type, FunctionType)
                            and isinstance(allowed, FunctionType)
                            or self._can_lower_junction_retype(member_type, allowed)
                        )
                    ),
                    None,
                )
                if resolved_type is None and literal_chain(child) is not None:
                    # A place gives its type to a bare literal too, or reports one that does not fit.
                    places = (kind for kind in expected_junction.members if kind in _LITERAL_PLACES)
                    resolved_type = next((kind for kind in places if self._adapt_literals(child, kind)), None)
                if resolved_type is None:
                    self._raise_error(
                        f"Junction member type {member_type} is not allowed by {place}",
                        child,
                        TypeMismatchError,
                        code="E0382",
                    )
                self._adapt_literals(child, resolved_type)
                if child.type == ASTType.JUNCTION_LITERAL and isinstance(resolved_type, JunctionType):
                    self._expected_expression_type = resolved_type
                    try:
                        self._safe_visit(child)
                    finally:
                        self._expected_expression_type = previous_expected
                resolved_member_types.append(resolved_type)  # type: ignore[arg-type]
            else:
                member_types.append(member_type)
                resolved_member_types.append(member_type)

        result_type = (
            expected_junction
            if expected_junction is not None and not expected_has_type_parameters
            else JunctionType(mode, tuple(member_types))
        )
        node.metadata["junction_resolved_member_types"] = tuple(resolved_member_types)
        return self._record_type(node, result_type) and node

    def _adapt_literals(self: Any, node: ASTNode, other: SemanticType) -> bool:
        """Give the number literals in a value the type of the other operand, or of their place, as for one literal."""
        kinds: set[Any] = {other}
        while any(isinstance(kind, JunctionType) for kind in kinds):
            kinds = {part for kind in kinds for part in (kind.members if isinstance(kind, JunctionType) else (kind,))}
        if len(kinds) != 1:
            return False
        (other,) = kinds
        other = other.wide or other
        if node.type == ASTType.JUNCTION_LITERAL:
            if not any([self._adapt_literals(child, other) for child in node.children]):
                return False
            members = tuple(self._node_type(child) for child in node.children)
            node.metadata["junction_resolved_member_types"] = members
            self._record_type(node, JunctionType(self._node_type(node).mode, members))
            return True
        if other in _LITERAL_TYPES:
            return self._adopt_operand_type(node, other)
        if self._node_type(node) == FLOAT32 and (targets := membership_targets(FLOAT32, other)):
            other = targets[0][1]
        return self._widen_literals(node, other)

    def _fit_junction(self: Any, node: ASTNode, expected: SemanticType, actual: JunctionType) -> None:
        """Check the members of a junction whose place has a refinement: each one of a literal, as in a list.

        A call with a junction for an ordinary parameter runs for each member, so each member enters the parameter.
        """
        if node.type != ASTType.JUNCTION_LITERAL:
            for member in actual.members:
                if not isinstance(expected, JunctionType) and not can_assign(expected, member):
                    self._reject_unchecked(node, expected, member, expected.name)
            return
        places = expected.members if isinstance(expected, JunctionType) else (expected,)
        for child in node.children:
            kind = self._value_type(child)
            fitting = [place for place in places if can_assign(place, kind)]
            based = [place for place in places if can_assign(substitute_type(place, TO_BASE), self._node_type(child))]
            if not fitting and based:
                self._fit_refinement(child, based[0])
        members = tuple(self._value_type(child) for child in node.children)
        if isinstance(expected, JunctionType):
            if all(any(can_assign(place, member) for place in places) for member in members):
                self._record_type(node, expected)
        else:
            self._record_type(node, JunctionType(actual.mode, members))

    def _junction_contains_union(self: Any, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, UnionType):
            return True
        if isinstance(semantic_type, JunctionType):
            return any(self._junction_contains_union(member) for member in semantic_type.members)
        if isinstance(semantic_type, TupleType):
            return any(self._junction_contains_union(element) for element in semantic_type.elements)
        if isinstance(semantic_type, ResultType):
            return self._junction_contains_union(semantic_type.success) or self._junction_contains_union(
                semantic_type.error
            )
        if isinstance(semantic_type, MapType):
            return self._junction_contains_union(semantic_type.key) or self._junction_contains_union(
                semantic_type.value
            )
        if isinstance(semantic_type, OptionType):
            return self._junction_contains_union(semantic_type.inner)
        if isinstance(semantic_type, (IteratorType, ArrayType, CollectionType)):
            return self._junction_contains_union(semantic_type.element)
        return False

    def _visit_declaration(self: Any, node: ASTNode, *, is_mutable: bool) -> None:
        declared_type = self._declared_type(node.value)
        if not isinstance(declared_type, JunctionType) or not node.children:
            return super()._visit_declaration(node, is_mutable=is_mutable)  # type: ignore[misc]
        contexts = getattr(self, "_junction_expression_contexts", None)
        if contexts is None:
            contexts = {}
            self._junction_expression_contexts = contexts
        value_node = node.children[0]
        contexts[id(value_node)] = declared_type
        try:
            return super()._visit_declaration(node, is_mutable=is_mutable)  # type: ignore[misc]
        finally:
            contexts.pop(id(value_node), None)

    def _visit_ClassAttribute(self: Any, node: ASTNode, class_symbol) -> None:
        declared_type = self._type_from_ast(node.value.declared_type) if node.value.declared_type is not None else None
        if not isinstance(declared_type, JunctionType) or not node.children:
            return super()._visit_ClassAttribute(node, class_symbol)  # type: ignore[misc]
        contexts = getattr(self, "_junction_expression_contexts", None)
        if contexts is None:
            contexts = {}
            self._junction_expression_contexts = contexts
        value_node = node.children[0]
        contexts[id(value_node)] = declared_type
        try:
            return super()._visit_ClassAttribute(node, class_symbol)  # type: ignore[misc]
        finally:
            contexts.pop(id(value_node), None)

    def _is_assignable(self: Any, target: SemanticType, value: SemanticType, node: ASTNode | None = None) -> bool:
        if (
            isinstance(target, OptionType)
            and isinstance(value, OptionType)
            and (isinstance(target.inner, JunctionType) or isinstance(value.inner, JunctionType))
        ):
            return target.inner == value.inner
        if isinstance(target, OptionType) and isinstance(value, JunctionType) and takes_junction(target):
            return self._is_assignable(target.inner, value, node)
        if isinstance(target, JunctionType) and not isinstance(value, UnknownType):
            return (
                isinstance(value, JunctionType)
                and target.mode == value.mode
                and all(
                    any(
                        self._junction_member_assignable(allowed, member, node)
                        and self._can_lower_junction_retype(member, allowed)
                        for allowed in target.members
                    )
                    for member in value.members
                )
            )
        if (
            getattr(self, "_junction_call_binding", False)
            and isinstance(value, JunctionType)
            and not takes_junction(target)
        ):
            members = value.members
            if node is not None and self._adapt_literals(node, target):
                adapted: Any = self._node_type(node)
                members = adapted.members
            if (
                isinstance(target, ProtocolType)
                or isinstance(target, GenericType)
                and isinstance(target.base, ProtocolType)
            ) and any(
                isinstance(member, RecordType)
                or isinstance(member, GenericType)
                and isinstance(member.base, RecordType)
                for member in members
            ):
                self._raise_error(
                    "Distributed record members cannot be converted to protocol parameters",
                    node,
                    TypeMismatchError,
                    code="E0382",
                )
            return all(self._is_assignable(target, member, node) for member in members)
        if target == BOOL and self._junction_contains_only_bools(value):
            return True
        return super()._is_assignable(target, value, node)  # type: ignore[misc]

    def _junction_member_assignable(
        self: Any, allowed: SemanticType, member: SemanticType, node: ASTNode | None = None
    ) -> bool:
        try:
            return self._is_assignable(allowed, member, node)
        except SemanticError as error:
            if error.code != "E0305":
                raise
            return False

    def _can_lower_junction_retype(self: Any, source: SemanticType, target: SemanticType) -> bool:
        if source == target:
            return True
        numeric = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
        if source in numeric and target in numeric:
            return can_assign(target, source)
        if isinstance(source, JunctionType) and isinstance(target, JunctionType):
            return source.mode == target.mode and all(
                any(
                    self._junction_member_assignable(allowed, member)
                    and self._can_lower_junction_retype(member, allowed)
                    for allowed in target.members
                )
                for member in source.members
            )
        if isinstance(source, TupleType) and isinstance(target, TupleType):
            return (
                not source.variadic
                and not target.variadic
                and len(source.elements) == len(target.elements)
                and all(
                    left == right
                    or left in numeric
                    and right in numeric
                    and can_assign(right, left)
                    or (
                        isinstance(left, ClassType)
                        or isinstance(left, GenericType)
                        and isinstance(left.base, ClassType)
                    )
                    and (
                        isinstance(right, ClassType)
                        or isinstance(right, GenericType)
                        and isinstance(right.base, ClassType)
                    )
                    and self._can_lower_junction_retype(left, right)
                    or isinstance(left, OptionType)
                    and isinstance(right, OptionType)
                    and left.inner in numeric
                    and right.inner in numeric
                    and can_assign(right.inner, left.inner)
                    for left, right in zip(source.elements, target.elements, strict=True)
                )
            )
        if isinstance(source, ResultType) and isinstance(target, ResultType):
            error_target = target.error
            while isinstance(error_target, OptionType):
                error_target = error_target.inner
            if source.error != target.error and (
                isinstance(error_target, ProtocolType)
                or isinstance(error_target, GenericType)
                and isinstance(error_target.base, ProtocolType)
            ):
                return False
            return all(
                left == right
                or left in numeric
                and right in numeric
                and can_assign(right, left)
                or (isinstance(left, ClassType) or isinstance(left, GenericType) and isinstance(left.base, ClassType))
                and self._can_lower_junction_retype(left, right)
                or isinstance(left, OptionType)
                and isinstance(right, OptionType)
                and self._can_lower_junction_retype(left, right)
                for left, right in ((source.success, target.success), (source.error, target.error))
            )
        if isinstance(source, OptionType) and isinstance(target, OptionType):
            return self._can_lower_junction_retype(source.inner, target.inner) and (
                isinstance(source.inner, (OptionType, ClassType))
                or isinstance(source.inner, GenericType)
                and isinstance(source.inner.base, ClassType)
                or source.inner in numeric
            )
        if isinstance(source, (IteratorType, ArrayType, CollectionType)) and isinstance(
            target, (IteratorType, ArrayType, CollectionType)
        ):
            return (
                type(source) is type(target)
                and not isinstance(source.element, JunctionType)
                and not isinstance(target.element, JunctionType)
                and (
                    not isinstance(source, IteratorType)
                    or not self._contains_complex_value(source.element)
                    and not self._contains_complex_value(target.element)
                )
                and (
                    not isinstance(source, ArrayType)
                    or not isinstance(target, ArrayType)
                    or source.length == target.length
                )
                and (
                    not isinstance(source, CollectionType)
                    or not isinstance(target, CollectionType)
                    or source.name.split("[", 1)[0] == target.name.split("[", 1)[0]
                )
                and self._can_lower_junction_retype(source.element, target.element)
            )
        if isinstance(source, MapType) and isinstance(target, MapType):
            return (
                not any(isinstance(item, JunctionType) for item in (source.key, source.value, target.key, target.value))
                and self._can_lower_junction_retype(source.key, target.key)
                and self._can_lower_junction_retype(source.value, target.value)
            )
        if isinstance(source, ClassType) and isinstance(target, GenericType) and isinstance(target.base, ClassType):
            source_symbol = self.current_scope.lookup(source.name) or self._lookup_symbol_by_codegen_name(source.name)
            target_symbol = self.current_scope.lookup(target.base.name) or self._lookup_symbol_by_codegen_name(
                target.base.name
            )
            if not isinstance(source_symbol, ClassSymbol) or not isinstance(target_symbol, ClassSymbol):
                return False
            bindings = self._base_type_bindings(source_symbol, target_symbol.name, source)
            return tuple(bindings.get(name) for name in target_symbol.type_parameters) == target.arguments
        return (
            isinstance(source, ClassType) or isinstance(source, GenericType) and isinstance(source.base, ClassType)
        ) and self._is_assignable(target, source)

    @staticmethod
    def _junction_mode(value: object) -> str:
        return str(getattr(value, "name", value)).lower()

    @classmethod
    def _junction_contains_only_bools(cls, semantic_type: SemanticType) -> bool:
        if not isinstance(semantic_type, JunctionType):
            return False
        return all(
            cls._junction_contains_only_bools(member) if isinstance(member, JunctionType) else can_assign(BOOL, member)
            for member in semantic_type.members
        )
