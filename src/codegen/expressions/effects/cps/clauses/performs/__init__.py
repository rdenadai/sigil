"""Suspend a handler clause for an operation handled by its parent."""

from llvmlite import ir

from src.analyzer.types import BOOL, NONE, OptionType, UnionType
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class ClausePerformCPSCodegenMixin:
    def _cps_clause_has_outer_perform(self, clause, result_type):
        nodes = list(self._nodes(self._cps_clause_statements(clause)))
        return any(
            self._cps_clause_perform_binding_supported(statement)
            or self._cps_clause_perform_statement_supported(statement)
            or self._cps_clause_return_perform_supported(statement, result_type)
            for statement in nodes
        ) or any(
            isinstance(statement.value, ASTNode)
            and any(self._cps_clause_perform_statement_supported(child) for child in self._nodes(statement.value))
            for statement in nodes
        )

    def _cps_clause_pure_binding(self, statement):
        return (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and bool(statement.children)
            and self._cps_supported_operation_result(self._node_semantic_type(statement))
            and (
                self._node_semantic_type(statement.children[0]) == self._node_semantic_type(statement)
                or self._cps_clause_wraps_option(statement)
                or self._cps_clause_binds_none(statement)
                # The analyzer already checked that the value fits one of the union's members.
                or isinstance(self._node_semantic_type(statement), UnionType)
            )
            and (
                self._cps_cleanup_expression_is_synchronous(statement.children[0])
                or self._cps_pure_record_literal(statement.children[0])
            )
        )

    def _cps_clause_wraps_option(self, statement):
        """Report a binding such as `let p: Option[Point] = Point { ... }` that wraps its value."""
        kind = self._node_semantic_type(statement)
        return isinstance(kind, OptionType) and self._node_semantic_type(statement.children[0]) == kind.inner

    def _cps_clause_binds_none(self, statement):
        """Report `let p: Option[Point] = None`, whose literal has its own type in a match arm."""
        return (
            isinstance(self._node_semantic_type(statement), OptionType)
            and statement.children[0].type == ASTType.NONE_LITERAL
        )

    def _emit_cps_clause_pure_binding(self, statement):
        kind = self._node_semantic_type(statement)
        if self._type_substitutions:
            kind = self._substitute_type(kind, self._type_substitutions)
        if self._type_ops_contains_complex(kind):
            value = self._cps_resume_value(statement.children[0], kind)
        else:
            source = self._node_semantic_type(statement.children[0])
            union = isinstance(kind, UnionType) and source != kind
            expected = kind if union or self._cps_clause_binds_none(statement) else None
            value = self._emit_expression(statement.children[0], expected)
            if self._cps_owned_value_type(source) and self._effect_value_is_borrowed(statement.children[0]):
                self._retain_managed(value, kind if union else source)
            if self._cps_clause_wraps_option(statement):
                value = self._coerce_option_payload(value, kind, source_type=source)
        slot = self._entry_alloca(value.type, statement.value.name)
        self._builder.store(value, slot)
        self._locals[statement.value.name] = slot
        self._local_semantic_types[statement.value.name] = kind
        return kind

    def _cps_clause_normalize_bound_resume(self, item, position):
        if (
            item.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or not item.children
            or item.children[0].type != ASTType.RESUME_EXPRESSION
            or not item.children[0].children
            or self._handle_computation_is_pure(item.children[0].children[0])
        ):
            return None
        resume = item.children[0]
        argument = resume.children[0]
        kind = self._node_semantic_type(argument)
        name = f".sigil.effect.clause.argument.{len(self.module.globals)}.{position}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument], argument.token)
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
        lowered = ASTNode(resume.type, resume.value, [identifier], resume.token, dict(resume.metadata))
        declaration = ASTNode(item.type, item.value, [lowered], item.token, dict(item.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = kind
        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
        self._synthetic_node_types[self._keep_synthetic_node(lowered)] = self._node_semantic_type(resume)
        self._synthetic_node_types[self._keep_synthetic_node(declaration)] = self._node_semantic_type(item)
        return [*self._cps_normalize_block([binding], str(position))[0], declaration]

    def _cps_clause_normalize_terminal_binding(self, item):
        if item.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} or not item.children:
            return item

        def normalize(expression):
            children = [normalize(child) for child in expression.children]
            if any(child is not original for child, original in zip(children, expression.children, strict=True)):
                lowered = ASTNode(
                    expression.type, expression.value, children, expression.token, dict(expression.metadata)
                )
                kind = self._node_semantic_type(expression)
                self._synthetic_node_types[self._keep_synthetic_node(lowered)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(lowered)] = kind
                expression = lowered
            return self._emit_effectful_terminal_call(expression) or expression

        terminal = normalize(item.children[0])
        if terminal is item.children[0]:
            return item
        declaration = ASTNode(item.type, item.value, [terminal], item.token, dict(item.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(declaration)] = self._node_semantic_type(item)
        return declaration

    def _cps_clause_statements(self, clause):
        if "cps_clause_statements" not in clause.metadata:
            for node in self._nodes(clause.children):
                if node.type == ASTType.RETURN_STATEMENT and not node.children:
                    node.children.append(ASTNode(ASTType.NONE_LITERAL, token=node.token))
                    self._synthetic_node_types[self._keep_synthetic_node(node.children[0])] = NONE
            statements = []
            for position, item in enumerate(self._cps_clause_value_matches(clause.children)):
                item = self._cps_clause_normalize_terminal_binding(item)
                resumed = self._cps_clause_normalize_bound_resume(item, position)
                if resumed is not None:
                    statements.extend(resumed)
                    continue
                if item.type == ASTType.TRY_STATEMENT and any(
                    child.type == ASTType.CATCH_CLAUSE for child in item.children
                ):
                    has_finally = any(child.type == ASTType.FINALLY_CLAUSE for child in item.children)
                    first_try = next(
                        (
                            index
                            for index, statement in enumerate(item.value)
                            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                            and statement.children
                            and statement.children[0].type == ASTType.TRY_EXPRESSION
                        ),
                        None,
                    )
                    if first_try and all(
                        self._cps_clause_pure_binding(statement)
                        or not has_finally
                        and self._cps_clause_perform_binding_supported(statement)
                        or statement.type == ASTType.CALL_EXPRESSION
                        and self._handle_computation_is_pure(statement)
                        for statement in item.value[:first_try]
                    ):
                        statements.extend(item.value[:first_try])
                        statements.append(
                            ASTNode(item.type, item.value[first_try:], item.children, item.token, dict(item.metadata))
                        )
                        continue
                    statements.append(item)
                    continue
                assignment = self._cps_clause_normalize_assignment(item, position)
                if assignment is not None:
                    statements.extend(assignment)
                    continue
                if (
                    item.type == ASTType.LOOP_STATEMENT
                    and isinstance(item.value, ASTNode)
                    and not self._handle_computation_is_pure(item.value)
                ):
                    statements.extend(self._cps_clause_normalize_nested_assignments(item, str(position)))
                else:
                    statements.extend(
                        lowered
                        for index, node in enumerate(self._cps_normalize_block([item], str(position))[0])
                        for lowered in self._cps_clause_normalize_nested_assignments(node, f"{position}.{index}")
                    )
            for position, statement in enumerate(statements):
                if statement.type == ASTType.MATCH_STATEMENT and not self._handle_computation_is_pure(statement.value):
                    subject = statement.value
                    kind = self._node_semantic_type(subject)
                    if not self._cps_supported_operation_result(kind):
                        continue
                    name = f".sigil.effect.clause.subject.{len(self.module.globals)}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [subject])
                    identifier = ASTNode(ASTType.IDENTIFIER, name, token=subject.token)
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = kind
                    self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
                    prefix = self._cps_normalize_block([binding])[0]
                    matched = ASTNode(ASTType.MATCH_STATEMENT, identifier, statement.children, statement.token)
                    statements = [*statements[:position], *prefix, matched, *statements[position + 1 :]]
                    break
                if statement.type != ASTType.CONDITIONAL_STATEMENT:
                    continue
                condition = statement.children[0].value
                if condition.type == ASTType.PERFORM_EXPRESSION and self._node_semantic_type(condition) == BOOL:
                    name = f".sigil.effect.clause.condition.{len(self.module.globals)}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [condition])
                    identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
                    self._synthetic_node_types[self._keep_synthetic_node(identifier)] = BOOL
                    first = statement.children[0]
                    taken = ASTNode(first.type, identifier, first.children, first.token, dict(first.metadata))
                    conditional = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, *statement.children[1:]])
                    statements = [*statements[:position], binding, conditional, *statements[position + 1 :]]
                    break
            if statements:
                terminal = self._cps_clause_bind_action_argument(statements[-1], "terminal")
                if terminal is not None:
                    statements = [*statements[:-1], *terminal]
            clause.metadata["cps_clause_statements"] = self._cps_clause_lower_matches(statements)
        return clause.metadata["cps_clause_statements"]

    def _cps_clause_bind_action_argument(self, terminal, position):
        """Bind the argument of a `resume` or `abort` that performs, so the action itself does not."""
        action = terminal.children[0] if terminal.type == ASTType.RETURN_STATEMENT and terminal.children else terminal
        if (
            action.type not in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
            or not action.children
            or self._handle_computation_is_pure(action.children[0])
        ):
            return None
        argument = action.children[0]
        kind = self._node_semantic_type(argument)
        name = f".sigil.effect.clause.argument.{len(self.module.globals)}.{position}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument], argument.token)
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = kind
        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
        prefix = self._cps_normalize_block([binding], f"argument.{position}")[0]
        lowered = ASTNode(action.type, children=[identifier], token=action.token)
        returned = (
            ASTNode(ASTType.RETURN_STATEMENT, children=[lowered])
            if terminal.type == ASTType.RETURN_STATEMENT
            else lowered
        )
        return [*prefix, returned]

    def _cps_clause_perform_statement_supported(self, statement):
        if statement.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
            return self._cps_effectful_call(statement) is not None
        return (
            statement.type == ASTType.PERFORM_EXPRESSION
            and self._cps_supported_operation_result(self._node_semantic_type(statement))
            and all(self._handle_computation_is_pure(argument) for argument in statement.children)
        )

    def _cps_clause_discarded_perform_node(self, statement):
        name = f".sigil.effect.clause.discarded.{len(self.module.globals)}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [statement], statement.token)
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = self._node_semantic_type(statement)
        return binding

    def _cps_clause_return_perform_supported(self, statement, result_type):
        if statement.type != ASTType.RETURN_STATEMENT or not statement.children:
            return False
        performed = statement.children[0]
        return (
            performed.type == ASTType.PERFORM_EXPRESSION
            and self._node_semantic_type(performed) == result_type
            and self._cps_supported_operation_result(result_type)
            and all(self._handle_computation_is_pure(argument) for argument in performed.children)
        )

    def _cps_clause_return_perform_nodes(self, statement):
        performed = statement.children[0]
        kind = self._node_semantic_type(performed)
        name = f".sigil.effect.clause.return.{len(self.module.globals)}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed], statement.token)
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.token)
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = kind
        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
        return binding, ASTNode(ASTType.RETURN_STATEMENT, children=[identifier], token=statement.token)

    def _cps_clause_perform_binding_supported(self, statement):
        if statement.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            return False
        performed = statement.children[0]
        if performed.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}:
            return not self._handle_computation_is_pure(performed) and self._cps_supported_operation_result(
                self._node_semantic_type(performed)
            )
        if performed.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
            return self._cps_effectful_call(performed) is not None
        return (
            performed.type == ASTType.PERFORM_EXPRESSION
            and self._cps_supported_operation_result(self._node_semantic_type(performed))
            and all(
                self._cps_supported_operation_result(self._node_semantic_type(argument))
                and self._handle_computation_is_pure(argument)
                for argument in performed.children
            )
        )

    def _emit_cps_clause_perform_stage(
        self,
        statement,
        remaining,
        runner,
        request,
        layouts,
        *,
        owns_request,
        handler_environment,
        managed_names,
        owned_names,
        discard=False,
        on_fallthrough=None,
        on_continue=None,
        on_break=None,
        loop_keys=None,
    ):
        performed = statement.children[0]
        if performed.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}:
            performed = self._cps_clause_guard_safe_call(performed)
            statement = ASTNode(statement.type, statement.value, [performed], statement.token, dict(statement.metadata))
            self._synthetic_node_types[self._keep_synthetic_node(statement)] = self._node_semantic_type(performed)
        if performed.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
            return self._emit_cps_clause_call_stage(
                statement,
                remaining,
                runner,
                request,
                layouts,
                owns_request=owns_request,
                handler_environment=handler_environment,
                managed_names=managed_names,
                owned_names=owned_names,
                discard=discard,
                on_fallthrough=on_fallthrough,
                on_continue=on_continue,
                on_break=on_break,
                loop_keys=loop_keys,
            )
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        zero = ir.Constant(integer, 0)
        outcome_type = runner.function_type.return_type
        value_type = self._node_semantic_type(performed)
        prepared = self._cps_operation_arguments(performed)
        arguments = tuple(value for value, _, _ in prepared)
        captures = [
            (name, self._builder.load(slot), kind)
            for name, slot in self._locals.items()
            if (kind := self._local_semantic_types.get(name)) is not None
        ]
        shared_names = self._cps_shared_capture_names()
        hold = self.module.globals.get("sigil_effect_frame_hold") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_hold"
        )
        request_index = 2 + len(arguments)
        captured, managed_indices = self._cps_clause_frame_captures(
            captures, managed_names, owned_names, request_index + 1
        )
        fields = [
            self._effect_operation_name(
                str(performed.metadata.get("resolved_effect", performed.value[0])), str(performed.value[1])
            ),
            ir.Constant(pointer, None),
            *arguments,
            request if owns_request else self._builder.call(hold, (request,)),
            *captured,
        ]
        handler_index = None
        if handler_environment is not None:
            handler_index = len(fields)
            retain_environment = hold if getattr(self, "_cps_shared_handler", None) else self._cps_clause_runtime()[0]
            fields.append(self._builder.call(retain_environment, (handler_environment,)))
        for index, (_, kind, borrowed) in enumerate(prepared, start=2):
            if self._cps_owned_value_type(kind):
                managed_indices[index] = kind
                if borrowed:
                    self._retain_managed(fields[index], kind)
        name = f".sigil.effect.clause.perform.{len(self.module.globals)}"
        callback = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, self._result_payload_llvm_type(value_type))),
            name=f"{name}.resume",
        )
        callback.linkage = "private"
        fields[1] = self._builder.bitcast(callback, pointer)
        owned_indices = (request_index, handler_index) if handler_index is not None else (request_index,)
        frame, layout = self._cps_clause_frame(
            fields, owned_indices, name, managed_indices=managed_indices, deep_copy_complex=True
        )
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_shared_handler = getattr(self, "_cps_shared_handler", None)
        saved_cleanup_frame = getattr(self, "_cps_cleanup_frame", None)
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._cps_cleanup_frame = callback.args[0]
        self._locals, self._local_semantic_types = {}, {}
        try:
            data = self._builder.bitcast(callback.args[0], layout.as_pointer())
            restored_request = self._builder.load(self._builder.gep(data, (zero, ir.Constant(integer, request_index))))
            restored_handler = (
                self._builder.load(self._builder.gep(data, (zero, ir.Constant(integer, handler_index))))
                if handler_index is not None
                else None
            )
            for index, (capture, _, kind) in enumerate(captures, start=request_index + 1):
                self._locals[capture] = self._builder.gep(data, (zero, ir.Constant(integer, index)))
                self._local_semantic_types[capture] = kind
            self._cps_rebind_shared_captures(restored_handler, shared_names)
            if loop_keys is not None:
                self._builder.store(restored_request, self._locals[loop_keys[0]])
                if restored_handler is not None:
                    self._builder.store(restored_handler, self._locals[loop_keys[1]])
            if not discard:
                destination = self._node_semantic_type(statement)
                if self._type_substitutions:
                    destination = self._substitute_type(destination, self._type_substitutions)
                value = callback.args[1]
                if value.type != self._llvm_type(destination):
                    value = self._coerce_option_payload(value, destination, source_type=value_type)
                slot = self._entry_alloca(value.type, statement.value.name)
                self._builder.store(value, slot)
                self._locals[statement.value.name] = slot
                self._local_semantic_types[statement.value.name] = destination
            retained = (
                frozenset({statement.value.name}) if not discard and self._cps_clause_owns(destination) else frozenset()
            )
            result = self._emit_cps_clause_stage(
                remaining,
                runner,
                restored_request,
                layouts,
                owns_request=False,
                # A new binding shadows the frame's borrowed capture of the same name.
                managed_names=frozenset(
                    name
                    for name, _, _ in captures
                    if name in managed_names | owned_names and (discard or name != statement.value.name)
                ),
                owned_names=retained,
                handler_environment=restored_handler,
                on_fallthrough=on_fallthrough,
                on_continue=on_continue,
                on_break=on_break,
                loop_keys=loop_keys,
            )
            if discard:
                self._cps_clause_release(callback.args[1], value_type)
            self._cps_transfer_cleanup_context(callback.args[0], result)
            self._builder.ret(result)
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._cps_shared_handler = saved_shared_handler
            self._cps_cleanup_frame = saved_cleanup_frame
        suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
        return self._builder.insert_value(suspended, frame, 2)
