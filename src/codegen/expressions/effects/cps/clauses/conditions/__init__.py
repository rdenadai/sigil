"""Preserve handler clause branches after an outer operation resumes."""

from dataclasses import replace

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import NONE, UnionType
from src.parser.schema import ASTNode, ASTType


class ClauseConditionCPSCodegenMixin:
    def _cps_clause_fallthrough(self):
        """Return a mark that ends a branch whose statements fall through, for support checks only.

        The statements after the branch are checked once on their own, instead of once per branch, which
        multiplied with each conditional in a row.
        """
        value = ASTNode(ASTType.NONE_LITERAL)
        self._synthetic_node_types[self._keep_synthetic_node(value)] = NONE
        return ASTNode(ASTType.RETURN_STATEMENT, children=[value], metadata={"cps_clause_fallthrough": True})

    def _cps_clause_branch_flow_supported(self, clause, statements, signature, operation_type, bound):
        if len(statements) == 1 and statements[0].metadata.get("cps_clause_fallthrough"):
            return True
        if len(statements) == 1 and statements[0].type == ASTType.RETURN_STATEMENT and statements[0].children:
            action = statements[0].children[0]
            if self._cps_clause_return_perform_supported(statements[0], signature.returns):
                return True
            if action.type == ASTType.RESUME_EXPRESSION:
                return (
                    self._node_semantic_type(action.children[0]) == operation_type
                    or isinstance(operation_type, UnionType)
                ) and self._handle_computation_is_pure(action.children[0])
            return self._node_semantic_type(action) == signature.returns and self._handle_computation_is_pure(action)
        if len(statements) == 1 and statements[0].type == ASTType.ABORT_EXPRESSION:
            return self._cps_clause_value_supported(statements[0].children[0], signature.returns)
        branch = ASTNode(ASTType.HANDLER_CLAUSE, clause.value, list(statements), clause.token, dict(clause.metadata))
        branch.metadata.pop("cps_clause_statements", None)
        branch.metadata["cps_bound_names"] = bound
        return self._cps_clause_flow_supported(branch, signature)

    def _cps_clause_flow_supported(self, clause, signature):
        statements = self._cps_clause_statements(clause)
        position = next(
            (i for i, statement in enumerate(statements) if statement.type == ASTType.CONDITIONAL_STATEMENT), None
        )
        if position is None:
            return super()._cps_clause_flow_supported(clause, signature)
        for name in signature.effects - {"Blocking"}:
            effect = self._effect_symbol(name)
            if not isinstance(effect, EffectSymbol) or any(
                not self._cps_supported_operation_result(returned)
                or any(not self._cps_supported_operation_result(parameter) for parameter in parameters)
                for parameters, returned in effect.operations.values()
            ):
                return False
        declared = {
            statement.value.name
            for statement in statements[:position]
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
        }
        bound = (
            set(clause.value[2]) | set(clause.metadata.get("cps_bound_names", ())) | set(self._locals or {}) | declared
        )
        prefix = all(
            self._cps_clause_discarded_or_bound_resume(statement)
            or self._cps_clause_perform_binding_supported(statement)
            or self._cps_clause_pure_binding(statement)
            or self._cps_clause_pure_step(statement)
            or self._cps_clause_assignment_supported(statement, bound)
            for statement in statements[:position]
        )
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_type = effect.operations[clause.value[1]][1]
        if not prefix:
            return False
        conditional = statements[position]
        remainder = statements[position + 1 :]
        if self._cps_clause_conditional_supported(conditional, signature.returns, operation_type, remainder):
            return True
        # An empty `else` falls through to the remainder, which is checked once below.
        arms = self._cps_conditional_arms(conditional)
        if arms is None or not self._handle_computation_is_pure(arms[0].value):
            return False
        names = declared | set(clause.metadata.get("cps_bound_names", ()))
        ending = {ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION}
        falling = [arm for arm in arms if not arm.children or arm.children[-1].type not in ending]
        return all(
            self._cps_clause_branch_flow_supported(
                clause,
                [*arm.children, self._cps_clause_fallthrough()] if arm in falling else arm.children,
                signature,
                operation_type,
                names,
            )
            for arm in arms
        ) and (
            not falling or self._cps_clause_branch_flow_supported(clause, remainder, signature, operation_type, names)
        )

    def _cps_clause_discarded_or_bound_resume(self, statement):
        declares = statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
        resumed = statement.children[0] if declares and statement.children else statement
        return (
            resumed.type == ASTType.RESUME_EXPRESSION
            and bool(resumed.children)
            and self._handle_computation_is_pure(resumed.children[0])
        )

    def _emit_cps_clause_stage(self, statements, runner, request, layouts, *, owns_request, **options):
        while statements:
            statement = statements[0]
            if "cps_conditional_scope_boundary" in statement.metadata:
                return self._emit_cps_clause_stage(
                    statements[1:], runner, request, layouts, owns_request=owns_request, **options
                )
            if "cps_clause_match_tail" in statement.metadata:
                tail, names = statement.metadata["cps_clause_match_tail"]
                return self._cps_clause_call_match_tail(tail, names, request, owns_request, options)
            if "cps_match_scope_exit" in statement.metadata:
                names, aliases = statement.metadata["cps_match_scope_exit"]
                owned = options.get("owned_names", frozenset())
                managed = options.get("managed_names", frozenset())
                for name in names:
                    kind = self._local_semantic_types[name]
                    if name in owned and self._cps_clause_owns(kind):
                        self._release_typeops_value(self._builder.load(self._locals[name]), kind)
                    owned = owned - {name}
                    managed = managed - {name}
                    self._locals.pop(name)
                    self._local_semantic_types.pop(name)
                    if name in aliases:
                        alias = aliases[name]
                        self._locals[name] = self._locals.pop(alias)
                        self._local_semantic_types[name] = self._local_semantic_types.pop(alias)
                        if alias in owned:
                            owned = (owned - {alias}) | {name}
                        if alias in managed:
                            managed = (managed - {alias}) | {name}
                options["owned_names"], options["managed_names"] = owned, managed
                return self._emit_cps_clause_stage(
                    statements[1:], runner, request, layouts, owns_request=owns_request, **options
                )
            elif self._cps_clause_pure_binding(statement):
                if statement.value.name in self._locals or any(
                    "cps_conditional_scope_boundary" in item.metadata for item in statements[1:]
                ):
                    break
                kind = self._emit_cps_clause_pure_binding(statement)
                if self._cps_clause_owns(kind):
                    options["owned_names"] = options.get("owned_names", frozenset()) | {statement.value.name}
            elif self._cps_clause_pure_step(statement):
                self._cps_clause_step(statement, None)
            else:
                break
            statements = statements[1:]
        if statements and statements[0].type == ASTType.MATCH_STATEMENT:
            # Not a native one: the loop above runs those.
            return self._emit_cps_clause_stage(
                statements, runner, request, layouts, owns_request=owns_request, **options
            )
        if not statements or statements[0].type != ASTType.CONDITIONAL_STATEMENT:
            return super()._emit_cps_clause_stage(
                statements, runner, request, layouts, owns_request=owns_request, **options
            )
        arms = self._cps_conditional_arms(statements[0])
        if all(self._cps_clause_pure_step(child) for arm in arms for child in arm.children):
            taken = self._builder.function.append_basic_block("clause_condition_taken")
            skipped = self._builder.function.append_basic_block("clause_condition_skipped")
            merge = self._builder.function.append_basic_block("clause_condition_merge")
            self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
            for arm, block in zip(arms, (taken, skipped), strict=True):
                self._builder.position_at_end(block)
                for child in arm.children:
                    self._cps_clause_step(child, None)
                self._builder.branch(merge)
            self._builder.position_at_end(merge)
            return self._emit_cps_clause_stage(
                statements[1:], runner, request, layouts, owns_request=owns_request, **options
            )
        # An arm can hide a local that the suffix or an enclosing loop still needs.
        arms = [
            ASTNode(arm.type, arm.value, self._cps_rename_shadowed(arm.children), arm.token, dict(arm.metadata))
            for arm in arms
        ]
        repeated = not any(self._cps_clause_block_terminates(arm.children) for arm in arms)
        if statements[1:] and (repeated or not owns_request and options.get("loop_keys") is not None):
            return self._emit_cps_clause_condition_join(
                statements, arms, runner, request, layouts, owns_request, options
            )
        outcome = runner.function_type.return_type
        result_slot = self._entry_alloca(outcome, "clause.condition.result")
        taken = self._builder.function.append_basic_block("clause_condition_taken")
        skipped = self._builder.function.append_basic_block("clause_condition_skipped")
        merge = self._builder.function.append_basic_block("clause_condition_merge")
        self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
        saved_locals, saved_types = self._locals, self._local_semantic_types
        for arm, block in zip(arms, (taken, skipped), strict=True):
            self._builder.position_at_end(block)
            self._locals = dict(saved_locals)
            self._local_semantic_types = dict(saved_types)
            boundary = ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_conditional_scope_boundary": True})
            result = self._emit_cps_clause_stage(
                [*arm.children, boundary, *statements[1:]],
                runner,
                request,
                layouts,
                owns_request=owns_request,
                **options,
            )
            self._builder.store(result, result_slot)
            self._builder.branch(merge)
        self._locals, self._local_semantic_types = saved_locals, saved_types
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)

    def _cps_clause_block_terminates(self, statements):
        if not statements:
            return False
        last = statements[-1]
        if last.type == ASTType.CONDITIONAL_STATEMENT:
            arms = self._cps_conditional_arms(last)
            return arms is not None and all(self._cps_clause_block_terminates(arm.children) for arm in arms)
        return last.type in {
            ASTType.RETURN_STATEMENT,
            ASTType.ABORT_EXPRESSION,
            ASTType.BREAK_STATEMENT,
            ASTType.CONTINUE_STATEMENT,
        }

    def _cps_rename_shadowed(self, statements):
        """Give every declaration that hides a visible local its own name."""
        shadowed = {
            node.value.name
            for node in self._nodes(statements)
            if node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and node.value.name in self._locals
        }
        for name in sorted(shadowed):
            statements = self._cps_rename_scope(statements, name, name)
        return statements

    def _cps_rename_scope(self, statements, name, renamed):
        result = []
        for statement in statements:
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                arms = []
                for arm in statement.children:
                    condition = (
                        self._rename_parent_parameter(arm.value, {name: renamed})
                        if isinstance(arm.value, ASTNode)
                        else arm.value
                    )
                    children = self._cps_rename_scope(arm.children, name, renamed)
                    arms.append(ASTNode(arm.type, condition, children, arm.token, dict(arm.metadata)))
                result.append(ASTNode(statement.type, statement.value, arms, statement.token, dict(statement.metadata)))
                continue
            rewritten = self._rename_parent_parameter(statement, {name: renamed})
            if (
                statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and statement.value.name == name
            ):
                self._cps_renamed_scopes = getattr(self, "_cps_renamed_scopes", 0) + 1
                renamed = f".sigil.scope.{self._cps_renamed_scopes}.{name}"
                rewritten = ASTNode(
                    rewritten.type,
                    replace(rewritten.value, name=renamed),
                    rewritten.children,
                    rewritten.token,
                    dict(rewritten.metadata),
                )
                semantic_type = self._node_semantic_type(statement)
                self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = semantic_type
            result.append(rewritten)
        return result

    def _emit_cps_clause_condition_join(self, statements, arms, runner, request, layouts, owns_request, options):
        """Emit the statements after a conditional once, in a function both arms call."""
        pointer = ir.IntType(8).as_pointer()
        outer_locals, outer_types = self._locals, self._local_semantic_types
        keys = options.get("loop_keys")
        if keys is None:
            prefix = f".sigil.effect.clause.scope.{len(self.module.globals)}"
            keys = (f"{prefix}.request", f"{prefix}.environment")
            self._locals, self._local_semantic_types = dict(outer_locals), dict(outer_types)
            for key, value in zip(keys, (request, options.get("handler_environment")), strict=True):
                slot = self._entry_alloca(pointer, key)
                self._builder.store(value if value is not None else ir.Constant(pointer, None), slot)
                self._locals[key] = slot
                self._local_semantic_types[key] = NONE
            options = {**options, "loop_keys": keys}
        captures = [(name, slot.type.pointee, self._local_semantic_types[name]) for name, slot in self._locals.items()]
        shared_names = self._cps_shared_capture_names()
        environment = options.get("handler_environment")
        managed = options.get("managed_names", frozenset()) | options.get("owned_names", frozenset())
        # A loop iteration borrows its captures. Elsewhere the suffix can assign them, so it takes ownership.
        borrows = options.get("on_continue") is not None
        function = ir.Function(
            self.module,
            ir.FunctionType(runner.function_type.return_type, (pointer, pointer, *(kind for _, kind, _ in captures))),
            name=f".sigil.effect.clause.join.{len(self.module.globals)}",
        )
        function.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_shared = getattr(self, "_cps_shared_handler", None)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            for index, (name, _, semantic_type) in enumerate(captures, start=2):
                slot = self._entry_alloca(function.args[index].type, name)
                self._builder.store(function.args[index], slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
            join_managed, join_owned = (
                self._cps_clause_own_assigned(statements[1:], captures, shared_names, managed, frozenset())
                if borrows
                else (frozenset(), managed)
            )
            restored_handler = function.args[1] if environment is not None else None
            self._cps_rebind_shared_captures(restored_handler, shared_names)
            request_key, environment_key = keys
            self._builder.store(function.args[0], self._locals[request_key])
            self._builder.store(function.args[1], self._locals[environment_key])
            result = self._emit_cps_clause_stage(
                statements[1:],
                runner,
                function.args[0],
                layouts,
                owns_request=False,
                **{
                    **options,
                    "handler_environment": restored_handler,
                    "managed_names": join_managed,
                    "owned_names": join_owned,
                },
            )
            self._builder.ret(result)
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._cps_shared_handler = saved_shared

        def join(current_managed, current_owned, _owns_request):
            request_key, environment_key = keys
            values = {name: self._builder.load(self._locals[name]) for name, _, _ in captures}
            if not borrows:
                for name in sorted(managed & current_managed):
                    values[name] = self._cps_clause_acquire(values[name], self._local_semantic_types[name])
            result = self._builder.call(
                function,
                (
                    self._builder.load(self._locals[request_key]),
                    self._builder.load(self._locals[environment_key]),
                    *values.values(),
                ),
            )
            for name in sorted(current_owned if borrows else current_owned - managed):
                self._cps_clause_release(self._builder.load(self._locals[name]), self._local_semantic_types[name])
            return result

        outcome = runner.function_type.return_type
        result_slot = self._entry_alloca(outcome, "clause.condition.result")
        taken = self._builder.function.append_basic_block("clause_condition_taken")
        skipped = self._builder.function.append_basic_block("clause_condition_skipped")
        merge = self._builder.function.append_basic_block("clause_condition_merge")
        self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
        for arm, block in zip(arms, (taken, skipped), strict=True):
            self._builder.position_at_end(block)
            self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
            result = self._emit_cps_clause_stage(
                arm.children,
                runner,
                request,
                layouts,
                owns_request=False,
                **{**options, "on_fallthrough": join},
            )
            self._builder.store(result, result_slot)
            self._builder.branch(merge)
        self._locals, self._local_semantic_types = outer_locals, outer_types
        self._builder.position_at_end(merge)
        if owns_request:
            self._builder.call(self._cps_clause_runtime()[1], (request,))
        return self._builder.load(result_slot)
