"""TypeOps callbacks for scalar and complex values, including complex ownership."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir

from src.analyzer.types import (
    COMPLEX,
    GenericType,
    OptionType,
    RecordType,
    ResultType,
    STRING,
    SemanticType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTNode
from src.codegen.statements.ownership.shared import memoized_by_type
from src.codegen.ffi import compiler_c_function

if TYPE_CHECKING:
    from collections.abc import Callable


class ScalarTypeOpsCodegenMixin:
    if TYPE_CHECKING:
        _emit_type_ops_callbacks: Callable[[SemanticType], tuple[ir.Function, ...]]
        _hash_field_function: Callable[[], ir.Function]
        _new_type_ops_function: Callable[[str, ir.Type, tuple[ir.Type, ...]], ir.Function]
        _type_ops_llvm_type: Callable[[SemanticType], ir.Type]

    def _emit_scalar_type_ops(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        suffix = str(semantic_type)
        value_type = self._type_ops_llvm_type(semantic_type)
        pointer = ir.IntType(8).as_pointer()

        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        copy_builder = ir.IRBuilder(copy.append_basic_block("entry"))
        source = copy_builder.bitcast(copy.args[1], value_type.as_pointer())
        destination = copy_builder.bitcast(copy.args[0], value_type.as_pointer())
        copy_builder.store(copy_builder.load(source), destination)
        if semantic_type == STRING:
            retain_runtime = self.module.globals.get("sigil_string_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_string_retain"
            )
            copy_builder.call(retain_runtime, (copy_builder.load(source),))
        copy_builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,))
        retain_builder = ir.IRBuilder(retain.append_basic_block("entry"))
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_string_retain"
            )
            retain_builder.call(
                runtime, (retain_builder.load(retain_builder.bitcast(retain.args[0], value_type.as_pointer())),)
            )
        retain_builder.ret_void()
        release = self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,))
        release_builder = ir.IRBuilder(release.append_basic_block("entry"))
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_string_release"
            )
            release_builder.call(
                runtime, (release_builder.load(release_builder.bitcast(release.args[0], value_type.as_pointer())),)
            )
        release_builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        ir.IRBuilder(freeze.append_basic_block("entry")).ret(ir.Constant(ir.IntType(1), 1))

        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        equal_builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = equal_builder.load(equal_builder.bitcast(equal.args[0], value_type.as_pointer()))
        right = equal_builder.load(equal_builder.bitcast(equal.args[1], value_type.as_pointer()))
        predicate = "oeq" if isinstance(value_type, (ir.FloatType, ir.DoubleType)) else "=="
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_equals") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_string_equals"
            )
            comparison = equal_builder.icmp_unsigned(
                "!=", equal_builder.call(runtime, (left, right)), ir.Constant(ir.IntType(8), 0)
            )
        else:
            comparison = (
                equal_builder.fcmp_ordered(predicate, left, right)
                if predicate == "oeq"
                else equal_builder.icmp_unsigned("==", left, right)
            )
        equal_builder.ret(comparison)
        hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_hash") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name="sigil_string_hash"
            )
            result = hash_builder.call(runtime, (value,))
        elif isinstance(value_type, (ir.FloatType, ir.DoubleType)):
            bits = hash_builder.bitcast(value, ir.IntType(32 if isinstance(value_type, ir.FloatType) else 64))
            result = hash_builder.zext(bits, ir.IntType(64)) if isinstance(value_type, ir.FloatType) else bits
            zero = ir.Constant(value_type, 0.0)
            result = hash_builder.select(
                hash_builder.fcmp_ordered("==", value, zero), ir.Constant(ir.IntType(64), 0), result
            )
        else:
            result = hash_builder.zext(value, ir.IntType(64)) if value.type.width < 64 else value
        hash_builder.ret(result)
        return copy, retain, release, freeze, equal, hash_function

    def _emit_complex_type_ops(self) -> tuple[ir.Function, ...]:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._llvm_type(COMPLEX)
        copy = self._new_type_ops_function(f".sigil.typeops.{COMPLEX}.copy", ir.VoidType(), (pointer, pointer))
        builder = ir.IRBuilder(copy.append_basic_block("entry"))
        source = builder.bitcast(copy.args[1], value_type.as_pointer())
        destination = builder.bitcast(copy.args[0], value_type.as_pointer())
        source_value = builder.load(source)
        empty_block = copy.append_basic_block("empty")
        allocate_block = copy.append_basic_block("allocate")
        builder.cbranch(
            builder.icmp_unsigned("==", source_value, ir.Constant(value_type, None)), empty_block, allocate_block
        )
        builder.position_at_end(empty_block)
        builder.store(ir.Constant(value_type, None), destination)
        builder.ret_void()
        builder.position_at_end(allocate_block)
        malloc = compiler_c_function(self.module, "malloc")
        allocation = builder.call(malloc, (ir.Constant(ir.IntType(64), 16),), name="complex_copy_allocation")
        allocation_failed = builder.icmp_unsigned("==", allocation, ir.Constant(pointer, None))
        failure_block = copy.append_basic_block("allocation_failure")
        success_block = copy.append_basic_block("allocation_succeeded")
        builder.cbranch(allocation_failed, failure_block, success_block)
        failure_builder = ir.IRBuilder(failure_block)
        self._emit_out_of_memory(failure_builder)  # type: ignore[attr-defined]
        builder.position_at_end(success_block)
        copied_value = builder.bitcast(allocation, self._complex_type.as_pointer())
        builder.store(builder.load(source_value), copied_value)
        builder.store(copied_value, destination)
        builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{COMPLEX}.retain", ir.VoidType(), (pointer,))
        builder = ir.IRBuilder(retain.append_basic_block("entry"))
        # A complex value has no reference count: a second owner of the slot gets a copy of its own.
        builder.call(copy, (retain.args[0], retain.args[0]))
        builder.ret_void()
        release = self._new_type_ops_function(f".sigil.typeops.{COMPLEX}.release", ir.VoidType(), (pointer,))
        builder = ir.IRBuilder(release.append_basic_block("entry"))
        complex_pointer = builder.load(builder.bitcast(release.args[0], value_type.as_pointer()))
        free = compiler_c_function(self.module, "free")
        builder.call(free, (builder.bitcast(complex_pointer, pointer),))
        builder.ret_void()
        freeze = self._new_type_ops_function(f".sigil.typeops.{COMPLEX}.freeze", ir.IntType(1), (pointer,))
        ir.IRBuilder(freeze.append_basic_block("entry")).ret(ir.Constant(ir.IntType(1), 1))

        equal = self._new_type_ops_function(f".sigil.typeops.{COMPLEX}.equal", ir.IntType(1), (pointer, pointer))
        builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left_pointer = builder.load(builder.bitcast(equal.args[0], value_type.as_pointer()))
        right_pointer = builder.load(builder.bitcast(equal.args[1], value_type.as_pointer()))
        left = builder.load(left_pointer)
        right = builder.load(right_pointer)
        real_equal = builder.fcmp_ordered("==", builder.extract_value(left, 0), builder.extract_value(right, 0))
        imag_equal = builder.fcmp_ordered("==", builder.extract_value(left, 1), builder.extract_value(right, 1))
        builder.ret(builder.and_(real_equal, imag_equal))

        hash_function = self._new_type_ops_function(f".sigil.typeops.{COMPLEX}.hash", ir.IntType(64), (pointer,))
        builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        complex_pointer = builder.load(builder.bitcast(hash_function.args[0], value_type.as_pointer()))
        value = builder.load(complex_pointer)
        real_bits = builder.bitcast(builder.extract_value(value, 0), ir.IntType(64))
        imag_bits = builder.bitcast(builder.extract_value(value, 1), ir.IntType(64))
        zero = ir.Constant(ir.DoubleType(), 0.0)
        real_bits = builder.select(
            builder.fcmp_ordered("==", builder.extract_value(value, 0), zero), ir.Constant(ir.IntType(64), 0), real_bits
        )
        imag_bits = builder.select(
            builder.fcmp_ordered("==", builder.extract_value(value, 1), zero), ir.Constant(ir.IntType(64), 0), imag_bits
        )
        result: ir.Value = ir.Constant(ir.IntType(64), 0)
        for bits in (real_bits, imag_bits):
            result = builder.call(self._hash_field_function(), (result, bits))
        builder.ret(result)
        return copy, retain, release, freeze, equal, hash_function

    @memoized_by_type
    def _type_ops_contains_complex(self, semantic_type: SemanticType) -> bool:
        if semantic_type == COMPLEX:
            return True
        if isinstance(semantic_type, OptionType):
            return self._type_ops_contains_complex(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return self._type_ops_contains_complex(semantic_type.success) or self._type_ops_contains_complex(
                semantic_type.error
            )
        if isinstance(semantic_type, TupleType):
            return any(self._type_ops_contains_complex(item) for item in semantic_type.elements)
        if isinstance(semantic_type, UnionType):
            # A complex member is stored inline by value, so only nested complex pointers count.
            return any(item != COMPLEX and self._type_ops_contains_complex(item) for item in semantic_type.members)
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            layout = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
            return any(
                self._type_ops_contains_complex(field)
                for field in self._record_field_types[layout].values()  # type: ignore[attr-defined]
            )
        return False

    def _snapshot_typeops_value(self, value: ir.Value, semantic_type: SemanticType, builder: ir.IRBuilder) -> ir.Value:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._llvm_type(semantic_type)
        source = (
            self._entry_alloca(value_type, "complex_copy_source")
            if builder is self._builder
            else builder.alloca(value_type, name="complex_copy_source")
        )
        destination = (
            self._entry_alloca(value_type, "complex_copy_destination")
            if builder is self._builder
            else builder.alloca(value_type, name="complex_copy_destination")
        )
        builder.store(value, source)
        callbacks = self._emit_type_ops_callbacks(semantic_type)
        builder.call(callbacks[0], (builder.bitcast(destination, pointer), builder.bitcast(source, pointer)))
        return builder.load(destination)

    def _release_typeops_value(
        self, value: ir.Value, semantic_type: SemanticType, builder: ir.IRBuilder | None = None
    ) -> None:
        builder = builder or self._builder
        pointer = ir.IntType(8).as_pointer()
        slot = (
            self._entry_alloca(self._llvm_type(semantic_type), "complex_release_value")
            if builder is self._builder
            else builder.alloca(self._llvm_type(semantic_type), name="complex_release_value")
        )
        builder.store(value, slot)
        callbacks = self._emit_type_ops_callbacks(semantic_type)
        builder.call(callbacks[2], (builder.bitcast(slot, pointer),))

    def _mark_owned_typeops_result(self, node: ASTNode, value: ir.Value) -> ir.Value:
        semantic_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        if self._type_ops_contains_complex(semantic_type) and value.type == self._llvm_type(semantic_type):
            node.metadata["owned_typeops_result"] = True
            self._track_expression_temporary(value, semantic_type)
        else:
            node.metadata.pop("owned_typeops_result", None)
        return value

    def _copy_complex_value(self, value: ir.Value, builder: ir.IRBuilder | None = None) -> ir.Value:
        return self._snapshot_typeops_value(value, COMPLEX, builder or self._builder)  # type: ignore[attr-defined]

    def _release_complex_value(self, value: ir.Value, builder: ir.IRBuilder | None = None) -> None:
        self._release_typeops_value(value, COMPLEX, builder)
