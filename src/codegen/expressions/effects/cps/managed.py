"""Managed outcomes for effectful Callable execution."""

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    ArrayType,
    INT32,
    INT64,
    NONE,
    STRING,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    HandleType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    RangeType,
    RecordType,
    ResultType,
    TupleType,
    UnionType,
)
from src.codegen.union_typeops import union_member_inline


def _shared_value(kind):
    """Tell whether a value is one pointer to a counted object, which a resumed frame retains and never copies."""
    base = kind.base if isinstance(kind, GenericType) else kind
    return isinstance(
        base,
        (ArrayType, ClassType, FunctionType, IteratorType, JunctionType, ProtocolType, RangeType),
    )


class ManagedCPSCodegenMixin:
    def _cps_union_supported(self, semantic_type):
        return all(
            member in {BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
            or self._union_member_managed_handle(member)
            # Records, tuples and options sit inline after the scalar payload; each needs its own clone-safe layout.
            or union_member_inline(member)
            and self._cps_complex_aggregate_member(member)
            for member in semantic_type.members
        )

    def _cps_scalar_type(self, semantic_type):
        if semantic_type is None:
            return False
        if self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        return semantic_type == NONE or isinstance(
            self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType)
        )

    def _cps_complex_result_variant(self, semantic_type):
        return (
            semantic_type in {COMPLEX, STRING}
            or self._cps_scalar_type(semantic_type)
            or isinstance(semantic_type, OptionType)
            and self._cps_complex_aggregate_member(semantic_type)
            or isinstance(semantic_type, UnionType)
            and self._cps_union_supported(semantic_type)
            or isinstance(
                semantic_type, (TupleType, RecordType, ResultType, CollectionType, EnumType, MapType, MatrixType)
            )
            and self._cps_supported_operation_result(semantic_type)
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, RecordType)
            and self._cps_supported_operation_result(semantic_type)
            or _shared_value(semantic_type)
        )

    def _cps_complex_aggregate_member(self, kind):
        if isinstance(kind, OptionType):
            kind = kind.inner
            return (
                kind in {COMPLEX, STRING}
                or self._cps_scalar_type(kind)
                or isinstance(kind, OptionType)
                and self._cps_complex_aggregate_member(kind)
                or isinstance(kind, (TupleType, RecordType, ResultType))
                and self._cps_supported_operation_result(kind)
                or isinstance(kind, GenericType)
                and isinstance(kind.base, RecordType)
                and self._cps_supported_operation_result(kind)
                or isinstance(kind, CollectionType)
                and kind.name.startswith(("list[", "set["))
                or isinstance(kind, (EnumType, MapType, MatrixType))
                or isinstance(kind, UnionType)
                and self._cps_union_supported(kind)
                or _shared_value(kind)
            )
        return (
            kind in {COMPLEX, STRING}
            or self._cps_scalar_type(kind)
            or isinstance(kind, TupleType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, RecordType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, GenericType)
            and isinstance(kind.base, RecordType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, ResultType)
            and all(self._cps_complex_result_variant(variant) for variant in (kind.success, kind.error))
            or isinstance(kind, CollectionType)
            and kind.name.startswith(("list[", "set["))
            or isinstance(kind, (EnumType, MapType, MatrixType))
            or isinstance(kind, UnionType)
            and self._cps_union_supported(kind)
            or _shared_value(kind)
        )

    def _cps_runtime_result_type(self, semantic_type):
        return (
            self._cps_scalar_type(semantic_type)
            or semantic_type == COMPLEX
            or isinstance(semantic_type, OptionType)
            and semantic_type.inner == COMPLEX
            or isinstance(semantic_type, OptionType)
            and (
                isinstance(semantic_type.inner, (OptionType, TupleType, RecordType, ResultType))
                or isinstance(semantic_type.inner, GenericType)
                and isinstance(semantic_type.inner.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type.inner)
            and self._cps_supported_operation_result(semantic_type.inner)
            or isinstance(semantic_type, TupleType)
            and self._type_ops_contains_complex(semantic_type)
            and all(self._cps_complex_aggregate_member(kind) for kind in semantic_type.elements)
            or (
                isinstance(semantic_type, RecordType)
                or isinstance(semantic_type, GenericType)
                and isinstance(semantic_type.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type)
            and all(
                self._cps_complex_aggregate_member(kind)
                for kind in self._record_field_types.get(self._record_layout_name(semantic_type), {}).values()
            )
            or isinstance(semantic_type, UnionType)
            and self._cps_union_supported(semantic_type)
            or isinstance(semantic_type, ResultType)
            and all(self._cps_complex_result_variant(kind) for kind in (semantic_type.success, semantic_type.error))
            or isinstance(semantic_type, (OptionType, ResultType))
            and not self._cps_contains_unsupported_value(semantic_type)
        )

    def _cps_contains_unsupported_value(self, semantic_type):
        if semantic_type == COMPLEX:
            return True
        if isinstance(semantic_type, UnionType):
            return not self._cps_union_supported(semantic_type)
        if isinstance(semantic_type, OptionType):
            return self._cps_contains_unsupported_value(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return any(
                self._cps_contains_unsupported_value(variant)
                for variant in (semantic_type.success, semantic_type.error)
            )
        if isinstance(semantic_type, TupleType):
            return any(self._cps_contains_unsupported_value(element) for element in semantic_type.elements)
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            fields = self._record_field_types.get(self._record_layout_name(semantic_type), {})
            return any(self._cps_contains_unsupported_value(field) for field in fields.values())
        return False

    def _cps_supported_operation_result(self, semantic_type):
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        if isinstance(semantic_type, ResultType) and all(
            self._cps_complex_result_variant(kind) for kind in (semantic_type.success, semantic_type.error)
        ):
            return True
        if (
            isinstance(semantic_type, OptionType)
            and (
                isinstance(semantic_type.inner, (OptionType, TupleType, RecordType, ResultType))
                or isinstance(semantic_type.inner, GenericType)
                and isinstance(semantic_type.inner.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type.inner)
        ):
            return self._cps_supported_operation_result(semantic_type.inner)
        if isinstance(semantic_type, TupleType) and all(
            self._cps_complex_aggregate_member(kind) for kind in semantic_type.elements
        ):
            return True
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            fields = self._record_field_types.get(self._record_layout_name(semantic_type), {})
            if fields and all(self._cps_complex_aggregate_member(kind) for kind in fields.values()):
                return True
        if (
            self._cps_contains_unsupported_value(semantic_type)
            and semantic_type != COMPLEX
            and not (isinstance(semantic_type, OptionType) and semantic_type.inner == COMPLEX)
            and not (isinstance(semantic_type, UnionType) and self._cps_union_supported(semantic_type))
        ):
            return False
        return (
            semantic_type == COMPLEX
            or isinstance(semantic_type, OptionType)
            and semantic_type.inner == COMPLEX
            or self._cps_runtime_result_type(semantic_type)
            or self._cps_managed_result_type(semantic_type)
        )

    def _cps_owned_value_type(self, semantic_type):
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        return self._cps_managed_result_type(semantic_type) or self._managed_value_needs_traversal(semantic_type)

    def _cps_clause_acquire(self, value, kind):
        """Return a value the caller can own next to the original one."""
        if self._type_ops_contains_complex(kind):
            return self._acquire_value(value, kind)
        self._retain_managed(value, kind)
        return value

    def _cps_frame_has_managed_values(self, kinds):
        return any(
            self._managed_runtime(kind, "retain") is not None
            or self._managed_value_needs_traversal(kind)
            or self._type_ops_contains_complex(kind)
            for kind in kinds
        )

    def _cps_managed_result_type(self, semantic_type):
        if self._cps_contains_unsupported_value(semantic_type):
            return False
        return (
            isinstance(semantic_type, (RecordType, TupleType))
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, (ClassType, RecordType, ProtocolType))
            or self._supported_managed_effect_type(semantic_type)
            or isinstance(
                semantic_type,
                (
                    ArrayType,
                    ClassType,
                    CollectionType,
                    FunctionType,
                    IteratorType,
                    JunctionType,
                    MapType,
                    ProtocolType,
                    RangeType,
                    HandleType,
                ),
            )
            and self._managed_runtime(semantic_type, "retain") is not None
        )

    def _cps_retain_resumed_argument(self, value, semantic_type, argument):
        if self._type_ops_contains_complex(semantic_type):
            return
        if argument.metadata.get("owned_typeops_result"):
            self._forget_expression_temporary(value)
        elif self._cps_owned_value_type(semantic_type) and self._effect_value_is_borrowed_as(argument, semantic_type):
            self._retain_managed(value, semantic_type)
