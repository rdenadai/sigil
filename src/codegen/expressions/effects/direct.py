"""Lowering of immediately handled effect operations."""

from llvmlite import ir

from src.analyzer.types import NONE
from src.parser.schema import ASTNode, ASTType


class DirectEffectCodegenMixin:
    def _emit_direct_callable_handle(self, node, source, expected_type):
        if (
            len(source.children) != 1
            or source.children[0].type != ASTType.RETURN_STATEMENT
            or (source.value.params or node.children[0].children or not source.children[0].children)
        ):
            return None
        performed = source.children[0].children[0]
        if performed.type != ASTType.PERFORM_EXPRESSION or performed.children:
            return None
        if self._type_ops_contains_complex(self._node_semantic_type(performed)) and any(
            len(clause.children) != 1 for clause in node.children[1:]
        ):
            return None
        for clause in node.children[1:]:
            if not clause.children or (clause.metadata.get("resolved_effect", clause.value[0]), clause.value[1]) != (
                performed.metadata.get("resolved_effect", performed.value[0]),
                performed.value[1],
            ):
                continue
            if len(clause.children) == 1:
                action = clause.children[0]
                if action.type == ASTType.RETURN_STATEMENT and action.children:
                    action = action.children[0]
                supported = (
                    action.type == ASTType.RESUME_EXPRESSION
                    and action.children
                    and (action.children[0].type == ASTType.IDENTIFIER and action.children[0].value in self._locals)
                )
            else:
                bindings = clause.children[:-1]
                terminal = clause.children[-1]
                supported = (
                    all(
                        binding.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                        and binding.children
                        and binding.children[0].type == ASTType.RESUME_EXPRESSION
                        and binding.children[0].children
                        and binding.children[0].children[0].type == ASTType.IDENTIFIER
                        and binding.children[0].children[0].value in self._locals
                        for binding in bindings
                    )
                    and terminal.type == ASTType.RETURN_STATEMENT
                    and terminal.children
                    and (
                        terminal.children[0].type == ASTType.IDENTIFIER
                        and terminal.children[0].value in {binding.value.name for binding in bindings}
                    )
                )
            if supported:
                handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[performed, *node.children[1:]], token=node.token)
                self._synthetic_node_types[self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
                return self._emit_direct_perform_handle(handled, expected_type)
        return None

    def _emit_direct_perform_handle(self, node: ASTNode, expected_type: object | None):
        computation = node.children[0]
        if not self._cps_supported_operation_result(self._node_semantic_type(computation)):
            raise self._error("Continuation lowering requires a supported operation result")
        for clause in node.children[1:]:
            if (
                clause.metadata.get("resolved_effect", clause.value[0]),
                clause.value[1],
            ) != (
                computation.metadata.get("resolved_effect", computation.value[0]),
                computation.value[1],
            ):
                continue
            statements = clause.children[:-1]
            action = clause.children[-1]
            if self._type_ops_contains_complex(self._node_semantic_type(computation)) and (
                statements or action.type not in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
            ):
                raise self._error("Continuation lowering requires a supported operation result")
            returned = action.type == ASTType.RETURN_STATEMENT and bool(action.children)
            if returned:
                action = action.children[0]
            elif statements:
                break
            if not returned and action.type not in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}:
                break
            previous_locals = self._locals
            previous_types = self._local_semantic_types
            self._locals = dict(previous_locals)
            self._local_semantic_types = dict(previous_types)
            owned = []
            handler_owned = []
            handler_locals = set()
            try:
                owned = self._emit_operation_bindings(computation, clause)
                computation_type = self._node_semantic_type(node)
                result_type = expected_type or computation_type
                for statement in statements:
                    if (
                        statement.type == ASTType.CALL_EXPRESSION
                        and self._handle_computation_is_pure(statement)
                        or self._effect_builtin_statement_is_pure(statement)  # type: ignore[attr-defined]
                    ):
                        self._emit_effect_discarded(statement)  # type: ignore[attr-defined]
                    elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                        initial = statement.children[0]
                        semantic_type = self._analysis["node_types"][id(statement)]
                        argument = initial.children[0] if initial.type == ASTType.RESUME_EXPRESSION else initial
                        if initial.type == ASTType.RESUME_EXPRESSION:
                            supported = self._handle_computation_is_pure(
                                argument
                            ) and self._cps_supported_operation_result(semantic_type)
                        elif initial.type == ASTType.HANDLE_EXPRESSION:
                            supported = isinstance(self._llvm_type(semantic_type), ir.IntType)
                        else:
                            supported = self._handle_computation_is_pure(initial) and (
                                isinstance(self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType))
                                or self._supported_managed_effect_type(semantic_type)
                            )
                        if not supported:
                            raise self._error("Continuation lowering does not support this handler binding")
                        source_type = self._node_semantic_type(argument)
                        if initial.type == ASTType.RESUME_EXPRESSION:
                            source_type = self._node_semantic_type(computation)
                            value = self._cps_resume_value(argument, source_type)
                            if value.type != self._llvm_type(computation_type):
                                value = self._coerce_option_payload(value, computation_type, source_type=source_type)
                            source_type = computation_type
                        else:
                            value = self._emit_expression(argument, semantic_type)
                        if value.type != self._llvm_type(semantic_type):
                            value = self._coerce_option_payload(value, semantic_type, source_type=source_type)
                        if self._cps_owned_value_type(semantic_type) and self._effect_value_is_borrowed_as(
                            argument, semantic_type
                        ):
                            self._retain_managed(value, semantic_type)
                        slot = self._entry_alloca(value.type, statement.value.name)
                        self._builder.store(value, slot)
                        self._locals[statement.value.name] = slot
                        self._local_semantic_types[statement.value.name] = semantic_type
                        handler_locals.add(statement.value.name)
                        if self._cps_owned_value_type(semantic_type):
                            handler_owned.append((slot, semantic_type))
                    elif (
                        statement.type == ASTType.ASSIGNMENT_EXPRESSION
                        and statement.children[0].type == ASTType.IDENTIFIER
                        and statement.children[0].value in handler_locals
                        and self._handle_computation_is_pure(statement.children[1])
                    ):
                        self._emit_assignment(statement)
                    else:
                        raise self._unsupported_effect_code(  # type: ignore[attr-defined]
                            "Continuation lowering does not support this handler statement", statement
                        )
                action_value = (
                    action.children[0]
                    if action.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
                    else action
                )
                previous_handler = getattr(self, "_active_effect_handler", None)
                self._active_effect_handler = getattr(self, "_active_outer_effect_handler", None)
                try:
                    if result_type == NONE and action_value.type == ASTType.NONE_LITERAL:
                        return ir.Constant(ir.IntType(8), 0)
                    source_type = self._node_semantic_type(action_value)
                    if action.type == ASTType.RESUME_EXPRESSION or (
                        action.type == ASTType.ABORT_EXPRESSION and self._type_ops_contains_complex(result_type)
                    ):
                        source_type = self._node_semantic_type(computation)
                        result = self._cps_resume_value(action_value, source_type)
                    else:
                        result = self._emit_expression(action_value, computation_type)
                    if result.type != self._llvm_type(computation_type):
                        result = self._coerce_option_payload(result, computation_type, source_type=source_type)
                    source_type = computation_type
                    if result.type != self._llvm_type(result_type):
                        result = self._coerce_option_payload(result, result_type, source_type=source_type)
                    if self._cps_owned_value_type(result_type) and self._effect_value_is_borrowed_as(
                        action_value, result_type
                    ):
                        self._retain_managed(result, result_type)
                    if self._type_ops_contains_complex(result_type) and action.type in {
                        ASTType.RESUME_EXPRESSION,
                        ASTType.ABORT_EXPRESSION,
                    }:
                        return self._mark_owned_typeops_result(node, result)
                    return result
                finally:
                    self._active_effect_handler = previous_handler
            finally:
                for slot, semantic_type in reversed(handler_owned):
                    self._release_managed(self._builder.load(slot), semantic_type)
                for value, semantic_type in owned:
                    self._release_managed(value, semantic_type)
                self._locals = previous_locals
                self._local_semantic_types = previous_types
        raise self._error("Continuation lowering is required for effectful handle expressions")

    def _emit_deep_perform(self, perform: ASTNode, handler: ASTNode):
        nested = ASTNode(ASTType.HANDLE_EXPRESSION, children=[perform, *handler.children[1:]], token=perform.token)
        return self._emit_direct_perform_handle(nested, self._node_semantic_type(perform))
