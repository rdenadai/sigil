"""What a type contains: complex values, unknown parts, type parameters and None members."""

from __future__ import annotations

from typing import Any

from src.analyzer.matrix.elements import matrix_element_problem
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import RecordSymbol
from src.analyzer.type_parts import too_deep_to_specialize
from src.analyzer.types import (
    BYTE,
    COMPLEX,
    JSON_NAME,
    NONE,
    ArrayType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    MatrixType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
)
from src.parser.schema import ASTNode


class TypeContentMixin:
    """Search the parts of a type, and reject parts that its place does not support."""

    def _contains_unknown(self: Any, semantic_type: SemanticType) -> bool:
        # The type of each outer literal holds the same type object, so its answer is kept.
        known = self._unknown_types.get(id(semantic_type))
        if known is None:
            known = self._unknown_types[id(semantic_type)] = (semantic_type, self._finds_unknown(semantic_type))
        return known[1]

    def _finds_unknown(self: Any, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, UnknownType):
            return True
        for attribute in ("inner", "success", "error", "element", "key", "value", "members", "elements", "arguments"):
            value = getattr(semantic_type, attribute, None)
            if isinstance(value, tuple) and any(self._contains_unknown(item) for item in value):
                return True
            if isinstance(value, SemanticType) and semantic_type.name != JSON_NAME and self._contains_unknown(value):
                return True
        return False

    def _contains_complex_value(
        self: Any, semantic_type: SemanticType, seen_records: set[SemanticType] | None = None
    ) -> bool:
        seen_records = set() if seen_records is None else seen_records
        if semantic_type == COMPLEX:
            return True
        if isinstance(semantic_type, OptionType):
            return semantic_type.name != JSON_NAME and self._contains_complex_value(semantic_type.inner, seen_records)
        if isinstance(semantic_type, ResultType):
            return self._contains_complex_value(semantic_type.success, seen_records) or self._contains_complex_value(
                semantic_type.error, seen_records
            )
        if isinstance(semantic_type, TupleType):
            return any(self._contains_complex_value(element, seen_records) for element in semantic_type.elements)
        if isinstance(semantic_type, ArrayType):
            return self._contains_complex_value(semantic_type.element, seen_records)
        if isinstance(semantic_type, CollectionType):
            return self._contains_complex_value(semantic_type.element, seen_records)
        if isinstance(semantic_type, MapType):
            return self._contains_complex_value(semantic_type.key, seen_records) or self._contains_complex_value(
                semantic_type.value, seen_records
            )
        if isinstance(semantic_type, UnionType):
            # A union stores a complex member inline by value, so only nested complex values count.
            return any(
                member != COMPLEX and self._contains_complex_value(member, seen_records)
                for member in semantic_type.members
            )
        record_type = (
            semantic_type.base
            if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
            else semantic_type
        )
        if isinstance(record_type, RecordType):
            if semantic_type in seen_records or too_deep_to_specialize(semantic_type):
                return False
            record = self._type_symbol(record_type)
            if not isinstance(record, RecordSymbol):
                return False
            seen_records.add(semantic_type)  # The first complex value ends the search.
            bindings = (
                dict(zip(record.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            return any(
                self._contains_complex_value(self._substitute_type(field.type, bindings), seen_records)
                for field in record.fields.values()
            )
        return False

    def _reject_none_union_member(self: Any, semantic_type: SemanticType, node: ASTNode | None) -> None:
        """Reject a union with a None member; Option already expresses an absent value."""
        if isinstance(semantic_type, UnionType) and NONE in semantic_type.members:
            self._raise_error(
                f"Union cannot include None: {semantic_type}",
                node,
                TypeMismatchError,
                code="E0300",
                help="Use Option[...] for a value that may be absent",
            )

    def _reject_complex_collection_element(self: Any, semantic_type: SemanticType, node: ASTNode) -> None:
        if self._contains_complex_value(semantic_type):
            self._raise_error(
                "Complex values are not supported as collection elements",
                node,
                TypeMismatchError,
                code="E0381",
            )

    def _reject_complex_iteration(self: Any, consumer: ASTNode, source_type: SemanticType) -> None:
        """Reject reading the complex values of a tuple one by one; other collections cannot hold them."""
        if isinstance(source_type, TupleType) and source_type.variadic:
            element = source_type.elements[0]
            self._reject_complex_collection_element(element, consumer)
            if self._contains_type_parameter(element):
                consumer.metadata["deferred_iteration_element"] = element

    def _validate_complex_collection_types(
        self: Any, semantic_type: SemanticType, node: ASTNode, *, checked: bool = False
    ) -> None:
        """Reject complex elements and keys that have no hash; ``checked`` marks a part of an accepted element."""
        if isinstance(semantic_type, (ArrayType, CollectionType)):
            if not checked:
                self._reject_complex_collection_element(semantic_type.element, node)
            if semantic_type.name.startswith("set["):
                self._validate_hashable_key(semantic_type.element, node, use="Set element")
            self._validate_complex_collection_types(semantic_type.element, node, checked=True)
        elif isinstance(semantic_type, MatrixType):
            if problem := matrix_element_problem(semantic_type.element, self.module_name):
                self._raise_error(problem, node, TypeMismatchError, code="E0372")
        elif isinstance(semantic_type, MapType):
            if not checked:
                self._reject_complex_collection_element(semantic_type.key, node)
                self._reject_complex_collection_element(semantic_type.value, node)
            self._validate_hashable_key(semantic_type.key, node)
            self._validate_complex_collection_types(semantic_type.key, node, checked=True)
            self._validate_complex_collection_types(semantic_type.value, node, checked=True)
        elif isinstance(semantic_type, OptionType):
            if semantic_type.name != JSON_NAME:
                self._validate_complex_collection_types(semantic_type.inner, node, checked=checked)
        elif isinstance(semantic_type, ResultType):
            self._validate_complex_collection_types(semantic_type.success, node, checked=checked)
            self._validate_complex_collection_types(semantic_type.error, node, checked=checked)
        elif isinstance(semantic_type, TupleType):
            for element in semantic_type.elements:
                self._validate_complex_collection_types(element, node, checked=checked)
        elif isinstance(semantic_type, UnionType):
            for member in semantic_type.members:
                # The unions of the standard modules name byte matrices; see matrix_element_problem.
                if not (isinstance(member, MatrixType) and member.element == BYTE):
                    self._validate_complex_collection_types(member, node, checked=checked)
        elif isinstance(semantic_type, FunctionType):
            # A function holds no value of these types, so the element that contains it says nothing of them.
            for parameter in semantic_type.parameters:
                self._validate_complex_collection_types(parameter, node)
            self._validate_complex_collection_types(semantic_type.returns, node)

    def _contains_type_parameter(self: Any, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, TypeParameterType):
            return True
        for attribute in (
            "inner",
            "success",
            "error",
            "element",
            "key",
            "value",
            "members",
            "elements",
            "arguments",
            "parameters",
            "returns",
        ):
            value = getattr(semantic_type, attribute, None)
            if isinstance(value, tuple) and any(self._contains_type_parameter(item) for item in value):
                return True
            if (
                isinstance(value, SemanticType)
                and semantic_type.name != JSON_NAME
                and self._contains_type_parameter(value)
            ):
                return True
        return False
