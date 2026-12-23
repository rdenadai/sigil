"""Emit shared loop body control and resume steps for handler clauses."""

from dataclasses import replace

from src.analyzer.types import BOOL, INT32, INT64
from src.parser.schema import ASTNode, ASTType

from .support import ClauseLoopSupportCPSCodegenMixin


class ClauseLoopBodyCPSCodegenMixin(ClauseLoopSupportCPSCodegenMixin):
    def _cps_clause_own_assigned(self, nodes, captures, shared_names, managed, owned):
        """Acquire the borrowed captures that `nodes` assign, and return the managed and owned names.

        A loop function that borrows its captures holds copies of them. Assigning one releases the value it
        replaces, which still belongs to the caller unless the function has a reference of its own.
        """
        assigned = {
            node.children[0].value
            for node in self._nodes(nodes)
            if node.type == ASTType.ASSIGNMENT_EXPRESSION and node.children[0].type == ASTType.IDENTIFIER
        } - set(shared_names)
        names = {name for name, _, kind in captures if name in assigned & managed and self._cps_clause_owns(kind)}
        for name in sorted(names):
            slot = self._locals[name]
            value = self._cps_clause_acquire(self._builder.load(slot), self._local_semantic_types[name])
            self._builder.store(value, slot)
        return managed - names, owned | names

    def _cps_clause_release_loop_frame(self, owned, request):
        """Release what a loop function still owns once the iteration or the suffix it called has returned."""
        for name in sorted(owned):
            self._cps_clause_release(self._builder.load(self._locals[name]), self._local_semantic_types[name])
        if request is not None:
            self._builder.call(self._cps_clause_runtime()[1], (request,))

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
                if self._cps_clause_native_match(child):
                    self._cps_clause_step(child, None)
                elif child.type == ASTType.ASSIGNMENT_EXPRESSION:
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

    def _emit_cps_iterative_conditional_steps(self, statements, advance, done, suspend):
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
            if self._cps_clause_native_match(child):
                self._cps_clause_step(child, None)
                emit_steps(remaining, target, suffix, owned, scope_start)
                return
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
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = self._node_semantic_type(child)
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
            if child.type not in {ASTType.ASSIGNMENT_EXPRESSION, ASTType.CALL_EXPRESSION}:
                # A resume is staged like a perform: the computation it continues runs from the handler's
                # dispatch loop, so a long computation does not nest one native call per resume.
                suspend([child, *self._cps_rename_shadowed(remaining), *suffix], owned)
                return
            if child.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(child)
            else:
                self._emit_expression(child)
            emit_steps(remaining, target, suffix, owned, scope_start)

        emit_steps(statements, advance, [])
