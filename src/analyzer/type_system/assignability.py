"""Decide whether a value type may be stored where another type is expected."""

from __future__ import annotations

from functools import partial
from typing import Any

from src.analyzer.contracts.names import shown
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import ClassSymbol, persistent_arguments
from src.analyzer.type_system.rows import is_row_type
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    EnumType,
    HandleType,
    IteratorType,
    JunctionType,
    MapType,
    NONE,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    can_assign,
    keeps_refinement,
    same_type_argument,
    JSON_NAME,
)
from src.parser.schema import ASTNode


class AssignabilityMixin:
    """Check assignability and hashable map keys."""

    # The last union that did not convert: the target, the union, and its member that does not fit.
    _union_misfit: tuple[SemanticType, SemanticType, SemanticType] | None

    def _is_assignable(self: Any, target: SemanticType, value: SemanticType, node: ASTNode | None = None) -> bool:
        if target.wide is not None:
            return can_assign(target, value)
        if target.name == JSON_NAME and target == value:
            return True
        if value.wide is not None and not isinstance(target, (OptionType, UnionType)):
            value = value.wide
        if isinstance(target, MapType):
            self._validate_hashable_key(target.key, node)
        if isinstance(value, TypeParameterType) and (
            isinstance(target, ProtocolType)
            or isinstance(target, GenericType)
            and isinstance(target.base, ProtocolType)
        ):
            bound = self._type_parameter_bound_type(value.name)
            if bound is not None and target in self._protocol_closure(bound):
                self._reject_handle_protocol_value(target, value, node)
                return True
        if (
            target == value
            and not isinstance(
                target,
                (
                    FunctionType,
                    GenericType,
                    CollectionType,
                    ArrayType,
                    MapType,
                    OptionType,
                    ResultType,
                    TupleType,
                    UnionType,
                ),
            )
            and not isinstance(value, FunctionType)
        ):
            return True
        if isinstance(target, GenericType) and isinstance(target.base, ClassType):
            actual = value.base if isinstance(value, GenericType) else value
            if isinstance(actual, ClassType):
                class_symbol = self.current_scope.lookup(actual.name) or self._lookup_symbol_by_codegen_name(
                    actual.name
                )
                target_symbol = self.current_scope.lookup(target.base.name) or self._lookup_symbol_by_codegen_name(
                    target.base.name
                )
                target_name = (
                    class_symbol.name_of_base(target_symbol)
                    if isinstance(class_symbol, ClassSymbol) and isinstance(target_symbol, ClassSymbol)
                    else None
                )
                if target_name is not None:
                    bindings = self._base_type_bindings(
                        class_symbol, target_name, value if isinstance(value, GenericType) else actual
                    )
                    actual_arguments = tuple(bindings[name] for name in getattr(target_symbol, "type_parameters", ()))
                    return len(actual_arguments) == len(target.arguments) and all(
                        same_type_argument(expected, actual_argument)
                        for expected, actual_argument in zip(target.arguments, actual_arguments, strict=True)
                    )
                if isinstance(value, GenericType) and (
                    actual.name == target.base.name
                    or isinstance(target_symbol, ClassSymbol)
                    and actual.name == target_symbol.type.name
                ):
                    return len(target.arguments) == len(value.arguments) and all(
                        same_type_argument(expected, actual_argument)
                        for expected, actual_argument in zip(target.arguments, value.arguments, strict=True)
                    )
        value_class = value.base if isinstance(value, GenericType) else value
        if isinstance(target, ClassType) and isinstance(value_class, ClassType):
            actual = self.current_scope.lookup(value_class.name) or self._lookup_symbol_by_codegen_name(
                value_class.name
            )
            expected = self.current_scope.lookup(target.name) or self._lookup_symbol_by_codegen_name(target.name)
            if isinstance(actual, ClassSymbol) and isinstance(expected, ClassSymbol):
                return any(
                    base is expected or expected.codegen_name is not None and base.codegen_name == expected.codegen_name
                    for name in actual.mro[1:]
                    if (base := actual.owner(name)) is not None
                )
        if self._extends_protocol(value, target):
            return True
        is_protocol = isinstance(getattr(target, "base", target), ProtocolType) and not is_row_type(target)
        if isinstance(value, UnionType) and is_protocol:
            return self._each_member_is_assignable(target, value, node)
        if isinstance(target, ProtocolType):
            self._validate_protocol_conformance(target, value, node)
            self._reject_handle_protocol_value(target, value, node)
            return True
        if isinstance(target, GenericType) and isinstance(target.base, ProtocolType):
            if target == value:
                return True
            self._validate_protocol_conformance(
                target.base, value, node, target.arguments, dict(target.associated_bindings)
            )
            self._reject_handle_protocol_value(target, value, node)
            return True
        if isinstance(target, CollectionType) and isinstance(value, CollectionType):
            return (
                target.name.split("[", 1)[0] == value.name.split("[", 1)[0]
                and self._is_assignable(target.element, value.element, node)
                and keeps_refinement(target.element, value.element)
            )
        if isinstance(target, ArrayType) and isinstance(value, ArrayType):
            return (
                target.length == value.length
                and self._is_assignable(target.element, value.element, node)
                and keeps_refinement(target.element, value.element)
            )
        if isinstance(target, MapType) and isinstance(value, MapType):
            return (
                self._is_assignable(target.key, value.key, node)
                and self._is_assignable(target.value, value.value, node)
                and keeps_refinement(target.key, value.key)
                and keeps_refinement(target.value, value.value)
            )
        if isinstance(target, OptionType) and isinstance(value, OptionType):
            return self._is_assignable(target.inner, value.inner, node)
        if isinstance(target, ResultType) and isinstance(value, ResultType):
            return self._is_assignable(target.success, value.success, node) and self._is_assignable(
                target.error, value.error, node
            )
        if isinstance(target, TupleType) and isinstance(value, TupleType):
            if target.variadic:
                element = target.elements[0]
                if value.variadic:
                    return self._is_assignable(element, value.elements[0], node)
                return bool(value.elements) and all(
                    self._is_assignable(element, actual, node) for actual in value.elements
                )
            return (
                not value.variadic
                and len(target.elements) == len(value.elements)
                and all(
                    self._is_assignable(expected, actual, node)
                    for expected, actual in zip(target.elements, value.elements, strict=True)
                )
            )
        if isinstance(target, UnionType) and isinstance(value, UnionType):
            for variant in value.members:
                for member in target.members:
                    try:
                        if self._is_assignable(member, variant, node):
                            break
                    except SemanticError:
                        continue
                else:
                    self._union_misfit = (target, value, variant)
                    return False
            return True
        if isinstance(target, UnionType):
            for member in target.members:
                try:
                    if self._is_assignable(member, value, node):
                        return True
                except SemanticError:
                    continue
            return False
        # Before the union fan-out, so a union source is rejected as it is for a bare row.
        if isinstance(target, OptionType) and is_row_type(target.inner) and value != NONE:
            return self._is_assignable(target.inner, value, node)
        if isinstance(target, OptionType) and value != NONE and not isinstance(value, (OptionType, UnionType)):
            return self._is_assignable(target.inner, value, node)
        if isinstance(value, UnionType):
            return self._each_member_is_assignable(target, value, node)
        return can_assign(target, value)

    def _each_member_is_assignable(self: Any, target: SemanticType, union: UnionType, node: ASTNode | None) -> bool:
        """Check the value that a union can hold one type at a time; an error then says which member does not fit."""
        for member in union.members:
            try:
                fits = self._is_assignable(target, member, node)
            except SemanticError as error:
                self._union_misfit = (target, union, member)
                held = shown(f"{member} is a member of {union}")
                if held not in (error.note or ""):
                    error.note = f"{error.note}. {held}" if error.note else held
                raise
            if not fits:
                self._union_misfit = (target, union, member)
                return False
        return True

    def _validate_hashable_key(
        self: Any,
        semantic_type: SemanticType,
        node: ASTNode | None = None,
        *,
        use: str = "Map key",
        seen: set[SemanticType] | None = None,
    ) -> None:
        seen = set() if seen is None else seen
        semantic_type = semantic_type.wide or semantic_type
        if semantic_type in seen:
            return  # The first problem raises an error, so one search needs each type once.
        seen.add(semantic_type)
        check = partial(self._validate_hashable_key, node=node, use=use, seen=seen)
        if isinstance(semantic_type, (JunctionType, UnionType)):
            for member in semantic_type.members:
                check(member)
            return
        if isinstance(semantic_type, EnumType):
            for name in semantic_type.variants():
                for field_type in semantic_type.fields(name).values():
                    check(field_type)
            return
        if isinstance(semantic_type, (CollectionType, MapType, IteratorType, HandleType)):
            self._raise_error(
                f"{use} type '{semantic_type}' is not hashable",
                node,
                code="E0305",
                help="Use a tuple, which cannot change" if isinstance(semantic_type, CollectionType) else None,
            )
        for argument in persistent_arguments(semantic_type) or ():
            check(argument)
        if isinstance(semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type, ClassType):
            self._check_class_key(semantic_type, node, use)
        elif isinstance(semantic_type, ArrayType):
            check(semantic_type.element)
        elif isinstance(semantic_type, OptionType):
            check(semantic_type.inner)
        elif isinstance(semantic_type, ResultType):
            check(semantic_type.success)
            check(semantic_type.error)
        elif isinstance(semantic_type, TupleType):
            for element in semantic_type.elements:
                check(element)
        elif isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            record_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
            symbol = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
                record_type.name
            )
            bindings = (
                dict(zip(symbol.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            for field in getattr(symbol, "fields", {}).values():
                check(self._substitute_type(field.type, bindings))
