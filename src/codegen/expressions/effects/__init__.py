"""Safety gate for handles that cannot suspend."""

from collections import defaultdict, deque

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, VariableSymbol
from src.analyzer.types import (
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

from .dispatch import EffectDispatchCodegenMixin
from .frames import EffectFrameCodegenMixin
from .worklist import FrameWorklistCodegenMixin


class EffectsCodegenMixin(
    EffectDispatchCodegenMixin,
    EffectFrameCodegenMixin,
    FrameWorklistCodegenMixin,
):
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
            source = ASTNode(ASTType.FUNCTION_DECLARATION, node.value, body, node.token, dict(node.metadata))
            if self._emit_linear_cps_entry(source, function, signature):
                for flag in ("cps_sequence_lowered", "cps_normalized"):
                    if source.metadata.get(flag):
                        node.metadata[flag] = True
                return
        if self._emit_linear_cps_entry(node, function, signature):  # type: ignore[attr-defined]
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
            self._release_managed(value, self._node_semantic_type(statement))  # type: ignore[attr-defined]

    def _effect_value_is_borrowed(self, node: ASTNode) -> bool:
        return self._operand_is_borrowed(node)

    def _effect_value_is_borrowed_as(self, node: ASTNode, target_type) -> bool:
        source_type = self._node_semantic_type(node)  # type: ignore[attr-defined]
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
            emitted = value = self._emit_expression(argument, parameter_type)
            argument_type = self._node_semantic_type(argument)  # type: ignore[attr-defined]
            if value.type != self._llvm_type(parameter_type):
                value = self._coerce_option_payload(value, parameter_type, source_type=argument_type)
            borrowed = self._effect_value_is_borrowed_as(argument, parameter_type)
            if REPLACED_READ in argument.metadata:
                borrowed = not take_kept_value(self, start) and borrowed
            arguments.append((value, parameter_type, borrowed, emitted))
        return arguments

    def _cps_resume_value(self, argument: ASTNode, operation_type):
        if operation_type == NONE:
            if argument.type != ASTType.NONE_LITERAL:
                self._emit_expression(argument)
            return ir.Constant(ir.IntType(8), 0)
        value = self._emit_expression(argument, operation_type)
        if value.type != self._llvm_type(operation_type):
            # Its reference moves into the converted value.
            self._forget_expression_temporary(value)  # type: ignore[attr-defined]
            value = self._coerce_option_payload(value, operation_type, source_type=self._node_semantic_type(argument))  # type: ignore[attr-defined]
        if self._type_ops_contains_complex(operation_type):
            source = value
            value = self._acquire_value(source, operation_type)
            if argument.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(source, operation_type)  # type: ignore[attr-defined]
            elif self._is_raw_typeops_literal(argument):
                self._release_raw_typeops_argument(argument, source, operation_type)
                getattr(self, "_pending_tuple_owners", {}).pop(id(argument), None)
        return value

    def _emit_effect_cleanup(self, statements: list[ASTNode]) -> None:
        if not self._cps_cleanup_statements_supported(statements, dict(self._local_semantic_types or {})):  # type: ignore[has-type]
            raise self._error("Continuation lowering does not support this finally block")
        previous_locals = self._locals  # type: ignore[has-type]
        previous_types = self._local_semantic_types  # type: ignore[has-type]
        previous_closures = dict(self._closure_locals)
        has_return_type = hasattr(self, "_current_return_type")
        if not has_return_type:
            self._current_return_type = None
        self._locals = dict(previous_locals)
        self._local_semantic_types = dict(previous_types)
        owned: list[tuple] = []
        tracked = self._cleanup_snapshot()  # type: ignore[attr-defined]
        enclosing_temporaries = getattr(self, "_expression_temporaries", [])
        self._expression_temporaries: list[tuple] = []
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
                    self._forget_expression_temporary(value)  # type: ignore[attr-defined]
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
                    self._emit_assignment_statement(statement)  # type: ignore[attr-defined]
                else:
                    raise self._error("Continuation lowering does not support this finally statement")
                # As in a plain block: release what the statement owned besides its value.
                self._drain_expression_temporaries()  # type: ignore[attr-defined]
            self._release_tracked_since(tracked)  # type: ignore[attr-defined]
            for slot, semantic_type in reversed(owned):
                self._release_managed(self._builder.load(slot), semantic_type)
        finally:
            self._discard_tracked_since(tracked)  # type: ignore[attr-defined]
            self._expression_temporaries = enclosing_temporaries
            self._locals = previous_locals
            self._local_semantic_types = previous_types
            self._closure_locals = previous_closures
            if not has_return_type:
                del self._current_return_type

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
        kind = self._node_semantic_type(node)  # type: ignore[attr-defined]
        if isinstance(kind, PrimitiveType):
            return True
        _, method = self._stringable_owner(kind)
        return method is not None and not method.type.effects - {"Blocking"}

    @staticmethod
    def _called_signature(call: ASTNode) -> object:
        """Return the type of what a call runs, which for a junction is the type that its members share."""
        metadata = call.metadata
        return (
            metadata.get("specialized_signature")
            or metadata.get("junction_callable_signature")
            or getattr(metadata.get("resolved_symbol"), "type", None)
        )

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
            callback = self._node_semantic_type(node.children[-1])  # type: ignore[attr-defined]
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
            signature = self._called_signature(node)
            if not isinstance(signature, FunctionType) or signature.effects - {"Blocking"}:
                return False
            # The signature of a constructor leaves out the effects of the defaults of its fields.
            if isinstance(symbol, ClassSymbol) and self._constructor_effects(symbol) - {"Blocking"}:  # type: ignore[attr-defined]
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
            callback = self._node_semantic_type(node.children[-1])  # type: ignore[attr-defined]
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
            signature = self._called_signature(node)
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
            held = node.metadata.get("junction_receiver_expression")
            return (held is None or self._cps_cleanup_expression_is_synchronous(held)) and all(
                self._cps_cleanup_expression_is_synchronous(child) for child in node.children
            )
        return node.type in {
            ASTType.BINARY_EXPRESSION,
            ASTType.LOGICAL_EXPRESSION,
            ASTType.CHAINED_COMPARISON_EXPRESSION,
            ASTType.CAST_EXPRESSION,
            ASTType.UNARY_EXPRESSION,
            ASTType.TERNARY_EXPRESSION,
        } and all(self._cps_cleanup_expression_is_synchronous(child) for child in node.children)


__all__ = ["EffectsCodegenMixin"]
