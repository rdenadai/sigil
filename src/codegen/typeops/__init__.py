"""LLVM TypeOps descriptors and callback dispatch."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import module_codegen_prefix
from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    ClassType,
    CollectionType,
    FLOAT32,
    FLOAT64,
    FunctionType,
    GenericType,
    INT32,
    INT64,
    INT8,
    HandleType,
    IteratorType,
    MapType,
    NONE,
    OptionType,
    RangeType,
    RecordType,
    ResultType,
    STRING,
    SemanticType,
    TupleType,
    UnionType,
)
from src.codegen.statements.ownership.shared import memoized_by_type
from src.codegen.typeops.aggregates import AggregateTypeOpsCodegenMixin
from src.codegen.typeops.arithmetic import ArithmeticTypeOpsCodegenMixin
from src.codegen.typeops.handles import HandleTypeOpsCodegenMixin
from src.codegen.typeops.json_methods import JsonCodegenMixin
from src.codegen.typeops.methods import MethodTypeOpsCodegenMixin
from src.codegen.typeops.cloning import CloneTypeOpsCodegenMixin
from src.codegen.typeops.ordering import OrderTypeOpsCodegenMixin
from src.codegen.typeops.persistent import PersistentTypeOpsCodegenMixin
from src.codegen.typeops.scalars import ScalarTypeOpsCodegenMixin
from src.codegen.typeops.static_values import StaticValueCodegenMixin
from src.codegen.union_typeops import UnionTypeOpsCodegenMixin, union_member_inline

__all__ = ["TypeOpsCodegenMixin"]


class TypeOpsCodegenMixin(
    AggregateTypeOpsCodegenMixin,
    HandleTypeOpsCodegenMixin,
    MethodTypeOpsCodegenMixin,
    ArithmeticTypeOpsCodegenMixin,
    OrderTypeOpsCodegenMixin,
    CloneTypeOpsCodegenMixin,
    StaticValueCodegenMixin,
    JsonCodegenMixin,
    PersistentTypeOpsCodegenMixin,
    ScalarTypeOpsCodegenMixin,
    UnionTypeOpsCodegenMixin,
):
    """Emit immutable descriptors for supported types."""

    def _generic_spelling(self, semantic_type: SemanticType) -> SemanticType:
        """Return `Box[int32]` for its layout `Box.int32`, so that both share one set of functions."""
        if not isinstance(semantic_type, ClassType):
            return semantic_type
        arguments = tuple(self._class_type_substitutions.get(semantic_type.name, {}).values())  # type: ignore[attr-defined]
        name = semantic_type.name.split(".", 1)[0]
        if not arguments or self._specialized_class_name(name, arguments) != semantic_type.name:  # type: ignore[attr-defined]
            return semantic_type
        return GenericType(ClassType(name), arguments)

    def _type_ops_descriptor(self, semantic_type: SemanticType, *, allow_complex: bool = False) -> ir.GlobalVariable:
        supported_complex = allow_complex and self._type_ops_contains_complex(semantic_type)
        if not self._type_ops_supported(semantic_type) and not supported_complex:
            raise self._error(f"TypeOps does not support '{semantic_type}' yet")
        semantic_type = self._generic_spelling(semantic_type)
        descriptor = self._type_ops_cache.get(semantic_type)
        if descriptor is not None:
            return descriptor

        self._ensure_type_ops_type()
        callbacks = self._emit_type_ops_callbacks(semantic_type)
        pointers = [callback.bitcast(ir.IntType(8).as_pointer()) for callback in callbacks]
        if self._type_ops_plain_value(semantic_type):
            pointers[:3] = [ir.Constant(ir.IntType(8).as_pointer(), None)] * 3
        name = self.module.scope.deduplicate(f".sigil.typeops.{semantic_type}")
        descriptor = ir.GlobalVariable(self.module, self._type_ops_type, name=name)
        descriptor.global_constant = True
        descriptor.linkage = "internal"
        descriptor.initializer = ir.Constant(
            self._type_ops_type,
            [
                ir.Constant(ir.IntType(64), self._type_ops_size(semantic_type)),
                ir.Constant(ir.IntType(64), self._type_ops_alignment(semantic_type)),
                ir.Constant(ir.IntType(8), int(self._type_ops_copy_owns(semantic_type))),
                *pointers,
                # Containers hold the value itself, not a copy; see sigil_type_ops.shared.
                ir.Constant(ir.IntType(8), 1),
            ],
        )
        self._type_ops_cache[semantic_type] = descriptor
        return descriptor

    def _type_ops_supported(self, semantic_type: SemanticType, seen: set[str] | None = None) -> bool:
        seen = set() if seen is None else seen
        return (
            semantic_type in {NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}
            or (isinstance(semantic_type, ArrayType) and self._type_ops_supported(semantic_type.element, seen))
            or (isinstance(semantic_type, OptionType) and self._type_ops_supported(semantic_type.inner, seen))
            or (
                isinstance(semantic_type, ResultType)
                and self._type_ops_supported(semantic_type.success, seen)
                and self._type_ops_supported(semantic_type.error, seen)
            )
            or (
                isinstance(semantic_type, TupleType)
                and all(self._type_ops_supported(element, seen) for element in semantic_type.elements)
            )
            or (
                isinstance(semantic_type, UnionType)
                and all(
                    member in {BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
                    or self._union_member_managed_handle(member)
                    or union_member_inline(member)
                    and self._type_ops_supported(member, seen)
                    for member in semantic_type.members
                )
            )
            or isinstance(semantic_type, (IteratorType, RangeType, HandleType))
            or isinstance(semantic_type, FunctionType)
            or isinstance(semantic_type, (CollectionType, MapType, ClassType))
            or self._protocol_value_type(semantic_type)
            or (isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType))
            or (isinstance(semantic_type, RecordType) and self._record_typeops_supported(semantic_type, seen))
            or (
                isinstance(semantic_type, GenericType)
                and isinstance(semantic_type.base, RecordType)
                and self._record_typeops_supported(semantic_type, seen)
            )
        )

    def _record_typeops_supported(self, semantic_type: SemanticType, seen: set[str]) -> bool:
        layout_name = self._record_layout_name(semantic_type)
        if layout_name in seen:
            return False
        if layout_name in self._supported_records:  # type: ignore[attr-defined]
            return True
        seen.add(layout_name)
        try:
            supported = all(
                self._type_ops_supported(field_type, seen)
                for field_type in self._record_field_types[layout_name].values()
            )
        finally:
            seen.remove(layout_name)
        if supported:
            self._supported_records.add(layout_name)  # type: ignore[attr-defined]
        return supported

    @memoized_by_type
    def _type_ops_plain_value(self, semantic_type: SemanticType) -> bool:
        """Report whether a value owns nothing, so that its copy, retain and release are no-ops.

        A record or a tuple of plain scalars is copied by copying its bytes: the callbacks that the
        descriptor would point to only walk the fields and copy each one. Leaving them out lets the
        runtime take its memcpy path, and keeps a container from calling the runtime for each element.
        """
        plain = {NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64}
        pending: list[SemanticType] = [semantic_type]
        seen: set[SemanticType] = set()
        while pending:
            current = pending.pop()
            if current in plain:
                continue
            if current in seen:
                continue
            seen.add(current)
            if isinstance(current, TupleType) and not current.variadic:
                pending.extend(current.elements)
            elif isinstance(current, RecordType) or (
                isinstance(current, GenericType) and isinstance(current.base, RecordType)
            ):
                layout = self._record_layout_name(current)  # type: ignore[attr-defined]
                pending.extend(stored for _, _, stored in self._stored_fields(layout))  # type: ignore[attr-defined]
            else:
                return False
        return True

    @memoized_by_type
    def _type_ops_copy_owns(self, semantic_type: SemanticType) -> bool:
        if semantic_type in {COMPLEX, STRING} or self._protocol_value_type(semantic_type):
            return True
        if isinstance(semantic_type, (CollectionType, MapType, RecordType)) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return True
        if isinstance(semantic_type, ClassType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return True
        if isinstance(semantic_type, TupleType) and semantic_type.variadic:
            return True
        if isinstance(semantic_type, (IteratorType, RangeType, HandleType)):
            return True
        if isinstance(semantic_type, FunctionType):
            return True
        if isinstance(semantic_type, ArrayType):
            return True
        if isinstance(semantic_type, OptionType):
            return self._type_ops_copy_owns(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return self._type_ops_copy_owns(semantic_type.success) or self._type_ops_copy_owns(semantic_type.error)
        if isinstance(semantic_type, TupleType):
            return any(self._type_ops_copy_owns(element) for element in semantic_type.elements)
        if isinstance(semantic_type, UnionType):
            return any(self._type_ops_copy_owns(member) for member in semantic_type.members)
        return semantic_type == STRING

    def _emit_type_ops_callbacks(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        semantic_type = self._generic_spelling(semantic_type)
        callbacks = self._type_ops_callbacks_cache.get(semantic_type)
        if callbacks is not None:
            return callbacks
        pointer = ir.IntType(8).as_pointer()
        suffix = str(semantic_type)
        declared = (
            self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer)),
            self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,)),
            self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,)),
            self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,)),
            self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer)),
            self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,)),
        )
        if isinstance(
            semantic_type,
            (ClassType, OptionType, ResultType, TupleType, ArrayType, CollectionType, MapType, RecordType),
        ) or (isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, (ClassType, RecordType))):
            content_equal = self._new_type_ops_function(
                f".sigil.typeops.{suffix}.content_equal", ir.IntType(1), (pointer, pointer)
            )
        else:
            content_equal = declared[4]
            if self._union_has_own_content(semantic_type) or (
                self._protocol_value_type(semantic_type)  # type: ignore[attr-defined]
                and self._calls_method(semantic_type, "equals")
            ):
                content_equal = self._new_type_ops_function(
                    f".sigil.typeops.{suffix}.content_equal", ir.IntType(1), (pointer, pointer)
                )
        held_copy = None
        if self._copy_runs_methods(semantic_type):
            held_copy = self._new_type_ops_function(
                f".sigil.typeops.{suffix}.held_copy", ir.VoidType(), (pointer, pointer)
            )
        # A value that contains its own type calls these while they have no body.
        self._type_ops_callbacks_cache[semantic_type] = (held_copy or declared[0], *declared[1:], content_equal)
        if semantic_type == COMPLEX:
            callbacks = self._emit_complex_type_ops()
        elif self._protocol_value_type(semantic_type):
            callbacks = self._emit_protocol_type_ops(semantic_type)
        elif semantic_type in {NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}:
            callbacks = self._emit_scalar_type_ops(semantic_type)
        elif isinstance(semantic_type, ArrayType):
            callbacks = self._emit_handle_type_ops(semantic_type)
        elif isinstance(semantic_type, OptionType):
            callbacks = self._emit_option_type_ops(semantic_type)
        elif isinstance(semantic_type, ResultType):
            callbacks = self._emit_result_type_ops(semantic_type)
        elif isinstance(semantic_type, TupleType):
            callbacks = (
                self._emit_handle_type_ops(semantic_type)
                if semantic_type.variadic
                else self._emit_tuple_type_ops(semantic_type)
            )
        elif isinstance(semantic_type, UnionType):
            callbacks = self._emit_union_type_ops(semantic_type)
        elif isinstance(semantic_type, (IteratorType, RangeType, HandleType)):
            callbacks = self._emit_handle_type_ops(semantic_type)
        elif isinstance(semantic_type, FunctionType):
            callbacks = self._emit_callable_type_ops(semantic_type)
        elif isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            callbacks = self._emit_sequence_type_ops(
                str(semantic_type),
                self._record_types[layout_name],
                [
                    (self._emit_type_ops_callbacks(stored), index)
                    for _, index, stored in self._stored_fields(layout_name)  # type: ignore[attr-defined]
                ],
            )
        elif isinstance(semantic_type, (CollectionType, MapType, ClassType)) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            callbacks = self._emit_handle_type_ops(semantic_type)
        else:
            raise self._error(f"TypeOps does not support '{semantic_type}' yet")
        content_equal = self._emit_content_equal(semantic_type, callbacks)
        if held_copy is not None:
            self._emit_held_copy(held_copy, semantic_type, callbacks)
            callbacks = (held_copy, *callbacks[1:])
        callbacks = (*callbacks, content_equal)
        self._type_ops_callbacks_cache[semantic_type] = callbacks
        return callbacks

    def _emit_content_equal(self, semantic_type: SemanticType, callbacks: tuple[ir.Function, ...]) -> ir.Function:
        if isinstance(semantic_type, ClassType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return self._emit_class_content_equal(semantic_type)
        if isinstance(semantic_type, OptionType):
            return self._emit_option_content_equal(semantic_type)
        if isinstance(semantic_type, ResultType):
            return self._emit_result_content_equal(semantic_type)
        if isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            fields = [
                (self._emit_type_ops_callbacks(element), index) for index, element in enumerate(semantic_type.elements)
            ]
            return self._emit_sequence_content_equal(
                str(semantic_type), self._type_ops_llvm_type(semantic_type), fields
            )
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            fields = [
                (self._emit_type_ops_callbacks(stored), index)
                for _, index, stored in self._stored_fields(layout_name)  # type: ignore[attr-defined]
            ]
            return self._emit_sequence_content_equal(str(semantic_type), self._record_types[layout_name], fields)
        if self._union_has_own_content(semantic_type):
            return self._emit_union_type_ops(semantic_type, content=True)[0]
        if self._compares_content_by_method(semantic_type):
            return self._emit_same_handle(semantic_type)
        if isinstance(semantic_type, (ArrayType, CollectionType, MapType)) or (
            isinstance(semantic_type, TupleType) and semantic_type.variadic
        ):
            pointer = ir.IntType(8).as_pointer()
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.content_equal", ir.IntType(1), (pointer, pointer)
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            runtime_name = self._handle_runtime_name(semantic_type, "content_equals")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.IntType(1), (pointer, pointer)), name=runtime_name
            )
            value_type = self._type_ops_llvm_type(semantic_type)
            left = builder.load(builder.bitcast(function.args[0], value_type.as_pointer()))
            right = builder.load(builder.bitcast(function.args[1], value_type.as_pointer()))
            builder.ret(builder.call(runtime, (left, right)))
            return function
        return callbacks[4]

    def _ensure_type_ops_type(self) -> None:
        if self._type_ops_type is not None:
            return
        self._type_ops_type = self.module.context.get_identified_type("sigil.type_ops")
        if self._type_ops_type.is_opaque:
            pointer = ir.IntType(8).as_pointer()
            self._type_ops_type.set_body(
                ir.IntType(64),
                ir.IntType(64),
                ir.IntType(8),
                pointer,
                pointer,
                pointer,
                pointer,
                pointer,
                pointer,
                pointer,
                ir.IntType(8),
            )

    def _hash_function(self, name: str, result: ir.Type, *arguments: ir.Type) -> ir.Function:
        """Return a function of src/runtime/hash.c."""
        existing = self.module.globals.get(name)
        return existing or ir.Function(self.module, ir.FunctionType(result, arguments), name=name)

    def _hash_field_function(self) -> ir.Function:
        number = ir.IntType(64)
        return self._hash_function("sigil_hash_field", number, number, number)

    def _new_type_ops_function(self, name: str, return_type: ir.Type, arguments: tuple[ir.Type, ...]) -> ir.Function:
        # The name of a type says all that its values own, so the modules of a program share these two operations. The
        # others can call the methods of a class, and a module has only the methods of the classes that it can see.
        shared = name.endswith((".retain", ".release"))
        if self._module_name is not None and not shared:
            name = f"{module_codegen_prefix(self._module_name)}__{name}"
        existing = self.module.globals.get(name)
        if isinstance(existing, ir.Function):
            return existing
        function = ir.Function(self.module, ir.FunctionType(return_type, arguments), name=name)
        if shared:
            function.linkage = "linkonce_odr"
        if return_type == ir.IntType(1):
            # The C runtime calls these, and reads a whole byte.
            function.return_value.add_attribute("zeroext")
        return function

    @memoized_by_type
    def _type_ops_size(self, semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, UnionType):
            offset = 16
            for member in semantic_type.members:
                if member == COMPLEX:
                    offset = self._round_up(offset, 8) + 16
                elif union_member_inline(member):
                    offset = self._round_up(offset, self._type_ops_alignment(member)) + self._type_ops_size(member)
            return self._round_up(offset, 8)
        if self._protocol_value_type(semantic_type):
            return 16
        if isinstance(semantic_type, FunctionType):
            return 16
        if isinstance(semantic_type, ArrayType):
            return 8
        if isinstance(semantic_type, OptionType):
            return self._round_up(1, self._type_ops_alignment(semantic_type.inner)) + self._type_ops_size(
                semantic_type.inner
            )
        if isinstance(semantic_type, ResultType):
            offset = 1
            for variant in (semantic_type.success, semantic_type.error):
                offset = self._round_up(offset, self._type_ops_alignment(variant)) + self._type_ops_size(variant)
            return self._round_up(offset, self._type_ops_alignment(semantic_type))
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                return 8
            offset = 0
            for element in semantic_type.elements:
                alignment = self._type_ops_alignment(element)
                offset = self._round_up(offset, alignment) + self._type_ops_size(element)
            return max(1, self._round_up(offset, self._type_ops_alignment(semantic_type)))
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            offset = 0
            for _, _, field_type in self._stored_fields(self._record_layout_name(semantic_type)):  # type: ignore[attr-defined]
                offset = self._round_up(offset, self._type_ops_alignment(field_type)) + self._type_ops_size(field_type)
            return self._round_up(offset, self._type_ops_alignment(semantic_type))
        if semantic_type == STRING:
            return 8
        if semantic_type in {BOOL, BYTE, INT8}:
            return 1
        if semantic_type == NONE:
            return 1
        if semantic_type in {INT32, CHAR, FLOAT32}:
            return 4
        return 8

    @memoized_by_type
    def _type_ops_alignment(self, semantic_type: SemanticType) -> int:
        if self._protocol_value_type(semantic_type):
            return 8
        if isinstance(semantic_type, ArrayType):
            return 8
        if isinstance(semantic_type, OptionType):
            return max(1, self._type_ops_alignment(semantic_type.inner))
        if isinstance(semantic_type, ResultType):
            return max(self._type_ops_alignment(semantic_type.success), self._type_ops_alignment(semantic_type.error))
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                return 8
            return max((self._type_ops_alignment(element) for element in semantic_type.elements), default=1)
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return max(
                (
                    self._type_ops_alignment(stored)
                    for _, _, stored in self._stored_fields(self._record_layout_name(semantic_type))  # type: ignore[attr-defined]
                ),
                default=1,
            )
        if semantic_type in {BOOL, BYTE, INT8}:
            return 1
        if semantic_type == NONE:
            return 1
        if semantic_type in {INT32, CHAR, FLOAT32}:
            return 4
        return 8

    @staticmethod
    def _round_up(value: int, alignment: int) -> int:
        return (value + alignment - 1) // alignment * alignment

    def _type_ops_llvm_type(self, semantic_type: SemanticType) -> ir.Type:
        if isinstance(semantic_type, UnionType):
            return self._llvm_type(semantic_type)
        if self._protocol_value_type(semantic_type):
            return self._llvm_type(semantic_type)
        if isinstance(semantic_type, FunctionType):
            return self._llvm_type(semantic_type)
        if semantic_type == COMPLEX:
            return self._llvm_type(COMPLEX)
        if semantic_type == STRING:
            return ir.IntType(8).as_pointer()
        if semantic_type in {BOOL, BYTE, INT8}:
            return ir.IntType(8)
        if semantic_type == CHAR:
            return ir.IntType(32)
        if semantic_type == NONE:
            return ir.IntType(8)
        if semantic_type == INT32:
            return ir.IntType(32)
        if semantic_type == INT64:
            return ir.IntType(64)
        if semantic_type == FLOAT32:
            return ir.FloatType()
        if isinstance(semantic_type, ArrayType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, RangeType):
            return self._llvm_type(semantic_type)
        if isinstance(semantic_type, OptionType):
            return ir.LiteralStructType([ir.IntType(1), self._type_ops_llvm_type(semantic_type.inner)])
        if isinstance(semantic_type, ResultType):
            return self._llvm_type(semantic_type)
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                return ir.IntType(8).as_pointer()
            return ir.LiteralStructType(
                [self._type_ops_llvm_type(element) for element in semantic_type.elements] or [ir.IntType(8)]
            )
        if isinstance(semantic_type, (CollectionType, MapType, ClassType, IteratorType, HandleType)) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return self._record_llvm_type(semantic_type)
        return ir.DoubleType()
