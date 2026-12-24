"""What it takes to keep or to release a value of each type."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    COMPLEX,
    FunctionType,
    GenericType,
    HandleType,
    MapType,
    OptionType,
    RangeType,
    ResultType,
    STRING,
    RecordType,
    TupleType,
    UnionType,
    IteratorType,
)
from src.codegen.statements.ownership.shared import memoized_by_type
from src.codegen.union_typeops import union_inline_index, union_member_inline


class ManagedValuesCodegenMixin:
    """Retains and releases the counted parts of a value."""

    def _managed_runtime(self, semantic_type, operation: str):
        if isinstance(semantic_type, TupleType) and semantic_type.variadic:
            name = f"sigil_tuple_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, IteratorType):
            name = f"sigil_iterator_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, HandleType):
            name = f"{semantic_type.runtime}_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, RangeType):
            name = f"sigil_range_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, ArrayType):
            name = f"sigil_array_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, CollectionType):
            if not semantic_type.name.startswith(("list[", "set[")):
                return None
            kind = "set" if semantic_type.name.startswith("set[") else "list"
            name = f"sigil_{kind}_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, MapType):
            name = f"sigil_map_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif self._protocol_value_type(semantic_type):
            name = f"sigil_protocol_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
        elif isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            return None
        elif isinstance(semantic_type, (ClassType, GenericType)):
            name = f"sigil_class_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, FunctionType):
            name = f"sigil_closure_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif semantic_type == STRING:
            name = f"sigil_string_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        else:
            return None
        return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)

    def _union_member_managed_handle(self, semantic_type) -> bool:
        return (
            semantic_type == STRING
            or isinstance(semantic_type, (MapType, HandleType))
            or isinstance(semantic_type, CollectionType)
            and semantic_type.name.startswith(("list[", "set["))
            or isinstance(semantic_type, TupleType)
            and semantic_type.variadic
            or isinstance(semantic_type, ClassType)
            and semantic_type.name != "PipelineError"
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, ClassType)
        )

    def _union_member_owned(self, semantic_type) -> bool:
        return self._union_member_managed_handle(semantic_type) or (
            semantic_type != COMPLEX
            and union_member_inline(semantic_type)
            and self._managed_value_needs_traversal(semantic_type)
        )

    def _dispatch_union_managed(self, value, semantic_type, operation, builder) -> None:
        if any(self._union_member_owned(member) for member in semantic_type.members):
            builder.call(self._union_managed_helper(semantic_type, operation), (value,))

    def _union_managed_helper(self, semantic_type, operation):
        """Emit one shared function per union and operation, so each cleanup site stays a single call."""
        function = self._new_type_ops_function(
            f".sigil.union.{semantic_type}.{operation}", ir.VoidType(), (self._llvm_type(semantic_type),)
        )
        if function.blocks:
            return function
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        saved = self._builder
        self._builder = builder
        try:
            self._emit_union_managed_chain(function.args[0], semantic_type, operation, builder)
            builder.ret_void()
        finally:
            self._builder = saved
        return function

    def _emit_union_managed_chain(self, value, semantic_type, operation, builder) -> None:
        tag = builder.extract_value(value, 0)
        payload = builder.extract_value(value, 1)
        for index, member in enumerate(semantic_type.members):
            if not self._union_member_owned(member):
                continue
            active = builder.function.append_basic_block(f"union_managed_{operation}")
            done = builder.function.append_basic_block(f"union_managed_{operation}_done")
            matches = builder.icmp_unsigned("==", tag, ir.Constant(tag.type, index))
            builder.cbranch(matches, active, done)
            builder.position_at_end(active)
            if union_member_inline(member):
                child = builder.extract_value(value, union_inline_index(semantic_type, member))
                if operation == "retain":
                    self._retain_managed(child, member, builder)
                else:
                    self._release_managed(child, member)
            else:
                pointer = builder.inttoptr(payload, ir.IntType(8).as_pointer())
                builder.call(self._managed_runtime(member, operation), (pointer,))
            builder.branch(done)
            builder.position_at_end(done)

    def _retain_managed(self, value, semantic_type, builder=None) -> None:
        """Retain a managed value when its runtime supports it."""
        builder = builder or self._builder
        if isinstance(semantic_type, UnionType):
            self._dispatch_union_managed(value, semantic_type, "retain", builder)
            return
        if self._shares_ownership_code(semantic_type):
            self._call_ownership(value, semantic_type, "retain", builder)
            return
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                runtime = self._managed_runtime(semantic_type, "retain")
                builder.call(runtime, (value,))
                return
            for index, element_type in enumerate(semantic_type.elements):
                self._retain_managed(
                    builder.extract_value(value, index, name="tuple_element_to_retain"), element_type, builder
                )
            return
        if isinstance(semantic_type, (IteratorType, HandleType)):
            runtime = self._managed_runtime(semantic_type, "retain")
            builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, ArrayType):
            runtime = self._managed_runtime(semantic_type, "retain")
            builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            for _, index, field_type in self._stored_fields(layout_name):  # type: ignore[attr-defined]
                self._retain_managed(builder.extract_value(value, index), field_type, builder)
            return
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "retain")
            if self._managed_value_needs_traversal(semantic_type.inner):
                present = builder.extract_value(value, 0, name="option_present")
                payload = builder.extract_value(value, 1, name="option_payload")
                retain_block = builder.function.append_basic_block("retain_option_payload")
                continue_block = builder.function.append_basic_block("after_retain_option_payload")
                builder.cbranch(present, retain_block, continue_block)
                builder.position_at_end(retain_block)
                self._retain_managed(payload, semantic_type.inner, builder)
                builder.branch(continue_block)
                builder.position_at_end(continue_block)
                return
            if runtime is None:
                return
            present = builder.extract_value(value, 0, name="option_present")
            payload = builder.extract_value(value, 1, name="option_payload")
            retain_block = builder.function.append_basic_block("retain_option")
            continue_block = builder.function.append_basic_block("after_retain_option")
            builder.cbranch(present, retain_block, continue_block)
            builder.position_at_end(retain_block)
            if self._protocol_value_type(semantic_type.inner):
                payload_data = builder.extract_value(payload, 0, name="option_protocol_data_to_retain")
                payload_witness = builder.bitcast(
                    builder.extract_value(payload, 1, name="option_protocol_witness_to_retain"),
                    ir.IntType(8).as_pointer(),
                )
                builder.call(runtime, (payload_data, payload_witness))
            elif isinstance(semantic_type.inner, FunctionType):
                payload = builder.extract_value(payload, 1, name="option_callable_environment_to_retain")
            elif isinstance(semantic_type.inner, (ClassType, GenericType, RangeType)):
                payload = builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                builder.call(runtime, (payload,))
            builder.branch(continue_block)
            builder.position_at_end(continue_block)
            return
        if isinstance(semantic_type, ResultType):
            self._dispatch_result_arm(
                value, semantic_type, lambda child, kind: self._retain_managed(child, kind, builder), "retain", builder
            )
            return
        runtime = self._managed_runtime(semantic_type, "retain")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = builder.extract_value(value, 1, name="closure_environment_to_retain")
            builder.call(runtime, (value,))
            return
        if self._protocol_value_type(semantic_type):
            witness = builder.bitcast(builder.extract_value(value, 1), ir.IntType(8).as_pointer())
            builder.call(runtime, (builder.extract_value(value, 0), witness))
            return
        if isinstance(semantic_type, (ClassType, GenericType, RangeType)):
            value = builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_retain")
        builder.call(runtime, (value,))

    def _release_managed(self, value, semantic_type) -> None:
        """Release a managed value when its runtime supports it."""
        if isinstance(semantic_type, UnionType):
            self._dispatch_union_managed(value, semantic_type, "release", self._builder)
            return
        if self._shares_ownership_code(semantic_type):
            self._call_ownership(value, semantic_type, "release")
            return
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                runtime = self._managed_runtime(semantic_type, "release")
                self._builder.call(runtime, (value,))
                return
            for index, element_type in enumerate(semantic_type.elements):
                self._release_managed(
                    self._builder.extract_value(value, index, name="tuple_element_to_release"), element_type
                )
            return
        if isinstance(semantic_type, (IteratorType, HandleType)):
            runtime = self._managed_runtime(semantic_type, "release")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, ArrayType):
            runtime = self._managed_runtime(semantic_type, "release")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            for _, index, field_type in self._stored_fields(layout_name):  # type: ignore[attr-defined]
                self._release_managed(self._builder.extract_value(value, index), field_type)
            return
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "release")
            if self._managed_value_needs_traversal(semantic_type.inner):
                present = self._builder.extract_value(value, 0, name="option_present")
                payload = self._builder.extract_value(value, 1, name="option_payload")
                release_block = self._builder.function.append_basic_block("release_option_payload")
                continue_block = self._builder.function.append_basic_block("after_release_option_payload")
                self._builder.cbranch(present, release_block, continue_block)
                self._builder.position_at_end(release_block)
                self._release_managed(payload, semantic_type.inner)
                self._builder.branch(continue_block)
                self._builder.position_at_end(continue_block)
                return
            if runtime is None:
                return
            present = self._builder.extract_value(value, 0, name="option_present")
            payload = self._builder.extract_value(value, 1, name="option_payload")
            release_block = self._builder.function.append_basic_block("release_option")
            continue_block = self._builder.function.append_basic_block("after_release_option")
            self._builder.cbranch(present, release_block, continue_block)
            self._builder.position_at_end(release_block)
            if self._protocol_value_type(semantic_type.inner):
                payload_data = self._builder.extract_value(payload, 0, name="option_protocol_data_to_release")
                payload_witness = self._builder.bitcast(
                    self._builder.extract_value(payload, 1, name="option_protocol_witness_to_release"),
                    ir.IntType(8).as_pointer(),
                )
                self._builder.call(runtime, (payload_data, payload_witness))
            elif isinstance(semantic_type.inner, FunctionType):
                payload = self._builder.extract_value(payload, 1, name="option_callable_environment_to_release")
            elif isinstance(semantic_type.inner, (ClassType, GenericType, RangeType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return
        if isinstance(semantic_type, ResultType):
            self._dispatch_result_arm(value, semantic_type, self._release_managed, "release")
            return
        runtime = self._managed_runtime(semantic_type, "release")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = self._builder.extract_value(value, 1, name="closure_environment_to_release")
            self._builder.call(runtime, (value,))
            return
        if self._protocol_value_type(semantic_type):
            witness = self._builder.bitcast(self._builder.extract_value(value, 1), ir.IntType(8).as_pointer())
            self._builder.call(runtime, (self._builder.extract_value(value, 0), witness))
            return
        if isinstance(semantic_type, (ClassType, GenericType, RangeType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_release")
        self._builder.call(runtime, (value,))

    @memoized_by_type
    def _managed_value_needs_traversal(self, semantic_type) -> bool:
        if isinstance(semantic_type, UnionType):
            return any(self._union_member_owned(member) for member in semantic_type.members)
        if isinstance(semantic_type, OptionType):
            return self._managed_runtime(
                semantic_type.inner, "release"
            ) is not None or self._managed_value_needs_traversal(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return any(
                self._managed_runtime(variant, "release") is not None or self._managed_value_needs_traversal(variant)
                for variant in (semantic_type.success, semantic_type.error)
            )
        if isinstance(semantic_type, TupleType):
            return any(
                self._managed_runtime(element, "release") is not None or self._managed_value_needs_traversal(element)
                for element in semantic_type.elements
            )
        return isinstance(semantic_type, ArrayType) or (
            isinstance(semantic_type, (RecordType, GenericType))
            and (isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType))
        )
