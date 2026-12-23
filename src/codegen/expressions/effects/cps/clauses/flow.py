"""Resume a handler clause after an outer handler completes its operation."""

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, EffectSymbol
from src.analyzer.types import (
    BOOL,
    INT32,
    NONE,
    FunctionType,
    OptionType,
    PrimitiveType,
    ResultType,
    TupleType,
    UnionType,
    can_assign,
)
from src.parser.schema import ASTNode, ASTType

from .calls import ClauseCallCPSCodegenMixin
from .frames import ClauseFrameCPSCodegenMixin
from .loops import ClauseLoopCPSCodegenMixin
from .performs import ClausePerformCPSCodegenMixin


class ClauseFlowCPSCodegenMixin(
    ClauseLoopCPSCodegenMixin, ClauseCallCPSCodegenMixin, ClausePerformCPSCodegenMixin, ClauseFrameCPSCodegenMixin
):
    def _cps_clause_value_supported(self, argument, expected_type):
        argument_type = self._node_semantic_type(argument)
        return (self._handle_computation_is_pure(argument) or self._cps_pure_record_literal(argument)) and (
            argument_type == expected_type
            or (isinstance(expected_type, OptionType) or isinstance(expected_type, PrimitiveType))
            and can_assign(expected_type, argument_type)
            or isinstance(expected_type, UnionType)
            and self._cps_runtime_result_type(expected_type)
            and can_assign(expected_type, argument_type)
            or isinstance(expected_type, TupleType)
            and argument.type == ASTType.TUPLE_LITERAL
            and can_assign(expected_type, argument_type)
        )

    def _cps_clause_conditional_arms(self, statement, remainder=()):
        arms = self._cps_conditional_arms(statement)
        if arms is not None and remainder and not arms[1].children:
            arms = arms[0], ASTNode(ASTType.ELSE_STATEMENT, children=list(remainder))
        return arms

    def _cps_clause_conditional_supported(self, statement, result_type, operation_type, remainder=()):
        arms = self._cps_clause_conditional_arms(statement, remainder)
        if (
            arms is None
            or self._node_semantic_type(arms[0].value) != BOOL
            or not self._handle_computation_is_pure(arms[0].value)
        ):
            return False
        for arm in arms:
            if not arm.children or any(
                not self._cps_clause_branch_step_supported(child, result_type, operation_type)
                for child in arm.children[:-1]
            ):
                return False
            returned = arm.children[-1]
            if returned.type == ASTType.CONDITIONAL_STATEMENT:
                if not self._cps_clause_conditional_supported(returned, result_type, operation_type):
                    return False
                continue
            if returned.type not in {ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION} or not returned.children:
                return False
            action = returned.children[0] if returned.type == ASTType.RETURN_STATEMENT else returned
            expression = (
                action.children[0] if action.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION} else action
            )
            expected = operation_type if action.type == ASTType.RESUME_EXPRESSION else result_type
            if not self._cps_clause_value_supported(expression, expected):
                return False
        return True

    def _cps_clause_branch_step_supported(self, statement, result_type, operation_type):
        if statement.type == ASTType.DESTRUCTURING_DECLARATION:
            return (
                len(statement.children) == 2
                and self._type_ops_contains_complex(self._node_semantic_type(statement.children[0]))
                and self._cps_supported_operation_result(self._node_semantic_type(statement.children[0]))
                and self._handle_computation_is_pure(statement.children[0])
            )
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} and statement.children:
            initial = statement.children[0]
            if self._node_semantic_type(statement) != result_type:
                return False
            if initial.type == ASTType.RESUME_EXPRESSION:
                return self._cps_clause_binding_supported(statement, result_type, operation_type)
            return (
                self._cps_scalar_type(result_type)
                and self._node_semantic_type(initial) == result_type
                and self._handle_computation_is_pure(initial)
            )
        return (
            self._cps_clause_pure_assert(statement)
            or self._cps_clause_scalar_assignment(statement)
            or self._effect_builtin_statement_is_pure(statement)
            or statement.type == ASTType.CALL_EXPRESSION
            and self._handle_computation_is_pure(statement)
        )

    def _cps_clause_return_match(self, statement):
        return (
            statement.type == ASTType.RETURN_STATEMENT
            and bool(statement.children)
            and statement.children[0].type == ASTType.MATCH_EXPRESSION
        )

    def _cps_clause_binding_supported(self, statement, result_type, operation_type):
        initial = statement.children[0]
        if initial.type == ASTType.RESUME_EXPRESSION:
            argument = initial.children[0]
            argument_type = self._node_semantic_type(argument)
            return self._cps_clause_value_supported(argument, operation_type) or (
                self._handle_computation_is_pure(argument)
                and self._llvm_type(argument_type) == self._llvm_type(operation_type)
            )
        return (
            self._cps_scalar_type(result_type)
            and self._node_semantic_type(statement) == result_type
            and self._handle_computation_is_pure(initial)
        )

    def _cps_clause_step(self, statement, resume_with):
        if statement.type == ASTType.RESUME_EXPRESSION:
            value = resume_with(statement.children[0])
            self._cps_clause_release(value, self._node_semantic_type(statement))
        elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
            self._emit_assignment(statement)
        elif statement.type == ASTType.ASSERT_STATEMENT:
            self._emit_assert(statement)
        elif statement.type == ASTType.FOR_STATEMENT:
            self._emit_for(statement, self._builder.function.name)
        elif statement.type == ASTType.LOOP_STATEMENT:
            self._emit_loop(statement, self._builder.function.name)
        elif statement.type == ASTType.MATCH_STATEMENT:
            # Clause lowering may have made the subject, and a plain match reads its type from the analysis.
            self._cps_clause_value_type(statement.value, self._node_semantic_type(statement.value))
            self._emit_match_statement(statement, self._builder.function.name)
        elif statement.type == ASTType.CONDITIONAL_STATEMENT:
            self._emit_conditional(statement, self._builder.function.name)
        elif statement.type == ASTType.TRY_STATEMENT:
            self._emit_cps_clause_native_try(statement)
        else:
            self._emit_effect_discarded(statement)

    def _emit_cps_clause_native_try(self, statement):
        """Run a `try` whose `catch` takes every error in place, with the types of the clause, not of its function."""
        result_type = self._cps_clause_result_type
        previous_type = getattr(self, "_current_return_type", None)
        self._current_return_type = result_type if isinstance(result_type, ResultType) else None
        snapshot, scope = self._cleanup_snapshot(), self._save_local_scope()
        try:
            self._emit_try_statement(statement, self._builder.function.name, cleanup=True)
            self._release_tracked_since(snapshot)
        finally:
            self._discard_tracked_since(snapshot)
            self._restore_local_scope(scope)
            self._current_return_type = previous_type

    def _cps_clause_operation_layouts(self, signature, clause):
        """Describe every operation that can be pending when a clause resumes.

        The clause's own operations belong to outer handlers, so the handled
        computation's signature does not list them.
        """
        layouts = {
            (name, operation): (parameters, returned)
            for name in sorted(signature.effects - {"Blocking"})
            for operation, (parameters, returned) in self._effect_symbol(name).operations.items()
        }
        for name in sorted(self._cps_clause_outward_effects(clause.children) - signature.effects - {"Blocking"}):
            for operation, (parameters, returned) in self._effect_symbol(name).operations.items():
                if all(self._cps_supported_operation_result(kind) for kind in (*parameters, returned)):
                    layouts[name, operation] = (parameters, returned)
        return layouts

    def _cps_clause_outward_effects(self, statements):
        effects = set()
        pending = list(statements)
        while pending:
            node = pending.pop()
            if node.type == ASTType.PERFORM_EXPRESSION:
                effects.add(str(node.metadata.get("resolved_effect", node.value[0])))
            elif node.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                called = self._cps_effectful_call(node)
                if called is not None:
                    effects |= called.effects
            elif node.type == ASTType.SAFE_MEMBER_EXPRESSION:
                access = node.metadata.get("safe_member_access")
                if access is not None and access.children:
                    effects |= self._cps_clause_safe_member_effects(access.children[0])
            nested = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
            pending.extend(child for child in (*nested, *node.children) if isinstance(child, ASTNode))
        return effects

    def _cps_clause_safe_member_effects(self, member):
        owner = self._method_owner_symbol(member)
        symbol = owner.methods.get(str(member.value)) if isinstance(owner, ClassSymbol) else None
        method = member.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        return method.effects if isinstance(method, FunctionType) else frozenset()

    def _cps_clause_flow_supported(self, clause, signature):
        statements = self._cps_clause_statements(clause)
        if len(statements) < 2:
            return False
        for name in signature.effects - {"Blocking"}:
            effect = self._effect_symbol(name)
            if not isinstance(effect, EffectSymbol) or any(
                not self._cps_supported_operation_result(result)
                or any(
                    parameter == NONE or not self._cps_supported_operation_result(parameter) for parameter in parameters
                )
                for parameters, result in effect.operations.values()
            ):
                return False
        bound = set(clause.value[2]) | set(clause.metadata.get("cps_bound_names", ())) | set(self._locals or {})
        for statement in statements[:-1]:
            if statement.type == ASTType.CALL_EXPRESSION:
                if not self._cps_clause_call_statement_supported(statement):
                    return False
            elif statement.type == ASTType.FOR_STATEMENT:
                if not self._cps_clause_native_loop(statement) and not self._cps_clause_loop_flow_supported(
                    statement, clause, bound
                ):
                    return False
            elif statement.type == ASTType.LOOP_STATEMENT:
                if not self._cps_clause_native_loop(statement) and not self._cps_clause_condition_loop_supported(
                    statement, clause, bound
                ):
                    return False
            elif statement.type == ASTType.RESUME_EXPRESSION:
                if not statement.children or not self._handle_computation_is_pure(statement.children[0]):
                    return False
            elif self._cps_clause_perform_binding_supported(statement):
                bound.add(statement.value.name)
                continue
            elif self._cps_clause_pure_binding(statement):
                bound.add(statement.value.name)
                continue
            elif self._cps_clause_simple_destructuring(statement):
                if statement.type == ASTType.DESTRUCTURING_DECLARATION:
                    bound.update(self._pattern_binding_names(statement.children[1]))
                continue
            elif self._cps_clause_perform_statement_supported(statement):
                continue
            elif self._cps_clause_assignment_supported(statement, bound) or self._cps_clause_pure_step(statement):
                continue
            elif statement.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} or (
                not statement.children or statement.children[0].type != ASTType.RESUME_EXPRESSION
            ):
                return False
            else:
                bound.add(statement.value.name)
        returned = statements[-1]
        if returned.metadata.get("cps_clause_fallthrough"):
            return True
        if not returned.children:
            return False
        if returned.type == ASTType.ABORT_EXPRESSION:
            return self._cps_clause_value_supported(returned.children[0], signature.returns)
        return returned.type == ASTType.RETURN_STATEMENT and (
            returned.children[0].type == ASTType.RESUME_EXPRESSION
            and self._handle_computation_is_pure(returned.children[0].children[0])
            or self._cps_clause_return_perform_supported(returned, signature.returns)
            or self._handle_computation_is_pure(returned.children[0])
        )

    def _emit_cps_clause_flow(self, clause, runner, request, signature, handler_environment=None):
        saved_locals, saved_types = self._locals, self._local_semantic_types
        previous_operation_type = getattr(self, "_cps_clause_operation_type", None)
        previous_result_type = getattr(self, "_cps_clause_result_type", None)
        self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
        try:
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            self._cps_clause_operation_type = effect.operations[clause.value[1]][1]
            self._cps_clause_result_type = signature.returns
            self._cps_bind_operation_arguments(request, clause, INT32)
            return self._emit_cps_clause_stage(
                self._cps_clause_statements(clause),
                runner,
                request,
                self._cps_clause_operation_layouts(signature, clause),
                owns_request=True,
                handler_environment=handler_environment,
            )
        finally:
            self._locals, self._local_semantic_types = saved_locals, saved_types
            self._cps_clause_operation_type = previous_operation_type
            self._cps_clause_result_type = previous_result_type

    def _cps_release_destructuring_source(self, statement, owned_names):
        source = statement.children[0]
        if (
            source.type == ASTType.IDENTIFIER
            and str(source.value).startswith(".sigil.effect.destructure.")
            and source.value in owned_names
        ):
            self._release_typeops_value(
                self._builder.load(self._locals[source.value]), self._local_semantic_types[source.value]
            )
            self._locals.pop(source.value)
            self._local_semantic_types.pop(source.value)
            return owned_names - {source.value}
        return owned_names

    def _emit_cps_clause_stage(
        self,
        statements,
        runner,
        request,
        layouts,
        *,
        owns_request,
        managed_names=frozenset(),
        owned_names=frozenset(),
        handler_environment=None,
        on_fallthrough=None,
        on_continue=None,
        on_break=None,
        loop_keys=None,
    ):
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        outcome_type = runner.function_type.return_type
        clone, release, _ = self._cps_clause_runtime()
        zero = ir.Constant(integer, 0)
        for index, statement in enumerate(statements):
            if (
                statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}
                and self._handle_computation_is_pure(statement)
                and not any(child.type == ASTType.RETURN_STATEMENT for child in self._nodes(statement))
            ):
                if statement.type == ASTType.FOR_STATEMENT:
                    self._emit_for(statement, self._builder.function.name)
                else:
                    self._emit_loop(statement, self._builder.function.name)
                return self._emit_cps_clause_stage(
                    statements[index + 1 :],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    managed_names=managed_names,
                    owned_names=owned_names,
                    handler_environment=handler_environment,
                    on_fallthrough=on_fallthrough,
                    on_continue=on_continue,
                    on_break=on_break,
                    loop_keys=loop_keys,
                )
            if statement.type == ASTType.DESTRUCTURING_ASSIGNMENT and self._cps_clause_simple_destructuring(statement):
                self._emit_destructuring(statement)
                owned_names = self._cps_release_destructuring_source(statement, owned_names)
                continue
            if self._cps_clause_simple_destructuring(statement) or (
                self._cps_clause_pure_binding(statement)
                and (
                    statement.value.name in self._locals
                    or any("cps_conditional_scope_boundary" in item.metadata for item in statements[index + 1 :])
                )
            ):
                destructuring = statement.type == ASTType.DESTRUCTURING_DECLARATION
                names = self._pattern_binding_names(statement.children[1]) if destructuring else [statement.value.name]
                aliases = {}
                for name in names:
                    if name in self._locals:
                        alias = f".sigil.effect.clause.destructure.shadow.{len(self.module.globals)}.{name}"
                        aliases[name] = alias
                        self._locals[alias] = self._locals[name]
                        self._local_semantic_types[alias] = self._local_semantic_types[name]
                        if name in managed_names:
                            managed_names = (managed_names - {name}) | {alias}
                        if name in owned_names:
                            owned_names = (owned_names - {name}) | {alias}
                tracking = (
                    self._option_locals,
                    self._list_locals,
                    self._set_locals,
                    self._map_locals,
                    self._class_locals,
                    self._closure_locals,
                )
                self._option_locals, self._list_locals, self._set_locals, self._map_locals, self._class_locals = (
                    [],
                    [],
                    [],
                    [],
                    [],
                )
                self._closure_locals = {}
                try:
                    if destructuring:
                        self._emit_destructuring(statement)
                    else:
                        self._emit_cps_clause_pure_binding(statement)
                finally:
                    (
                        self._option_locals,
                        self._list_locals,
                        self._set_locals,
                        self._map_locals,
                        self._class_locals,
                        self._closure_locals,
                    ) = tracking
                if destructuring:
                    owned_names = self._cps_release_destructuring_source(statement, owned_names)
                owned = owned_names | {
                    name for name in names if self._cps_clause_owns(self._local_semantic_types[name])
                }
                scope_exit = ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_match_scope_exit": (names, aliases)})
                remaining = list(statements[index + 1 :])
                boundary = next(
                    (
                        position
                        for position, item in enumerate(remaining)
                        if "cps_conditional_scope_boundary" in item.metadata
                        or "cps_conditional_scope_exit" in item.metadata
                    ),
                    None,
                )
                if boundary is None:
                    remaining.append(scope_exit)
                else:
                    scope_exit.metadata["cps_conditional_scope_exit"] = True
                    remaining.insert(boundary, scope_exit)

                def exit_loop(callback, current_managed, current_owned, owns):
                    for name in names:
                        if name in aliases and aliases[name] not in self._locals:
                            continue
                        if name in current_owned:
                            self._release_typeops_value(
                                self._builder.load(self._locals[name]), self._local_semantic_types[name]
                            )
                        current_owned = current_owned - {name}
                        current_managed = current_managed - {name}
                        self._locals.pop(name, None)
                        self._local_semantic_types.pop(name, None)
                        if name in aliases:
                            alias = aliases[name]
                            self._locals[name] = self._locals.pop(alias)
                            self._local_semantic_types[name] = self._local_semantic_types.pop(alias)
                            if alias in current_owned:
                                current_owned = (current_owned - {alias}) | {name}
                            if alias in current_managed:
                                current_managed = (current_managed - {alias}) | {name}
                    return callback(current_managed, current_owned, owns)

                return self._emit_cps_clause_stage(
                    remaining,
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    managed_names=managed_names,
                    owned_names=owned,
                    handler_environment=handler_environment,
                    on_fallthrough=((lambda *state: exit_loop(on_fallthrough, *state)) if on_fallthrough else None),
                    on_continue=((lambda *state: exit_loop(on_continue, *state)) if on_continue else None),
                    on_break=(lambda *state: exit_loop(on_break, *state)) if on_break else None,
                    loop_keys=loop_keys,
                )
            if statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
                callback = on_break if statement.type == ASTType.BREAK_STATEMENT else on_continue
                return callback(managed_names, owned_names, owns_request)
            if self._cps_clause_pure_binding(statement):
                kind = self._emit_cps_clause_pure_binding(statement)
                if self._cps_clause_owns(kind):
                    owned_names = owned_names | {statement.value.name}
                continue
            if self._cps_clause_perform_statement_supported(statement):
                return self._emit_cps_clause_perform_stage(
                    self._cps_clause_discarded_perform_node(statement),
                    statements[index + 1 :],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    handler_environment=handler_environment,
                    managed_names=managed_names,
                    owned_names=owned_names,
                    discard=True,
                    on_fallthrough=on_fallthrough,
                    on_continue=on_continue,
                    on_break=on_break,
                    loop_keys=loop_keys,
                )
            if (
                statement.type == ASTType.RETURN_STATEMENT
                and statement.children
                and self._cps_clause_return_perform_supported(
                    statement, self._node_semantic_type(statement.children[0])
                )
            ):
                binding, returned = self._cps_clause_return_perform_nodes(statement)
                return self._emit_cps_clause_perform_stage(
                    binding,
                    [returned],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    handler_environment=handler_environment,
                    managed_names=managed_names,
                    owned_names=owned_names,
                    on_fallthrough=on_fallthrough,
                    on_continue=on_continue,
                    on_break=on_break,
                    loop_keys=loop_keys,
                )
            if self._cps_clause_perform_binding_supported(statement):
                remaining = list(statements[index + 1 :])
                boundary = next(
                    (
                        position
                        for position, item in enumerate(remaining)
                        if "cps_conditional_scope_boundary" in item.metadata
                        or "cps_conditional_scope_exit" in item.metadata
                    ),
                    None,
                )
                if boundary is not None:
                    name = statement.value.name
                    aliases = {}
                    if name in self._locals:
                        alias = f".sigil.effect.clause.binding.shadow.{len(self.module.globals)}.{name}"
                        aliases[name] = alias
                        self._locals[alias] = self._locals[name]
                        self._local_semantic_types[alias] = self._local_semantic_types[name]
                        if name in managed_names:
                            managed_names = (managed_names - {name}) | {alias}
                        if name in owned_names:
                            owned_names = (owned_names - {name}) | {alias}
                    scope_exit = ASTNode(
                        ASTType.RETURN_STATEMENT,
                        metadata={"cps_match_scope_exit": ([name], aliases), "cps_conditional_scope_exit": True},
                    )
                    remaining.insert(boundary, scope_exit)
                return self._emit_cps_clause_perform_stage(
                    statement,
                    remaining,
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    handler_environment=handler_environment,
                    managed_names=managed_names,
                    owned_names=owned_names,
                    on_fallthrough=on_fallthrough,
                    on_continue=on_continue,
                    on_break=on_break,
                    loop_keys=loop_keys,
                )
            if statement.type == ASTType.ABORT_EXPRESSION:
                result_type = self._cps_clause_result_type
                value = self._cps_resume_value(statement.children[0], result_type)
                if (
                    self._cps_owned_value_type(result_type)
                    and not self._type_ops_contains_complex(result_type)
                    and self._effect_value_is_borrowed_as(statement.children[0], result_type)
                ):
                    self._retain_managed(value, result_type)
                for name in sorted(owned_names):
                    kind = self._local_semantic_types[name]
                    self._cps_clause_release(self._builder.load(self._locals[name]), kind)
                if owns_request:
                    self._builder.call(release, (request,))
                result = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 2), 0)
                return self._builder.insert_value(result, value, 1)
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION or self._cps_clause_pure_step(statement):
                self._cps_clause_step(statement, None)
                continue
            if statement.type == ASTType.TRY_STATEMENT:
                return self._emit_cps_clause_stage(
                    statements[index:],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    managed_names=managed_names,
                    owned_names=owned_names,
                    handler_environment=handler_environment,
                    on_fallthrough=on_fallthrough,
                    on_continue=on_continue,
                    on_break=on_break,
                    loop_keys=loop_keys,
                )
            if statement.type == ASTType.FOR_STATEMENT:
                return self._emit_cps_clause_loop_stage(
                    statement,
                    statements[index + 1 :],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    handler_environment=handler_environment,
                    managed_names=managed_names,
                    owned_names=owned_names,
                )
            if statement.type == ASTType.LOOP_STATEMENT:
                return self._emit_cps_clause_condition_loop_stage(
                    statement,
                    statements[index + 1 :],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    handler_environment=handler_environment,
                    managed_names=managed_names,
                    owned_names=owned_names,
                )
            action = statement if statement.type == ASTType.RESUME_EXPRESSION else statement.children[0]
            if action.type == ASTType.RESUME_EXPRESSION:
                deferred = self._cps_resume_request is not None
                operation_type = self._cps_clause_operation_type
                argument = self._cps_resume_value(action.children[0], operation_type)
                self._cps_retain_resumed_argument(argument, operation_type, action.children[0])
                copied = self._builder.call(clone, (request,))
                prefix = self._builder.bitcast(copied, ir.LiteralStructType((pointer, pointer)).as_pointer())
                callback = self._builder.load(self._builder.gep(prefix, (zero, ir.Constant(integer, 1))))
                callback_type = ir.FunctionType(outcome_type, (pointer, argument.type))
                resumed = self._builder.call(
                    self._builder.bitcast(callback, callback_type.as_pointer()), (copied, argument)
                )
                if deferred:
                    if (
                        statement.type == ASTType.RETURN_STATEMENT
                        and not owned_names
                        and not self._cps_resume_protected
                    ):
                        held = request if owns_request else self._builder.call(self._cps_dispatch_hold(), (request,))
                        return self._cps_request_resume(resumed, copied, request=held)
                else:
                    routed = self._builder.call(
                        runner, (resumed, handler_environment) if handler_environment is not None else (resumed,)
                    )
                    self._builder.call(release, (copied,))
                captures = [
                    (name, self._builder.load(slot), self._local_semantic_types.get(name))
                    for name, slot in self._locals.items()
                ]
                shared_names = self._cps_shared_capture_names()
                captured, managed_captures = self._cps_clause_frame_captures(captures, managed_names, owned_names, 1)
                hold = self.module.globals.get("sigil_effect_frame_hold") or ir.Function(
                    self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_hold"
                )
                held = request if owns_request else self._builder.call(hold, (request,))
                values = (held, *captured)
                if handler_environment is not None:
                    retain_environment = hold if getattr(self, "_cps_shared_handler", None) else clone
                    values += (self._builder.call(retain_environment, (handler_environment,)),)
                environment, frame_type = self._cps_clause_frame(
                    values,
                    (0, len(values) - 1) if handler_environment is not None else (0,),
                    f"{runner.name}.clause.env.{len(self.module.globals)}",
                    held_indices=(0,),
                    managed_indices=managed_captures,
                    deep_copy_complex=True,
                )
                continuation = ir.Function(
                    self.module,
                    ir.FunctionType(outcome_type, (pointer, outcome_type.elements[1])),
                    name=f"{runner.name}.clause.stage.{len(self.module.globals)}",
                )
                continuation.linkage = "private"
                saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
                saved_shared_handler = getattr(self, "_cps_shared_handler", None)
                self._builder = ir.IRBuilder(continuation.append_basic_block("entry"))
                self._locals, self._local_semantic_types = {}, {}
                try:
                    env = self._builder.bitcast(continuation.args[0], frame_type.as_pointer())
                    restored_request = self._builder.load(self._builder.gep(env, (zero, zero)))
                    restored_handler = (
                        self._builder.load(self._builder.gep(env, (zero, ir.Constant(integer, len(values) - 1))))
                        if handler_environment is not None
                        else None
                    )
                    for offset, (name, _, _) in enumerate(captures, start=1):
                        self._locals[name] = self._builder.gep(env, (zero, ir.Constant(integer, offset)))
                        self._local_semantic_types[name] = saved_types[name]
                    self._cps_rebind_shared_captures(restored_handler, shared_names)
                    if loop_keys is not None:
                        self._builder.store(restored_request, self._locals[loop_keys[0]])
                        if restored_handler is not None:
                            self._builder.store(restored_handler, self._locals[loop_keys[1]])
                    if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                        destination_type = self._node_semantic_type(statement)
                        source_type = self._cps_clause_result_type
                        if self._type_substitutions:
                            destination_type = self._substitute_type(destination_type, self._type_substitutions)
                            source_type = self._substitute_type(source_type, self._type_substitutions)
                        value = continuation.args[1]
                        if value.type != self._llvm_type(destination_type):
                            value = self._coerce_option_payload(value, destination_type, source_type=source_type)
                        slot = self._entry_alloca(value.type, statement.value.name)
                        self._builder.store(value, slot)
                        self._locals[statement.value.name] = slot
                        self._local_semantic_types[statement.value.name] = destination_type
                        remaining = statements[index + 1 :]
                        owned = (
                            frozenset({statement.value.name})
                            if self._cps_clause_owns(destination_type)
                            else frozenset()
                        )
                        result = self._emit_cps_clause_stage(
                            remaining,
                            runner,
                            restored_request,
                            layouts,
                            owns_request=False,
                            managed_names=frozenset(
                                name for name, _, _ in captures if name in managed_names | owned_names
                            ),
                            owned_names=owned,
                            handler_environment=restored_handler,
                            on_fallthrough=on_fallthrough,
                            on_continue=on_continue,
                            on_break=on_break,
                            loop_keys=loop_keys,
                        )
                    elif statement.type == ASTType.RESUME_EXPRESSION:
                        self._cps_clause_release(continuation.args[1], self._cps_clause_result_type)
                        result = self._emit_cps_clause_stage(
                            statements[index + 1 :],
                            runner,
                            restored_request,
                            layouts,
                            owns_request=False,
                            managed_names=frozenset(
                                name for name, _, _ in captures if name in managed_names | owned_names
                            ),
                            handler_environment=restored_handler,
                            on_fallthrough=on_fallthrough,
                            on_continue=on_continue,
                            on_break=on_break,
                            loop_keys=loop_keys,
                        )
                    else:
                        result = self._builder.insert_value(ir.Constant(outcome_type, None), continuation.args[1], 1)
                    self._builder.ret(result)
                finally:
                    self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
                    self._cps_shared_handler = saved_shared_handler
                if deferred:
                    return self._cps_request_resume(resumed, copied, environment=environment, continuation=continuation)
                return self._emit_cps_clause_select(routed, environment, continuation, layouts)
            if statement.type == ASTType.RETURN_STATEMENT:
                semantic_type = self._node_semantic_type(action)
                if semantic_type is not None and self._type_substitutions:
                    semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
                result_type = self._cps_clause_result_type
                if self._type_substitutions:
                    result_type = self._substitute_type(result_type, self._type_substitutions)
                copied = self._type_ops_contains_complex(result_type)
                if result_type == NONE or copied:
                    value = self._cps_resume_value(action, result_type)
                else:
                    value = self._emit_expression(action, result_type)
                    if value.type != self._llvm_type(result_type):
                        value = self._coerce_option_payload(value, result_type, source_type=semantic_type)
                if (
                    self._cps_owned_value_type(result_type)
                    and not copied
                    and self._effect_value_is_borrowed_as(action, result_type)
                    and (action.type != ASTType.IDENTIFIER or action.value not in owned_names)
                ):
                    self._retain_managed(value, result_type)
                for name in sorted(owned_names):
                    if copied or action.type != ASTType.IDENTIFIER or action.value != name:
                        kind = self._local_semantic_types[name]
                        self._cps_clause_release(self._builder.load(self._locals[name]), kind)
                if owns_request:
                    self._builder.call(release, (request,))
                return self._builder.insert_value(ir.Constant(outcome_type, None), value, 1)
            raise self._error("Continuation lowering requires a terminal handler clause")
        if on_fallthrough is not None:
            return on_fallthrough(managed_names, owned_names, owns_request)
        raise self._error("Continuation lowering requires a terminal handler clause")
