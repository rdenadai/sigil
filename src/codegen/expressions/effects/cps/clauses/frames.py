"""Frames that keep a suspended handler clause and bind its result."""

from llvmlite import ir

from src.codegen.expressions.effects.worklist import CLONE, RELEASE
from src.codegen.ffi import compiler_c_function


class ClauseFrameCPSCodegenMixin:
    def _cps_clause_runtime(self):
        pointer = ir.IntType(8).as_pointer()
        action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
        clone = self.module.globals.get("sigil_effect_frame_clone_inside") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, pointer.as_pointer(), ir.IntType(64))),
            name="sigil_effect_frame_clone_inside",
        )
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        allocate = self.module.globals.get("sigil_effect_frame_new_owned") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(64), action, action)),
            name="sigil_effect_frame_new_owned",
        )
        return clone, release, allocate

    def _cps_clause_frame(self, fields, owned_indices, name):
        """Allocate a frame that owns the frames at `owned_indices`."""
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        zero = ir.Constant(integer, 0)
        frame_type = self._effect_frame_type(value.type for value in fields)
        action_type = ir.FunctionType(ir.VoidType(), (pointer,))
        callbacks = []
        saved_builder = self._builder
        try:
            for suffix, action in (("retain", CLONE), ("release", RELEASE)):
                callback = ir.Function(self.module, action_type, name=f"{name}.{suffix}")
                callback.linkage = "private"
                self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
                frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
                slots = [self._builder.gep(frame, (zero, ir.Constant(integer, index))) for index in owned_indices]
                self._emit_cps_frame_actions([(self._builder.load(slot), slot, action) for slot in slots])
                self._builder.ret_void()
                callbacks.append(callback)
        finally:
            self._builder = saved_builder
        source = self._entry_alloca(frame_type, name)
        value = ir.Constant(frame_type, None)
        for index, field in enumerate(fields):
            value = self._builder.insert_value(value, field, index)
        self._builder.store(value, source)
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(frame_type.as_pointer(), None), (ir.Constant(integer, 1),)), ir.IntType(64)
        )
        return self._builder.call(
            self._cps_clause_runtime()[2], (self._builder.bitcast(source, pointer), size, *callbacks)
        ), frame_type

    def _emit_cps_clause_bind(
        self,
        step,
        environment,
        continuation,
        argument_types,
        operation_type,
        selector=None,
        operations=(),
        abort_continuation=None,
    ):
        """Run `continuation` with the value of `step`, now or after the operation that `step` waits for.

        `operations` are the ones that have this layout, when no selector has checked the operation before.
        """
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        zero = ir.Constant(integer, 0)
        child_outcome_type = step.type
        outcome_type = continuation.function_type.return_type
        name = f".sigil.effect.clause.bind.{len(self.module.globals)}"
        binder = ir.Function(self.module, ir.FunctionType(outcome_type, (child_outcome_type, pointer)), name=name)
        resume = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, self._result_payload_llvm_type(operation_type))),
            name=f"{name}.resume",
        )
        binder.linkage = resume.linkage = "private"
        clone, release, _ = self._cps_clause_runtime()
        prefix_type = ir.LiteralStructType((pointer, pointer, *[self._llvm_type(kind) for kind in argument_types]))
        frame_type = ir.LiteralStructType(
            (pointer, pointer, *[self._llvm_type(kind) for kind in argument_types], pointer, pointer)
        )
        child_index = 2 + len(argument_types)
        env_index = child_index + 1
        saved_builder = self._builder
        try:
            self._builder = ir.IRBuilder(resume.append_basic_block("entry"))
            frame = self._builder.bitcast(resume.args[0], frame_type.as_pointer())
            child = self._builder.load(self._builder.gep(frame, (zero, ir.Constant(integer, child_index))))
            env_slot = self._builder.gep(frame, (zero, ir.Constant(integer, env_index)))
            captured_env = self._builder.load(env_slot)
            child_frame = self._builder.bitcast(child, prefix_type.as_pointer())
            callback = self._builder.load(self._builder.gep(child_frame, (zero, ir.Constant(integer, 1))))
            child_callback = ir.FunctionType(child_outcome_type, (pointer, resume.args[1].type))
            invoked = self._builder.call(
                self._builder.bitcast(callback, child_callback.as_pointer()), (child, resume.args[1])
            )
            completed = resume.append_basic_block("child_completed")
            pending = resume.append_basic_block("child_pending")
            dispatch = resume.append_basic_block("child_dispatch")
            self._builder.cbranch(
                self._builder.icmp_unsigned(
                    "!=", self._builder.extract_value(invoked, 0), ir.Constant(ir.IntType(8), 1)
                ),
                completed,
                pending,
            )
            self._builder.position_at_end(completed)
            self._builder.call(release, (child,))
            self._builder.store(
                ir.Constant(pointer, None), self._builder.gep(frame, (zero, ir.Constant(integer, child_index)))
            )
            self._builder.branch(dispatch)
            self._builder.position_at_end(pending)
            self._builder.branch(dispatch)
            self._builder.position_at_end(dispatch)
            self._builder.store(ir.Constant(pointer, None), env_slot)
            routed = self._builder.call(selector or binder, (invoked, captured_env))
            self._builder.ret(routed)

            self._builder = ir.IRBuilder(binder.append_basic_block("entry"))
            tag = self._builder.extract_value(binder.args[0], 0)
            done = binder.append_basic_block("done")
            other = binder.append_basic_block("other")
            self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)), done, other)
            self._builder.position_at_end(done)
            value = self._builder.extract_value(binder.args[0], 1)
            continued = self._builder.call(continuation, (binder.args[1], value))
            self._builder.call(release, (binder.args[1],))
            self._builder.ret(continued)

            self._builder.position_at_end(other)
            aborted = binder.append_basic_block("aborted")
            suspended = binder.append_basic_block("suspended")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)), aborted, suspended
            )
            self._builder.position_at_end(aborted)
            self._builder.call(release, (binder.args[1],))
            if child_outcome_type == outcome_type:
                self._builder.ret(binder.args[0])
            elif abort_continuation is not None:
                converted = self._builder.call(
                    abort_continuation, (ir.Constant(pointer, None), self._builder.extract_value(binder.args[0], 1))
                )
                self._builder.ret(self._builder.insert_value(converted, ir.Constant(ir.IntType(8), 2), 0))
            else:
                trap = self.module.globals.get("llvm.trap") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                )
                self._builder.call(trap, ())
                self._builder.unreachable()
            self._builder.position_at_end(suspended)
            child = self._builder.extract_value(binder.args[0], 2)
            prefix = self._builder.bitcast(child, prefix_type.as_pointer())
            operation = self._builder.load(self._builder.gep(prefix, (zero, zero)))
            if operations:
                self._emit_cps_operation_check(operation, operations)
            arguments = tuple(
                self._builder.load(self._builder.gep(prefix, (zero, ir.Constant(integer, index))))
                for index in range(2, child_index)
            )
            frame, _ = self._cps_clause_frame(
                (operation, self._builder.bitcast(resume, pointer), *arguments, child, binder.args[1]),
                (child_index, env_index),
                f"{name}.frame",
            )
            result = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(result, frame, 2))
        finally:
            self._builder = saved_builder
        return self._builder.call(binder, (step, environment))

    def _emit_cps_operation_check(self, operation, expected):
        """Stop the program at an operation outside `expected`: its arguments have a layout that is not known here."""
        known = self._builder.function.append_basic_block("operation_known")
        for effect, method in expected:
            following = self._builder.function.append_basic_block("operation_next")
            order = self._builder.call(
                self._cps_dispatch_strcmp(), (operation, self._effect_operation_name(effect, method))
            )
            self._builder.cbranch(self._builder.icmp_signed("==", order, order.type(0)), known, following)
            self._builder.position_at_end(following)
        self._emit_cps_dispatch_trap()
        self._builder.position_at_end(known)

    def _emit_cps_clause_select(self, step, environment, continuation, layouts, *, abort_continuation=None):
        kinds = list(dict.fromkeys(layouts.values()))
        if len(kinds) == 1:
            argument_types, operation_type = kinds[0]
            return self._emit_cps_clause_bind(
                step,
                environment,
                continuation,
                argument_types,
                operation_type,
                operations=layouts,
                abort_continuation=abort_continuation,
            )
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        zero = ir.Constant(integer, 0)
        selector = ir.Function(
            self.module,
            ir.FunctionType(continuation.function_type.return_type, (step.type, pointer)),
            name=f".sigil.effect.clause.select.{len(self.module.globals)}",
        )
        selector.linkage = "private"
        saved_builder = self._builder
        self._builder = ir.IRBuilder(selector.append_basic_block("entry"))
        try:
            tag = self._builder.extract_value(selector.args[0], 0)
            pending = selector.append_basic_block("pending")
            finished = selector.append_basic_block("finished")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), pending, finished
            )
            self._builder.position_at_end(finished)
            argument_types, operation_type = kinds[0]
            self._builder.ret(
                self._emit_cps_clause_bind(
                    selector.args[0],
                    selector.args[1],
                    continuation,
                    argument_types,
                    operation_type,
                    abort_continuation=abort_continuation,
                )
            )
            self._builder.position_at_end(pending)
            child = self._builder.extract_value(selector.args[0], 2)
            prefix = self._builder.bitcast(child, ir.LiteralStructType((pointer, pointer)).as_pointer())
            operation = self._builder.load(self._builder.gep(prefix, (zero, zero)))
            strcmp = compiler_c_function(self.module, "strcmp")
            for (effect, method), (argument_types, operation_type) in layouts.items():
                expected = self._effect_operation_name(effect, method)
                matches = self._builder.icmp_signed("==", self._builder.call(strcmp, (operation, expected)), zero)
                matched = selector.append_basic_block("matched")
                skipped = selector.append_basic_block("next_operation")
                self._builder.cbranch(matches, matched, skipped)
                self._builder.position_at_end(matched)
                self._builder.ret(
                    self._emit_cps_clause_bind(
                        selector.args[0],
                        selector.args[1],
                        continuation,
                        argument_types,
                        operation_type,
                        selector=selector,
                        abort_continuation=abort_continuation,
                    )
                )
                self._builder.position_at_end(skipped)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()
        finally:
            self._builder = saved_builder
        return self._builder.call(selector, (step, environment))
