"""Safety gate for handles that cannot suspend."""

from collections import defaultdict, deque

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, VariableSymbol
from src.analyzer.types import (
    INT32,
    NONE,
    STRING,
    CollectionType,
    FunctionType,
    GenericType,
    PrimitiveType,
    RecordType,
)
from src.codegen.expressions.lifetimes import REPLACED_READ, take_kept_value
from src.codegen.statements.ownership import DISCARDED_EXPRESSIONS
from src.parser.schema import ASTNode, ASTType

from .control_flow import EffectConditionalCodegenMixin
from .dispatch import EffectDispatchCodegenMixin
from .direct import DirectEffectCodegenMixin
from .frames import EffectAbort, EffectFrameCodegenMixin
from .worklist import FrameWorklistCodegenMixin


class EffectsCodegenMixin(
    EffectConditionalCodegenMixin,
    EffectDispatchCodegenMixin,
    EffectFrameCodegenMixin,
    FrameWorklistCodegenMixin,
    DirectEffectCodegenMixin,
):
    def _compose_callable_suffix(self, source: ASTNode, suffix: ASTNode | None) -> ASTNode:
        if suffix is None:
            return source
        if not source.children or source.children[-1].type != ASTType.RETURN_STATEMENT:
            raise self._error("Continuation lowering requires a terminal callable return")
        expression = ASTNode(
            suffix.type,
            suffix.value,
            [source.children[-1].children[0], suffix.children[1]],
            suffix.token,
            dict(suffix.metadata),
        )
        self._synthetic_node_types[self._keep_synthetic_node(expression)] = self._node_semantic_type(suffix)  # type: ignore[attr-defined]
        returned = ASTNode(ASTType.RETURN_STATEMENT, children=[expression], token=source.children[-1].token)
        return ASTNode(ASTType.FUNCTION_DECLARATION, source.value, [*source.children[:-1], returned], source.token)

    def _emit_forwarded_callable_handle(self, node: ASTNode, source: ASTNode):
        call = node.children[0]
        if not source.value.params or len(call.children) != len(source.value.params) or not source.children:
            return None
        if (
            len(source.children) == 2
            and source.children[0].type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and source.children[1].type == ASTType.RETURN_STATEMENT
            and source.children[1].children
        ):
            binding = source.children[0]
            expression = source.children[1].children[0]
            if (
                expression.type != ASTType.BINARY_EXPRESSION
                or expression.children[0].type != ASTType.IDENTIFIER
                or expression.children[0].value != binding.value.name
            ):
                return None
            suffix = expression
            forwarded_call = binding.children[0]
        elif (
            len(source.children) == 1
            and source.children[0].type == ASTType.RETURN_STATEMENT
            and source.children[0].children
        ):
            expression = source.children[0].children[0]
            suffix = None
            if expression.type == ASTType.BINARY_EXPRESSION and len(expression.children) == 2:
                suffix = expression
                forwarded_call = expression.children[0]
            else:
                forwarded_call = expression
        else:
            return None
        if suffix is not None:
            if not self._handle_computation_is_pure(expression.children[1]):
                return None
        argument = call.children[0]
        if (
            forwarded_call.type != ASTType.CALL_EXPRESSION
            or forwarded_call.value != source.value.params[0].name
            or len(forwarded_call.children) != len(source.value.params) - 1
            or argument.type != ASTType.IDENTIFIER
        ):
            return None
        forwarded_arguments = []
        for parameter, forwarded_argument, actual_argument in zip(
            source.value.params[1:], forwarded_call.children, call.children[1:], strict=True
        ):
            if (
                forwarded_argument.type != ASTType.IDENTIFIER
                or forwarded_argument.value != parameter.name
                or actual_argument.type != ASTType.IDENTIFIER
                or not self._handle_computation_is_pure(actual_argument)
            ):
                return None
            forwarded_arguments.append(actual_argument)
        operation = ASTNode(
            ASTType.CALL_EXPRESSION,
            argument.value,
            forwarded_arguments,
            token=argument.token,
            metadata={"resolved_symbol": argument.metadata.get("resolved_symbol")},
        )
        forwarded = ASTNode(ASTType.HANDLE_EXPRESSION, children=[operation, *node.children[1:]], token=node.token)
        self._synthetic_node_types[self._keep_synthetic_node(forwarded)] = self._node_semantic_type(node)  # type: ignore[attr-defined]
        direct_source = self._effect_source(operation)
        if direct_source is not None and self._function_has_perform(direct_source):
            return self._emit_suspended_function_handle(forwarded, self._compose_callable_suffix(direct_source, suffix))
        sources = self._local_effect_sources(operation)
        return self._emit_mutable_effect_handle(forwarded, sources, suffix) if sources else None

    def _emit_effect_trap(self, node: ASTNode, name: str, signature=None) -> None:
        signature = signature or self._analysis["symbols"][node.value.name].type
        function = self.module.globals.get(name)
        if not isinstance(function, ir.Function):
            function = ir.Function(self.module, self._callable_function_type(signature), name=name)
        if function.blocks:
            return
        self._cps_checked_statement: ASTNode | None = node
        body = [self._rewrite_omitted_default_calls(statement) for statement in node.children]
        if any(rewritten is not original for rewritten, original in zip(body, node.children, strict=True)):
            source = ASTNode(ASTType.FUNCTION_DECLARATION, node.value, body, node.token)
            if self._emit_linear_cps_entry(source, function, signature):
                for flag in ("cps_sequence_lowered", "cps_normalized"):
                    if source.metadata.get(flag):
                        node.metadata[flag] = True
                return
        if self._emit_recursive_cps_entry(node, function, signature):
            return
        if self._emit_if_cps_entry(node, function, signature):
            return
        if self._emit_conditional_cps_entry(node, function, signature):
            return
        if self._emit_simple_effect_entry(node, function, signature):
            return
        # The check stops at the statement that it rejects. A statement that the lowering made may have no line.
        rejected = self._cps_checked_statement
        raise self._unsupported_effect_code(
            f"Continuation lowering is required for effectful function '{node.value.name}'",
            rejected if rejected is not None and rejected.token is not None else node,
        )

    def _unsupported_effect_code(self, message: str, node: ASTNode):
        """Return the error for code that the check accepts and the lowering does not, with its line and a way out."""
        line = f" at line {node.token.line}" if node.token is not None else ""
        return self._error(f"{message}{line}; moving part of the code into a function of its own can avoid it")  # type: ignore[attr-defined]

    def _locate_effect_error(self, error: Exception, node: ASTNode) -> Exception:
        """Add the line of `node` to an error for code that the lowering does not support, unless it has one."""
        message = str(error)
        if not message.startswith("Continuation lowering") or " at line " in message:
            return error
        return self._unsupported_effect_code(message, node)

    def _effect_source(self, call: ASTNode) -> ASTNode | None:
        if call.type != ASTType.CALL_EXPRESSION:
            return None
        resolved = call.metadata.get("resolved_symbol")
        name = (
            resolved.callable_target.name
            if isinstance(resolved, VariableSymbol) and resolved.callable_target
            else call.value
        )
        sources = getattr(self, "_effect_function_sources", None)
        if sources is None:
            sources = self._effect_function_sources = {
                candidate.value.name: candidate
                for candidate in self._ast.get("body", ())
                if candidate.type == ASTType.FUNCTION_DECLARATION
            }
        source = sources.get(name)
        if source is None or (
            resolved is not self._analysis["symbols"].get(name)
            and not (
                isinstance(resolved, VariableSymbol) and resolved.callable_target is self._analysis["symbols"].get(name)
            )
        ):
            return None
        return source

    @staticmethod
    def _supported_managed_effect_type(semantic_type: object) -> bool:
        return semantic_type == STRING or (
            isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list[")
        )

    def _emit_operation_bindings(self, perform: ASTNode, clause: ASTNode):
        owned = []
        effect_name = str(perform.metadata.get("resolved_effect", perform.value[0]))
        parameter_types = self._effect_symbol(effect_name).operations[perform.value[1]][0]
        if any(
            not self._handle_computation_is_pure(argument) or not self._cps_supported_operation_result(parameter_type)
            for argument, parameter_type in zip(perform.children, parameter_types, strict=True)
        ):
            raise self._error("Continuation lowering is required for performed operation arguments")
        for binding, (value, semantic_type, borrowed) in zip(
            clause.value[2], self._cps_operation_arguments(perform), strict=True
        ):
            if self._cps_owned_value_type(semantic_type):
                if borrowed:
                    self._retain_managed(value, semantic_type)
                owned.append((value, semantic_type))
            slot = self._entry_alloca(value.type, binding)
            self._builder.store(value, slot)
            self._locals[binding] = slot
            self._local_semantic_types[binding] = semantic_type
        return owned

    def _function_has_perform(self, node: ASTNode, seen: set[str] | None = None) -> bool:
        sources = getattr(self, "_effect_function_sources", None)
        if sources is None:
            sources = self._effect_function_sources = {
                candidate.value.name: candidate
                for candidate in self._ast.get("body", ())
                if candidate.type == ASTType.FUNCTION_DECLARATION
            }
        reachable = getattr(self, "_effect_reaching_perform", None)
        if reachable is None:
            dependents = defaultdict(set)
            reachable = set()
            for name, source in sources.items():
                pending = list(source.children)
                while pending:
                    current = pending.pop()
                    if not isinstance(current, ASTNode) or current.type in {
                        ASTType.FUNCTION_DECLARATION,
                        ASTType.LAMBDA_EXPRESSION,
                    }:
                        continue
                    if current.type == ASTType.PERFORM_EXPRESSION:
                        reachable.add(name)
                    elif (
                        current.type == ASTType.SAFE_MEMBER_EXPRESSION
                        and (access := current.metadata.get("safe_member_access")) is not None
                        and self._cps_effectful_call(access) is not None  # type: ignore[attr-defined]
                    ):
                        reachable.add(name)
                    elif current.type == ASTType.CALL_EXPRESSION:
                        called = self._effect_source(current)
                        if called is not None:
                            dependents[called.value.name].add(name)
                        pending.extend(
                            argument
                            for argument, omitted in zip(
                                current.metadata.get("bound_arguments", ()),
                                current.metadata.get("bound_argument_defaults", ()),
                            )
                            if omitted
                        )
                    pending.extend(current.children)
                    receiver = current.metadata.get("junction_receiver_expression")
                    if isinstance(receiver, ASTNode):
                        pending.append(receiver)
                    values = current.value if isinstance(current.value, (list, tuple)) else (current.value,)
                    pending.extend(value for value in values if isinstance(value, ASTNode))
            queue = deque(reachable)
            while queue:
                for caller in dependents[queue.popleft()] - reachable:
                    reachable.add(caller)
                    queue.append(caller)
            self._effect_reaching_perform = reachable
        if sources.get(node.value.name) is node:
            return node.value.name in reachable
        visited = set() if seen is None else set(seen)
        visited.add(node.value.name)
        pending = list(node.children)
        while pending:
            current = pending.pop()
            if not isinstance(current, ASTNode) or current.type in {
                ASTType.FUNCTION_DECLARATION,
                ASTType.LAMBDA_EXPRESSION,
            }:
                continue
            if current.type == ASTType.PERFORM_EXPRESSION:
                return True
            if (
                current.type == ASTType.SAFE_MEMBER_EXPRESSION
                and (access := current.metadata.get("safe_member_access")) is not None
                and self._cps_effectful_call(access) is not None  # type: ignore[attr-defined]
            ):
                return True
            if current.type == ASTType.CALL_EXPRESSION:
                called = self._effect_source(current)
                if called is not None and called.value.name not in visited:
                    if called.value.name in reachable:
                        return True
                    visited.add(called.value.name)
                    pending.extend(called.children)
                pending.extend(
                    argument
                    for argument, omitted in zip(
                        current.metadata.get("bound_arguments", ()),
                        current.metadata.get("bound_argument_defaults", ()),
                    )
                    if omitted
                )
            pending.extend(current.children)
            receiver = current.metadata.get("junction_receiver_expression")
            if isinstance(receiver, ASTNode):
                pending.append(receiver)
            values = current.value if isinstance(current.value, (list, tuple)) else (current.value,)
            pending.extend(value for value in values if isinstance(value, ASTNode))
        return False

    def _function_cps_forwardable(self, node: ASTNode) -> bool:
        if (
            not node.children
            or node.children[-1].type != ASTType.RETURN_STATEMENT
            or any(
                statement.type != ASTType.CALL_EXPRESSION
                or self._node_semantic_type(statement) != NONE
                or not self._handle_computation_is_pure(statement)
                for statement in node.children[:-1]
            )
        ):
            return False
        returned = node.children[-1].children[0]
        if returned.type == ASTType.HANDLE_EXPRESSION and len(returned.children) > 1:
            source_type = self._analysis["symbols"][node.value.name].type
            parameter_types = dict(
                zip((param.name for param in node.value.params), source_type.parameters, strict=True)
            )
            if any(
                not self._cps_clause_forwards_perform(clause)
                and not self._cps_clause_flow_supported(clause, self._analysis["symbols"][node.value.name].type)
                and not self._effect_builtin_statement_is_pure(statement, parameter_types)
                and (
                    child.type == ASTType.PERFORM_EXPRESSION
                    or child.type == ASTType.CALL_EXPRESSION
                    and not self._handle_computation_is_pure(child)
                )
                for clause in returned.children[1:]
                for statement in clause.children
                for child in self._nodes(statement)
            ):
                return False
            returned = returned.children[0]
        while returned.type == ASTType.BINARY_EXPRESSION and returned.value == "+":
            suffix = returned.children[1]
            if suffix.type != ASTType.INTEGER_LITERAL and not (
                suffix.type == ASTType.CALL_EXPRESSION
                and not suffix.children
                and self._handle_computation_is_pure(suffix)
                and self._effect_source(suffix) is not None
                and self._node_semantic_type(suffix) == INT32
            ):
                return False
            returned = returned.children[0]
        symbol = returned.metadata.get("resolved_symbol")
        signature = returned.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        omitted = returned.metadata.get("bound_argument_defaults")
        return (
            returned.type == ASTType.CALL_EXPRESSION
            and isinstance(signature, FunctionType)
            and bool(signature.effects - {"Blocking"})
            and all(self._handle_computation_is_pure(argument) for argument in returned.children)
            and not (omitted is None and any(signature.default_effects))
            and not (
                omitted is not None
                and any(used and effects for used, effects in zip(omitted, signature.default_effects, strict=False))
            )
        )

    def _inline_suspended_return_calls(self, node: ASTNode, seen: frozenset[str] = frozenset()) -> ASTNode:
        if node.type == ASTType.CALL_EXPRESSION and not node.children:
            called = self._effect_source(node)
            if called is not None and self._function_has_perform(called):
                if called.value.name in seen:
                    raise self._error("Continuation lowering does not support recursive effectful calls")
                if len(called.children) != 1 or called.children[0].type != ASTType.RETURN_STATEMENT:
                    raise self._error("Continuation lowering requires a direct return in called function")
                return self._inline_suspended_return_calls(called.children[0].children[0], seen | {called.value.name})
        children = [self._inline_suspended_return_calls(child, seen) for child in node.children]
        if all(child is original for child, original in zip(children, node.children, strict=True)):
            return node
        cloned = ASTNode(node.type, node.value, children, node.token, dict(node.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(cloned)] = self._node_semantic_type(node)  # type: ignore[attr-defined]
        return cloned

    def _suspended_return(self, node: ASTNode):
        statements = list(node.children)
        signature = node.metadata.get("cps_signature") or self._analysis["symbols"][node.value.name].type
        if (
            statements
            and statements[-1].type not in {ASTType.RETURN_STATEMENT, ASTType.TRY_STATEMENT}
            and signature.returns == NONE
        ):
            statements.append(ASTNode(ASTType.RETURN_STATEMENT, children=[ASTNode(ASTType.NONE_LITERAL)]))
        prefix = []
        cleanup = []
        if statements and statements[-1].type == ASTType.TRY_STATEMENT:
            protected = statements[-1]
            clauses = protected.children
            if len(clauses) != 1 or clauses[0].type != ASTType.FINALLY_CLAUSE:
                raise self._error("Continuation lowering requires a single finally clause")
            prefix = statements[:-1]
            cleanup = clauses[0].children
            statements = protected.value
        if statements and statements[-1].type == ASTType.CONDITIONAL_STATEMENT:
            conditional = self._pure_conditional_return(statements[-1], signature.returns)
            if conditional is not None:
                statements = [*statements[:-1], ASTNode(ASTType.RETURN_STATEMENT, children=[conditional])]
        if not statements or statements[-1].type != ASTType.RETURN_STATEMENT:
            raise self._error("Continuation lowering requires a terminal return")
        expression = self._inline_suspended_return_calls(statements[-1].children[0])
        for index, statement in enumerate(statements[:-1]):
            if (
                statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and statement.children[0].type == ASTType.PERFORM_EXPRESSION
            ):
                return (
                    prefix + statements[:index],
                    expression,
                    statement.children[0],
                    statement,
                    statements[index + 1 : -1],
                    cleanup,
                )
            if statement.type == ASTType.PERFORM_EXPRESSION:
                return prefix + statements[:index], expression, statement, None, statements[index + 1 : -1], cleanup
        pending = [expression]
        performs = []
        while pending:
            current = pending.pop()
            if current.type == ASTType.PERFORM_EXPRESSION:
                performs.append(current)
            pending.extend(child for child in reversed(current.children) if isinstance(child, ASTNode))
        if not performs:
            raise self._error("Continuation lowering requires a performed operation")
        if len(performs) > 1 and expression.type != ASTType.BINARY_EXPRESSION:
            raise self._error("Continuation lowering requires linear evaluation of performed operations")
        return prefix + statements[:-1], expression, performs[0], None, [], cleanup

    def _effect_builtin_statement_is_pure(self, node: ASTNode, available_types=None) -> bool:
        """Report whether a statement only calls a builtin method.

        The receiver must be one of the available names when the caller gives them.
        """
        receiver, member = node.value, node
        if node.type == ASTType.SAFE_MEMBER_EXPRESSION:
            receiver, member = node.children[0].value, node.children[1]
        while member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            member = member.children[0]
        return (
            node.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.SAFE_MEMBER_EXPRESSION}
            and (available_types is None or isinstance(receiver, str) and receiver in available_types)
            and bool(member.metadata.get("builtin_member"))
            and self._handle_computation_is_pure(node)
        )

    def _emit_effect_discarded(self, statement: ASTNode) -> None:
        """Emit an expression statement and release the result that nothing reads."""
        value = self._emit_expression(statement)
        if statement.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(value, self._node_semantic_type(statement))  # type: ignore[attr-defined]
        elif not self._effect_value_is_borrowed(statement):
            self._release_managed(value, self._node_semantic_type(statement))

    def _effect_value_is_borrowed(self, node: ASTNode) -> bool:
        return self._operand_is_borrowed(node)

    def _effect_value_is_borrowed_as(self, node: ASTNode, target_type) -> bool:
        source_type = self._node_semantic_type(node)
        if source_type is not None and self._type_substitutions:
            source_type = self._substitute_type(source_type, self._type_substitutions)
        if self._protocol_value_type(target_type) and (
            isinstance(source_type, RecordType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, RecordType)
        ):
            return False
        return self._effect_value_is_borrowed(node)

    def _cps_operation_arguments(self, performed: ASTNode):
        effect_name = str(performed.metadata.get("resolved_effect", performed.value[0]))
        effect = self._effect_symbol(effect_name)
        parameter_types = effect.operations[performed.value[1]][0]
        arguments = []
        for argument, parameter_type in zip(performed.children, parameter_types, strict=True):
            start = len(self._expression_temporaries)  # type: ignore[attr-defined]
            value = self._emit_expression(argument, parameter_type)
            argument_type = self._node_semantic_type(argument)
            if value.type != self._llvm_type(parameter_type):
                value = self._coerce_option_payload(value, parameter_type, source_type=argument_type)
            borrowed = self._effect_value_is_borrowed_as(argument, parameter_type)
            if REPLACED_READ in argument.metadata:
                borrowed = not take_kept_value(self, start) and borrowed
            arguments.append((value, parameter_type, borrowed))
        return arguments

    def _cps_resume_value(self, argument: ASTNode, operation_type):
        if operation_type == NONE:
            if argument.type != ASTType.NONE_LITERAL:
                self._emit_expression(argument)
            return ir.Constant(ir.IntType(8), 0)
        value = self._emit_expression(argument, operation_type)
        if value.type != self._llvm_type(operation_type):
            value = self._coerce_option_payload(value, operation_type, source_type=self._node_semantic_type(argument))
        if self._type_ops_contains_complex(operation_type):
            source = value
            value = self._acquire_value(source, operation_type)
            if argument.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(source, operation_type)
            elif self._is_raw_typeops_literal(argument):
                self._release_raw_typeops_argument(argument, source, operation_type)
                getattr(self, "_pending_tuple_owners", {}).pop(id(argument), None)
        return value

    def _emit_effect_cleanup(self, statements: list[ASTNode]) -> None:
        if not self._cps_cleanup_statements_supported(statements, dict(self._local_semantic_types or {})):
            raise self._error("Continuation lowering does not support this finally block")
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        previous_closures = dict(self._closure_locals)
        has_return_type = hasattr(self, "_current_return_type")
        if not has_return_type:
            self._current_return_type = None
        self._locals = dict(previous_locals)
        self._local_semantic_types = dict(previous_types)
        owned: list[tuple] = []
        tracked = self._cleanup_snapshot()  # type: ignore[attr-defined]
        try:
            for statement in statements:
                if statement.type == ASTType.FUNCTION_DECLARATION:
                    self._emit_local_function_declaration(statement)
                elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    semantic_type = self._analysis["node_types"][id(statement)]
                    if self._type_substitutions:
                        semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
                    initial = statement.children[0]
                    managed = self._cps_owned_value_type(semantic_type)
                    value = self._emit_expression(initial, semantic_type)
                    if managed and self._effect_value_is_borrowed(initial):
                        self._retain_managed(value, semantic_type)
                    slot = self._entry_alloca(value.type, f"{statement.value.name}.effect.finally")
                    self._builder.store(value, slot)
                    self._locals[statement.value.name] = slot
                    self._local_semantic_types[statement.value.name] = semantic_type
                    owned.append((slot, semantic_type))
                elif statement.type == ASTType.CALL_EXPRESSION or statement.type in DISCARDED_EXPRESSIONS:
                    self._emit_effect_discarded(statement)
                elif statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                    self._emit_destructuring(statement)  # type: ignore[attr-defined]
                elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                    arms = self._cps_conditional_arms(statement)
                    taken = self._builder.function.append_basic_block("effect_cleanup_then")
                    skipped = self._builder.function.append_basic_block("effect_cleanup_else")
                    done = self._builder.function.append_basic_block("effect_cleanup_done")
                    self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
                    for block, arm in zip((taken, skipped), arms, strict=True):
                        self._builder.position_at_end(block)
                        self._emit_effect_cleanup(arm.children)
                        self._builder.branch(done)
                    self._builder.position_at_end(done)
                elif statement.type == ASTType.ASSERT_STATEMENT:
                    self._emit_assert(statement)
                elif statement.type == ASTType.MATCH_STATEMENT:
                    self._emit_match_statement(statement, self._builder.function.name)
                elif statement.type == ASTType.FOR_STATEMENT:
                    self._emit_for(statement, self._builder.function.name)
                elif statement.type == ASTType.LOOP_STATEMENT:
                    self._emit_loop(statement, self._builder.function.name)
                elif statement.type == ASTType.TRY_STATEMENT:
                    if len(statement.children) == 1 and statement.children[0].type == ASTType.FINALLY_CLAUSE:
                        self._emit_effect_cleanup([*statement.value, *statement.children[0].children])
                    else:
                        previous_return_type = getattr(self, "_current_return_type", None)
                        self._current_return_type = getattr(self, "_cps_return_type", None) or previous_return_type
                        try:
                            self._emit_try_statement(statement, self._builder.function.name, cleanup=True)
                        finally:
                            self._current_return_type = previous_return_type
                elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    self._emit_assignment(statement)
                else:
                    raise self._error("Continuation lowering does not support this finally statement")
            self._release_tracked_since(tracked)  # type: ignore[attr-defined]
            for slot, semantic_type in reversed(owned):
                self._release_managed(self._builder.load(slot), semantic_type)
        finally:
            self._discard_tracked_since(tracked)  # type: ignore[attr-defined]
            self._locals = previous_locals
            self._local_semantic_types = previous_types
            self._closure_locals = previous_closures
            if not has_return_type:
                del self._current_return_type

    def _emit_suspended_function_handle(self, node: ASTNode, source: ASTNode):
        computation = node.children[0]
        if source.children and source.children[-1].type == ASTType.TRY_STATEMENT:
            protected = source.children[-1]
            if (
                len(protected.value) == 1
                and protected.value[0].type == ASTType.CONDITIONAL_STATEMENT
                and len(protected.children) == 1
                and protected.children[0].type == ASTType.FINALLY_CLAUSE
            ):
                expression = self._effectful_condition_expression(node, protected.value[0])
                if expression is not None:
                    returned = ASTNode(ASTType.RETURN_STATEMENT, children=[expression], token=protected.token)
                    rewritten_try = ASTNode(
                        ASTType.TRY_STATEMENT, [returned], protected.children, protected.token, dict(protected.metadata)
                    )
                    suspended = ASTNode(
                        ASTType.FUNCTION_DECLARATION, source.value, [*source.children[:-1], rewritten_try], source.token
                    )
                    return self._emit_suspended_function_handle(node, suspended)
        if source.children and source.children[-1].type == ASTType.RETURN_STATEMENT and source.children[-1].children:
            returned = source.children[-1].children[0]
            suffix = returned if returned.type == ASTType.BINARY_EXPRESSION else None
            forwarded_call = suffix.children[0] if suffix is not None else returned
            called = self._effect_source(forwarded_call)
            if called is not None and self._function_has_perform(called):
                if called is source:
                    raise self._error("Continuation lowering does not support recursive effectful calls")
                if source.value.params:
                    if (
                        len(computation.children) != len(source.value.params)
                        or len(forwarded_call.children) != len(source.value.params)
                        or any(
                            argument.type != ASTType.IDENTIFIER or argument.value != parameter.name
                            for argument, parameter in zip(forwarded_call.children, source.value.params, strict=True)
                        )
                    ):
                        raise self._error("Continuation lowering requires one-to-one positional forwarding")
                    forwarded_call = ASTNode(
                        ASTType.CALL_EXPRESSION,
                        forwarded_call.value,
                        list(computation.children),
                        forwarded_call.token,
                        dict(forwarded_call.metadata),
                    )
                if suffix is not None:
                    right = suffix.children[1]
                    mapped = False
                    if right.type == ASTType.IDENTIFIER and source.value.params:
                        position = next(
                            (index for index, param in enumerate(source.value.params) if right.value == param.name),
                            None,
                        )
                        if position is not None and position < len(called.value.params):
                            replacement = ASTNode(
                                ASTType.IDENTIFIER, called.value.params[position].name, token=right.token
                            )
                            self._synthetic_node_types[self._keep_synthetic_node(replacement)] = (  # type: ignore[attr-defined]
                                self._node_semantic_type(right)
                            )
                            suffix = ASTNode(
                                suffix.type,
                                suffix.value,
                                [suffix.children[0], replacement],
                                suffix.token,
                                dict(suffix.metadata),
                            )
                            self._synthetic_node_types[self._keep_synthetic_node(suffix)] = self._node_semantic_type(  # type: ignore[attr-defined]
                                returned
                            )
                            mapped = True
                    if (
                        suffix.value not in {"+", "-", "*"}
                        or (right.type != ASTType.INTEGER_LITERAL and not mapped)
                        or not isinstance(self._llvm_type(self._node_semantic_type(node)), ir.IntType)
                    ):
                        raise self._error(
                            "Continuation lowering requires an integer literal or forwarded parameter suffix"
                        )
                prefix = source.children[:-1]
                if prefix:
                    if source.value.params and any(
                        argument.type
                        not in {
                            ASTType.INTEGER_LITERAL,
                            ASTType.FLOAT_LITERAL,
                            ASTType.BOOLEAN_LITERAL,
                            ASTType.BYTE_LITERAL,
                            ASTType.CHAR_LITERAL,
                            ASTType.NONE_LITERAL,
                        }
                        for argument in computation.children
                    ):
                        raise self._error("Continuation lowering requires literal wrapper arguments before prefix")
                    if any(
                        statement.type != ASTType.CALL_EXPRESSION
                        or self._node_semantic_type(statement) != NONE
                        or not self._handle_computation_is_pure(statement)
                        for statement in prefix
                    ):
                        raise self._error("Continuation lowering requires pure void wrapper prefix")
                    for statement in prefix:
                        self._emit_expression(statement)
                forwarded = ASTNode(
                    ASTType.HANDLE_EXPRESSION, children=[forwarded_call, *node.children[1:]], token=node.token
                )
                self._synthetic_node_types[self._keep_synthetic_node(forwarded)] = self._node_semantic_type(node)  # type: ignore[attr-defined]
                return self._emit_suspended_function_handle(forwarded, self._compose_callable_suffix(called, suffix))
        if len(source.children) == 1 and source.children[0].type == ASTType.CONDITIONAL_STATEMENT:
            return self._emit_conditional_effect_handle(node, source)
        if (
            len(source.children) == 1
            and source.children[0].type == ASTType.RETURN_STATEMENT
            and source.children[0].children[0].type == ASTType.HANDLE_EXPRESSION
        ):
            if computation.children:
                raise self._error("Continuation lowering requires a parameter-free nested handler")
            previous_handler = getattr(self, "_active_effect_handler", None)
            previous_outer = getattr(self, "_active_outer_effect_handler", None)
            self._active_effect_handler = node
            self._active_outer_effect_handler = previous_handler
            try:
                return self._emit_expression(source.children[0].children[0])
            finally:
                self._active_effect_handler = previous_handler
                self._active_outer_effect_handler = previous_outer
        prefix, expression, perform, binding, suffix, cleanup = self._suspended_return(source)
        if expression.type == ASTType.TERNARY_EXPRESSION:
            branch_operations = {
                (child.metadata.get("resolved_effect", child.value[0]), child.value[1])
                for branch in expression.children[1:]
                for child in self._nodes(branch)
                if child.type == ASTType.PERFORM_EXPRESSION
            }
            if any(
                (clause.metadata.get("resolved_effect", clause.value[0]), clause.value[1]) in branch_operations
                and any(child.type == ASTType.ABORT_EXPRESSION for child in self._nodes(clause.children))
                for clause in node.children[1:]
            ):
                raise self._error("Continuation lowering requires abort propagation through conditional branches")
        if len(computation.children) != len(source.value.params):
            raise self._error("Continuation lowering requires supplied positional arguments")
        result_type = self._node_semantic_type(node)
        if (
            not isinstance(self._llvm_type(result_type), (ir.IntType, ir.FloatType, ir.DoubleType))
            and result_type != NONE
            and not self._supported_managed_effect_type(result_type)
        ):
            raise self._error("Continuation lowering requires scalar, string, or list result")
        perform_type = self._node_semantic_type(perform)
        if not isinstance(
            self._llvm_type(perform_type), (ir.IntType, ir.FloatType, ir.DoubleType)
        ) and not self._supported_managed_effect_type(perform_type):
            raise self._error("Continuation lowering requires a scalar, string, or list operation")
        if any(
            not self._handle_computation_is_pure(statement) and not self._effect_builtin_statement_is_pure(statement)
            for statement in prefix
        ):
            raise self._error("Continuation lowering requires a pure prefix")

        previous_locals = self._locals
        previous_types = self._local_semantic_types
        self._locals = dict(previous_locals)
        self._local_semantic_types = dict(previous_types)
        frame_names = []
        heap_frame = None
        try:
            signature = source.metadata.get("cps_signature") or self._analysis["symbols"][source.value.name].type
            for parameter, argument, semantic_type in zip(
                source.value.params, computation.children, signature.parameters, strict=True
            ):
                if not self._handle_computation_is_pure(argument) or (
                    argument.type != ASTType.IDENTIFIER
                    and not isinstance(self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType))
                    and (
                        argument.type not in {ASTType.STRING_LITERAL, ASTType.STRING_TEMPLATE}
                        or semantic_type != STRING
                    )
                ):
                    raise self._error("Continuation lowering requires borrowed positional arguments")
                value = self._emit_expression(argument, semantic_type)
                if argument.type == ASTType.IDENTIFIER:
                    self._retain_managed(value, semantic_type)
                slot = self._entry_alloca(value.type, f"{parameter.name}.effect.frame")
                self._builder.store(value, slot)
                self._locals[parameter.name] = slot
                self._local_semantic_types[parameter.name] = semantic_type
                frame_names.append(parameter.name)
            for statement in prefix:
                if statement.type == ASTType.CALL_EXPRESSION or self._effect_builtin_statement_is_pure(statement):
                    self._emit_effect_discarded(statement)
                elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    semantic_type = self._analysis["node_types"][id(statement)]
                    if isinstance(self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType)):
                        self._emit_declaration(statement)
                    elif self._supported_managed_effect_type(semantic_type):
                        initial = statement.children[0]
                        value = self._emit_expression(initial, semantic_type)
                        if self._effect_value_is_borrowed(initial):
                            self._retain_managed(value, semantic_type)
                        slot = self._entry_alloca(value.type, f"{statement.value.name}.effect.frame")
                        self._builder.store(value, slot)
                        self._locals[statement.value.name] = slot
                        self._local_semantic_types[statement.value.name] = semantic_type
                    else:
                        raise self._error("Continuation lowering requires scalar, string, or list captured locals")
                    frame_names.append(statement.value.name)
                else:
                    raise self._error("Continuation lowering does not support this prefix statement")
            frame = {
                name: (self._builder.load(slot, name=f"{name}.effect.frame"), self._local_semantic_types[name])
                for name, slot in self._locals.items()
                if name in frame_names
            }
            heap_frame, resume_function = self._make_effect_continuation(
                node, source, expression, perform, frame, binding, suffix, cleanup
            )
            for clause in node.children[1:]:
                if (
                    clause.metadata.get("resolved_effect", clause.value[0]),
                    clause.value[1],
                ) != (
                    perform.metadata.get("resolved_effect", perform.value[0]),
                    perform.value[1],
                ):
                    continue
                handler_locals = self._locals
                handler_types = self._local_semantic_types
                self._locals = dict(handler_locals)
                self._local_semantic_types = dict(handler_types)
                owned = []
                handler_owned = []
                handler_owned_names = set()
                try:
                    owned = self._emit_operation_bindings(perform, clause)
                    for statement in clause.children:
                        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                            resume = statement.children[0]
                            if resume.type == ASTType.RESUME_EXPRESSION:
                                result = self._emit_effect_resume(
                                    resume.children[0],
                                    node,
                                    expression,
                                    perform,
                                    frame,
                                    binding,
                                    suffix,
                                    cleanup,
                                    heap_frame,
                                    resume_function,
                                )
                            elif resume.type == ASTType.PERFORM_EXPRESSION and getattr(
                                self, "_active_effect_handler", None
                            ):
                                result = self._emit_expression(resume)
                            elif self._handle_computation_is_pure(resume):
                                semantic_type = self._analysis["node_types"][id(statement)]
                                if not isinstance(
                                    self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType)
                                ) and not self._supported_managed_effect_type(semantic_type):
                                    raise self._error("Continuation lowering does not support this handler local")
                                result = self._emit_expression(resume, semantic_type)
                                if self._supported_managed_effect_type(
                                    semantic_type
                                ) and self._effect_value_is_borrowed(resume):
                                    self._retain_managed(result, semantic_type)
                            else:
                                raise self._error("Continuation lowering requires resume binding")
                            slot = self._entry_alloca(result.type, statement.value.name)
                            self._builder.store(result, slot)
                            self._locals[statement.value.name] = slot
                            self._local_semantic_types[statement.value.name] = self._analysis["node_types"][
                                id(statement)
                            ]
                            handler_owned.append((slot, self._local_semantic_types[statement.value.name]))
                            handler_owned_names.add(statement.value.name)
                        elif statement.type == ASTType.RESUME_EXPRESSION:
                            return self._emit_effect_resume(
                                statement.children[0],
                                node,
                                expression,
                                perform,
                                frame,
                                binding,
                                suffix,
                                cleanup,
                                heap_frame,
                                resume_function,
                            )
                        elif (
                            statement.type == ASTType.CALL_EXPRESSION
                            and self._handle_computation_is_pure(statement)
                            or self._effect_builtin_statement_is_pure(statement)
                        ):
                            self._emit_effect_discarded(statement)
                        elif (
                            statement.type == ASTType.ASSIGNMENT_EXPRESSION
                            and statement.children[0].type == ASTType.IDENTIFIER
                            and statement.children[0].value in handler_owned_names
                            and self._handle_computation_is_pure(statement.children[1])
                        ):
                            self._emit_assignment(statement)
                        elif (
                            statement.type == ASTType.RETURN_STATEMENT
                            and statement.children
                            and statement.children[0].type == ASTType.RESUME_EXPRESSION
                        ):
                            return self._emit_effect_resume(
                                statement.children[0].children[0],
                                node,
                                expression,
                                perform,
                                frame,
                                binding,
                                suffix,
                                cleanup,
                                heap_frame,
                                resume_function,
                            )
                        elif statement.type in {ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION}:
                            result = self._emit_expression(statement.children[0])
                            if self._effect_value_is_borrowed(statement.children[0]):
                                self._retain_managed(result, self._node_semantic_type(statement.children[0]))
                            if (
                                statement.type == ASTType.ABORT_EXPRESSION
                                and source.value.name == ".sigil.effect.continuation"
                            ):
                                raise EffectAbort(result)
                            return result
                        else:
                            raise self._unsupported_effect_code(
                                "Continuation lowering does not support this handler statement", statement
                            )
                finally:
                    for slot, semantic_type in reversed(handler_owned):
                        self._release_managed(self._builder.load(slot), semantic_type)
                    for value, semantic_type in owned:
                        self._release_managed(value, semantic_type)
                    self._locals = handler_locals
                    self._local_semantic_types = handler_types
            raise self._error("Continuation lowering requires a matching handler clause")
        finally:
            self._emit_effect_cleanup(cleanup)
            for name in reversed(frame_names):
                slot = self._locals[name]
                self._release_managed(self._builder.load(slot), self._local_semantic_types[name])
            self._release_effect_heap_frame(heap_frame)
            self._locals = previous_locals
            self._local_semantic_types = previous_types

    def _effect_member_call_is_pure(self, member):
        """Report whether a resolved method call performs no effect."""
        if member.metadata.get("builtin_member") or member.metadata.get("provided_method"):
            return all(self._handle_computation_is_pure(argument) for argument in member.children)
        owner = self._method_owner_symbol(member)
        method = owner.methods.get(str(member.value)) if isinstance(owner, ClassSymbol) else None
        signature = member.metadata.get("specialized_signature") or getattr(method, "type", None)
        if not isinstance(signature, FunctionType) or signature.effects - {"Blocking"}:
            return False
        defaults = [effects - {"Blocking"} for effects in signature.default_effects]
        if signature.parameter_names and signature.parameter_names[0] == "self":
            defaults = defaults[1:]
        omitted = member.metadata.get("bound_argument_defaults")
        if (
            omitted is None
            and any(defaults)
            or omitted is not None
            and any(used and effects for used, effects in zip(omitted, defaults, strict=False))
        ):
            return False
        return all(self._handle_computation_is_pure(argument) for argument in member.children)

    def _interpolation_is_pure(self, node: ASTNode) -> bool:
        """Report whether a template renders a value without performing: a primitive, or a pure `to_string`."""
        kind = self._node_semantic_type(node)
        if isinstance(kind, PrimitiveType):
            return True
        _, method = self._stringable_owner(kind)
        return method is not None and not method.type.effects - {"Blocking"}

    def _handle_computation_is_pure(self, node: ASTNode) -> bool:
        while node.type == ASTType.COALESCE_EXPRESSION:
            left, node = node.children
            if not self._handle_computation_is_pure(left):
                return False
        if node.type == ASTType.LAMBDA_EXPRESSION:
            return True
        receiver = node.metadata.get("junction_receiver_expression")
        if isinstance(receiver, ASTNode) and not self._handle_computation_is_pure(receiver):
            return False
        if (
            node.type == ASTType.CALL_EXPRESSION
            and node.value in {"reduce", "each"}
            and node.children
            and self._is_builtin_call(node.value, node)
        ):
            callback = self._node_semantic_type(node.children[-1])
            if isinstance(callback, FunctionType) and callback.effects - {"Blocking"}:
                return False
        if node.type == ASTType.STRING_TEMPLATE:
            return all(
                self._interpolation_is_pure(child) and self._handle_computation_is_pure(child)
                for child in node.children
            )
        if node.type == ASTType.RECORD_LITERAL:
            return self._cps_pure_record_literal(node)
        if node.type in {
            ASTType.HANDLE_EXPRESSION,
            ASTType.PERFORM_EXPRESSION,
            ASTType.RESUME_EXPRESSION,
            ASTType.ABORT_EXPRESSION,
            ASTType.CUSTOM_NUMERIC_LITERAL,
            ASTType.PIPE_EXPRESSION,
        }:
            return False
        if (
            node.type == ASTType.CLASS_MEMBER_ACCESS
            and node.children
            and node.children[0].type == ASTType.CALL_EXPRESSION
        ):
            if node.metadata.get("module_member_call") and self._cps_pure_class_constructor(  # type: ignore[attr-defined]
                node.children[0]
            ):
                return True
            return self._effect_member_call_is_pure(node.children[0])
        if node.type == ASTType.SAFE_MEMBER_EXPRESSION and len(node.children) == 2:
            receiver, access = node.children
            if access.type == ASTType.CALL_EXPRESSION:
                return self._handle_computation_is_pure(receiver) and self._effect_member_call_is_pure(access)
            return self._handle_computation_is_pure(receiver)
        if node.type == ASTType.CALL_EXPRESSION and self._cps_pure_class_constructor(node):
            return True
        # Printing a junction records no signature, and neither does an assertion builtin.
        if (
            node.type == ASTType.CALL_EXPRESSION
            and not (node.value == "print" and self._is_builtin_call("print", node))
            and not node.metadata.keys() & {"assert_comparison", "assert_pattern"}
        ):
            symbol = node.metadata.get("resolved_symbol")
            signature = node.metadata.get("specialized_signature") or getattr(symbol, "type", None)
            if not isinstance(signature, FunctionType) or signature.effects - {"Blocking"}:
                return False
            omitted = node.metadata.get("bound_argument_defaults")
            defaults = [effects - {"Blocking"} for effects in signature.default_effects]
            if omitted is None and any(defaults):
                return False
            if omitted is not None and any(used and effects for used, effects in zip(omitted, defaults, strict=False)):
                return False
        values = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
        return all(
            self._handle_computation_is_pure(child) for child in (*node.children, *values) if isinstance(child, ASTNode)
        )

    def _cps_cleanup_expression_is_synchronous(self, node: ASTNode) -> bool:
        if (
            node.type == ASTType.CALL_EXPRESSION
            and node.value in {"reduce", "each"}
            and node.children
            and self._is_builtin_call(node.value, node)
        ):
            callback = self._node_semantic_type(node.children[-1])
            if not isinstance(callback, FunctionType) or callback.effects - {"Blocking"}:
                return False
        if self._handle_computation_is_pure(node):
            return True
        if node.type == ASTType.RECORD_LITERAL:
            return self._cps_pure_record_literal(node)
        if node.type == ASTType.STRING_TEMPLATE:
            return all(
                self._interpolation_is_pure(child) and self._cps_cleanup_expression_is_synchronous(child)
                for child in node.children
            )
        if node.type == ASTType.CALL_EXPRESSION:
            symbol = node.metadata.get("resolved_symbol")
            signature = node.metadata.get("specialized_signature") or getattr(symbol, "type", None)
            if not isinstance(signature, FunctionType) or signature.effects - {"Blocking"}:
                return False
            omitted = node.metadata.get("bound_argument_defaults")
            if omitted is None and any(effects - {"Blocking"} for effects in signature.default_effects):
                return False
            if omitted is not None and any(
                used and effects - {"Blocking"}
                for used, effects in zip(omitted, signature.default_effects, strict=False)
            ):
                return False
            return all(self._cps_cleanup_expression_is_synchronous(child) for child in node.children)
        return node.type in {
            ASTType.BINARY_EXPRESSION,
            ASTType.LOGICAL_EXPRESSION,
            ASTType.CHAINED_COMPARISON_EXPRESSION,
            ASTType.CAST_EXPRESSION,
            ASTType.UNARY_EXPRESSION,
            ASTType.TERNARY_EXPRESSION,
        } and all(self._cps_cleanup_expression_is_synchronous(child) for child in node.children)


__all__ = ["EffectsCodegenMixin"]
