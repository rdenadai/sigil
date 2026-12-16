"""Continuation stages for dependent performed operations."""

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    OptionType,
    PrimitiveType,
    RangeType,
    RecordType,
    ResultType,
    TupleType,
    UnionType,
    can_assign,
)
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .calls import CallCPSCodegenMixin
from .loops import LoopCPSCodegenMixin
from .matches import MatchCPSCodegenMixin
from .results import ResultCPSCodegenMixin


class SequenceCPSCodegenMixin(CallCPSCodegenMixin, LoopCPSCodegenMixin, MatchCPSCodegenMixin, ResultCPSCodegenMixin):
    def _cps_safe_perform(self, expression):
        if expression.type != ASTType.SAFE_MEMBER_EXPRESSION or len(expression.children) != 2:
            return None
        receiver, call = expression.children
        result_type = self._node_semantic_type(expression)
        access = expression.metadata.get("safe_member_access")
        effectful_method = access is not None and self._cps_effectful_call(access) is not None
        defaults = call.metadata.get("bound_arguments", ())
        omitted = call.metadata.get("bound_argument_defaults", ())
        omitted_indices = [index for index, used in enumerate(omitted) if used]
        omitted_values = [defaults[index] for index in omitted_indices]
        effectful_defaults = [
            default
            for default in omitted_values
            if default.type == ASTType.PERFORM_EXPRESSION
            or self._cps_effectful_call(default) is not None
            or self._cps_normalized_operands(default) is not None
        ]
        effectful_default = bool(effectful_defaults)
        if effectful_default and any(
            not self._cps_supported_operation_result(self._node_semantic_type(default))
            or not (
                self._handle_computation_is_pure(default)
                or default.type == ASTType.PERFORM_EXPRESSION
                and all(self._handle_computation_is_pure(arg) for arg in default.children)
                or self._cps_effectful_call(default) is not None
                or self._cps_normalized_operands(default) is not None
            )
            for default in omitted_values
        ):
            return None
        if (
            not isinstance(result_type, OptionType)
            or not self._cps_supported_operation_result(result_type.inner)
            or not self._handle_computation_is_pure(receiver)
            or call.type != ASTType.CALL_EXPRESSION
            or not call.children
            and not effectful_default
            and not effectful_method
            or "bound_arguments" not in call.metadata
            or any(
                omitted
                and not effectful_default
                and (
                    not self._handle_computation_is_pure(default)
                    or not self._cps_scalar_type(self._node_semantic_type(default))
                )
                for default, omitted in zip(
                    call.metadata.get("bound_arguments", ()), call.metadata.get("bound_argument_defaults", ())
                )
            )
        ):
            return None
        values = [
            arg.children[0] if arg.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} else arg
            for arg in call.children
        ]
        performed = [
            arg
            for arg in values
            if arg.type == ASTType.PERFORM_EXPRESSION
            or self._cps_effectful_call(arg) is not None
            or self._cps_normalized_operands(arg) is not None
        ]
        if (
            not performed
            and not effectful_default
            and not effectful_method
            or any(
                item.type == ASTType.PERFORM_EXPRESSION
                and (
                    not self._cps_supported_operation_result(self._node_semantic_type(item))
                    or not all(self._handle_computation_is_pure(arg) for arg in item.children)
                )
                for item in performed
            )
            or any(
                not (self._handle_computation_is_pure(arg) or self._cps_pure_record_literal(arg))
                or not self._cps_supported_operation_result(self._node_semantic_type(arg))
                for arg in values
                if all(arg is not item for item in performed)
            )
        ):
            return None
        return receiver, call, [*performed, *effectful_defaults, *([access] if effectful_method else [])]

    def _cps_coalesce_payload_supported(self, semantic_type):
        """Report whether a coalescing payload survives suspension as an owned value."""
        return (
            self._cps_scalar_type(semantic_type)
            or semantic_type == COMPLEX
            or self._supported_managed_effect_type(semantic_type)
            or isinstance(
                semantic_type,
                (
                    ArrayType,
                    ClassType,
                    CollectionType,
                    GenericType,
                    MapType,
                    OptionType,
                    RecordType,
                    ResultType,
                    TupleType,
                    UnionType,
                ),
            )
            and self._cps_supported_operation_result(semantic_type)
        )

    def _cps_coalesce_option(self, left):
        """Evaluate a coalescing operand and keep its option value owned.

        Non-identifier operands are bound to a local so the option payload stays
        owned across suspension and is released with the frame.
        """
        option_type = self._node_semantic_type(left)
        if left.type == ASTType.IDENTIFIER:
            return self._emit_expression(left)
        name = f".sigil.effect.coalesce.left.{len(self.module.globals)}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
        reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
        for item in (binding, reference):
            self._synthetic_node_types[id(item)] = option_type
            self._analysis["node_types"][id(item)] = option_type
        self._emit_declaration(binding)
        return self._builder.load(self._locals[name])

    def _cps_coalesce_fallback_supported(self, fallback):
        """Report whether a coalescing fallback can suspend while it is evaluated."""
        if self._cps_effectful_call(fallback) is not None:
            return True
        if fallback.type == ASTType.MATCH_EXPRESSION and self._cps_embedded_conditional(fallback):
            return True
        performed = self._cps_performed_expression(fallback)
        if performed is not None:
            return all(self._handle_computation_is_pure(argument) for argument in performed.children)
        operands = self._cps_normalized_operands(fallback)
        if operands is None:
            return False
        prefixes, performed, suffix = operands
        return (
            self._cps_supported_operation_result(self._node_semantic_type(performed))
            and all(
                self._handle_computation_is_pure(item) or self._cps_coalesce_fallback_supported(item)
                for item in prefixes
            )
            and all(self._handle_computation_is_pure(item) for item in suffix)
        )

    def _cps_coalesce_fallback_plan(self, template, fallback, position):
        """Plan the evaluation of a coalescing fallback.

        Returns None when the fallback performs no effect, otherwise a pair of
        (supported, statements). The statements are None when the fallback is
        emitted as a single expression.
        """
        if self._cps_effectful_call(fallback) is not None:
            if template.type == ASTType.RETURN_STATEMENT:
                returned = ASTNode(ASTType.RETURN_STATEMENT, children=[fallback], token=template.token)
                statements = self._cps_normalize_statement(returned, position)
                return statements is not None, statements
            return True, None
        if fallback.type == ASTType.MATCH_EXPRESSION and self._cps_embedded_conditional(fallback):
            candidate = ASTNode(template.type, template.value, [fallback], template.token, dict(template.metadata))
            self._synthetic_node_types[id(candidate)] = self._node_semantic_type(template)
            self._analysis["node_types"][id(candidate)] = self._node_semantic_type(template)
            return True, self._cps_normalize_statement(candidate, position) or [candidate]
        performed = self._cps_performed_expression(fallback)
        if performed is None and self._cps_normalized_operands(fallback) is None:
            return None
        if performed is not None:
            return True, None
        candidate = ASTNode(template.type, template.value, [fallback], template.token, dict(template.metadata))
        self._synthetic_node_types[id(candidate)] = self._node_semantic_type(template)
        self._analysis["node_types"][id(candidate)] = self._node_semantic_type(template)
        statements = self._cps_normalize_statement(candidate, position)
        return statements is not None, statements

    def _cps_cleanup_capture_types(self, statements, outer_types):
        available = outer_types.copy()
        for statement in statements:
            if statement.type not in {
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.DESTRUCTURING_DECLARATION,
            } or not (statement.children and self._handle_computation_is_pure(statement.children[0])):
                break
            if statement.type == ASTType.DESTRUCTURING_DECLARATION:
                for leaf in self._nodes(statement.children[1]):
                    if leaf.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and leaf.value != "_":
                        available[str(leaf.value)] = self._node_semantic_type(leaf)
            else:
                available[statement.value.name] = self._node_semantic_type(statement)
        return available

    def _cps_sequence_pure_expression(self, expression, types):
        if self._cps_cleanup_expression_is_synchronous(expression):
            return True
        if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
            member = expression.children[0]
            receiver = types.get(str(expression.value))
            while (
                member.type == ASTType.CLASS_MEMBER_ACCESS
                and member.children
                and (
                    isinstance(receiver, RecordType)
                    or isinstance(receiver, GenericType)
                    and isinstance(receiver.base, RecordType)
                )
            ):
                fields = self._record_field_types.get(self._record_layout_name(receiver), {})
                receiver = fields.get(str(member.value))
                member = member.children[0]
            return (
                (
                    isinstance(receiver, ArrayType)
                    or isinstance(receiver, CollectionType)
                    and receiver.name.startswith("list[")
                )
                and member.type == ASTType.CALL_EXPRESSION
                and member.value in {"get", "len", "contains"}
                and all(self._cps_sequence_pure_expression(argument, types) for argument in member.children)
            )
        if expression.type == ASTType.CALL_EXPRESSION:
            symbol = expression.metadata.get("resolved_symbol")
            signature = expression.metadata.get("specialized_signature") or getattr(symbol, "type", None)
            return (
                isinstance(signature, FunctionType)
                and not signature.effects
                and not any(signature.default_effects)
                and all(self._cps_sequence_pure_expression(argument, types) for argument in expression.children)
            )
        return expression.type in {
            ASTType.BINARY_EXPRESSION,
            ASTType.LOGICAL_EXPRESSION,
            ASTType.CAST_EXPRESSION,
            ASTType.UNARY_EXPRESSION,
        } and all(self._cps_sequence_pure_expression(child, types) for child in expression.children)

    def _cps_cleanup_operand_supported(self, expression, types):
        return self._cps_sequence_pure_expression(expression, types) or self._cps_cleanup_expression_is_synchronous(
            expression
        )

    def _cps_cleanup_statements_supported(self, statements, available_types, *, in_loop=False):
        for statement in statements:
            if statement.type not in {
                ASTType.CONDITIONAL_STATEMENT,
                ASTType.FOR_STATEMENT,
                ASTType.FUNCTION_DECLARATION,
                ASTType.LOOP_STATEMENT,
                ASTType.MATCH_STATEMENT,
                ASTType.TRY_STATEMENT,
            } and any(
                child.type == ASTType.IDENTIFIER and child.value not in available_types
                for child in self._nodes(statement)
            ):
                return False
            if statement.type == ASTType.CALL_EXPRESSION:
                if not self._cps_cleanup_expression_is_synchronous(
                    statement
                ) or not self._cps_supported_operation_result(self._node_semantic_type(statement)):
                    return False
            elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                kind = self._node_semantic_type(statement)
                if self._type_substitutions:
                    kind = self._substitute_type(kind, self._type_substitutions)
                if (
                    not statement.children
                    or not self._cps_cleanup_expression_is_synchronous(statement.children[0])
                    or not self._cps_supported_operation_result(kind)
                ):
                    return False
                available_types[statement.value.name] = kind
            elif statement.type == ASTType.FUNCTION_DECLARATION:
                if statement.value.type_parameters:
                    return False
                available_types[statement.value.name] = self._node_semantic_type(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                target, value = statement.children
                kind = self._node_semantic_type(target)
                if self._type_substitutions:
                    kind = self._substitute_type(kind, self._type_substitutions)
                receiver = available_types.get(target.value)
                field_target = (
                    target.type == ASTType.CLASS_MEMBER_ACCESS
                    and (
                        isinstance(receiver, ClassType)
                        or isinstance(receiver, GenericType)
                        and isinstance(receiver.base, ClassType)
                    )
                    and len(target.children) == 1
                    and target.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                    and not target.children[0].children
                )
                if (
                    not field_target
                    and (target.type != ASTType.IDENTIFIER or target.value not in available_types)
                    or not self._cps_cleanup_expression_is_synchronous(value)
                    or not self._cps_supported_operation_result(kind)
                ):
                    return False
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                arms = self._cps_conditional_arms(statement)
                if (
                    arms is None
                    or not self._cps_cleanup_operand_supported(arms[0].value, available_types)
                    or any(
                        child.type == ASTType.IDENTIFIER and child.value not in available_types
                        for child in self._nodes(arms[0].value)
                    )
                    or any(
                        not self._cps_cleanup_statements_supported(
                            arm.children, available_types.copy(), in_loop=in_loop
                        )
                        for arm in arms
                    )
                ):
                    return False
            elif statement.type == ASTType.MATCH_STATEMENT:
                subject = statement.value
                subject_type = self._node_semantic_type(subject)
                if not self._cps_cleanup_operand_supported(subject, available_types) or any(
                    child.type == ASTType.IDENTIFIER and child.value not in available_types
                    for child in self._nodes(subject)
                ):
                    return False
                for arm in statement.children:
                    pattern = arm.children[0]
                    arm_types = available_types.copy()
                    for name in self._pattern_binding_names(pattern):
                        arm_types[name] = self._match_binding_type(pattern, name, subject_type)
                    if len(arm.children) == 3 and not self._cps_cleanup_operand_supported(arm.children[1], arm_types):
                        return False
                    if not self._cps_cleanup_statements_supported([arm.children[-1]], arm_types, in_loop=in_loop):
                        return False
            elif statement.type == ASTType.FOR_STATEMENT:
                iterators = statement.value
                if not isinstance(iterators, list) or len(statement.children) <= len(iterators):
                    return False
                iterable = statement.children[len(iterators)]
                kind = self._node_semantic_type(iterable)
                if (
                    not self._cps_cleanup_operand_supported(iterable, available_types)
                    or any(
                        child.type == ASTType.IDENTIFIER and child.value not in available_types
                        for child in self._nodes(iterable)
                    )
                    or kind != STRING
                    and not isinstance(kind, (RangeType, ArrayType, CollectionType))
                    or not self._cps_cleanup_statements_supported(
                        statement.children[len(iterators) + 1 :],
                        self._cps_loop_binding_types(available_types, iterators),
                        in_loop=True,
                    )
                ):
                    return False
            elif statement.type == ASTType.LOOP_STATEMENT:
                condition = statement.value
                if (
                    condition is not None
                    and (
                        self._node_semantic_type(condition) != BOOL
                        or not self._cps_cleanup_operand_supported(condition, available_types)
                        or any(
                            child.type == ASTType.IDENTIFIER and child.value not in available_types
                            for child in self._nodes(condition)
                        )
                    )
                    or not self._cps_cleanup_statements_supported(
                        statement.children, available_types.copy(), in_loop=True
                    )
                ):
                    return False
            elif statement.type == ASTType.TRY_STATEMENT:
                catches = [child for child in statement.children if child.type == ASTType.CATCH_CLAUSE]
                if (
                    not catches
                    and len(statement.children) == 1
                    and statement.children[0].type == ASTType.FINALLY_CLAUSE
                ):
                    nested_types = available_types.copy()
                    if (
                        self._try_error_type(statement.value) is not None
                        or not self._cps_cleanup_statements_supported(statement.value, nested_types, in_loop=in_loop)
                        or not self._cps_cleanup_statements_supported(
                            statement.children[0].children, nested_types, in_loop=in_loop
                        )
                    ):
                        return False
                    continue
                last = catches[-1].value if catches else None
                while last is not None and last.type == ASTType.BINDING_PATTERN:
                    last = last.children[0]
                error_type = self._try_error_type(statement.value)
                if (
                    error_type is None
                    or last is None
                    or last.type != ASTType.WILDCARD_PATTERN
                    or not self._cps_cleanup_statements_supported(
                        statement.value, available_types.copy(), in_loop=in_loop
                    )
                ):
                    return False
                for clause in statement.children:
                    if clause.type == ASTType.CATCH_CLAUSE:
                        if self._try_error_type(clause.children) is not None:
                            return False
                        pattern = self._catch_payload_pattern(clause.value)
                        catch_types = available_types.copy()
                        for name in self._pattern_binding_names(pattern):
                            catch_types[name] = self._match_binding_type(pattern, name, error_type)
                        if not self._cps_cleanup_statements_supported(clause.children, catch_types, in_loop=in_loop):
                            return False
                    elif clause.type == ASTType.FINALLY_CLAUSE:
                        if self._try_error_type(
                            clause.children
                        ) is not None or not self._cps_cleanup_statements_supported(
                            clause.children, available_types.copy(), in_loop=in_loop
                        ):
                            return False
                    else:
                        return False
            elif statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
                if not in_loop:
                    return False
            elif statement.type == ASTType.ASSERT_STATEMENT:
                if (
                    len(statement.children) != 1
                    or self._node_semantic_type(statement.children[0]) != BOOL
                    or not self._cps_cleanup_operand_supported(statement.children[0], available_types)
                ):
                    return False
            elif not self._effect_list_append_is_pure(statement, available_types):
                return False
        return True

    def _emit_sequence_cps_entry(self, node, function, signature, argument_offset=1):
        statements = node.children
        cleanup = ()
        parameter_types = dict(
            zip((parameter.name for parameter in node.value.params), signature.parameters, strict=True)
        )
        if len(statements) == 1 and statements[0].type == ASTType.TRY_STATEMENT:
            protected = statements[0]
            if len(protected.children) != 1 or protected.children[0].type != ASTType.FINALLY_CLAUSE:
                return False
            statements = protected.value
            cleanup = protected.children[0].children
            available_types = self._cps_cleanup_capture_types(statements, parameter_types)
            if not self._cps_cleanup_statements_supported(cleanup, available_types):
                return False
        if (
            not self._cps_runtime_result_type(signature.returns)
            and not self._cps_managed_result_type(signature.returns)
            or any(not self._cps_supported_operation_result(parameter) for parameter in signature.parameters)
        ):
            return False
        performs = sum(child.type == ASTType.PERFORM_EXPRESSION for child in self._nodes(statements))
        calls = sum(self._cps_effectful_call(child) is not None for child in self._nodes(statements))
        performs += calls
        performs += sum(
            self._cps_safe_perform(child) is not None
            for child in self._nodes(statements)
            if child.type == ASTType.SAFE_MEMBER_EXPRESSION
        )
        if not performs:
            pending = list(self._nodes(statements))
            while pending:
                child = pending.pop()
                if child.type == ASTType.TRY_STATEMENT:
                    pending.extend(self._nodes(child.value))
                elif child.type == ASTType.PERFORM_EXPRESSION or self._cps_effectful_call(child) is not None:
                    performs = 1
                    break
        performs += sum(
            condition.type == ASTType.PERFORM_EXPRESSION
            for statement in self._nodes(statements)
            if statement.type in {ASTType.IF_STATEMENT, ASTType.ELSE_IF_STATEMENT}
            for condition in self._nodes(statement.value)
        )
        performs += sum(
            condition.type == ASTType.PERFORM_EXPRESSION
            for statement in self._nodes(statements)
            if statement.type == ASTType.LOOP_STATEMENT
            for condition in self._nodes(statement.value)
        )
        effectful_loop = any(
            child.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}
            and (
                child.type == ASTType.LOOP_STATEMENT
                and isinstance(child.value, ASTNode)
                and child.value.type == ASTType.PERFORM_EXPRESSION
                or any(
                    nested.type == ASTType.PERFORM_EXPRESSION or self._cps_effectful_call(nested) is not None
                    for nested in self._nodes(
                        child.children[2:] if child.type == ASTType.FOR_STATEMENT else child.children
                    )
                )
            )
            for child in self._nodes(statements)
        )
        if (
            not performs and not effectful_loop and not node.metadata.get("cps_constructor")
        ) or not self._cps_sequence_supported(
            statements,
            {parameter.name for parameter in node.value.params},
            result_type=signature.returns,
            allow_fallthrough=signature.returns == NONE,
            types=parameter_types.copy(),
        ):
            return False
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        saved_constructor = getattr(self, "_is_constructor", None)
        saved_result_type = getattr(self, "_cps_return_type", None)
        saved_options = getattr(self, "_option_locals", None)
        saved_lists = getattr(self, "_list_locals", None)
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._is_constructor = False
        self._cps_return_type = signature.returns
        self._option_locals = []
        self._list_locals = []
        try:
            for index, (parameter, semantic_type) in enumerate(
                zip(node.value.params, signature.parameters, strict=True)
            ):
                slot = self._entry_alloca(self._llvm_type(semantic_type), parameter.name)
                value = function.args[argument_offset + index]
                if self._type_ops_contains_complex(semantic_type):
                    value = self._acquire_value(value, semantic_type)
                else:
                    self._retain_managed(value, semantic_type)
                self._builder.store(value, slot)
                self._locals[parameter.name] = slot
                self._local_semantic_types[parameter.name] = semantic_type
                self._track_managed_local(slot, semantic_type)
            self._emit_cps_sequence(statements, function, cleanup=cleanup or None)
        finally:
            self._cps_leave_runtime_scope(saved_scope)
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
            if saved_options is None:
                del self._option_locals
            else:
                self._option_locals = saved_options
            if saved_lists is None:
                del self._list_locals
            else:
                self._list_locals = saved_lists
            if saved_constructor is None:
                del self._is_constructor
            else:
                self._is_constructor = saved_constructor
            if saved_result_type is None:
                del self._cps_return_type
            else:
                self._cps_return_type = saved_result_type
        node.metadata["cps_sequence_lowered"] = True
        return True

    def _cps_performed_expression(self, expression):
        if expression.type == ASTType.PERFORM_EXPRESSION:
            return expression
        if (
            expression.type == ASTType.MATCH_EXPRESSION
            and isinstance(expression.value, ASTNode)
            and expression.value.type == ASTType.PERFORM_EXPRESSION
            and self._node_semantic_type(expression) == INT32
            and all(self._handle_computation_is_pure(arm) for arm in expression.children)
        ):
            return expression.value
        if expression.type == ASTType.CALL_EXPRESSION and expression.children:
            symbol = expression.metadata.get("resolved_symbol")
            signature = expression.metadata.get("specialized_signature") or getattr(symbol, "type", None)
            if (
                isinstance(signature, FunctionType)
                and not signature.effects
                and not any(signature.default_effects)
                and self._node_semantic_type(expression) == INT32
                and all(self._handle_computation_is_pure(argument) for argument in expression.children[1:])
                and self._node_semantic_type(expression.children[0]) == INT32
            ):
                return self._cps_performed_expression(expression.children[0])
            return None
        operator = (
            expression.value[1]
            if isinstance(expression.value, list) and len(expression.value) == 3
            else expression.value
        )
        if (
            expression.type == ASTType.BINARY_EXPRESSION
            and isinstance(operator, str)
            and operator in {"+", "-", "*"}
            and self._node_semantic_type(expression) == INT32
            and len(expression.children) == 2
            and self._handle_computation_is_pure(expression.children[1])
        ):
            left = expression.children[0]
            if self._node_semantic_type(left) == INT32:
                return self._cps_performed_expression(left)
        if (
            expression.type == ASTType.LOGICAL_EXPRESSION
            and operator in {"==", "!=", "<", ">", "<=", ">="}
            and self._node_semantic_type(expression) == BOOL
            and len(expression.children) == 2
            and self._handle_computation_is_pure(expression.children[1])
        ):
            return self._cps_performed_expression(expression.children[0])
        return None

    def _cps_conditional_arms(self, statement):
        branches = statement.children
        if not branches or branches[0].type != ASTType.IF_STATEMENT:
            return None
        if len(branches) == 1:
            return branches[0], ASTNode(ASTType.ELSE_STATEMENT, children=[])
        second = branches[1]
        if second.type == ASTType.ELSE_IF_STATEMENT:
            nested_if = ASTNode(ASTType.IF_STATEMENT, second.value, second.children, second.token)
            nested = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[nested_if, *branches[2:]])
            return branches[0], ASTNode(ASTType.ELSE_STATEMENT, children=[nested])
        if len(branches) == 2 and second.type == ASTType.ELSE_STATEMENT:
            return branches[0], second
        return None

    def _cps_effectful_loop_condition(self, loop):
        condition = loop.value
        if (
            condition is None
            or condition.type != ASTType.PERFORM_EXPRESSION
            or self._node_semantic_type(condition) != BOOL
            or any(not self._handle_computation_is_pure(argument) for argument in condition.children)
        ):
            return None
        name = f".sigil.effect.loop.condition.{len(self.module.globals)}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, "bool"), [condition], condition.token)
        taken = ASTNode(ASTType.IF_STATEMENT, identifier, loop.children, loop.token)
        skipped = ASTNode(ASTType.ELSE_STATEMENT, children=[ASTNode(ASTType.BREAK_STATEMENT)])
        branch = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, skipped])
        self._synthetic_node_types[id(binding)] = BOOL
        self._synthetic_node_types[id(identifier)] = BOOL
        return ASTNode(ASTType.LOOP_STATEMENT, children=[binding, branch], token=loop.token)

    def _cps_sequence_supported(
        self, statements, names, *, result_type=INT32, allow_fallthrough=False, allow_break=False, types=None
    ):
        types = {} if types is None else types
        for index, statement in enumerate(statements):
            if statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
                return allow_break
            if statement.type == ASTType.RETURN_STATEMENT:
                if result_type == NONE:
                    return not statement.children or statement.children[0].type == ASTType.NONE_LITERAL
                expression = statement.children[0] if statement.children else None
                if expression is not None and self._cps_safe_perform(expression) is not None:
                    return self._node_semantic_type(expression) == result_type
                if expression is not None and expression.type == ASTType.COALESCE_EXPRESSION:
                    left, fallback = expression.children
                    option_type = self._node_semantic_type(left)
                    if (
                        isinstance(option_type, OptionType)
                        and option_type.inner == result_type
                        and self._cps_coalesce_payload_supported(result_type)
                        and (self._handle_computation_is_pure(left) or self._cps_safe_perform(left) is not None)
                        and (
                            self._cps_coalesce_fallback_supported(fallback)
                            or self._cps_safe_perform(left) is not None
                            and self._handle_computation_is_pure(fallback)
                        )
                    ):
                        return True
                performed = self._cps_performed_expression(expression) if expression is not None else None
                expression_type = self._node_semantic_type(expression) if expression is not None else None
                if expression_type is not None and self._type_substitutions:
                    expression_type = self._substitute_type(expression_type, self._type_substitutions)
                return (
                    expression is not None
                    and (
                        expression_type == result_type
                        or (
                            isinstance(expression_type, PrimitiveType)
                            and isinstance(result_type, PrimitiveType)
                            or isinstance(result_type, OptionType)
                            or isinstance(result_type, JunctionType)
                        )
                        and can_assign(result_type, expression_type)
                    )
                    and (
                        self._cps_sequence_pure_expression(expression, types)
                        or performed is not None
                        and all(
                            self._cps_supported_operation_result(self._node_semantic_type(argument))
                            and self._handle_computation_is_pure(argument)
                            for argument in performed.children
                        )
                        or self._cps_match_supported(expression, names, result_type)
                        or expression.type == ASTType.RECORD_LITERAL
                        and expression.metadata.get("cps_pure_record")
                    )
                )
            if statement.type == ASTType.TRY_STATEMENT:
                return (
                    len(statement.children) == 1
                    and statement.children[0].type == ASTType.FINALLY_CLAUSE
                    and self._cps_cleanup_statements_supported(
                        statement.children[0].children, self._cps_cleanup_capture_types(statement.value, types)
                    )
                    and self._cps_sequence_supported(
                        statement.value,
                        names.copy(),
                        result_type=result_type,
                        allow_fallthrough=allow_fallthrough or index < len(statements) - 1,
                        allow_break=allow_break,
                        types=types.copy(),
                    )
                    and (
                        index == len(statements) - 1
                        or self._cps_sequence_supported(
                            statements[index + 1 :],
                            names.copy(),
                            result_type=result_type,
                            allow_fallthrough=allow_fallthrough,
                            allow_break=allow_break,
                            types=types.copy(),
                        )
                    )
                )
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                branches = self._cps_conditional_arms(statement)
                if branches is None:
                    return False
                condition = branches[0].value
                return (
                    self._node_semantic_type(condition) == BOOL
                    and (
                        self._handle_computation_is_pure(condition)
                        or condition.type == ASTType.PERFORM_EXPRESSION
                        and all(self._handle_computation_is_pure(arg) for arg in condition.children)
                    )
                    and all(
                        self._cps_sequence_supported(
                            branch.children,
                            names.copy(),
                            result_type=result_type,
                            allow_fallthrough=allow_fallthrough or index < len(statements) - 1,
                            allow_break=allow_break,
                            types=types.copy(),
                        )
                        for branch in branches
                    )
                    and (
                        index == len(statements) - 1
                        or self._cps_sequence_supported(
                            statements[index + 1 :],
                            names.copy(),
                            result_type=result_type,
                            allow_fallthrough=allow_fallthrough,
                            allow_break=allow_break,
                            types=types.copy(),
                        )
                    )
                )
            if statement.type == ASTType.FOR_STATEMENT:
                iterable_index = len(statement.value)
                if (
                    len(statement.children) > iterable_index
                    and statement.children[iterable_index].type == ASTType.IDENTIFIER
                    and isinstance(self._node_semantic_type(statement.children[iterable_index]), RangeType)
                    and self._handle_computation_is_pure(statement)
                    and not any(
                        child.type in {ASTType.RETURN_STATEMENT, ASTType.TRY_STATEMENT}
                        for child in self._nodes(statement)
                    )
                ):
                    continue
                if self._cps_iterator_loop_supported(statement, names, result_type, types):
                    continue
                if self._cps_string_loop_supported(statement, names, result_type, types):
                    continue
                if self._cps_collection_loop_supported(statement, names, result_type, types):
                    continue
                iterator = statement.children[0] if statement.children else None
                iterable = statement.children[1] if len(statement.children) > 1 else None
                if (
                    len(statement.children) < 3
                    or iterator.type != ASTType.IDENTIFIER
                    or iterator.value in names
                    or iterable.type not in {ASTType.RANGE_EXPRESSION, ASTType.IDENTIFIER}
                    or iterable.type == ASTType.IDENTIFIER
                    and iterable.value not in names
                    or not isinstance(self._node_semantic_type(iterable), RangeType)
                    or self._node_semantic_type(iterable).element not in {BYTE, INT8, INT32, INT64}
                    or any(not self._handle_computation_is_pure(bound) for bound in iterable.children)
                    or not self._cps_sequence_supported(
                        statement.children[2:],
                        names | {iterator.value},
                        result_type=result_type,
                        allow_fallthrough=True,
                        allow_break=True,
                        types={**types, iterator.value: self._node_semantic_type(iterator)},
                    )
                ):
                    return False
                continue
            if statement.type == ASTType.LOOP_STATEMENT:
                transformed = self._cps_effectful_loop_condition(statement)
                if transformed is not None:
                    return self._cps_sequence_supported(
                        [transformed, *statements[index + 1 :]],
                        names.copy(),
                        result_type=result_type,
                        allow_fallthrough=allow_fallthrough,
                        allow_break=allow_break,
                        types=types.copy(),
                    )
                if (
                    statement.value is not None
                    and (
                        self._node_semantic_type(statement.value) != BOOL
                        or not self._handle_computation_is_pure(statement.value)
                    )
                    or not self._cps_sequence_supported(
                        statement.children,
                        names.copy(),
                        result_type=result_type,
                        allow_fallthrough=True,
                        allow_break=True,
                        types=types.copy(),
                    )
                ):
                    return False
                continue
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                target = statement.children[0]
                if (
                    target.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                    or target.value not in names
                    or target.type == ASTType.IDENTIFIER
                    and not self._cps_supported_operation_result(types.get(target.value))
                    and types.get(target.value) != COMPLEX
                    and not (isinstance(types.get(target.value), OptionType) and types[target.value].inner == COMPLEX)
                    or target.type == ASTType.CLASS_MEMBER_ACCESS
                    and not self._cps_supported_operation_result(self._node_semantic_type(target))
                    or not (
                        self._handle_computation_is_pure(statement.children[1])
                        or self._cps_pure_record_literal(statement.children[1])
                    )
                ):
                    return False
                continue
            if statement.type == ASTType.ASSERT_STATEMENT:
                if (
                    len(statement.children) != 1
                    or self._node_semantic_type(statement.children[0]) != BOOL
                    or not self._handle_computation_is_pure(statement.children[0])
                ):
                    return False
                continue
            if statement.type == ASTType.CALL_EXPRESSION or (
                statement.type == ASTType.CLASS_MEMBER_ACCESS
                and statement.children
                and statement.children[0].type == ASTType.CALL_EXPRESSION
            ):
                if (
                    not self._handle_computation_is_pure(statement)
                    and not self._cps_sequence_pure_expression(statement, types)
                    and not self._effect_list_append_is_pure(statement, types)
                    and self._cps_effectful_call(statement) is None
                ):
                    return False
                continue
            if statement.type == ASTType.PERFORM_EXPRESSION:
                if not self._cps_supported_operation_result(self._node_semantic_type(statement)) or any(
                    not self._cps_supported_operation_result(self._node_semantic_type(argument))
                    or not self._handle_computation_is_pure(argument)
                    for argument in statement.children
                ):
                    return False
                continue
            if statement.type == ASTType.MATCH_STATEMENT:
                has_suffix = index < len(statements) - 1
                if not self._cps_match_statement_supported(
                    statement, names, result_type, allow_fallthrough or has_suffix, allow_break, types
                ):
                    return False
                if not has_suffix:
                    return True
                continue
            if statement.type == ASTType.DESTRUCTURING_DECLARATION:
                source, pattern = statement.children
                if not self._handle_computation_is_pure(source):
                    return False
                for binding in self._nodes([pattern]):
                    if binding.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and binding.value != "_":
                        names.add(binding.value)
                        types[binding.value] = self._node_semantic_type(binding)
                continue
            if statement.type == ASTType.DESTRUCTURING_ASSIGNMENT:
                source, pattern = statement.children
                if not self._handle_computation_is_pure(source) or any(
                    binding.value not in names
                    for binding in self._nodes([pattern])
                    if binding.type == ASTType.IDENTIFIER_PATTERN and binding.value != "_"
                ):
                    return False
                continue
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} and statement.children:
                initializer = statement.children[0]
                if (
                    initializer.type == ASTType.MATCH_EXPRESSION
                    and self._handle_computation_is_pure(initializer.value)
                    and self._cps_match_supported(initializer, names, self._node_semantic_type(statement))
                ):
                    name = statement.value.name
                    kind = self._node_semantic_type(statement)
                    result_name = f".sigil.effect.match.result.{name}"
                    if not self._cps_match_statement_supported(
                        self._cps_match_binding_statement(statement, result_name),
                        names | {result_name},
                        result_type,
                        allow_fallthrough or index < len(statements) - 1,
                        allow_break,
                        {**types, result_name: kind},
                    ):
                        return False
                    names.add(name)
                    types[name] = kind
                    continue
                if self._cps_safe_perform(initializer) is not None:
                    names.add(statement.value.name)
                    types[statement.value.name] = self._node_semantic_type(statement)
                    continue
                if initializer.type == ASTType.COALESCE_EXPRESSION:
                    left, fallback = initializer.children
                    option_type = self._node_semantic_type(left)
                    kind = self._node_semantic_type(statement)
                    if (
                        isinstance(option_type, OptionType)
                        and option_type.inner == kind
                        and self._cps_coalesce_payload_supported(kind)
                        and self._handle_computation_is_pure(left)
                        and self._cps_coalesce_fallback_supported(fallback)
                    ):
                        names.add(statement.value.name)
                        types[statement.value.name] = kind
                        continue
                if initializer.type == ASTType.TRY_EXPRESSION and initializer.metadata.get("cps_try"):
                    source_type = self._node_semantic_type(initializer.children[0])
                    if (
                        not isinstance(source_type, ResultType)
                        or not isinstance(result_type, ResultType)
                        or (
                            not self._cps_try_payload_supported(source_type.error, result_type.error)
                            or not self._cps_try_payload_supported(
                                source_type.success, self._node_semantic_type(statement)
                            )
                        )
                    ):
                        return False
                    names.add(statement.value.name)
                    types[statement.value.name] = self._node_semantic_type(statement)
                    continue
                if initializer.type == ASTType.TRY_EXPRESSION:
                    return False
            if statement.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                return False
            semantic_type = self._node_semantic_type(statement)
            if self._type_substitutions:
                semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
            if (
                not self._cps_supported_operation_result(semantic_type)
                and semantic_type != COMPLEX
                and not (isinstance(semantic_type, OptionType) and semantic_type.inner == COMPLEX)
                and not (
                    isinstance(semantic_type, TupleType)
                    and all(kind == COMPLEX or self._cps_scalar_type(kind) for kind in semantic_type.elements)
                )
                and not (
                    isinstance(semantic_type, RecordType)
                    and all(
                        kind == COMPLEX
                        or self._cps_scalar_type(kind)
                        or isinstance(kind, OptionType)
                        and kind.inner == COMPLEX
                        for kind in self._record_field_types[self._record_layout_name(semantic_type)].values()
                    )
                )
                or not statement.children
            ):
                return False
            initializer = statement.children[0]
            performed = self._cps_performed_expression(initializer)
            if performed is not None:
                if not self._cps_supported_operation_result(self._node_semantic_type(performed)) or any(
                    not self._cps_supported_operation_result(self._node_semantic_type(argument))
                    or not self._handle_computation_is_pure(argument)
                    for argument in performed.children
                ):
                    return False
            elif (
                not self._cps_sequence_pure_expression(initializer, types)
                and self._cps_effectful_call(initializer) is None
                and not (initializer.type == ASTType.RECORD_LITERAL and initializer.metadata.get("cps_pure_record"))
            ):
                return False
            names.add(statement.value.name)
            types[statement.value.name] = semantic_type
        return allow_fallthrough

    def _emit_cps_sequence_return(self, value, expression, cleanup, parent_frame, outcome_type):
        pointer = ir.IntType(8).as_pointer()
        semantic_type = self._node_semantic_type(expression) if expression is not None else NONE
        if self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        return_type = self._cps_return_type
        if (
            isinstance(semantic_type, JunctionType)
            and isinstance(return_type, JunctionType)
            and semantic_type != return_type
        ):
            converted = self._emit_junction_retype(value, semantic_type, return_type)
            if converted is not None:
                if expression is not None and not self._junction_expression_is_borrowed(expression):
                    self._release_expression_temporary(value, semantic_type)
                value = converted
                semantic_type = return_type
        if (
            isinstance(semantic_type, PrimitiveType)
            and isinstance(return_type, PrimitiveType)
            and semantic_type != NONE
        ):
            value = self._coerce_option_payload(value, return_type, source_type=semantic_type)
        elif isinstance(return_type, OptionType) and semantic_type != return_type and semantic_type != NONE:
            value = self._coerce_option_payload(value, return_type, source_type=semantic_type)
            semantic_type = return_type
        if (
            expression is not None
            and expression.type != ASTType.PERFORM_EXPRESSION
            and self._type_ops_contains_complex(return_type)
        ):
            source = value
            value = self._acquire_value(source, return_type)
            if expression.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(source, return_type)
            elif self._is_raw_typeops_literal(expression):
                self._release_raw_typeops_argument(expression, source, return_type)
                getattr(self, "_pending_tuple_owners", {}).pop(id(expression), None)
        elif (
            expression is not None
            and self._cps_owned_value_type(semantic_type)
            and self._effect_value_is_borrowed(expression)
        ):
            self._retain_managed(value, semantic_type)
        if cleanup is not None:
            if parent_frame is None:
                self._emit_effect_cleanup(cleanup)
            else:
                clean = self._builder.function.append_basic_block("effect_cleanup")
                pending = self._builder.function.append_basic_block("effect_cleanup_pending")
                done = self._builder.function.append_basic_block("effect_cleanup_done")
                self._builder.cbranch(
                    self._builder.icmp_unsigned("==", parent_frame, ir.Constant(pointer, None)), clean, pending
                )
                self._builder.position_at_end(clean)
                self._emit_effect_cleanup(cleanup)
                self._builder.branch(done)
                self._builder.position_at_end(pending)
                unattached = getattr(self, "_cps_unattached_cleanups", {}).get(id(parent_frame), ())
                if unattached:
                    self._emit_effect_cleanup(unattached)
                self._builder.branch(done)
                self._builder.position_at_end(done)
        self._release_cps_managed_locals()
        self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), value, 1))

    def _cps_straight_tail_names(self, statements):
        """Find live slots in a straight-line suffix with no implicit references."""
        if not statements:
            return None
        last = statements[-1]
        if (
            last.type != ASTType.RETURN_STATEMENT
            or last.metadata.get("cps_match_tail") is not None
            or len(last.children) != 1
        ):
            return None
        returned = last.children[0]
        if returned.type == ASTType.COALESCE_EXPRESSION and returned.children[1].type == ASTType.INTEGER_LITERAL:
            returned = returned.children[0]
        if returned.type != ASTType.IDENTIFIER:
            return None
        live = {returned.value}
        explicit_operands = {
            ASTType.IDENTIFIER,
            ASTType.INTEGER_LITERAL,
            ASTType.BOOLEAN_LITERAL,
            ASTType.NONE_LITERAL,
            ASTType.STRING_LITERAL,
            ASTType.TUPLE_LITERAL,
            ASTType.SPREAD_EXPRESSION,
            ASTType.NAMED_ARGUMENT,
            ASTType.PERFORM_EXPRESSION,
        }
        for statement in reversed(statements[:-1]):
            if (
                statement.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                or not statement.children
            ):
                return None
            expression = statement.children[0]
            live.discard(statement.value.name)
            if expression.type == ASTType.COALESCE_EXPRESSION:
                left, fallback = expression.children
                if (
                    left.type != ASTType.IDENTIFIER
                    or fallback.type != ASTType.PERFORM_EXPRESSION
                    or fallback.children
                    or self._node_semantic_type(statement) not in {BOOL, BYTE, INT8, INT32, INT64}
                ):
                    return None
                live.add(left.value)
                continue
            if expression.type != ASTType.SAFE_MEMBER_EXPRESSION:
                return None
            receiver, call = expression.children
            if receiver.type != ASTType.IDENTIFIER or call.type != ASTType.CALL_EXPRESSION:
                return None
            live.add(receiver.value)
            defaults = [
                value
                for value, omitted in zip(
                    call.metadata.get("bound_arguments", ()), call.metadata.get("bound_argument_defaults", ())
                )
                if omitted
            ]
            for operand in self._nodes([*call.children, *defaults]):
                if operand.type not in explicit_operands:
                    return None
                if operand.type == ASTType.IDENTIFIER:
                    live.add(operand.value)
        return tuple(name for name in self._locals if name in live)

    def _emit_cps_conditional_tail(
        self,
        statements,
        function,
        on_fallthrough,
        cleanup,
        parent_frame,
        on_break,
        on_continue,
        *,
        names=None,
        pending_tails=None,
        match_suffix_liveness=None,
    ):
        if names is None:
            names = tuple(self._locals)
        types = {name: self._local_semantic_types[name] for name in names}
        pointer = ir.IntType(8).as_pointer()
        tail = ir.Function(
            self.module,
            ir.FunctionType(
                function.function_type.return_type,
                (pointer, *(self._locals[name].type for name in names)),
            ),
            name=f"{function.name}.effect.join.{len(self.module.globals)}",
        )
        tail.linkage = "private"
        pending = getattr(self, "_cps_unattached_cleanups", {})
        inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()

        def emit_tail():
            saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
            saved_options, saved_lists = self._option_locals, self._list_locals
            saved_scope = self._cps_enter_runtime_scope()
            self._builder = ir.IRBuilder(tail.append_basic_block("entry"))
            self._locals, self._local_semantic_types = {}, {}
            self._option_locals, self._list_locals = [], []
            if inherited:
                pending[id(tail.args[0])] = inherited
            try:
                for name, argument in zip(names, tail.args[1:], strict=True):
                    self._locals[name] = argument
                    self._local_semantic_types[name] = types[name]
                self._emit_cps_sequence(
                    statements,
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=tail.args[0],
                    on_break=on_break,
                    on_continue=on_continue,
                    pending_join_tails=pending_tails,
                    match_suffix_liveness=match_suffix_liveness,
                )
            finally:
                if inherited:
                    pending.pop(id(tail.args[0]), None)
                self._cps_leave_runtime_scope(saved_scope)
                self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
                self._option_locals, self._list_locals = saved_options, saved_lists

        if pending_tails is None:
            emit_tail()
        else:
            pending_tails.append(emit_tail)
        return tail, names

    def _emit_cps_sequence(
        self,
        statements,
        function,
        on_fallthrough=None,
        *,
        cleanup=None,
        parent_frame=None,
        on_break=None,
        on_continue=None,
        pending_join_tails=None,
        match_suffix_liveness=None,
    ):
        outcome_type = function.function_type.return_type
        pointer = ir.IntType(8).as_pointer()
        for index, statement in enumerate(statements):
            if statement.type == ASTType.RETURN_STATEMENT and "cps_match_tail" in statement.metadata:
                self._emit_cps_match_tail(statement.metadata["cps_match_tail"], parent_frame)
                return
            if (
                statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and statement.children
                and statement.children[0].type == ASTType.MATCH_EXPRESSION
                and self._handle_computation_is_pure(statement.children[0].value)
                and self._cps_match_supported(
                    statement.children[0], set(self._locals), self._node_semantic_type(statement)
                )
            ):
                kind = self._node_semantic_type(statement)
                result_name = f".sigil.effect.match.result.{len(self.module.globals)}.{statement.value.name}"
                slot = self._entry_alloca(self._llvm_type(kind), result_name)
                self._builder.store(ir.Constant(self._llvm_type(kind), None), slot)
                self._locals[result_name] = slot
                self._local_semantic_types[result_name] = kind
                self._track_managed_local(slot, kind)
                reference = ASTNode(ASTType.IDENTIFIER, result_name, token=statement.token)
                publish = ASTNode(
                    statement.type, statement.value, [reference], statement.token, dict(statement.metadata)
                )
                for node in (reference, publish):
                    self._synthetic_node_types[id(node)] = kind
                    self._analysis["node_types"][id(node)] = kind
                self._emit_cps_match_statement(
                    self._cps_match_binding_statement(statement, result_name),
                    [publish, *statements[index + 1 :]],
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                    pending_tails=pending_join_tails,
                )
                return
            coalesce_position = f"coalesce.{index}"
            if (
                statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and statement.children
                and statement.children[0].type == ASTType.COALESCE_EXPRESSION
            ):
                left, fallback = statement.children[0].children
                plan = self._cps_coalesce_fallback_plan(statement, fallback, coalesce_position)
                if plan is not None and plan[0]:
                    supported, fallback_statements = plan
                    option = self._cps_coalesce_option(left)
                    some = self._builder.function.append_basic_block("coalesce_binding_some")
                    none = self._builder.function.append_basic_block("coalesce_binding_none")
                    self._builder.cbranch(self._builder.extract_value(option, 0), some, none)
                    saved_locals = self._locals.copy()
                    saved_types = self._local_semantic_types.copy()
                    tracking = self._save_managed_tracking()
                    self._builder.position_at_end(some)
                    value = self._builder.extract_value(option, 1)
                    kind = self._node_semantic_type(statement)
                    if self._type_ops_contains_complex(kind):
                        value = self._acquire_value(value, kind)
                    elif self._cps_owned_value_type(kind):
                        self._retain_managed(value, kind)
                    slot = self._entry_alloca(value.type, statement.value.name)
                    self._builder.store(value, slot)
                    self._locals[statement.value.name] = slot
                    self._local_semantic_types[statement.value.name] = kind
                    self._track_managed_local(slot, kind)
                    suffix = statements[index + 1 :]
                    names = None
                    if (
                        on_fallthrough is None
                        and on_break is None
                        and on_continue is None
                        and cleanup is None
                        and not getattr(self, "_cps_unattached_cleanups", {}).get(id(parent_frame))
                    ):
                        names = self._cps_straight_tail_names(suffix)
                    pending_tails = None
                    if names is not None:
                        pending_tails = [] if pending_join_tails is None else pending_join_tails
                    tail, names = self._emit_cps_conditional_tail(
                        suffix,
                        function,
                        on_fallthrough,
                        cleanup,
                        parent_frame,
                        on_break,
                        on_continue,
                        names=names,
                        pending_tails=pending_tails,
                    )

                    def after_binding(frame):
                        arguments = (frame if frame is not None else ir.Constant(pointer, None),) + tuple(
                            self._locals[name] for name in names
                        )
                        result = self._builder.call(tail, arguments)
                        self._release_cps_managed_locals()
                        self._builder.ret(result)

                    after_binding(parent_frame)
                    self._locals, self._local_semantic_types = saved_locals, saved_types
                    self._restore_managed_tracking(tracking)
                    self._builder.position_at_end(none)
                    if fallback_statements is None:
                        resumed = ASTNode(
                            statement.type, statement.value, [fallback], statement.token, dict(statement.metadata)
                        )
                        self._synthetic_node_types[id(resumed)] = self._node_semantic_type(statement)
                        self._analysis["node_types"][id(resumed)] = self._node_semantic_type(statement)
                        fallback_statements = [resumed]
                    self._emit_cps_sequence(
                        fallback_statements,
                        function,
                        after_binding,
                        cleanup=cleanup,
                        parent_frame=parent_frame,
                        on_break=on_break,
                        on_continue=on_continue,
                    )
                    if pending_tails is not None and pending_join_tails is None:
                        while pending_tails:
                            pending_tails.pop()()
                    return
            expression = (
                statement.children[0]
                if statement.type
                in {ASTType.RETURN_STATEMENT, ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and statement.children
                else None
            )
            coalesce = (
                expression
                if statement.type == ASTType.RETURN_STATEMENT
                and expression is not None
                and expression.type == ASTType.COALESCE_EXPRESSION
                else None
            )
            safe_expression = coalesce.children[0] if coalesce is not None else expression
            if safe_expression is not None and (safe := self._cps_safe_perform(safe_expression)) is not None:
                expression = safe_expression
                binding = statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                pending_tails = None
                if binding:
                    binding_name = statement.value.name
                    result_slot_name = f".sigil.effect.safe.result.{len(self.module.globals)}"
                    kind = self._node_semantic_type(statement)
                    slot = self._entry_alloca(self._llvm_type(kind), result_slot_name)
                    self._builder.store(ir.Constant(self._llvm_type(kind), None), slot)
                    previous_locals, previous_types = self._locals, self._local_semantic_types
                    self._locals = {**previous_locals, binding_name: slot}
                    self._local_semantic_types = {**previous_types, binding_name: kind}
                    try:
                        suffix = statements[index + 1 :]
                        live = None
                        if (
                            on_fallthrough is None
                            and on_break is None
                            and on_continue is None
                            and cleanup is None
                            and not getattr(self, "_cps_unattached_cleanups", {}).get(id(parent_frame))
                        ):
                            live = self._cps_straight_tail_names(suffix)
                        if live is not None:
                            pending_tails = [] if pending_join_tails is None else pending_join_tails
                        tail, names = self._emit_cps_conditional_tail(
                            suffix,
                            function,
                            on_fallthrough,
                            cleanup,
                            parent_frame,
                            on_break,
                            on_continue,
                            names=live,
                            pending_tails=pending_tails,
                        )
                    finally:
                        self._locals, self._local_semantic_types = previous_locals, previous_types
                    self._locals[result_slot_name] = slot
                    self._local_semantic_types[result_slot_name] = kind
                    self._track_managed_local(slot, kind)

                    def after_safe(frame):
                        arguments = (frame if frame is not None else ir.Constant(pointer, None),) + tuple(
                            self._locals[result_slot_name if name == binding_name else name] for name in names
                        )
                        result = self._builder.call(tail, arguments)
                        self._release_cps_managed_locals()
                        self._builder.ret(result)

                receiver, call, performed = safe
                receiver_type = self._node_semantic_type(receiver)
                receiver_name = f".sigil.effect.safe.receiver.{len(self.module.globals)}"
                receiver_binding = ASTNode(
                    ASTType.VARIABLE_DECLARATION, ASTDeclaration(receiver_name, None), [receiver], receiver.token
                )
                receiver_ref = ASTNode(ASTType.IDENTIFIER, receiver_name, token=receiver.token)
                for item in (receiver_binding, receiver_ref):
                    self._synthetic_node_types[id(item)] = receiver_type
                    self._analysis["node_types"][id(item)] = receiver_type
                self._emit_declaration(receiver_binding)
                option = self._builder.load(self._locals[receiver_name])
                some = self._builder.function.append_basic_block("safe_effect_some")
                none = self._builder.function.append_basic_block("safe_effect_none")
                self._builder.cbranch(self._builder.extract_value(option, 0), some, none)
                tracking = self._save_managed_tracking()
                self._builder.position_at_end(none)
                if binding:
                    after_safe(parent_frame)
                elif coalesce is None:
                    self._emit_cps_sequence_return(
                        ir.Constant(self._llvm_type(self._node_semantic_type(expression)), None),
                        expression,
                        cleanup,
                        parent_frame,
                        outcome_type,
                    )
                else:
                    self._emit_cps_sequence(
                        [ASTNode(ASTType.RETURN_STATEMENT, children=[coalesce.children[1]])],
                        function,
                        cleanup=cleanup,
                        parent_frame=parent_frame,
                    )
                self._restore_managed_tracking(tracking)
                self._builder.position_at_end(some)
                name = f".sigil.effect.safe.argument.{len(self.module.globals)}"
                prefix = []
                arguments = []
                last_perform = performed[-1]
                past_performs = False
                for source in call.children:
                    child = (
                        source.children[0]
                        if source.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}
                        else source
                    )
                    pure_record = self._cps_pure_record_literal(child)
                    original_child = child
                    if pure_record:
                        child = ASTNode(
                            child.type,
                            child.value,
                            list(child.children),
                            child.token,
                            {**child.metadata, "cps_pure_record": True},
                        )
                        self._synthetic_node_types[id(child)] = self._node_semantic_type(original_child)
                        self._analysis["node_types"][id(child)] = self._node_semantic_type(original_child)
                    if past_performs:
                        replacement = child
                    else:
                        prefix_name = f"{name}.prefix.{len(prefix)}"
                        prefix_binding = ASTNode(
                            ASTType.VARIABLE_DECLARATION,
                            ASTDeclaration(prefix_name, None),
                            [child],
                            child.token,
                        )
                        prefix_ref = ASTNode(ASTType.IDENTIFIER, prefix_name, token=child.token)
                        for item in (prefix_binding, prefix_ref):
                            self._synthetic_node_types[id(item)] = self._node_semantic_type(child)
                            self._analysis["node_types"][id(item)] = self._node_semantic_type(child)
                        if (
                            child.type != ASTType.PERFORM_EXPRESSION
                            and self._cps_effectful_call(child) is None
                            and not pure_record
                            and not self._handle_computation_is_pure(child)
                        ):
                            normalized = self._cps_normalize_statement(prefix_binding, prefix_name)
                            if normalized is None:
                                raise self._error("Cannot normalize effectful optional method argument")
                            prefix.extend(normalized)
                        else:
                            prefix.append(prefix_binding)
                        replacement = prefix_ref
                        if original_child is last_perform:
                            past_performs = True
                    if source.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
                        replacement = ASTNode(
                            source.type, source.value, [replacement], source.token, dict(source.metadata)
                        )
                        self._synthetic_node_types[id(replacement)] = self._node_semantic_type(source)
                        self._analysis["node_types"][id(replacement)] = self._node_semantic_type(source)
                    arguments.append(replacement)
                call_metadata = dict(call.metadata)
                omitted = call_metadata.get("bound_argument_defaults", ())
                effectful_defaults = [
                    index
                    for index, used in enumerate(omitted)
                    if used and any(call_metadata["bound_arguments"][index] is item for item in performed)
                ]
                if effectful_defaults:
                    parameter_names = call_metadata.get("bound_argument_names", ())
                    kinds = call_metadata["bound_argument_types"]
                    indices = list(call_metadata.get("bound_argument_source_indices", range(len(call.children))))
                    renamed = {}
                    staged_arguments = []
                    offset = 0
                    for source in arguments:
                        if source.type == ASTType.SPREAD_EXPRESSION:
                            tuple_type = self._node_semantic_type(source)
                            spread_indices = indices[offset : offset + len(tuple_type.elements)]
                            projected, references = self._cps_method_spread_bindings(
                                source.children[0], spread_indices, kinds, f"{name}.spread.{offset}"
                            )
                            prefix.extend(projected)
                            staged_arguments.extend(references)
                            for parameter_index, reference in zip(spread_indices, references, strict=True):
                                renamed[parameter_names[parameter_index]] = reference.value
                            offset += len(spread_indices)
                        else:
                            parameter_index = indices[offset]
                            conversion, reference = self._cps_coerce_argument_binding(
                                source.children[0] if source.type == ASTType.NAMED_ARGUMENT else source,
                                kinds[parameter_index],
                            )
                            if conversion is not None:
                                prefix.append(conversion)
                            staged_arguments.append(reference)
                            renamed[parameter_names[parameter_index]] = reference.value
                            offset += 1
                    arguments = staged_arguments
                    if any(
                        node.value == "self" and node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                        for index, used in enumerate(omitted)
                        if used
                        for node in self._nodes([call_metadata["bound_arguments"][index]])
                    ):
                        self_name = f"{name}.self"
                        self_value = self._builder.extract_value(option, 1)
                        self_type = receiver_type.inner
                        self_slot = self._entry_alloca(self_value.type, self_name)
                        self._retain_managed(self_value, self_type)
                        self._builder.store(self_value, self_slot)
                        self._locals[self_name] = self_slot
                        self._local_semantic_types[self_name] = self_type
                        self._track_managed_local(self_slot, self_type)
                        renamed["self"] = self_name
                    for default_index, used in enumerate(omitted):
                        if not used:
                            continue
                        default = call_metadata["bound_arguments"][default_index]
                        default = self._rename_parent_parameter(default, renamed)
                        default_name = f"{name}.default.{default_index}"
                        default_binding = ASTNode(
                            ASTType.VARIABLE_DECLARATION, ASTDeclaration(default_name, None), [default], default.token
                        )
                        default_ref = ASTNode(ASTType.IDENTIFIER, default_name, token=default.token)
                        for item in (default_binding, default_ref):
                            self._synthetic_node_types[id(item)] = self._node_semantic_type(default)
                            self._analysis["node_types"][id(item)] = self._node_semantic_type(default)
                        if (
                            default.type != ASTType.PERFORM_EXPRESSION
                            and self._cps_effectful_call(default) is None
                            and not self._handle_computation_is_pure(default)
                        ):
                            normalized = self._cps_normalize_statement(default_binding, default_name)
                            if normalized is None:
                                raise self._error("Cannot normalize effectful optional method default")
                            prefix.extend(normalized)
                        else:
                            prefix.append(default_binding)
                        arguments.append(default_ref)
                        indices.append(default_index)
                        renamed[parameter_names[default_index]] = default_name
                    call_metadata["bound_argument_defaults"] = [False] * len(omitted)
                    call_metadata["bound_argument_source_indices"] = indices
                indices = call_metadata.get("bound_argument_source_indices", range(len(arguments)))
                bound = list(call_metadata["bound_arguments"])
                offset = 0
                for source in arguments:
                    if source.type == ASTType.SPREAD_EXPRESSION:
                        offset += len(self._node_semantic_type(source).elements)
                    else:
                        bound[indices[offset]] = source.children[0] if source.type == ASTType.NAMED_ARGUMENT else source
                        offset += 1
                call_metadata["bound_arguments"] = bound
                rewritten_call = ASTNode(call.type, call.value, arguments, call.token, call_metadata)
                self._synthetic_node_types[id(rewritten_call)] = self._node_semantic_type(call)
                self._analysis["node_types"][id(rewritten_call)] = self._node_semantic_type(call)
                access = expression.metadata["safe_member_access"]
                rewritten_access = ASTNode(
                    access.type, access.value, [rewritten_call], access.token, dict(access.metadata)
                )
                self._synthetic_node_types[id(rewritten_access)] = self._node_semantic_type(access)
                self._analysis["node_types"][id(rewritten_access)] = self._node_semantic_type(access)
                rewritten = ASTNode(
                    expression.type,
                    expression.value,
                    [receiver_ref, rewritten_call],
                    expression.token,
                    {**expression.metadata, "safe_member_access": rewritten_access},
                )
                self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(expression)
                self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(expression)
                if self._cps_effectful_call(rewritten_access) is not None:
                    self_name = f"{name}.self"
                    if self_name not in self._locals:
                        self_value = self._builder.extract_value(option, 1)
                        self_type = receiver_type.inner
                        self_slot = self._entry_alloca(self_value.type, self_name)
                        self._retain_managed(self_value, self_type)
                        self._builder.store(self_value, self_slot)
                        self._locals[self_name] = self_slot
                        self._local_semantic_types[self_name] = self_type
                        self._track_managed_local(self_slot, self_type)
                    method = ASTNode(access.type, self_name, [rewritten_call], access.token, dict(access.metadata))
                    self._synthetic_node_types[id(method)] = self._node_semantic_type(access)
                    self._analysis["node_types"][id(method)] = self._node_semantic_type(access)
                    result_name = f"{name}.result"
                    result = ASTNode(ASTType.IDENTIFIER, result_name, token=expression.token)
                    result_binding = ASTNode(
                        ASTType.VARIABLE_DECLARATION, ASTDeclaration(result_name, None), [method], expression.token
                    )
                    for item in (result, result_binding):
                        self._synthetic_node_types[id(item)] = self._node_semantic_type(expression)
                        self._analysis["node_types"][id(item)] = self._node_semantic_type(expression)
                    prefix.append(result_binding)
                    rewritten = result
                if coalesce is not None:
                    rewritten = ASTNode(
                        coalesce.type,
                        coalesce.value,
                        [rewritten, coalesce.children[1]],
                        coalesce.token,
                        dict(coalesce.metadata),
                    )
                    self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(coalesce)
                    self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(coalesce)
                if binding:
                    target = ASTNode(ASTType.IDENTIFIER, result_slot_name, token=statement.token)
                    self._synthetic_node_types[id(target)] = kind
                    self._analysis["node_types"][id(target)] = kind
                    final = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[target, rewritten])
                else:
                    final = ASTNode(ASTType.RETURN_STATEMENT, children=[rewritten])
                self._emit_cps_sequence(
                    [*prefix, final],
                    function,
                    after_safe if binding else None,
                    cleanup=cleanup,
                    parent_frame=parent_frame,
                )
                if pending_tails is not None and pending_join_tails is None:
                    while pending_tails:
                        pending_tails.pop()()
                return
            if (
                statement.type == ASTType.RETURN_STATEMENT
                and statement.children
                and statement.children[0].type == ASTType.COALESCE_EXPRESSION
                and (
                    plan := self._cps_coalesce_fallback_plan(
                        statement, statement.children[0].children[1], coalesce_position
                    )
                )
                is not None
            ):
                expression = statement.children[0]
                left, fallback = expression.children
                supported, fallback_statements = plan
                if not supported:
                    raise self._error("Continuation lowering is required for effectful coalescing")
                option = self._cps_coalesce_option(left)
                some = self._builder.function.append_basic_block("coalesce_some")
                none = self._builder.function.append_basic_block("coalesce_none")
                self._builder.cbranch(self._builder.extract_value(option, 0), some, none)
                tracking = self._save_managed_tracking()
                self._builder.position_at_end(some)
                value = self._builder.extract_value(option, 1)
                payload_type = self._node_semantic_type(expression)
                if self._cps_owned_value_type(payload_type):
                    self._retain_managed(value, payload_type)
                self._emit_cps_sequence_return(value, expression, cleanup, parent_frame, outcome_type)
                self._restore_managed_tracking(tracking)
                self._builder.position_at_end(none)
                if fallback_statements is None:
                    fallback_statements = [ASTNode(ASTType.RETURN_STATEMENT, children=[fallback])]
                self._emit_cps_sequence(
                    fallback_statements,
                    function,
                    cleanup=cleanup,
                    parent_frame=parent_frame,
                )
                return
            if (
                statement.type == ASTType.RETURN_STATEMENT
                and statement.children
                and self._cps_match_supported(
                    statement.children[0], set(self._locals), self._node_semantic_type(statement.children[0])
                )
            ):
                self._emit_cps_match(statement.children[0], function, cleanup, parent_frame)
                return
            if statement.type == ASTType.BREAK_STATEMENT:
                on_break(parent_frame)
                return
            if statement.type == ASTType.CONTINUE_STATEMENT:
                (on_continue or on_fallthrough)(parent_frame)
                return
            if statement.type == ASTType.RETURN_STATEMENT and (
                not statement.children or self._cps_performed_expression(statement.children[0]) is None
            ):
                expression = statement.children[0] if statement.children else None
                value = (
                    ir.Constant(ir.IntType(8), 0)
                    if expression is None or expression.type == ASTType.NONE_LITERAL and self._cps_return_type == NONE
                    else self._emit_expression(expression, self._cps_return_type)
                    if expression.type == ASTType.NONE_LITERAL
                    else self._emit_expression(expression)
                )
                self._emit_cps_sequence_return(value, expression, cleanup, parent_frame, outcome_type)
                return
            if statement.type == ASTType.TRY_STATEMENT:
                if index < len(statements) - 1 or on_fallthrough is not None:
                    pending_cleanups = getattr(self, "_cps_unattached_cleanups", None)
                    if pending_cleanups is None:
                        pending_cleanups = self._cps_unattached_cleanups = {}
                    cleanup_key = id(parent_frame)
                    previous_cleanups = pending_cleanups.get(cleanup_key, ())

                    def finish_try(frame):
                        if frame is not None:
                            clear = self.module.globals.get("sigil_effect_frame_clear_cleanup") or ir.Function(
                                self.module,
                                ir.FunctionType(ir.VoidType(), (pointer,)),
                                name="sigil_effect_frame_clear_cleanup",
                            )
                            self._builder.call(clear, (frame,))
                        self._emit_effect_cleanup(statement.children[0].children)

                    def after_try(frame):
                        finish_try(frame)
                        current = pending_cleanups.pop(cleanup_key, None)
                        if previous_cleanups:
                            pending_cleanups[cleanup_key] = previous_cleanups
                        try:
                            self._emit_cps_sequence(
                                statements[index + 1 :],
                                function,
                                on_fallthrough,
                                cleanup=cleanup,
                                parent_frame=None if cleanup is not None else frame,
                                on_break=on_break,
                                on_continue=on_continue,
                            )
                        finally:
                            if current is not None:
                                pending_cleanups[cleanup_key] = current

                    def break_try(frame):
                        finish_try(frame)
                        on_break(None if cleanup is not None else frame)

                    def continue_try(frame):
                        finish_try(frame)
                        (on_continue or on_fallthrough)(None if cleanup is not None else frame)

                    if parent_frame is not None:
                        pending_cleanups[cleanup_key] = (*statement.children[0].children, *previous_cleanups)
                    try:
                        self._emit_cps_sequence(
                            statement.value,
                            function,
                            after_try,
                            cleanup=[*statement.children[0].children, *(cleanup or ())],
                            parent_frame=parent_frame,
                            on_break=break_try if on_break is not None else None,
                            on_continue=continue_try if on_fallthrough is not None else None,
                        )
                    finally:
                        if previous_cleanups:
                            pending_cleanups[cleanup_key] = previous_cleanups
                        else:
                            pending_cleanups.pop(cleanup_key, None)
                    return
                pending = getattr(self, "_cps_unattached_cleanups", None)
                if pending is None:
                    pending = self._cps_unattached_cleanups = {}
                key = id(parent_frame)
                previous = pending.get(key, ())
                if parent_frame is not None:
                    pending[key] = (*statement.children[0].children, *previous)
                try:
                    self._emit_cps_sequence(
                        statement.value,
                        function,
                        on_fallthrough,
                        cleanup=[*statement.children[0].children, *(cleanup or ())],
                        parent_frame=parent_frame,
                        on_break=on_break,
                        on_continue=on_continue,
                    )
                finally:
                    if previous:
                        pending[key] = previous
                    else:
                        pending.pop(key, None)
                return
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                branches = self._cps_conditional_arms(statement)
                condition = branches[0].value
                if condition.type == ASTType.PERFORM_EXPRESSION:
                    name = f".sigil.effect.condition.{len(self.module.globals)}"
                    identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
                    binding = ASTNode(
                        ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, "bool"), [condition], condition.token
                    )
                    branch = ASTNode(ASTType.IF_STATEMENT, identifier, branches[0].children, branches[0].token)
                    conditional = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[branch, *branches[1:]])
                    self._synthetic_node_types[id(binding)] = BOOL
                    self._synthetic_node_types[id(identifier)] = BOOL
                    self._emit_cps_sequence(
                        [binding, conditional, *statements[index + 1 :]],
                        function,
                        on_fallthrough,
                        cleanup=cleanup,
                        parent_frame=parent_frame,
                        on_break=on_break,
                        on_continue=on_continue,
                    )
                    return
                suffix = statements[index + 1 :]
                tail = (
                    self._emit_cps_conditional_tail(
                        suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
                    )
                    if suffix
                    else None
                )
                condition = self._emit_expression(branches[0].value)
                taken = self._builder.function.append_basic_block("effect_then")
                skipped = self._builder.function.append_basic_block("effect_else")
                self._builder.cbranch(condition, taken, skipped)
                saved_locals, saved_types = self._locals, self._local_semantic_types
                saved_tracking = self._save_managed_tracking()
                for block, branch in zip((taken, skipped), branches, strict=True):
                    self._builder.position_at_end(block)
                    self._locals = dict(saved_locals)
                    self._local_semantic_types = dict(saved_types)
                    self._restore_managed_tracking(tuple(items.copy() for items in saved_tracking))
                    declared = {
                        child.value.name
                        for child in branch.children
                        if child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    }
                    for child in branch.children:
                        if child.type == ASTType.DESTRUCTURING_DECLARATION:
                            declared.update(child.metadata.get("destructuring_names", ()))
                    aliases = {}
                    for name in declared & saved_locals.keys():
                        alias = f".sigil.effect.branch.{id(branch)}.{name}"
                        aliases[name] = alias
                        self._locals[alias] = self._locals[name]
                        self._local_semantic_types[alias] = self._local_semantic_types[name]

                    def restore_branch():
                        for name in declared:
                            if name in aliases:
                                alias = aliases[name]
                                self._locals[name] = self._locals.pop(alias)
                                self._local_semantic_types[name] = self._local_semantic_types.pop(alias)
                            else:
                                self._locals.pop(name, None)
                                self._local_semantic_types.pop(name, None)

                    def after_branch(frame):
                        restore_branch()
                        if tail is not None:
                            continuation, names = tail
                            arguments = (frame if frame is not None else ir.Constant(pointer, None),) + tuple(
                                self._locals[name] for name in names
                            )
                            result = self._builder.call(continuation, arguments)
                            self._release_cps_managed_locals()
                            self._builder.ret(result)
                        else:
                            self._emit_cps_sequence(
                                suffix,
                                function,
                                on_fallthrough,
                                cleanup=cleanup,
                                parent_frame=frame,
                                on_break=on_break,
                                on_continue=on_continue,
                            )

                    def branch_break(frame):
                        restore_branch()
                        on_break(frame)

                    def branch_continue(frame):
                        restore_branch()
                        on_continue(frame)

                    self._emit_cps_sequence(
                        branch.children,
                        function,
                        after_branch,
                        cleanup=cleanup,
                        parent_frame=parent_frame,
                        on_break=branch_break if on_break is not None else None,
                        on_continue=branch_continue if on_continue is not None else None,
                    )
                self._locals, self._local_semantic_types = saved_locals, saved_types
                self._restore_managed_tracking(saved_tracking)
                return
            if statement.type == ASTType.FOR_STATEMENT:
                iterable = statement.children[len(statement.value)]
                if (
                    iterable.type == ASTType.IDENTIFIER
                    and isinstance(self._node_semantic_type(iterable), RangeType)
                    and self._handle_computation_is_pure(statement)
                    and not any(
                        child.type in {ASTType.RETURN_STATEMENT, ASTType.TRY_STATEMENT}
                        for child in self._nodes(statement)
                    )
                ):
                    self._emit_for(statement, self._builder.function.name)
                    continue
                emitter = (
                    self._emit_cps_iterator_loop
                    if isinstance(self._node_semantic_type(statement.children[len(statement.value)]), IteratorType)
                    else self._emit_cps_string_loop
                    if self._node_semantic_type(statement.children[len(statement.value)]) == STRING
                    else self._emit_cps_collection_loop
                    if self._cps_is_collection_loop(statement)
                    else self._emit_cps_loop
                )
                emitter(
                    statement,
                    statements[index + 1 :],
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                )
                return
            if statement.type == ASTType.LOOP_STATEMENT:
                transformed = self._cps_effectful_loop_condition(statement)
                if transformed is not None:
                    self._emit_cps_sequence(
                        [transformed, *statements[index + 1 :]],
                        function,
                        on_fallthrough,
                        cleanup=cleanup,
                        parent_frame=parent_frame,
                        on_break=on_break,
                        on_continue=on_continue,
                    )
                    return
                self._emit_cps_condition_loop(
                    statement,
                    statements[index + 1 :],
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                )
                return
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(statement, discard=True)
                continue
            if statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                self._emit_destructuring(statement)
                continue
            if statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
                continue
            if statement.type == ASTType.CALL_EXPRESSION or (
                statement.type == ASTType.CLASS_MEMBER_ACCESS
                and statement.children
                and statement.children[0].type == ASTType.CALL_EXPRESSION
            ):
                if self._cps_effectful_call(statement) is not None:
                    self._emit_cps_call_stage(
                        statement,
                        statements[index + 1 :],
                        function,
                        on_fallthrough,
                        cleanup,
                        parent_frame,
                        on_break,
                        on_continue,
                    )
                    return
                value = self._emit_expression(statement)
                self._release_managed(value, self._node_semantic_type(statement))
                continue
            if statement.type == ASTType.MATCH_STATEMENT:
                self._emit_cps_match_statement(
                    statement,
                    statements[index + 1 :],
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                    pending_tails=pending_join_tails,
                    suffix_liveness=match_suffix_liveness,
                )
                return
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} and statement.children:
                initializer = statement.children[0]
                if initializer.type == ASTType.TRY_EXPRESSION and initializer.metadata.get("cps_try"):
                    self._emit_cps_try_stage(
                        statement,
                        statements[index + 1 :],
                        function,
                        on_fallthrough,
                        cleanup,
                        parent_frame,
                        on_break,
                        on_continue,
                    )
                    return
            initializer = statement if statement.type == ASTType.PERFORM_EXPRESSION else statement.children[0]
            if self._cps_effectful_call(initializer) is not None:
                self._emit_cps_call_stage(
                    statement,
                    statements[index + 1 :],
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                )
                return
            performed = self._cps_performed_expression(initializer)
            if performed is None:
                self._emit_declaration(statement)
                continue

            prepared = self._cps_operation_arguments(performed)
            arguments = tuple(value for value, _, _ in prepared)
            parameter_types = tuple(kind for _, kind, _ in prepared)
            captures = [(name, self._builder.load(slot)) for name, slot in self._locals.items()]
            callback = ir.Function(
                self.module,
                ir.FunctionType(
                    outcome_type, (pointer, self._result_payload_llvm_type(self._node_semantic_type(performed)))
                ),
                name=f"{function.name}.effect.stage.{len(self.module.globals)}",
            )
            callback.linkage = "private"
            saved_builder = self._builder
            saved_locals = self._locals
            saved_types = self._local_semantic_types
            saved_options = self._option_locals
            saved_lists = self._list_locals
            saved_classes = self._class_locals
            saved_scope = self._cps_enter_runtime_scope()
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._locals, self._local_semantic_types = {}, {}
            self._option_locals = []
            self._list_locals = []
            self._class_locals = []
            try:
                frame_type = self._effect_frame_type(
                    (pointer, pointer, *[value.type for value in arguments], *[value.type for _, value in captures])
                )
                frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
                zero = ir.Constant(ir.IntType(32), 0)
                for offset, (name, _) in enumerate(captures, start=2 + len(arguments)):
                    self._locals[name] = self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), offset)))
                    self._local_semantic_types[name] = saved_types[name]
                if statement.type == ASTType.RETURN_STATEMENT:
                    value = self._emit_cps_resumed_expression(initializer, performed, callback.args[1])
                    self._emit_cps_sequence_return(value, initializer, cleanup, callback.args[0], outcome_type)
                else:
                    if statement.type == ASTType.PERFORM_EXPRESSION and self._type_ops_contains_complex(
                        self._node_semantic_type(performed)
                    ):
                        self._release_typeops_value(callback.args[1], self._node_semantic_type(performed))
                    elif statement.type == ASTType.PERFORM_EXPRESSION and self._cps_owned_value_type(
                        self._node_semantic_type(performed)
                    ):
                        self._release_managed(callback.args[1], self._node_semantic_type(performed))
                    if statement.type != ASTType.PERFORM_EXPRESSION:
                        value = self._emit_cps_resumed_expression(initializer, performed, callback.args[1])
                        destination_type = self._node_semantic_type(statement)
                        source_type = self._node_semantic_type(initializer)
                        if self._type_substitutions:
                            destination_type = self._substitute_type(destination_type, self._type_substitutions)
                            source_type = self._substitute_type(source_type, self._type_substitutions)
                        if source_type != destination_type and (
                            isinstance(source_type, UnionType) or isinstance(destination_type, UnionType)
                        ):
                            converted = self._prepare_destructuring_assignment_value(
                                value, source_type, destination_type
                            )
                            if self._type_ops_contains_complex(source_type):
                                self._release_typeops_value(value, source_type)
                            else:
                                self._release_managed(value, source_type)
                            value = converted
                        elif value.type != self._llvm_type(destination_type):
                            value = self._coerce_option_payload(value, destination_type, source_type=source_type)
                        slot = self._entry_alloca(value.type, statement.value.name)
                        self._builder.store(value, slot)
                        self._locals[statement.value.name] = slot
                        self._local_semantic_types[statement.value.name] = destination_type
                        self._track_managed_local(slot, destination_type)
                    self._emit_cps_sequence(
                        statements[index + 1 :],
                        function,
                        on_fallthrough,
                        cleanup=cleanup,
                        parent_frame=callback.args[0],
                        on_break=on_break,
                        on_continue=on_continue,
                    )
            finally:
                self._cps_leave_runtime_scope(saved_scope)
                self._builder = saved_builder
                self._locals = saved_locals
                self._local_semantic_types = saved_types
                self._option_locals = saved_options
                self._list_locals = saved_lists
                self._class_locals = saved_classes

            request = self._effect_step_request(
                performed,
                callback,
                *(value for _, value in captures),
                arguments=arguments,
                argument_types=parameter_types,
                capture_types=tuple(saved_types[name] for name, _ in captures),
            )
            for argument, (value, parameter_type, borrowed) in zip(performed.children, prepared, strict=True):
                if self._type_ops_contains_complex(parameter_type) and argument.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, parameter_type)
                elif not borrowed:
                    self._release_managed(value, parameter_type)
            if cleanup is not None:
                release_callback = self._emit_cps_frame_cleanup(
                    cleanup, frame_type, captures, len(arguments), saved_types
                )
                action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
                setter = self.module.globals.get("sigil_effect_frame_set_cleanup") or ir.Function(
                    self.module,
                    ir.FunctionType(ir.VoidType(), (pointer, action)),
                    name="sigil_effect_frame_set_cleanup",
                )
                self._builder.call(setter, (request, release_callback))
                if parent_frame is not None:
                    clearer = self.module.globals.get("sigil_effect_frame_clear_cleanup") or ir.Function(
                        self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_clear_cleanup"
                    )
                    self._builder.call(clearer, (parent_frame,))
            self._release_cps_managed_locals()
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))
            return
        if on_fallthrough is not None:
            on_fallthrough(parent_frame)
        elif function.function_type.return_type.elements[1] == ir.IntType(8):
            self._emit_cps_sequence_return(ir.Constant(ir.IntType(8), 0), None, cleanup, parent_frame, outcome_type)

    def _emit_cps_resumed_expression(self, expression, performed, value):
        previous_perform = getattr(self, "_active_effect_node", None)
        previous_value = getattr(self, "_active_effect_value", None)
        self._active_effect_node, self._active_effect_value = performed, value
        try:
            return self._emit_expression(expression)
        finally:
            self._active_effect_node, self._active_effect_value = previous_perform, previous_value

    def _release_cps_managed_locals(self):
        for slot in reversed(tuple(self._closure_locals.values())):
            self._release_closure_slot(slot)
        self._closure_locals.clear()
        for slot, semantic_type in reversed(self._map_locals):
            self._release_managed(self._builder.load(slot), semantic_type)
        self._map_locals.clear()
        for slot, semantic_type in reversed(self._set_locals):
            self._release_managed(self._builder.load(slot), semantic_type)
        self._set_locals.clear()
        for slot, semantic_type in reversed(self._class_locals):
            self._release_managed(self._builder.load(slot), semantic_type)
        self._class_locals.clear()
        for slot, semantic_type in reversed(self._list_locals):
            self._release_managed(self._builder.load(slot), semantic_type)
        self._list_locals.clear()
        for slot, semantic_type in reversed(self._option_locals):
            value = self._builder.load(slot)
            if self._type_ops_contains_complex(semantic_type):
                self._release_typeops_value(value, semantic_type)
            else:
                self._release_managed(value, semantic_type)
        self._option_locals.clear()

    def _emit_cps_frame_cleanup(self, statements, frame_type, captures, argument_count, semantic_types):
        pointer = ir.IntType(8).as_pointer()
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer,)),
            name=f".sigil.effect.finally.{len(self.module.globals)}",
        )
        callback.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
            zero = ir.Constant(ir.IntType(32), 0)
            for offset, (name, _) in enumerate(captures, start=2 + argument_count):
                self._locals[name] = self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), offset)))
                self._local_semantic_types[name] = semantic_types[name]
            self._emit_effect_cleanup(statements)
            self._builder.ret_void()
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
        return callback
