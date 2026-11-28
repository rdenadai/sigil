"""Continuation stages for dependent performed operations."""

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    INT32,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    IteratorType,
    OptionType,
    PrimitiveType,
    RangeType,
    ResultType,
    can_assign,
)
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .calls import CallCPSCodegenMixin
from .loops import LoopCPSCodegenMixin
from .matches import MatchCPSCodegenMixin
from .results import ResultCPSCodegenMixin


class SequenceCPSCodegenMixin(CallCPSCodegenMixin, LoopCPSCodegenMixin, MatchCPSCodegenMixin, ResultCPSCodegenMixin):
    def _cps_cleanup_capture_types(self, statements, outer_types):
        available = outer_types.copy()
        for statement in statements:
            if statement.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} or not (
                statement.children and self._handle_computation_is_pure(statement.children[0])
            ):
                break
            available[statement.value.name] = self._node_semantic_type(statement)
        return available

    def _cps_sequence_pure_expression(self, expression, types):
        if self._cps_cleanup_expression_is_synchronous(expression):
            return True
        if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
            member = expression.children[0]
            receiver = types.get(str(expression.value))
            return (
                isinstance(receiver, CollectionType)
                and receiver.name.startswith("list[")
                and member.type == ASTType.CALL_EXPRESSION
                and member.value in {"get", "len", "contains"}
                and all(self._cps_sequence_pure_expression(argument, types) for argument in member.children)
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
                self._builder.store(function.args[argument_offset + index], slot)
                self._locals[parameter.name] = slot
                self._local_semantic_types[parameter.name] = semantic_type
                self._retain_managed(function.args[argument_offset + index], semantic_type)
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
                    or iterable.type != ASTType.RANGE_EXPRESSION
                    or not isinstance(self._node_semantic_type(iterable), RangeType)
                    or any(
                        self._node_semantic_type(bound) != INT32 or not self._handle_computation_is_pure(bound)
                        for bound in iterable.children
                    )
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
                    or target.type == ASTType.CLASS_MEMBER_ACCESS
                    and not self._cps_supported_operation_result(self._node_semantic_type(target))
                    or not self._handle_computation_is_pure(statement.children[1])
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
                return self._cps_match_statement_supported(
                    statement, statements[index + 1 :], names, result_type, allow_fallthrough, allow_break, types
                )
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} and statement.children:
                initializer = statement.children[0]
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
            if not self._cps_supported_operation_result(semantic_type) or not statement.children:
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
                not self._cps_cleanup_expression_is_synchronous(initializer)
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

    def _emit_cps_conditional_tail(
        self, statements, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
    ):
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
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options, saved_lists = self._option_locals, self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(tail.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals, self._list_locals = [], []
        pending = getattr(self, "_cps_unattached_cleanups", {})
        inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()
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
            )
        finally:
            if inherited:
                pending.pop(id(tail.args[0]), None)
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals, self._list_locals = saved_options, saved_lists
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
    ):
        outcome_type = function.function_type.return_type
        pointer = ir.IntType(8).as_pointer()
        for index, statement in enumerate(statements):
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
                        self._emit_cps_sequence(
                            statements[index + 1 :],
                            function,
                            on_fallthrough,
                            cleanup=cleanup,
                            parent_frame=None if cleanup is not None else frame,
                            on_break=on_break,
                            on_continue=on_continue,
                        )

                    def break_try(frame):
                        finish_try(frame)
                        on_break(None if cleanup is not None else frame)

                    def continue_try(frame):
                        finish_try(frame)
                        (on_continue or on_fallthrough)(None if cleanup is not None else frame)

                    self._emit_cps_sequence(
                        statement.value,
                        function,
                        after_try,
                        cleanup=[*statement.children[0].children, *(cleanup or ())],
                        parent_frame=parent_frame,
                        on_break=break_try if on_break is not None else None,
                        on_continue=continue_try if on_fallthrough is not None else None,
                    )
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
                self._emit_assignment(statement)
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
                frame_type = ir.LiteralStructType(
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
                    if statement.type == ASTType.PERFORM_EXPRESSION and self._cps_owned_value_type(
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
                        if value.type != self._llvm_type(destination_type):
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
            for value, parameter_type, borrowed in prepared:
                if not borrowed:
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
            self._release_managed(self._builder.load(slot), semantic_type)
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
