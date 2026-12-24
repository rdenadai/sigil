"""The LLVM type of a value of each semantic type."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    ClassValueType,
    CollectionType,
    FunctionType,
    GenericType,
    HandleType,
    IteratorType,
    MapType,
    OptionType,
    ProtocolType,
    RangeType,
    RecordType,
    ResultType,
    TupleType,
    UnionType,
    is_c_pointer,
)
from src.codegen.union_typeops import union_member_inline


class LlvmTypeMixin:
    """Lay out values, functions and callables."""

    def _llvm_type(self: Any, semantic_type: object, *, length: int | None = None) -> ir.Type:
        if semantic_type == INT32:
            return ir.IntType(32)
        if semantic_type == FLOAT32:
            return ir.FloatType()
        if semantic_type == FLOAT64:
            return ir.DoubleType()
        if semantic_type == BOOL:
            return ir.IntType(1)
        if semantic_type == BYTE:
            return ir.IntType(8)
        if semantic_type == CHAR:
            return ir.IntType(32)
        if semantic_type == INT8:
            return ir.IntType(8)
        if semantic_type == INT64:
            return ir.IntType(64)
        if semantic_type == NONE:
            return ir.VoidType()
        if semantic_type == STRING or is_c_pointer(semantic_type):
            return ir.IntType(8).as_pointer()
        if semantic_type == COMPLEX:
            return self._complex_type.as_pointer()
        if isinstance(semantic_type, RangeType):
            return (self._range64_type if semantic_type.element == INT64 else self._range_type).as_pointer()
        if isinstance(semantic_type, (IteratorType, HandleType)):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, ProtocolType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ProtocolType)
        ):
            return self._protocol_llvm_type(semantic_type)
        if isinstance(semantic_type, ClassType):
            class_type = self._class_types.get(semantic_type.name)
            if class_type is None:
                class_type = self.module.context.get_identified_type(f"sigil.class.{semantic_type.name}")
                self._class_types[semantic_type.name] = class_type
            return class_type.as_pointer()
        if isinstance(semantic_type, ClassValueType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, RecordType):
            return self._record_llvm_type(semantic_type)
        if isinstance(semantic_type, GenericType):
            if isinstance(semantic_type.base, RecordType):
                return self._record_llvm_type(semantic_type)
            return self._llvm_type(
                ClassType(self._specialized_class_name(semantic_type.base.name, semantic_type.arguments))
            )
        if isinstance(semantic_type, FunctionType):
            return self._callable_value_type(semantic_type)
        if isinstance(semantic_type, ArrayType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                return ir.IntType(8).as_pointer()
            return ir.LiteralStructType(
                [self._result_payload_llvm_type(element) for element in semantic_type.elements] or [ir.IntType(8)]
            )
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, MapType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, OptionType):
            return ir.LiteralStructType([ir.IntType(1), self._result_payload_llvm_type(semantic_type.inner)])
        if isinstance(semantic_type, ResultType):
            success = self._result_payload_llvm_type(semantic_type.success)
            error = self._result_payload_llvm_type(semantic_type.error)
            return ir.LiteralStructType([ir.IntType(8), success, error])
        if isinstance(semantic_type, UnionType):
            inline = [
                self._union_inline_llvm_type(member) for member in semantic_type.members if union_member_inline(member)
            ]
            return ir.LiteralStructType([ir.IntType(8), ir.IntType(64), *inline])
        raise self._error(f"Unsupported LLVM type: {semantic_type}")

    def _result_payload_llvm_type(self: Any, semantic_type: object) -> ir.Type:
        return ir.IntType(8) if semantic_type == NONE else self._llvm_type(semantic_type)

    def _callable_function_type(self: Any, signature: FunctionType) -> ir.FunctionType:
        """Return callable code-pointer type, including its environment argument."""
        return ir.FunctionType(
            self._effect_outcome_type(signature.returns)
            if signature.effects - {"Blocking"}
            else self._llvm_type(signature.returns),
            [
                ir.IntType(8).as_pointer(),
                *[self._result_payload_llvm_type(parameter) for parameter in signature.parameters],
            ],
        )

    def _callable_value_type(self: Any, signature: FunctionType) -> ir.LiteralStructType:
        """Return the uniform first-class callable pair type."""
        return ir.LiteralStructType([self._callable_function_type(signature).as_pointer(), ir.IntType(8).as_pointer()])

    @staticmethod
    def _null_environment() -> ir.Constant:
        return ir.Constant(ir.IntType(8).as_pointer(), None)


__all__ = ["LlvmTypeMixin"]
