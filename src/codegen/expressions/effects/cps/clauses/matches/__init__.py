"""Preserve handler clause match arms after an outer operation resumes."""

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, EffectSymbol, FunctionSymbol
from src.analyzer.types import BOOL, NONE, FunctionType
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

from .values import ClauseMatchValueCPSCodegenMixin

LITERAL_PATTERNS = {
    ASTType.INTEGER_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.WILDCARD_PATTERN,
}


class ClauseMatchCPSCodegenMixin(ClauseMatchValueCPSCodegenMixin):
    def _cps_clause_match_tail(self, statements, runner, request, layouts, options):
        names = tuple(self._locals)
        kinds = {name: self._local_semantic_types[name] for name in names}
        handler = options.get("handler_environment")
        pointer = ir.IntType(8).as_pointer()
        arguments = [pointer, *(self._locals[name].type for name in names)]
        if handler is not None:
            arguments.append(handler.type)
        tail = ir.Function(
            self.module,
            ir.FunctionType(runner.function_type.return_type, arguments),
            name=f".sigil.effect.clause.match.tail.{len(self.module.globals)}",
        )
        tail.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        tracking = self._save_managed_tracking()
        self._restore_managed_tracking(([], [], [], [], [], {}))
        self._builder = ir.IRBuilder(tail.append_basic_block("entry"))
        self._locals = dict(zip(names, tail.args[1 : 1 + len(names)], strict=True))
        self._local_semantic_types = kinds
        try:
            tail_options = {
                **options,
                "managed_names": frozenset(names),
                "owned_names": frozenset(),
                "handler_environment": tail.args[-1] if handler is not None else None,
            }
            result = self._emit_cps_clause_stage(
                statements, runner, tail.args[0], layouts, owns_request=False, **tail_options
            )
            self._builder.ret(result)
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._restore_managed_tracking(tracking)
        return tail, names

    def _cps_clause_call_match_tail(self, tail, names, request, owns_request, options):
        arguments = [request, *(self._locals[name] for name in names)]
        if options.get("handler_environment") is not None:
            arguments.append(options["handler_environment"])
        result = self._builder.call(tail, arguments)
        for name in sorted(options.get("owned_names", frozenset())):
            kind = self._local_semantic_types[name]
            value = self._builder.load(self._locals[name])
            self._cps_clause_release(value, kind)
        if owns_request:
            self._builder.call(self._cps_clause_runtime()[1], (request,))
        return result

    def _cps_clause_guard_performs(self, arm):
        if len(arm.children) != 3:
            return False
        guard = arm.children[1]
        return not self._handle_computation_is_pure(guard) and self._cps_clause_guard_supported(guard)

    def _cps_clause_guard_safe_coalesce(self, node):
        if node.type != ASTType.COALESCE_EXPRESSION or node.children[0].type != ASTType.SAFE_MEMBER_EXPRESSION:
            return False
        safe = node.children[0]
        if self._cps_safe_perform(safe) is not None:
            return True
        receiver = safe.children[0]
        return (
            len(safe.children) == 2
            and safe.children[1].type == ASTType.CALL_EXPRESSION
            and receiver.type == ASTType.PERFORM_EXPRESSION
            and all(self._handle_computation_is_pure(child) for child in receiver.children)
            and self._cps_supported_operation_result(self._node_semantic_type(receiver))
        )

    def _cps_clause_guard_supported(self, guard):
        if self._node_semantic_type(guard) != BOOL:
            return False
        if self._handle_computation_is_pure(guard):
            return True
        if guard.type == ASTType.LOGICAL_EXPRESSION and guard.value in {TokenKeyword.AND, TokenKeyword.OR}:
            return len(guard.children) == 2 and all(self._cps_clause_guard_supported(child) for child in guard.children)
        return (
            guard.type == ASTType.PERFORM_EXPRESSION
            and all(self._handle_computation_is_pure(argument) for argument in guard.children)
            or self._cps_effectful_call(guard) is not None
            or self._cps_normalized_operands(guard) is not None
            or any(self._cps_clause_guard_safe_coalesce(node) for node in self._nodes(guard))
        )

    def _cps_clause_guard_safe_call(self, node):
        if self._cps_clause_guard_safe_coalesce(node) or (
            node.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            and not self._handle_computation_is_pure(node)
        ):
            effects = set()
            referenced = set()
            safe = node if node.type == ASTType.SAFE_MEMBER_EXPRESSION else node.children[0]
            call = safe.children[1] if safe.type == ASTType.SAFE_MEMBER_EXPRESSION else None
            defaults = [
                argument
                for argument, omitted in zip(
                    call.metadata.get("bound_arguments", ()) if call is not None else (),
                    call.metadata.get("bound_argument_defaults", ()) if call is not None else (),
                    strict=False,
                )
                if omitted
            ]
            access = safe.metadata.get("safe_member_access") if call is not None else None
            nodes = list(self._nodes(node))
            nodes.extend(self._nodes(defaults))
            if access is not None:
                nodes.append(access)
                method = self._runtime_cps_method_signature(access)
                if method is None and access.children:
                    member = access.children[0]
                    owner = self._analysis["symbols"].get(member.metadata.get("resolved_method_owner"))
                    symbol = owner.methods.get(str(member.value)) if isinstance(owner, ClassSymbol) else None
                    method = member.metadata.get("specialized_signature") or getattr(symbol, "type", None)
                if isinstance(method, FunctionType):
                    effects.update(method.effects)
            for child in nodes:
                if child.type == ASTType.PERFORM_EXPRESSION:
                    effects.add(str(child.metadata.get("resolved_effect", child.value[0])))
                elif child.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                    if child.type == ASTType.CLASS_MEMBER_ACCESS:
                        referenced.add(str(child.value))
                    signature = self._cps_effectful_call(child)
                    if signature is not None:
                        effects.update(signature.effects)
                elif child.type == ASTType.IDENTIFIER:
                    referenced.add(str(child.value))
            captures = [(name, kind) for name, kind in self._local_semantic_types.items() if name in referenced]
            name = f".sigil.effect.guard.safe.{len(self.module.globals)}"
            kind = self._node_semantic_type(node)
            signature = FunctionType(
                name,
                tuple(kind for _, kind in captures),
                kind,
                parameter_names=tuple(capture for capture, _ in captures),
                effects=frozenset(effects),
            )
            source = ASTNode(
                ASTType.FUNCTION_DECLARATION,
                ASTFunctionDeclaration(name, [ASTTypeValue(capture, None) for capture, _ in captures], None),
                [ASTNode(ASTType.RETURN_STATEMENT, children=[node])],
                metadata={"cps_normalized": True},
            )
            function = ir.Function(self.module, self._callable_function_type(signature), name=name)
            if not self._emit_simple_effect_entry(source, function, signature):
                raise self._error("Continuation lowering does not support optional method in handler guard")
            arguments = []
            for capture, capture_type in captures:
                argument = ASTNode(ASTType.IDENTIFIER, capture)
                self._synthetic_node_types[self._keep_synthetic_node(argument)] = capture_type
                arguments.append(argument)
            call = ASTNode(
                ASTType.CALL_EXPRESSION, name, arguments, metadata={"resolved_symbol": FunctionSymbol(name, signature)}
            )
            self._synthetic_node_types[self._keep_synthetic_node(call)] = kind
            return call
        children = [self._cps_clause_guard_safe_call(child) for child in node.children]
        if all(child is original for child, original in zip(children, node.children, strict=True)):
            return node
        rewritten = ASTNode(node.type, node.value, children, node.token, dict(node.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(node)
        return rewritten

    def _cps_clause_guard_stages(self, condition, selected, rejected, name):
        if (
            not self._handle_computation_is_pure(condition)
            and condition.type == ASTType.LOGICAL_EXPRESSION
            and condition.value in {TokenKeyword.AND, TokenKeyword.OR}
        ):
            left, right = condition.children
            right_stages = self._cps_clause_guard_stages(right, selected, rejected, f"{name}.right")
            return self._cps_clause_guard_stages(
                left,
                right_stages if condition.value == TokenKeyword.AND else selected,
                rejected if condition.value == TokenKeyword.AND else right_stages,
                f"{name}.left",
            )
        if not self._handle_computation_is_pure(condition):
            condition = self._cps_clause_guard_safe_call(condition)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [condition])
            reference = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
            self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
            self._synthetic_node_types[self._keep_synthetic_node(reference)] = BOOL
            staged = self._cps_normalize_statement(binding, name) or [binding]
            return [*staged, *self._cps_clause_guard_stages(reference, selected, rejected, name)]
        return [
            ASTNode(
                ASTType.CONDITIONAL_STATEMENT,
                children=[
                    ASTNode(ASTType.IF_STATEMENT, condition, selected),
                    ASTNode(ASTType.ELSE_STATEMENT, children=rejected),
                ],
            )
        ]

    def _cps_clause_lower_matches(self, statements):
        """Turn literal matches into branches, so both share one lowering.

        A guard that performs keeps its match: the subject must outlive the
        suspension.
        """
        lowered = []
        for statement in statements:
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                arms = [
                    ASTNode(arm.type, arm.value, self._cps_clause_lower_matches(arm.children), arm.token, arm.metadata)
                    for arm in statement.children
                ]
                statement = ASTNode(statement.type, statement.value, arms, statement.token, statement.metadata)
            returned = self._cps_clause_return_match(statement)
            matched = statement.children[0] if returned else statement
            if matched.type not in {ASTType.MATCH_STATEMENT, ASTType.MATCH_EXPRESSION} or not all(
                arm.children[0].type in LITERAL_PATTERNS
                and (len(arm.children) == 2 or self._handle_computation_is_pure(arm.children[1]))
                for arm in matched.children
            ):
                lowered.append(statement)
                continue
            subject = matched.value
            if subject.type != ASTType.IDENTIFIER:
                kind = self._node_semantic_type(subject)
                name = f".sigil.effect.clause.subject.{len(self._synthetic_node_types)}"
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [subject], subject.token)
                subject = ASTNode(ASTType.IDENTIFIER, name, token=subject.token)
                self._synthetic_node_types[self._keep_synthetic_node(binding)] = self._synthetic_node_types[
                    self._keep_synthetic_node(subject)
                ] = kind
                self._analysis["node_types"][self._keep_synthetic_node(subject)] = kind
                lowered.append(binding)
            lowered.extend(self._cps_clause_match_branches(subject, matched.children, returned))
        return lowered

    def _cps_clause_match_branches(self, subject, arms, returned):
        pattern, action = arms[0].children[0], arms[0].children[-1]
        guard = arms[0].children[1] if len(arms[0].children) == 3 else None
        if returned and action.type != ASTType.ABORT_EXPRESSION:
            action = ASTNode(ASTType.RETURN_STATEMENT, children=[action], token=action.token)
        body = action.children[0].children if action.metadata.get("cps_clause_arm") else [action]
        if pattern.type == ASTType.WILDCARD_PATTERN:
            if guard is None:
                return body
            condition = guard
        else:
            self._synthetic_node_types[self._keep_synthetic_node(pattern)] = self._node_semantic_type(subject)
            equality = ASTNode(ASTType.LOGICAL_EXPRESSION, TokenOperator.EQUAL_EQUAL, [subject, pattern], pattern.token)
            condition = self._cps_clause_boolean(equality)
            if guard is not None:
                # The logical operators evaluate both sides; a guard runs only after its pattern matched.
                missed = self._cps_clause_boolean(ASTNode(ASTType.BOOLEAN_LITERAL, False, token=guard.token))
                condition = self._cps_clause_boolean(
                    ASTNode(ASTType.TERNARY_EXPRESSION, children=[condition, guard, missed], token=guard.token)
                )
        later = self._cps_clause_match_branches(subject, arms[1:], returned)
        taken = ASTNode(ASTType.IF_STATEMENT, condition, body, arms[0].token)
        skipped = ASTNode(ASTType.ELSE_STATEMENT, children=later)
        return [ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, skipped], token=arms[0].token)]

    def _cps_clause_boolean(self, node):
        self._synthetic_node_types[self._keep_synthetic_node(node)] = self._analysis["node_types"][
            self._keep_synthetic_node(node)
        ] = BOOL
        return node

    def _cps_clause_flow_supported(self, clause, signature):
        statements = self._cps_clause_statements(clause)
        position = next(
            (i for i, statement in enumerate(statements) if statement.type == ASTType.MATCH_STATEMENT), None
        )
        if (
            position is None
            or not any(self._cps_clause_perform_binding_supported(statement) for statement in statements[:position])
            and not any(
                self._cps_clause_perform_statement_supported(arm.children[-1])
                or not self._handle_computation_is_pure(arm.children[-1])
                and self._cps_clause_arm_steps(arm.children[-1], "arm") is not None
                or arm.children[-1].metadata.get("cps_clause_arm")
                for arm in statements[position].children
            )
            and not any(self._cps_clause_guard_performs(arm) for arm in statements[position].children)
        ):
            return super()._cps_clause_flow_supported(clause, signature)
        for name in signature.effects - {"Blocking"}:
            effect = self._effect_symbol(name)
            if not isinstance(effect, EffectSymbol) or any(
                not self._cps_supported_operation_result(returned)
                or any(not self._cps_supported_operation_result(parameter) for parameter in parameters)
                for parameters, returned in effect.operations.values()
            ):
                return False
        if not all(
            self._cps_clause_perform_binding_supported(statement)
            or self._cps_clause_pure_binding(statement)
            or self._cps_clause_simple_destructuring(statement)
            or statement.type == ASTType.CALL_EXPRESSION
            and self._node_semantic_type(statement) == NONE
            and self._handle_computation_is_pure(statement)
            for statement in statements[:position]
        ):
            return False
        handled = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_type = handled.operations[clause.value[1]][1]
        bound = set(clause.metadata.get("cps_bound_names", ())) | {
            statement.value.name
            for statement in statements[:position]
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
        }

        def arm_block_supported(arm):
            # An arm runs its steps, then the statements after the match, checked below, unless the steps end.
            steps = arm.children[-1].children[0].children
            if not self._cps_clause_block_terminates(steps):
                steps = [*steps, self._cps_clause_fallthrough()]
            names = bound | set(self._pattern_binding_names(arm.children[0]))
            return self._cps_clause_branch_flow_supported(clause, steps, signature, operation_type, names)

        def match_supported(matched):
            return (
                self._cps_supported_operation_result(self._node_semantic_type(matched.value))
                and self._handle_computation_is_pure(matched.value)
                and all(
                    self._handle_computation_is_pure(arm.children[0])
                    and (
                        len(arm.children) == 2
                        or self._node_semantic_type(arm.children[1]) == BOOL
                        and (self._handle_computation_is_pure(arm.children[1]) or self._cps_clause_guard_performs(arm))
                    )
                    and (
                        self._cps_clause_perform_statement_supported(arm.children[-1])
                        or self._cps_clause_arm_steps(arm.children[-1], "arm") is not None
                        or arm.children[-1].metadata.get("cps_clause_arm")
                        and arm_block_supported(arm)
                        or arm.children[-1].type == ASTType.RESUME_EXPRESSION
                        and self._cps_clause_value_supported(arm.children[-1].children[0], operation_type)
                        or arm.children[-1].type == ASTType.ABORT_EXPRESSION
                        and self._node_semantic_type(arm.children[-1].children[0]) == signature.returns
                        and self._handle_computation_is_pure(arm.children[-1].children[0])
                        or self._cps_supported_operation_result(self._node_semantic_type(arm.children[-1]))
                        and self._handle_computation_is_pure(arm.children[-1])
                        or arm.children[-1].type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
                        and self._cps_supported_operation_result(self._node_semantic_type(arm.children[-1]))
                    )
                    for arm in matched.children
                )
            )

        return match_supported(statements[position]) and all(
            statement.metadata.get("cps_clause_fallthrough")
            or statement.type == ASTType.MATCH_STATEMENT
            and match_supported(statement)
            or self._cps_clause_perform_binding_supported(statement)
            or self._cps_clause_perform_statement_supported(statement)
            or self._cps_clause_simple_destructuring(statement)
            or self._cps_clause_pure_binding(statement)
            or statement.type == ASTType.FOR_STATEMENT
            and (
                self._handle_computation_is_pure(statement)
                and self._cps_clause_pure_loop(statement, operation_type, set(self._locals or {}), allow_match=True)
                or self._cps_clause_loop_flow_supported(statement, clause, set(self._locals or {}))
            )
            or statement.type == ASTType.LOOP_STATEMENT
            and (
                self._handle_computation_is_pure(statement)
                and not any(child.type == ASTType.RETURN_STATEMENT for child in self._nodes(statement))
                or self._cps_clause_condition_loop_supported(
                    statement,
                    clause,
                    set(self._locals or {})
                    | {
                        child.value.name
                        for child in statements
                        if child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    },
                )
            )
            or self._cps_clause_pure_try(statement)
            or self._cps_clause_sequential_finally(statement)
            or statement.type == ASTType.CONDITIONAL_STATEMENT
            and self._cps_clause_loop_control_supported(statement, set())
            or statement.type == ASTType.CALL_EXPRESSION
            and self._cps_supported_operation_result(self._node_semantic_type(statement))
            and self._handle_computation_is_pure(statement)
            or statement.type == ASTType.RETURN_STATEMENT
            and bool(statement.children)
            and (
                statement.children[0].type == ASTType.RESUME_EXPRESSION
                and self._handle_computation_is_pure(statement.children[0].children[0])
                or self._node_semantic_type(statement.children[0]) == signature.returns
                and self._handle_computation_is_pure(statement.children[0])
            )
            for statement in statements[position + 1 :]
        )

    def _cps_clause_arm_steps(self, action, position):
        """Return the steps of an arm that assigns a local, binding a value that performs first, or None."""
        if action.type != ASTType.ASSIGNMENT_EXPRESSION or action.children[0].type != ASTType.IDENTIFIER:
            return None
        if self._handle_computation_is_pure(action.children[1]):
            return [action]
        steps = self._cps_clause_normalize_assignment(action, position)
        if steps is None or not all(self._cps_clause_perform_binding_supported(step) for step in steps[:-1]):
            return None
        return steps

    def _emit_cps_clause_stage(self, statements, runner, request, layouts, *, owns_request, **options):
        if not statements or statements[0].type != ASTType.MATCH_STATEMENT:
            return super()._emit_cps_clause_stage(
                statements, runner, request, layouts, owns_request=owns_request, **options
            )
        if statements[1:]:
            continuation = self._cps_clause_match_tail(statements[1:], runner, request, layouts, options)
            statements = [
                statements[0],
                ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_clause_match_tail": continuation}),
            ]
        matched = statements[0]
        subject_type = self._node_semantic_type(matched.value)
        subject = self._emit_expression(matched.value)
        if self._cps_owned_value_type(subject_type) and self._match_subject_is_owned(matched.value):
            name = f".sigil.effect.clause.subject.{len(self.module.globals)}"
            slot = self._entry_alloca(subject.type, name)
            self._builder.store(subject, slot)
            self._locals[name] = slot
            self._local_semantic_types[name] = subject_type
            options["owned_names"] = options.get("owned_names", frozenset()) | {name}
        if matched.value.type == ASTType.IDENTIFIER and str(matched.value.value).startswith(
            ".sigil.effect.clause.subject.value."
        ):
            subject_node = matched.value
        else:
            subject_name = f".sigil.effect.clause.subject.value.{len(self.module.globals)}"
            subject_slot = self._entry_alloca(subject.type, subject_name)
            self._builder.store(subject, subject_slot)
            self._locals[subject_name] = subject_slot
            self._local_semantic_types[subject_name] = subject_type
            subject_node = ASTNode(ASTType.IDENTIFIER, subject_name, token=matched.value.token)
            self._synthetic_node_types[self._keep_synthetic_node(subject_node)] = subject_type
        result_slot = self._entry_alloca(runner.function_type.return_type, "clause.match.result")
        merge = self._builder.function.append_basic_block("clause_match_merge")
        for index, arm in enumerate(matched.children):
            selected = self._builder.function.append_basic_block("clause_match_arm")
            skipped = self._builder.function.append_basic_block("clause_match_next")
            self._builder.cbranch(self._emit_match_pattern(arm.children[0], subject, subject_type), selected, skipped)
            self._builder.position_at_end(selected)
            saved_locals, saved_types = self._locals, self._local_semantic_types
            tail = None
            if self._cps_clause_guard_performs(arm):
                fallback = ASTNode(ASTType.MATCH_STATEMENT, subject_node, matched.children[index + 1 :])
                tail = self._cps_clause_match_tail([fallback, *statements[1:]], runner, request, layouts, options)
            self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
            names = self._pattern_binding_names(arm.children[0])
            aliases = {}
            arm_options = dict(options)
            for name in names:
                if name not in self._locals:
                    continue
                alias = f".sigil.effect.clause.shadow.{len(self.module.globals)}.{name}"
                aliases[name] = alias
                self._locals[alias] = self._locals[name]
                self._local_semantic_types[alias] = self._local_semantic_types[name]
                for key in ("managed_names", "owned_names"):
                    present = arm_options.get(key, frozenset())
                    if name in present:
                        arm_options[key] = (present - {name}) | {alias}
            saved_tracking = (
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
            self._emit_match_bindings(arm.children[0], subject, subject_type)
            (
                self._option_locals,
                self._list_locals,
                self._set_locals,
                self._map_locals,
                self._class_locals,
                self._closure_locals,
            ) = saved_tracking
            arm_options["owned_names"] = arm_options.get("owned_names", frozenset()) | set(names)
            scope_exit = ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_match_scope_exit": (names, aliases)})
            action = arm.children[-1]
            if action.metadata.get("cps_clause_arm"):
                steps = action.children[0].children
            else:
                steps = self._cps_clause_arm_steps(action, f"arm.{len(self.module.globals)}")
            if steps is None and action.type not in {
                ASTType.CALL_EXPRESSION,
                ASTType.PERFORM_EXPRESSION,
                ASTType.RESUME_EXPRESSION,
                ASTType.ABORT_EXPRESSION,
            }:
                binding = ASTNode(
                    ASTType.VARIABLE_DECLARATION,
                    ASTDeclaration(f".sigil.effect.clause.arm.{len(self.module.globals)}", None),
                    [action],
                )
                self._synthetic_node_types[self._keep_synthetic_node(binding)] = self._node_semantic_type(action)
                action = binding
            steps = steps or [action]
            if len(arm.children) == 3:
                if self._cps_clause_guard_performs(arm):
                    name = f".sigil.effect.clause.guard.{len(self.module.globals)}"
                    fallback = ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_clause_match_tail": tail})
                    staged = self._cps_clause_guard_stages(
                        arm.children[1],
                        [*steps, scope_exit, *statements[1:]],
                        [scope_exit, fallback],
                        name,
                    )
                    value = self._emit_cps_clause_stage(
                        staged, runner, request, layouts, owns_request=owns_request, **arm_options
                    )
                else:
                    guarded = self._builder.function.append_basic_block("clause_match_guard")
                    rejected = self._builder.function.append_basic_block("clause_match_rejected")
                    self._builder.cbranch(self._emit_expression(arm.children[1]), guarded, rejected)
                    self._builder.position_at_end(rejected)
                    for name in names:
                        kind = self._local_semantic_types[name]
                        if self._cps_clause_owns(kind):
                            self._release_typeops_value(self._builder.load(self._locals[name]), kind)
                    self._builder.branch(skipped)
                    self._builder.position_at_end(guarded)
                    value = self._emit_cps_clause_stage(
                        [*steps, scope_exit, *statements[1:]],
                        runner,
                        request,
                        layouts,
                        owns_request=owns_request,
                        **arm_options,
                    )
            else:
                value = self._emit_cps_clause_stage(
                    [*steps, scope_exit, *statements[1:]],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    **arm_options,
                )
            self._builder.store(value, result_slot)
            self._builder.branch(merge)
            self._locals, self._local_semantic_types = saved_locals, saved_types
            self._builder.position_at_end(skipped)
            if tail is not None:
                value = self._cps_clause_call_match_tail(*tail, request, owns_request, options)
                self._builder.store(value, result_slot)
                self._builder.branch(merge)
                break
        if not self._builder.block.is_terminated:
            self._builder.unreachable()
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)
