"""CPS iteration over native cursors with typed PipelineError results."""

from llvmlite import ir

from src.analyzer.types import INT64, ClassType, IteratorType, ResultType
from src.parser.schema import ASTType

from .quiet import QuietLoopCPSCodegenMixin


class IteratorCPSCodegenMixin(QuietLoopCPSCodegenMixin):
    def _cps_loop_binding_types(self, types, iterators):
        return {**(types or {}), **{item.value: self._node_semantic_type(item) for item in iterators}}

    def _cps_iterator_loop_supported(self, loop, names, result_type, types=None):
        iterators = loop.value if isinstance(loop.value, list) else ()
        if len(iterators) not in {1, 2} or len(loop.children) <= len(iterators):
            return False
        iterable = loop.children[len(iterators)]
        semantic_type = self._node_semantic_type(iterable)
        bindings = [iterator.value for iterator in iterators]
        return (
            isinstance(result_type, ResultType)
            and isinstance(result_type.error, ClassType)
            and result_type.error.name == "PipelineError"
            and iterable.type == ASTType.IDENTIFIER
            and isinstance(semantic_type, IteratorType)
            and (self._cps_scalar_type(semantic_type.element) or self._cps_managed_result_type(semantic_type.element))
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

    def _emit_cps_iterator_error(self, iterator, function, cleanup, parent_frame):
        pointer = ir.IntType(8).as_pointer()
        error_runtime = self.module.globals.get("sigil_pipeline_error") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_pipeline_error"
        )
        error = self._builder.call(error_runtime, (iterator,))
        outcome_type = function.function_type.return_type
        result_type = outcome_type.elements[1]
        value = ir.Constant(result_type, None)
        value = self._builder.insert_value(value, ir.Constant(ir.IntType(8), 0), 0)
        value = self._builder.insert_value(value, self._builder.bitcast(error, result_type.elements[2]), 2)
        self._emit_cps_sequence_return(value, None, cleanup, parent_frame, outcome_type)

    def _emit_cps_iterator_loop(
        self, loop, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
    ):
        integer = ir.IntType(64)
        pointer = ir.IntType(8).as_pointer()
        names = tuple(self._locals)
        types = {name: self._local_semantic_types[name] for name in names}
        values = tuple(self._builder.load(self._locals[name]) for name in names)
        iterators = loop.value
        iterable = loop.children[len(iterators)]
        iterator_type = self._node_semantic_type(iterable)
        loop_function = ir.Function(
            self.module,
            ir.FunctionType(function.function_type.return_type, (integer, pointer, *[value.type for value in values])),
            name=f"{function.name}.effect.loop.iterator.{len(self.module.globals)}",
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
            self._local_semantic_types[index_name] = INT64
            carried = dict(self._locals)
            head = loop_function.append_basic_block("effect_iterator_head")
            self._builder.branch(head)
            self._builder.position_at_end(head)
            index = self._builder.load(index_slot)
            cursor = self._builder.load(self._locals[iterable.value])
            element_type = iterator_type.element
            element = self._entry_alloca(self._collection_element_llvm_type(element_type), "effect.iterator.element")
            next_runtime = self.module.globals.get("sigil_iterator_next") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_iterator_next"
            )
            status = self._builder.call(next_runtime, (cursor, self._void_pointer(element)))
            body = loop_function.append_basic_block("effect_iterator_body")
            failed = loop_function.append_basic_block("effect_iterator_error")
            completed = loop_function.append_basic_block("effect_iterator_done")
            other = loop_function.append_basic_block("effect_iterator_status")
            self._builder.cbranch(self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 1)), body, other)
            loop_locals = self._locals.copy()
            loop_types = self._local_semantic_types.copy()
            loop_tracking = self._save_managed_tracking()
            self._builder.position_at_end(other)
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", status, ir.Constant(ir.IntType(8), 2)), failed, completed
            )
            self._builder.position_at_end(failed)
            self._emit_cps_iterator_error(cursor, function, cleanup, loop_function.args[1])
            self._builder.position_at_end(completed)
            self._locals = loop_locals.copy()
            self._local_semantic_types = loop_types.copy()
            self._restore_managed_tracking(tuple(items.copy() for items in loop_tracking))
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
            self._locals = loop_locals.copy()
            self._local_semantic_types = loop_types.copy()
            self._restore_managed_tracking(tuple(items.copy() for items in loop_tracking))
            self._locals[index_name] = index_slot
            self._local_semantic_types[index_name] = INT64
            iteration_tracking = self._cleanup_snapshot()
            item = self._builder.load(element)
            if self._llvm_type(element_type) == ir.IntType(1):
                item = self._builder.trunc(item, ir.IntType(1))
            for iterator, value, semantic_type in zip(
                iterators,
                (index, item)[-len(iterators) :],
                (INT64, element_type)[-len(iterators) :],
                strict=True,
            ):
                slot = self._entry_alloca(value.type, iterator.value)
                self._builder.store(value, slot)
                self._locals[iterator.value] = slot
                self._local_semantic_types[iterator.value] = semantic_type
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
