"""Emit shared loop body control and resume steps for handler clauses."""

from dataclasses import replace

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import BOOL, INT32, INT64
from src.parser.schema import ASTNode, ASTType

from .support import ClauseLoopSupportCPSCodegenMixin


class ClauseLoopBodyCPSCodegenMixin(ClauseLoopSupportCPSCodegenMixin):
    def _emit_cps_iterative_resume(self, statement, runner, request, environment):
        pointer = ir.IntType(8).as_pointer()
        zero = ir.Constant(ir.IntType(32), 0)
        clone, release, _ = self._cps_clause_runtime()
        operation_type = self._cps_clause_operation_type
        argument_node = statement.children[0]
        argument = self._cps_resume_value(argument_node, operation_type)
        self._cps_retain_resumed_argument(argument, operation_type, argument_node)
        copied = self._builder.call(clone, (request,))
        prefix = self._builder.bitcast(copied, ir.LiteralStructType((pointer, pointer)).as_pointer())
        callback = self._builder.load(self._builder.gep(prefix, (zero, ir.Constant(ir.IntType(32), 1))))
        callback_type = ir.FunctionType(runner.function_type.return_type, (pointer, argument.type))
        resumed = self._builder.call(self._builder.bitcast(callback, callback_type.as_pointer()), (copied, argument))
        routed = self._builder.call(runner, (resumed, environment) if environment is not None else (resumed,))
        self._builder.call(release, (copied,))
        return routed

    def _cps_bind_iterative_resume(self, statement, routed):
        """Finish a resume step that completed in place: bind the resumed result or drop it."""
        value = self._builder.extract_value(routed, 1)
        if statement.type == ASTType.RESUME_EXPRESSION:
            self._cps_clause_release(value, self._cps_clause_result_type)
            return
        destination = self._node_semantic_type(statement)
        if value.type != self._llvm_type(destination):
            value = self._coerce_option_payload(value, destination, source_type=self._cps_clause_result_type)
        slot = self._entry_alloca(value.type, statement.value.name)
        self._builder.store(value, slot)
        self._locals[statement.value.name] = slot
        self._local_semantic_types[statement.value.name] = destination

    def _cps_clause_loop_exit(self, statement, on_break, on_continue, managed_names, owned_names):
        callback = on_break if statement.type == ASTType.BREAK_STATEMENT else on_continue
        return callback(managed_names, owned_names)

    def _emit_cps_iterative_loop_control(self, statement, done, advance):
        if statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
            self._builder.branch(done if statement.type == ASTType.BREAK_STATEMENT else advance)
            return
        first, second = self._cps_conditional_arms(statement)
        function = self._builder.function
        taken = function.append_basic_block("loop_control_taken")
        alternate = function.append_basic_block("loop_control_else")
        following = function.append_basic_block("loop_control_next")
        self._builder.cbranch(self._emit_expression(first.value), taken, alternate)
        for block, arm in ((taken, first), (alternate, second)):
            self._builder.position_at_end(block)
            for child in arm.children:
                if child.type == ASTType.ASSIGNMENT_EXPRESSION:
                    self._emit_assignment(child)
                elif child.type == ASTType.CALL_EXPRESSION:
                    self._emit_expression(child)
                else:
                    self._emit_cps_iterative_loop_control(child, done, advance)
                if self._builder.block.is_terminated:
                    break
            if not self._builder.block.is_terminated:
                self._builder.branch(following)
        self._builder.position_at_end(following)

    def _emit_cps_iterative_conditional_steps(self, statements, advance, done, resume, pending, suspend):
        function = self._builder.function

        def release_owned(owned):
            for name in reversed(owned):
                self._cps_clause_release(self._builder.load(self._locals[name]), self._local_semantic_types[name])

        def emit_steps(steps, target, suffix, owned=(), scope_start=0):
            if not steps:
                release_owned(owned[scope_start:])
                self._builder.branch(target)
                return
            child, remaining = steps[0], steps[1:]
            if child.type == ASTType.CONDITIONAL_STATEMENT:
                arms = self._cps_conditional_arms(child)
                taken = function.append_basic_block("loop_branch_taken")
                skipped = function.append_basic_block("loop_branch_skipped")
                merge = function.append_basic_block("loop_branch_merge")
                self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
                for arm, block in zip(arms, (taken, skipped), strict=True):
                    self._builder.position_at_end(block)
                    emit_steps(arm.children, merge, [*remaining, *suffix], owned, len(owned))
                self._builder.position_at_end(merge)
                emit_steps(remaining, target, suffix, owned, scope_start)
                return
            if self._cps_clause_returned_resume(child):
                # The staged return releases the scope's values and leaves the loop.
                suspend([child], owned)
                return
            if child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
                release_owned(owned)
                self._builder.branch(done if child.type == ASTType.BREAK_STATEMENT else advance)
                return
            if self._cps_clause_perform_statement_supported(child):
                suspend([child, *self._cps_rename_shadowed(remaining), *suffix], owned)
                return
            if self._cps_clause_perform_binding_supported(child):
                name = child.value.name
                if name in self._locals:
                    renamed = f".sigil.loop.branch.{len(self.module.globals)}.{name}"
                    binding = ASTNode(
                        child.type,
                        replace(child.value, name=renamed),
                        child.children,
                        child.token,
                        dict(child.metadata),
                    )
                    self._synthetic_node_types[id(binding)] = self._node_semantic_type(child)
                    remaining = self._cps_rename_scope(remaining, name, renamed)
                    child, name = binding, renamed
                kind = self._node_semantic_type(child)
                if (kind in {BOOL, INT32, INT64} or self._cps_owned_value_type(kind)) and (
                    self._cps_clause_immediate_condition(child.children[0])
                ):
                    saved_locals, saved_types = self._locals, self._local_semantic_types
                    self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
                    result = self._emit_expression(child.children[0])
                    value = self._builder.extract_value(result, 1)
                    slot = self._entry_alloca(value.type, name)
                    self._builder.store(value, slot)
                    self._locals[name] = slot
                    self._local_semantic_types[name] = kind
                    child_owned = (*owned, name) if self._cps_clause_owns(kind) else owned
                    emit_steps(remaining, target, suffix, child_owned, scope_start)
                    self._locals, self._local_semantic_types = saved_locals, saved_types
                    return
                suspend([child, *self._cps_rename_shadowed(remaining), *suffix], owned)
                return
            if self._cps_clause_pure_binding(child) and child.value.name not in self._locals:
                saved_locals, saved_types = self._locals, self._local_semantic_types
                self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
                kind = self._emit_cps_clause_pure_binding(child)
                child_owned = (*owned, child.value.name) if self._cps_clause_owns(kind) else owned
                emit_steps(remaining, target, suffix, child_owned, scope_start)
                self._locals, self._local_semantic_types = saved_locals, saved_types
                return
            if child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                routed = resume(child.children[0])
                completed = function.append_basic_block("resume_bound")
                suspended = function.append_basic_block("resume_bind_pending")
                self._builder.cbranch(
                    self._builder.icmp_unsigned(
                        "==", self._builder.extract_value(routed, 0), ir.Constant(ir.IntType(8), 0)
                    ),
                    completed,
                    suspended,
                )
                self._builder.position_at_end(suspended)
                pending([child, *self._cps_rename_shadowed(remaining), *suffix], routed, owned)
                self._builder.position_at_end(completed)
                saved_locals, saved_types = self._locals, self._local_semantic_types
                self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
                # The completed resume hands its result to the binding, which releases it with its scope.
                self._cps_bind_iterative_resume(child, routed)
                kind = self._local_semantic_types[child.value.name]
                child_owned = (*owned, child.value.name) if self._cps_clause_owns(kind) else owned
                emit_steps(remaining, target, suffix, child_owned, scope_start)
                self._locals, self._local_semantic_types = saved_locals, saved_types
                return
            if child.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(child)
            elif child.type == ASTType.CALL_EXPRESSION:
                self._emit_expression(child)
            else:
                routed = resume(child)
                completed = function.append_basic_block("resume_completed")
                suspended = function.append_basic_block("resume_pending")
                self._builder.cbranch(
                    self._builder.icmp_unsigned(
                        "==", self._builder.extract_value(routed, 0), ir.Constant(ir.IntType(8), 0)
                    ),
                    completed,
                    suspended,
                )
                self._builder.position_at_end(suspended)
                pending([child, *self._cps_rename_shadowed(remaining), *suffix], routed, owned)
                self._builder.position_at_end(completed)
                self._cps_clause_release(self._builder.extract_value(routed, 1), self._cps_clause_result_type)
            emit_steps(remaining, target, suffix, owned, scope_start)

        emit_steps(statements, advance, [])
