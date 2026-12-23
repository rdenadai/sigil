"""Loops over strings and materialized collections, carrying live locals."""

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import (
    BOOL,
    CHAR,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    GenericType,
    RecordType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTType

from .iterators import IteratorCPSCodegenMixin


class SequenceLoopCPSCodegenMixin(IteratorCPSCodegenMixin):
    def _cps_string_loop_supported(self, loop, names, result_type, types=None):
        iterators = loop.value if isinstance(loop.value, list) else ()
        if len(iterators) not in {1, 2} or len(loop.children) <= len(iterators):
            return False
        iterable = loop.children[len(iterators)]
        bindings = [iterator.value for iterator in iterators]
        return (
            iterable.type == ASTType.IDENTIFIER
            and self._node_semantic_type(iterable) == STRING
            and iterable.value in names
            and len(set(bindings)) == len(bindings)
            and not set(bindings) & names
            and self._cps_sequence_supported(
                loop.children[len(iterators) + 1 :],
                names | set(bindings),
                result_type=result_type,
                allow_fallthrough=True,
                allow_break=True,
                types=self._cps_loop_binding_types(types, iterators),
            )
        )

    def _emit_cps_string_loop(
        self, loop, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
    ):
        integer = ir.IntType(64)
        pointer = ir.IntType(8).as_pointer()
        names = tuple(self._locals)
        types = {name: self._local_semantic_types[name] for name in names}
        values = tuple(self._builder.load(self._locals[name]) for name in names)
        iterators = loop.value
        iterable_name = loop.children[len(iterators)].value
        text = self._builder.load(self._locals[iterable_name])
        loop_function = ir.Function(
            self.module,
            ir.FunctionType(
                function.function_type.return_type, (integer, pointer, integer, pointer, *(v.type for v in values))
            ),
            name=f"{function.name}.effect.loop.string.{len(self.module.globals)}",
        )
        loop_function.linkage = "private"
        index, frame, byte_offset, source, *local_values = loop_function.args
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options, saved_lists = self._option_locals, self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(loop_function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals, self._list_locals = [], []
        pending = self._cps_unattached_cleanups
        inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()
        if inherited:
            pending[id(frame)] = inherited
            self._cps_cleanup_joins.add(loop_function)
        try:
            for name, semantic_type, value in zip(names, types.values(), local_values, strict=True):
                slot = self._entry_alloca(value.type, name)
                self._builder.store(value, slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
                self._retain_managed(value, semantic_type)
                self._track_managed_local(slot, semantic_type)
            index_name = f"{loop_function.name}.index"
            index_slot = self._entry_alloca(integer, index_name)
            self._builder.store(index, index_slot)
            self._locals[index_name] = index_slot
            self._local_semantic_types[index_name] = INT64
            source_name = f"{loop_function.name}.source"
            source_slot = self._entry_alloca(pointer, source_name)
            self._builder.store(source, source_slot)
            self._locals[source_name] = source_slot
            self._local_semantic_types[source_name] = STRING
            self._retain_managed(source, STRING)
            self._track_managed_local(source_slot, STRING)
            # Capture the advanced offset with the ordinal in each continuation.
            offset_name = f"{loop_function.name}.byte_offset"
            offset_slot = self._entry_alloca(integer, offset_name)
            self._builder.store(byte_offset, offset_slot)
            self._locals[offset_name] = offset_slot
            self._local_semantic_types[offset_name] = INT64
            length_runtime = self.module.globals.get("sigil_string_scalar_length") or ir.Function(
                self.module, ir.FunctionType(integer, (pointer,)), name="sigil_string_scalar_length"
            )
            length = self._builder.call(length_runtime, (source,))
            carried = dict(self._locals)
            head = loop_function.append_basic_block("effect_string_head")
            self._builder.branch(head)
            self._builder.position_at_end(head)
            index = self._builder.load(index_slot)
            body = loop_function.append_basic_block("effect_string_body")
            completed = loop_function.append_basic_block("effect_string_done")
            self._builder.cbranch(self._builder.icmp_signed("<", index, length), body, completed)
            loop_locals = self._locals.copy()
            loop_types = self._local_semantic_types.copy()
            loop_tracking = self._save_managed_tracking()
            self._builder.position_at_end(completed)
            for name in (index_name, offset_name, source_name):
                del self._locals[name]
                del self._local_semantic_types[name]
            self._emit_cps_sequence(
                suffix,
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=frame,
                on_break=on_break,
                on_continue=on_continue,
            )
            self._builder.position_at_end(body)
            self._locals = loop_locals
            self._local_semantic_types = loop_types
            self._restore_managed_tracking(loop_tracking)
            iteration_tracking = self._cleanup_snapshot()
            scalar = self._entry_alloca(ir.IntType(32), "effect.string.scalar")
            self._emit_string_next_scalar(source, offset_slot, scalar)
            for iterator, value, semantic_type in zip(
                iterators,
                (index, self._builder.load(scalar))[-len(iterators) :],
                (INT64, CHAR)[-len(iterators) :],
                strict=True,
            ):
                slot = self._entry_alloca(value.type, iterator.value)
                self._builder.store(value, slot)
                self._locals[iterator.value] = slot
                self._local_semantic_types[iterator.value] = semantic_type

            def repeat(active_parent):
                following = self._checked_integer_operation(
                    "+", self._builder.load(self._locals[index_name]), ir.Constant(integer, 1)
                )
                if self._cps_loop_branch_back(quiet, active_parent, ((index_name, following),)):
                    return
                arguments = (
                    following,
                    self._cps_joined_frame(loop_function, active_parent),
                    self._builder.load(self._locals[offset_name]),
                    self._builder.load(self._locals[source_name]),
                    *(self._builder.load(self._locals[name]) for name in names),
                )
                result = self._builder.call(loop_function, arguments)
                self._release_cps_managed_locals()
                self._builder.ret(result)

            def break_loop(active_parent):
                self._cps_leave_loop_scope(names)
                self._emit_cps_sequence(
                    suffix,
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=active_parent,
                    on_break=on_break,
                    on_continue=on_continue,
                )

            previous, quiet = self._cps_enter_quiet_loop(loop_function, head, frame, carried, iteration_tracking)
            try:
                self._emit_cps_sequence(
                    loop.children[len(iterators) + 1 :],
                    function,
                    repeat,
                    cleanup=cleanup,
                    parent_frame=frame,
                    on_break=break_loop,
                    on_continue=repeat,
                )
            finally:
                self._cps_quiet_loop = previous
        finally:
            if inherited:
                pending.pop(id(frame), None)
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals, self._list_locals = saved_options, saved_lists
        result = self._builder.call(
            loop_function,
            (
                ir.Constant(integer, 0),
                parent_frame or ir.Constant(pointer, None),
                ir.Constant(integer, 0),
                text,
                *values,
            ),
        )
        self._release_cps_managed_locals()
        self._builder.ret(result)

    def _cps_is_collection_loop(self, loop):
        iterators = loop.value if isinstance(loop.value, list) else ()
        if len(iterators) not in {1, 2} or len(loop.children) <= len(iterators):
            return False
        iterable = loop.children[len(iterators)]
        collection = self._node_semantic_type(iterable)
        return (
            iterable.type == ASTType.IDENTIFIER
            and (
                isinstance(collection, ArrayType)
                or isinstance(collection, CollectionType)
                and collection.name.startswith(("list[", "set["))
            )
            and collection.element != NONE
            and (
                self._cps_scalar_type(collection.element)
                or self._supported_managed_effect_type(collection.element)
                or self._cps_loop_aggregate_element(collection.element)
            )
        )

    def _cps_loop_aggregate_element(self, element):
        """Report a tuple, record or union element that a loop binding can copy out of its collection."""
        base = element.base if isinstance(element, GenericType) else element
        return (
            isinstance(base, (TupleType, RecordType))
            and self._cps_supported_operation_result(element)
            or isinstance(element, UnionType)
            and self._cps_union_supported(element)
        )

    def _cps_collection_loop_supported(self, loop, names, result_type, types=None):
        if not self._cps_is_collection_loop(loop):
            return False
        iterators = loop.value
        iterable = loop.children[len(iterators)]
        bindings = [iterator.value for iterator in iterators]
        return (
            iterable.value in names
            and len(set(bindings)) == len(bindings)
            and not set(bindings) & names
            and self._cps_sequence_supported(
                loop.children[len(iterators) + 1 :],
                names | set(bindings),
                result_type=result_type,
                allow_fallthrough=True,
                allow_break=True,
                types=self._cps_loop_binding_types(types, iterators),
            )
        )

    def _emit_cps_collection_loop(
        self, loop, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
    ):
        integer = ir.IntType(32)
        pointer = ir.IntType(8).as_pointer()
        names = tuple(self._locals)
        types = {name: self._local_semantic_types[name] for name in names}
        values = tuple(self._builder.load(self._locals[name]) for name in names)
        iterators = loop.value
        iterable_name = loop.children[len(iterators)].value
        collection_type = self._node_semantic_type(loop.children[len(iterators)])
        element_type = collection_type.element
        collection_kind = (
            "array"
            if isinstance(collection_type, ArrayType)
            else "set"
            if collection_type.name.startswith("set[")
            else "list"
        )
        loop_function = ir.Function(
            self.module,
            ir.FunctionType(function.function_type.return_type, (integer, pointer, *[value.type for value in values])),
            name=f"{function.name}.effect.loop.{collection_kind}.{len(self.module.globals)}",
        )
        loop_function.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options, saved_lists = self._option_locals, self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(loop_function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals, self._list_locals = [], []
        pending = self._cps_unattached_cleanups
        inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()
        if inherited:
            pending[id(loop_function.args[1])] = inherited
            self._cps_cleanup_joins.add(loop_function)
        try:
            for name, semantic_type, value in zip(names, types.values(), loop_function.args[2:], strict=True):
                slot = self._entry_alloca(value.type, name)
                self._builder.store(value, slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
                self._retain_managed(value, semantic_type)
                self._track_managed_local(slot, semantic_type)
            index_name = f"{loop_function.name}.index"
            index_slot = self._entry_alloca(integer, index_name)
            self._builder.store(loop_function.args[0], index_slot)
            self._locals[index_name] = index_slot
            self._local_semantic_types[index_name] = INT32
            carried = dict(self._locals)
            head = loop_function.append_basic_block("effect_list_head")
            self._builder.branch(head)
            self._builder.position_at_end(head)
            index = self._builder.load(index_slot)
            collection = self._builder.load(self._locals[iterable_name])
            if collection_kind == "array":
                length = ir.Constant(integer, collection_type.length)
            else:
                length_name = f"sigil_{collection_kind}_len"
                length_runtime = self.module.globals.get(length_name) or ir.Function(
                    self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name=length_name
                )
                length = self._builder.trunc(self._builder.call(length_runtime, (collection,)), integer)
            body = loop_function.append_basic_block("effect_list_body")
            completed = loop_function.append_basic_block("effect_list_done")
            self._builder.cbranch(self._builder.icmp_signed("<", index, length), body, completed)
            loop_locals = self._locals.copy()
            loop_types = self._local_semantic_types.copy()
            loop_tracking = self._save_managed_tracking()
            self._builder.position_at_end(completed)
            del self._locals[index_name]
            del self._local_semantic_types[index_name]
            self._emit_cps_sequence(
                suffix,
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=loop_function.args[1],
                on_break=on_break,
                on_continue=on_continue,
            )
            self._builder.position_at_end(body)
            self._locals = loop_locals
            self._local_semantic_types = loop_types
            self._restore_managed_tracking(loop_tracking)
            self._locals[index_name] = index_slot
            self._local_semantic_types[index_name] = INT32
            iteration_tracking = self._cleanup_snapshot()
            get_name = f"sigil_{collection_kind}_get"
            get_runtime = self.module.globals.get(get_name) or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8), (pointer, ir.IntType(64), pointer)),
                name=get_name,
            )
            element = self._entry_alloca(self._collection_element_llvm_type(element_type), "effect.list.element")
            found = self._builder.call(
                get_runtime,
                (collection, self._builder.sext(index, ir.IntType(64)), self._void_pointer(element)),
            )
            if collection_kind == "array":
                self._trap_on_runtime_failure(found, "array_get")
            item = self._builder.load(element)
            if element_type == BOOL:
                item = self._builder.trunc(item, ir.IntType(1))
            for iterator, value, semantic_type in zip(
                iterators,
                (index, item)[-len(iterators) :],
                (INT32, element_type)[-len(iterators) :],
                strict=True,
            ):
                slot = self._entry_alloca(self._llvm_type(semantic_type), iterator.value)
                self._builder.store(value, slot)
                self._locals[iterator.value] = slot
                self._local_semantic_types[iterator.value] = semantic_type
                if self._supported_managed_effect_type(semantic_type) or self._cps_loop_aggregate_element(
                    semantic_type
                ):
                    # The runtime copies the element out of the collection, so the binding owns it.
                    self._track_managed_local(slot, semantic_type)

            def repeat(active_parent):
                following = self._checked_integer_operation(
                    "+", self._builder.load(self._locals[index_name]), ir.Constant(integer, 1)
                )
                if self._cps_loop_branch_back(quiet, active_parent, ((index_name, following),)):
                    return
                arguments = (
                    following,
                    self._cps_joined_frame(loop_function, active_parent),
                    *(self._builder.load(self._locals[name]) for name in names),
                )
                result = self._builder.call(loop_function, arguments)
                self._release_cps_managed_locals()
                self._builder.ret(result)

            def break_loop(active_parent):
                self._cps_leave_loop_scope(names)
                self._emit_cps_sequence(
                    suffix,
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=active_parent,
                    on_break=on_break,
                    on_continue=on_continue,
                )

            previous, quiet = self._cps_enter_quiet_loop(
                loop_function, head, loop_function.args[1], carried, iteration_tracking
            )
            try:
                self._emit_cps_sequence(
                    loop.children[len(iterators) + 1 :],
                    function,
                    repeat,
                    cleanup=cleanup,
                    parent_frame=loop_function.args[1],
                    on_break=break_loop,
                    on_continue=repeat,
                )
            finally:
                self._cps_quiet_loop = previous
        finally:
            if inherited:
                pending.pop(id(loop_function.args[1]), None)
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals, self._list_locals = saved_options, saved_lists
        result = self._builder.call(
            loop_function, (ir.Constant(integer, 0), parent_frame or ir.Constant(pointer, None), *values)
        )
        self._release_cps_managed_locals()
        self._builder.ret(result)
