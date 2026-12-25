"""Eligibility checks for statements in CPS sequences."""

from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    INT8,
    INT32,
    INT64,
    NONE,
    ArrayType,
    CollectionType,
    FunctionType,
    GenericType,
    JunctionType,
    OptionType,
    PrimitiveType,
    RangeType,
    RecordType,
    TupleType,
    can_assign,
)
from src.parser.schema import ASTType

from .cleanup import _module_variable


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
            and len(member.children) < 2  # A fallback gives a value that the caller owns.
            and all(self._cps_sequence_pure_expression(argument, types) for argument in member.children)
        )
    held = expression.metadata.get("junction_receiver_expression")
    if held is not None and not self._cps_sequence_pure_expression(held, types):
        return False
    if expression.type == ASTType.CALL_EXPRESSION:
        symbol = expression.metadata.get("resolved_symbol")
        signature = expression.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        return (
            isinstance(signature, FunctionType)
            and not signature.effects - {"Blocking"}
            and not any(effects - {"Blocking"} for effects in signature.default_effects)
            and all(self._cps_sequence_pure_expression(argument, types) for argument in expression.children)
        )
    return expression.type in {
        ASTType.BINARY_EXPRESSION,
        ASTType.LOGICAL_EXPRESSION,
        ASTType.CAST_EXPRESSION,
        ASTType.UNARY_EXPRESSION,
    } and all(self._cps_sequence_pure_expression(child, types) for child in expression.children)


def _cps_sequence_supported(
    self, statements, names, *, result_type=INT32, allow_fallthrough=False, allow_break=False, types=None
):
    types = {} if types is None else types
    for index, statement in enumerate(statements):
        self._cps_checked_statement = statement
        if statement.type == ASTType.ELLIPSIS_LITERAL:
            continue
        if statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
            return allow_break
        aborted = self._cps_aborted_value(statement)
        if aborted is not None:
            return self._handle_computation_is_pure(aborted)
        if statement.type == ASTType.RETURN_STATEMENT:
            if result_type == NONE:
                returned = statement.children[0] if statement.children else None
                return (
                    returned is None
                    or returned.type == ASTType.NONE_LITERAL
                    or returned.type == ASTType.PERFORM_EXPRESSION
                    and all(self._handle_computation_is_pure(argument) for argument in returned.children)
                )
            expression = statement.children[0] if statement.children else None
            if expression is not None and self._cps_safe_perform(expression) is not None:
                return self._node_semantic_type(expression) == result_type
            if expression is not None and expression.type == ASTType.COALESCE_EXPRESSION:
                left, fallback = expression.children
                option_type = self._node_semantic_type(left)
                if (
                    isinstance(option_type, OptionType)
                    and option_type.inner == result_type
                    and self._cps_supported_operation_result(result_type)
                    and not (left.type == ASTType.SAFE_MEMBER_EXPRESSION and self._cps_holds_member(fallback))
                    and (
                        self._handle_computation_is_pure(left)
                        and self._cps_coalesce_fallback_supported(fallback)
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
                    and self._cps_converts_in_place(result_type, expression_type)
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
            if statement.children[0].type == ASTType.CATCH_CLAUSE:
                return self._cps_catch_supported(
                    statement,
                    statements[index + 1 :],
                    names,
                    result_type=result_type,
                    allow_fallthrough=allow_fallthrough,
                    allow_break=allow_break,
                    types=types,
                )
            return (
                len(statement.children) == 1
                and statement.children[0].type == ASTType.FINALLY_CLAUSE
                and self._cps_cleanup_statements_supported(statement.children[0].children, types.copy())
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
                        names,
                        result_type=result_type,
                        allow_fallthrough=allow_fallthrough,
                        allow_break=allow_break,
                        types=types,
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
                    child.type in {ASTType.RETURN_STATEMENT, ASTType.TRY_STATEMENT} for child in self._nodes(statement)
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
            if not statement.metadata.get("loop_can_break", True):
                return True  # Nothing after an endless loop runs, so the block needs no `return`.
            continue
        if statement.type in {ASTType.FUNCTION_DECLARATION, ASTType.DECORATOR}:
            declaration = statement
            while declaration.type == ASTType.DECORATOR:
                declaration = declaration.children[0]
            names.add(declaration.value.name)
            types[declaration.value.name] = self._node_semantic_type(declaration)
            continue
        if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
            target = statement.children[0]
            holder = target.metadata.get("junction_receiver_expression")
            module_variable = target.metadata.get("module_member") or "codegen_name" in target.metadata
            if (
                target.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                or not module_variable
                and (target.value not in names if holder is None else not self._handle_computation_is_pure(holder))
                or target.type == ASTType.IDENTIFIER
                and not module_variable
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
                or not self._cps_condition_type(self._node_semantic_type(statement.children[0]))
                or not self._handle_computation_is_pure(statement.children[0])
            ):
                return False
            continue
        if self._member_access_returns_call(statement) or self._effect_builtin_statement_is_pure(statement, types):
            if (
                not self._handle_computation_is_pure(statement)
                and not self._cps_sequence_pure_expression(statement, types)
                and not self._effect_builtin_statement_is_pure(statement, types)
                and self._cps_effectful_call(statement) is None
            ):
                return False
            continue
        if statement.type == ASTType.TRY_EXPRESSION and self._handle_computation_is_pure(statement):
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
                binding.value not in names and not _module_variable(binding)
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
                and self._cps_match_suspends(initializer, self._node_semantic_type(statement))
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
                    and self._cps_supported_operation_result(kind)
                    and self._handle_computation_is_pure(left)
                    and self._cps_coalesce_fallback_supported(fallback)
                ):
                    names.add(statement.value.name)
                    types[statement.value.name] = kind
                    continue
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
            and (
                self._cps_effectful_call(initializer) is None
                or not self._cps_converts_in_place(semantic_type, self._cps_value_type(initializer))
            )
            and not (initializer.type == ASTType.RECORD_LITERAL and initializer.metadata.get("cps_pure_record"))
        ):
            return False
        names.add(statement.value.name)
        types[statement.value.name] = semantic_type
    return allow_fallthrough
