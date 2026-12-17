"""Lower condition-driven handler clause loops across suspension."""

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import BOOL, NONE
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .body import ClauseLoopBodyCPSCodegenMixin


class ClauseConditionLoopCPSCodegenMixin(ClauseLoopBodyCPSCodegenMixin):
    def _emit_cps_clause_condition_loop_stage(
        self,
        statement,
        suffix,
        runner,
        request,
        layouts,
        *,
        owns_request,
        handler_environment,
        managed_names,
        owned_names,
    ):
        pointer = ir.IntType(8).as_pointer()
        captures = [
            (name, self._builder.load(slot), kind)
            for name, slot in self._locals.items()
            if (kind := self._local_semantic_types.get(name)) is not None
        ]
        shared_names = self._cps_shared_capture_names()
        name = f".sigil.effect.clause.condition.loop.{len(self.module.globals)}"
        function_type = ir.FunctionType(
            runner.function_type.return_type,
            (pointer, pointer, *(value.type for _, value, _ in captures)),
        )
        owned = ir.Function(self.module, function_type, name=f"{name}.owned")
        borrowed = ir.Function(self.module, function_type, name=f"{name}.borrowed")
        owned.linkage = borrowed.linkage = "private"
        request_key, environment_key = f"{name}.request", f"{name}.environment"
        resume_positions = [
            index for index, child in enumerate(statement.children) if self._cps_clause_loop_resume(child) is not None
        ]
        nested_resume = any(self._cps_clause_nested_resume(child) for child in statement.children)
        immediate_condition = statement.value is not None and self._cps_clause_immediate_condition(statement.value)
        # A loop with an immediate condition runs in place. Binding a managed resume value there takes the branch
        # steps, which release what they bind.
        nested_resume = nested_resume or (
            immediate_condition
            and any(
                child.type != ASTType.RESUME_EXPRESSION
                and self._cps_clause_loop_resume(child) is not None
                and not self._cps_scalar_type(self._node_semantic_type(child))
                for child in statement.children
            )
        )
        # As in clause loops over an iterable, only a nested resume or an immediate condition runs in place.
        iterative = (
            (nested_resume or immediate_condition)
            and (
                statement.value is None
                and nested_resume
                or statement.value is not None
                and (self._handle_computation_is_pure(statement.value) or immediate_condition)
            )
            and (bool(resume_positions) or nested_resume)
            and all(
                self._cps_clause_iterative_statement_supported(
                    child, shared_names, allow_control=True, allow_nested_resume=nested_resume
                )
                for child in statement.children
            )
        )
        if (
            nested_resume
            and not iterative
            and (statement.value is None or self._handle_computation_is_pure(statement.value) or immediate_condition)
        ):
            raise self._error("Continuation lowering requires an iterative conditional resume loop")
        if immediate_condition and not iterative:
            raise self._error("Continuation lowering requires an iterative effectful condition loop")
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_shared_handler = getattr(self, "_cps_shared_handler", None)
        saved_scope = self._cps_enter_runtime_scope()
        try:
            for function, owns_frame in ((owned, True), (borrowed, False)):
                self._cps_shared_handler = saved_shared_handler
                stage_managed = managed_names if owns_frame else managed_names | owned_names
                stage_owned = owned_names if owns_frame else frozenset()
                self._builder = ir.IRBuilder(function.append_basic_block("entry"))
                self._locals, self._local_semantic_types = {}, {}
                for offset, (capture, _, kind) in enumerate(captures, start=2):
                    slot = self._entry_alloca(function.args[offset].type, capture)
                    self._builder.store(function.args[offset], slot)
                    self._locals[capture] = slot
                    self._local_semantic_types[capture] = kind
                for local, value in ((request_key, function.args[0]), (environment_key, function.args[1])):
                    slot = self._entry_alloca(pointer, local)
                    self._builder.store(value, slot)
                    self._locals[local] = slot
                    self._local_semantic_types[local] = NONE
                environment = function.args[1] if handler_environment is not None else None
                self._cps_rebind_shared_captures(environment, shared_names)
                saved_names, saved_kinds = dict(self._locals), dict(self._local_semantic_types)

                def next_iteration(current_managed, current_owned):
                    capture_names = {capture for capture, _, _ in captures}
                    for local in current_owned - capture_names:
                        self._cps_clause_release(
                            self._builder.load(self._locals[local]), self._local_semantic_types[local]
                        )
                    return self._builder.call(
                        borrowed,
                        (
                            self._builder.load(self._locals[request_key]),
                            self._builder.load(self._locals[environment_key]),
                            *(self._builder.load(self._locals[capture]) for capture, _, _ in captures),
                        ),
                    )

                def break_loop(current_managed, current_owned):
                    return self._emit_cps_clause_stage(
                        suffix,
                        runner,
                        self._builder.load(self._locals[request_key]),
                        layouts,
                        owns_request=False,
                        managed_names=current_managed,
                        owned_names=current_owned,
                        handler_environment=(
                            self._builder.load(self._locals[environment_key]) if environment is not None else None
                        ),
                    )

                if (
                    statement.value is not None
                    and not self._handle_computation_is_pure(statement.value)
                    and not immediate_condition
                ):
                    name = f"{function.name}.predicate"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [statement.value])
                    identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.value.token)
                    self._synthetic_node_types[id(binding)] = BOOL
                    self._synthetic_node_types[id(identifier)] = BOOL
                    conditional = ASTNode(
                        ASTType.CONDITIONAL_STATEMENT,
                        children=[
                            ASTNode(ASTType.IF_STATEMENT, identifier, statement.children),
                            ASTNode(ASTType.ELSE_STATEMENT, children=list(suffix)),
                        ],
                    )
                    staged = self._cps_normalize_block([binding])[0]
                    result = self._emit_cps_clause_stage(
                        [*staged, conditional],
                        runner,
                        function.args[0],
                        layouts,
                        owns_request=owns_frame,
                        managed_names=stage_managed,
                        owned_names=stage_owned,
                        handler_environment=environment,
                        on_fallthrough=next_iteration,
                        on_continue=next_iteration,
                        on_break=break_loop,
                        loop_keys=(request_key, environment_key),
                    )
                    self._builder.ret(result)
                    continue

                body = function.append_basic_block("body")
                done = function.append_basic_block("done")
                condition = function.append_basic_block("condition") if iterative else None
                if condition is not None:
                    self._builder.branch(condition)
                    self._builder.position_at_end(condition)
                if statement.value is None:
                    self._builder.branch(body)
                else:
                    value = self._emit_expression(statement.value)
                    if immediate_condition:
                        value = self._builder.extract_value(value, 1, name="loop_condition")
                    self._builder.cbranch(value, body, done)
                self._builder.position_at_end(body)
                if iterative and nested_resume:

                    def resume(child):
                        return self._emit_cps_iterative_resume(child, runner, function.args[0], environment)

                    def pending(steps, routed, owned):
                        result = self._emit_cps_clause_stage(
                            steps,
                            runner,
                            function.args[0],
                            layouts,
                            owns_request=owns_frame,
                            managed_names=stage_managed,
                            owned_names=stage_owned | frozenset(owned),
                            handler_environment=environment,
                            on_fallthrough=next_iteration,
                            on_continue=next_iteration,
                            on_break=break_loop,
                            loop_keys=(request_key, environment_key),
                            precomputed_resume=routed,
                        )
                        self._builder.ret(result)

                    def suspend(steps, owned):
                        pending(steps, None, owned)

                    self._emit_cps_iterative_conditional_steps(
                        statement.children, condition, done, resume, pending, suspend
                    )
                elif iterative:
                    for index, child in enumerate(statement.children):
                        if (
                            child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                            and self._cps_clause_loop_resume(child) is None
                        ):
                            call = child.children[0]
                            call_step = self._emit_expression(call)
                            completed = function.append_basic_block("call_completed")
                            pending_call = function.append_basic_block("call_pending")
                            self._builder.cbranch(
                                self._builder.icmp_unsigned(
                                    "==", self._builder.extract_value(call_step, 0), ir.Constant(ir.IntType(8), 0)
                                ),
                                completed,
                                pending_call,
                            )
                            self._builder.position_at_end(pending_call)
                            result = self._emit_cps_clause_call_stage(
                                child,
                                statement.children[index + 1 :],
                                runner,
                                function.args[0],
                                layouts,
                                owns_request=owns_frame,
                                handler_environment=environment,
                                managed_names=stage_managed,
                                owned_names=stage_owned,
                                on_fallthrough=next_iteration,
                                on_break=break_loop,
                                loop_keys=(request_key, environment_key),
                                precomputed_step=call_step,
                            )
                            self._builder.ret(result)
                            self._builder.position_at_end(completed)
                            result_value = self._builder.extract_value(call_step, 1)
                            destination = self._node_semantic_type(child)
                            if result_value.type != self._llvm_type(destination):
                                result_value = self._coerce_option_payload(
                                    result_value, destination, source_type=self._node_semantic_type(call)
                                )
                            result_slot = self._entry_alloca(result_value.type, child.value.name)
                            self._builder.store(result_value, result_slot)
                            self._locals[child.value.name] = result_slot
                            self._local_semantic_types[child.value.name] = destination
                            continue
                        if child.type == ASTType.ASSIGNMENT_EXPRESSION:
                            self._emit_assignment(child)
                            continue
                        if child.type == ASTType.CALL_EXPRESSION:
                            self._emit_expression(child)
                            continue
                        if child.type in {
                            ASTType.BREAK_STATEMENT,
                            ASTType.CONTINUE_STATEMENT,
                            ASTType.CONDITIONAL_STATEMENT,
                        }:
                            self._emit_cps_iterative_loop_control(child, done, condition)
                            if self._builder.block.is_terminated:
                                break
                            continue
                        routed = self._emit_cps_iterative_resume(
                            self._cps_clause_loop_resume(child), runner, function.args[0], environment
                        )
                        completed = function.append_basic_block("resume_completed")
                        pending = function.append_basic_block("resume_pending")
                        self._builder.cbranch(
                            self._builder.icmp_unsigned(
                                "==", self._builder.extract_value(routed, 0), ir.Constant(ir.IntType(8), 0)
                            ),
                            completed,
                            pending,
                        )
                        self._builder.position_at_end(pending)
                        result = self._emit_cps_clause_stage(
                            statement.children[index:],
                            runner,
                            function.args[0],
                            layouts,
                            owns_request=owns_frame,
                            managed_names=stage_managed,
                            owned_names=stage_owned,
                            handler_environment=environment,
                            on_fallthrough=next_iteration,
                            on_continue=next_iteration,
                            on_break=break_loop,
                            loop_keys=(request_key, environment_key),
                            precomputed_resume=routed,
                        )
                        self._builder.ret(result)
                        self._builder.position_at_end(completed)
                        self._cps_bind_iterative_resume(child, routed)
                    if not self._builder.block.is_terminated:
                        self._builder.branch(condition)
                else:
                    result = self._emit_cps_clause_stage(
                        statement.children,
                        runner,
                        function.args[0],
                        layouts,
                        owns_request=owns_frame,
                        managed_names=stage_managed,
                        owned_names=stage_owned,
                        handler_environment=environment,
                        on_fallthrough=next_iteration,
                        on_continue=next_iteration,
                        on_break=break_loop,
                        loop_keys=(request_key, environment_key),
                    )
                    self._builder.ret(result)
                self._builder.position_at_end(done)
                self._locals, self._local_semantic_types = saved_names, saved_kinds
                result = self._emit_cps_clause_stage(
                    suffix,
                    runner,
                    function.args[0],
                    layouts,
                    owns_request=owns_frame,
                    managed_names=stage_managed,
                    owned_names=stage_owned,
                    handler_environment=environment,
                )
                self._builder.ret(result)
        finally:
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._cps_shared_handler = saved_shared_handler
        result = self._builder.call(
            owned if owns_request else borrowed,
            (request, handler_environment or ir.Constant(pointer, None), *(value for _, value, _ in captures)),
        )
        if not owns_request:
            for local in owned_names:
                self._cps_clause_release(self._builder.load(self._locals[local]), self._local_semantic_types[local])
        return result
