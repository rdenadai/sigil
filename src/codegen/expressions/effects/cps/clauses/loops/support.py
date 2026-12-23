"""Check which handler clause loops and body statements can be lowered."""

from typing import TYPE_CHECKING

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
    MapType,
    OptionType,
    ProtocolType,
    RangeType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from llvmlite import ir  # type: ignore[import-untyped]


class ClauseLoopSupportCPSCodegenMixin:
    if TYPE_CHECKING:
        # The generator supplies these fields to both loop emitters and their helpers.
        _builder: ir.IRBuilder
        _locals: dict[str, ir.Value]
        _local_semantic_types: dict[str, SemanticType]

    def _cps_clause_simple_destructuring(self, statement):
        if (
            statement.type not in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
            or len(statement.children) != 2
        ):
            return False
        source, pattern = statement.children
        kind = self._node_semantic_type(source)
        base = kind.base if isinstance(kind, GenericType) else kind

        def supported_value(member):
            return (
                isinstance(member, TupleType)
                and not member.variadic
                and all(supported_value(element) for element in member.elements)
                or self._cps_scalar_type(member)
                or member in {COMPLEX, STRING}
                or isinstance(
                    member,
                    (
                        ArrayType,
                        ClassType,
                        FunctionType,
                        GenericType,
                        IteratorType,
                        OptionType,
                        ProtocolType,
                        RecordType,
                        ResultType,
                        UnionType,
                    ),
                )
                and self._cps_supported_operation_result(member)
                or isinstance(member, MapType)
                or isinstance(member, CollectionType)
                and member.name.startswith(("list[", "set["))
            )

        def supported(node, member):
            if node.type == ASTType.WILDCARD_PATTERN:
                return supported_value(member)
            base_member = member.base if isinstance(member, GenericType) else member
            if node.type == ASTType.STRUCT_PATTERN and isinstance(base_member, (ClassType, RecordType)):
                return self._cps_supported_operation_result(member)
            if node.type == ASTType.TUPLE_PATTERN and isinstance(member, TupleType) and not member.variadic:
                rest = bool(node.children and node.children[-1].type == ASTType.REST_PATTERN)
                prefix = node.children[:-1] if rest else node.children
                return (
                    len(member.elements) >= len(prefix)
                    and (rest or len(member.elements) == len(prefix))
                    and all(
                        supported(child, element)
                        for child, element in zip(prefix, member.elements[: len(prefix)], strict=True)
                    )
                    and (not rest or all(supported_value(element) for element in member.elements[len(prefix) :]))
                )
            return node.type == ASTType.IDENTIFIER_PATTERN and supported_value(member)

        shape = (
            isinstance(kind, TupleType)
            and pattern.type == ASTType.TUPLE_PATTERN
            and (
                supported(pattern, kind)
                or kind.variadic
                and len(pattern.children) == 2
                and pattern.children[0].type == ASTType.IDENTIFIER_PATTERN
                and pattern.children[1].type == ASTType.REST_PATTERN
                and supported_value(kind.elements[0])
            )
            or isinstance(base, (ClassType, RecordType))
            and pattern.type == ASTType.STRUCT_PATTERN
            and self._cps_supported_operation_result(kind)
        )
        return shape and (
            self._handle_computation_is_pure(source)
            or source.type == ASTType.PERFORM_EXPRESSION
            and self._cps_supported_operation_result(kind)
            and all(self._handle_computation_is_pure(argument) for argument in source.children)
        )

    def _cps_clause_loop_control_supported(self, statement, bound):
        arms = self._cps_conditional_arms(statement)
        return (
            arms is not None
            and self._node_semantic_type(arms[0].value) == BOOL
            and self._handle_computation_is_pure(arms[0].value)
            and all(
                child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                or self._cps_clause_native_match(child)
                or child.type == ASTType.RETURN_STATEMENT
                and bool(child.children)
                and self._cps_supported_operation_result(self._node_semantic_type(child.children[0]))
                and self._handle_computation_is_pure(child.children[0])
                or child.type == ASTType.CALL_EXPRESSION
                and self._node_semantic_type(child) == NONE
                and self._handle_computation_is_pure(child)
                or self._cps_clause_simple_destructuring(child)
                or self._cps_clause_pure_binding(child)
                or self._cps_clause_perform_binding_supported(child)
                or self._cps_clause_loop_assignment(child, bound)
                for arm in arms
                for child in arm.children
            )
        )

    def _cps_clause_iterative_statement_supported(
        self, statement, shared_names, *, allow_control=False, allow_nested_resume=False
    ):
        """Report whether a loop body statement can run inside the iterative path.

        Immediate steps run in the loop helper. Supported suspensions are
        staged with the locals and ownership needed by their continuation.
        """
        if statement.type == ASTType.RESUME_EXPRESSION or self._cps_clause_native_match(statement):
            return True
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.children
            and str(statement.value.name) not in self._locals
            and statement.children[0].type == ASTType.RESUME_EXPRESSION
            and (
                self._cps_scalar_type(self._node_semantic_type(statement))
                # The branch steps release what they bind; the other in-place path keeps only scalars.
                or allow_nested_resume
                and self._cps_supported_operation_result(self._node_semantic_type(statement))
            )
        ):
            return self._handle_computation_is_pure(statement.children[0].children[0])
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.children
            and str(statement.value.name) not in self._locals
            and self._cps_scalar_type(self._node_semantic_type(statement))
            and self._cps_effectful_call(statement.children[0]) is not None
            and all(self._handle_computation_is_pure(child) for child in statement.children[0].children)
        ):
            return True
        if allow_nested_resume and (
            self._cps_clause_perform_binding_supported(statement)
            or self._cps_clause_perform_statement_supported(statement)
        ):
            return True
        if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
            return (
                statement.children[0].type == ASTType.IDENTIFIER
                and self._cps_supported_operation_result(
                    self._local_semantic_types.get(str(statement.children[0].value))
                )
                and (allow_nested_resume or str(statement.children[0].value) not in shared_names)
                and self._handle_computation_is_pure(statement.children[1])
            )
        if statement.type == ASTType.CALL_EXPRESSION:
            return self._node_semantic_type(statement) == NONE and self._handle_computation_is_pure(statement)
        if allow_control and statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
            return True
        if allow_nested_resume and self._cps_clause_returned_resume(statement):
            return self._handle_computation_is_pure(statement.children[0].children[0])
        if allow_nested_resume and self._cps_clause_pure_binding(statement):
            return str(statement.value.name) not in self._locals
        if allow_control and statement.type == ASTType.CONDITIONAL_STATEMENT:
            arms = self._cps_conditional_arms(statement)
            return (
                arms is not None
                and self._handle_computation_is_pure(arms[0].value)
                and all(
                    (allow_nested_resume or child.type != ASTType.RESUME_EXPRESSION)
                    and self._cps_clause_iterative_statement_supported(
                        child, shared_names, allow_control=True, allow_nested_resume=allow_nested_resume
                    )
                    for arm in arms
                    for child in arm.children
                )
            )
        return False

    def _cps_clause_condition_loop_supported(self, statement, clause, bound):
        if any(self._cps_clause_sequential_finally(child) for child in statement.children):
            body = [
                nested
                for child in statement.children
                for nested in (child.value if self._cps_clause_sequential_finally(child) else (child,))
            ]
            return self._cps_clause_condition_loop_supported(
                ASTNode(statement.type, statement.value, body, statement.token, dict(statement.metadata)), clause, bound
            )
        if (
            statement.type != ASTType.LOOP_STATEMENT
            or statement.value is not None
            and (
                not isinstance(statement.value, ASTNode)
                or self._node_semantic_type(statement.value) != BOOL
                or not (
                    self._handle_computation_is_pure(statement.value)
                    or statement.value.type == ASTType.PERFORM_EXPRESSION
                    and all(self._handle_computation_is_pure(argument) for argument in statement.value.children)
                    or self._cps_effectful_call(statement.value) is not None
                    or self._cps_normalized_operands(statement.value) is not None
                )
            )
        ):
            return False
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_type = effect.operations[clause.value[1]][1]
        if not any(
            child.type == ASTType.RESUME_EXPRESSION
            or child.type == ASTType.MATCH_STATEMENT
            and not self._cps_clause_arm_block_match(child)
            and not self._cps_clause_native_match(child)
            for child in statement.children
        ) and any(self._cps_clause_staged_performs(child) for child in statement.children):
            if self._cps_clause_staged_steps_supported(statement.children, bound):
                return True
            # A branch that resumes after its perform takes the nested resume path below.
            if not any(self._cps_clause_nested_resume(child) for child in statement.children):
                return False
        if any(
            child.type == ASTType.MATCH_STATEMENT
            and any(self._cps_clause_guard_performs(arm) for arm in child.children)
            for child in statement.children
        ):
            return all(
                child.type == ASTType.MATCH_STATEMENT
                and self._cps_supported_operation_result(self._node_semantic_type(child.value))
                and self._handle_computation_is_pure(child.value)
                and all(
                    self._handle_computation_is_pure(arm.children[0])
                    and (
                        len(arm.children) == 2
                        or self._handle_computation_is_pure(arm.children[1])
                        or self._cps_clause_guard_performs(arm)
                    )
                    and (
                        self._cps_clause_perform_statement_supported(arm.children[-1])
                        or self._cps_supported_operation_result(self._node_semantic_type(arm.children[-1]))
                        and self._handle_computation_is_pure(arm.children[-1])
                        or arm.children[-1].type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
                        and self._cps_supported_operation_result(self._node_semantic_type(arm.children[-1]))
                    )
                    for arm in child.children
                )
                or self._cps_clause_loop_assignment(child, bound)
                or child.type == ASTType.CALL_EXPRESSION
                and self._handle_computation_is_pure(child)
                or self._cps_clause_pure_binding(child)
                or self._cps_clause_perform_binding_supported(child)
                or self._cps_clause_perform_statement_supported(child)
                or self._cps_clause_simple_destructuring(child)
                or child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                or child.type == ASTType.CONDITIONAL_STATEMENT
                and self._cps_clause_loop_control_supported(child, bound)
                for child in statement.children
            )
        if any(self._cps_clause_nested_resume(child) for child in statement.children):
            if all(
                self._cps_clause_nested_loop_step_supported(child, operation_type, bound)
                for child in statement.children
            ):
                return True
        first_resume = next(
            (
                index
                for index, child in enumerate(statement.children)
                if self._cps_clause_loop_resume(child) is not None
            ),
            None,
        )
        return first_resume is not None and all(
            child.type == ASTType.CALL_EXPRESSION
            and self._cps_supported_operation_result(self._node_semantic_type(child))
            and self._handle_computation_is_pure(child)
            or self._cps_clause_native_match(child)
            or (resumed := self._cps_clause_loop_resume(child)) is not None
            and self._cps_clause_value_supported(resumed.children[0], operation_type)
            or self._cps_clause_loop_assignment(child, bound)
            or self._cps_clause_perform_binding_supported(child)
            or child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
            and index > first_resume
            or child.type == ASTType.CONDITIONAL_STATEMENT
            and index > first_resume
            and self._cps_clause_loop_control_supported(child, bound)
            for index, child in enumerate(statement.children)
        )

    def _cps_clause_arm_block_match(self, statement):
        """Report a match whose arms each run a block, as a match value that performs becomes in a clause."""
        return statement.type == ASTType.MATCH_STATEMENT and all(
            arm.children[-1].metadata.get("cps_clause_arm") for arm in statement.children
        )

    def _cps_clause_staged_performs(self, statement):
        """Report a loop body statement that binds a perform, directly or in a branch."""
        if self._cps_clause_arm_block_match(statement):
            return True
        if statement.type != ASTType.CONDITIONAL_STATEMENT:
            return self._cps_clause_perform_binding_supported(statement)
        arms = self._cps_conditional_arms(statement)
        return arms is not None and any(
            self._cps_clause_staged_performs(child) or self._cps_clause_perform_statement_supported(child)
            for arm in arms
            for child in arm.children
        )

    def _cps_clause_staged_steps_supported(self, statements, bound):
        """Report whether a staged loop body, or a branch in it, runs only steps the clause stage suspends in."""
        bound = set(bound)
        for child in statements:
            if self._cps_clause_native_match(child):
                continue
            if child.type == ASTType.CONDITIONAL_STATEMENT:
                arms = self._cps_conditional_arms(child)
                if (
                    arms is None
                    or self._node_semantic_type(arms[0].value) != BOOL
                    or not self._handle_computation_is_pure(arms[0].value)
                    or not all(self._cps_clause_staged_steps_supported(arm.children, bound) for arm in arms)
                ):
                    return False
                continue
            if self._cps_clause_arm_block_match(child):
                if not self._cps_clause_staged_match_supported(child, bound):
                    return False
                continue
            if not (
                self._cps_clause_perform_binding_supported(child)
                or self._cps_clause_perform_statement_supported(child)
                or self._cps_clause_pure_binding(child)
                or self._cps_clause_simple_destructuring(child)
                or self._cps_clause_loop_assignment(child, bound)
                or child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                or child.type == ASTType.CALL_EXPRESSION
                and self._handle_computation_is_pure(child)
            ):
                return False
            if child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                bound.add(child.value.name)
        return True

    def _cps_clause_staged_match_supported(self, statement, bound):
        return (
            self._cps_supported_operation_result(self._node_semantic_type(statement.value))
            and self._handle_computation_is_pure(statement.value)
            and all(
                self._handle_computation_is_pure(arm.children[0])
                and (
                    len(arm.children) == 2
                    or self._node_semantic_type(arm.children[1]) == BOOL
                    and self._handle_computation_is_pure(arm.children[1])
                )
                and self._cps_clause_staged_steps_supported(
                    arm.children[-1].children[0].children, bound | set(self._pattern_binding_names(arm.children[0]))
                )
                for arm in statement.children
            )
        )

    def _cps_clause_returned_resume(self, statement):
        return (
            statement.type == ASTType.RETURN_STATEMENT
            and bool(statement.children)
            and statement.children[0].type == ASTType.RESUME_EXPRESSION
        )

    def _cps_clause_nested_loop_step_supported(self, child, operation_type, bound):
        if (resumed := self._cps_clause_loop_resume(child)) is not None:
            return self._cps_clause_value_supported(resumed.children[0], operation_type)
        if self._cps_clause_returned_resume(child):
            return self._cps_clause_value_supported(child.children[0].children[0], operation_type)
        if child.type == ASTType.CONDITIONAL_STATEMENT and not self._cps_clause_native_match(child):
            arms = self._cps_conditional_arms(child)
            return (
                arms is not None
                and self._node_semantic_type(arms[0].value) == BOOL
                and self._handle_computation_is_pure(arms[0].value)
                and all(
                    self._cps_clause_nested_loop_step_supported(nested, operation_type, bound)
                    for arm in arms
                    for nested in arm.children
                )
            )
        return (
            child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
            or self._cps_clause_native_match(child)
            or self._cps_clause_pure_binding(child)
            or self._cps_clause_perform_binding_supported(child)
            or self._cps_clause_perform_statement_supported(child)
            or self._cps_clause_loop_assignment(child, bound)
            or child.type == ASTType.CALL_EXPRESSION
            and self._node_semantic_type(child) == NONE
            and self._handle_computation_is_pure(child)
        )

    def _cps_clause_loop_assignment(self, statement, bound):
        """Report a pure assignment to a clause local that a loop body may run in place."""
        return (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and statement.children[0].type == ASTType.IDENTIFIER
            and statement.children[0].value in bound
            and self._cps_supported_operation_result(self._node_semantic_type(statement.children[0]))
            and self._handle_computation_is_pure(statement.children[1])
        )

    def _cps_clause_loop_resume(self, statement):
        """Return the resume a loop body statement runs: a bare resume or the initializer of a scalar binding."""
        if statement.type == ASTType.RESUME_EXPRESSION:
            return statement
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.children
            and statement.children[0].type == ASTType.RESUME_EXPRESSION
            and self._cps_supported_operation_result(self._node_semantic_type(statement))
        ):
            return statement.children[0]
        return None

    def _cps_clause_nested_resume(self, statement):
        if statement.type != ASTType.CONDITIONAL_STATEMENT:
            return False
        arms = self._cps_conditional_arms(statement)
        return arms is not None and any(
            self._cps_clause_loop_resume(child) is not None
            or self._cps_clause_returned_resume(child)
            or self._cps_clause_nested_resume(child)
            for arm in arms
            for child in arm.children
        )

    def _cps_clause_immediate_condition(self, expression):
        if expression.type != ASTType.CALL_EXPRESSION or self._cps_effectful_call(expression) is None:
            return False
        if expression.metadata.get("resolved_symbol") is not self._analysis["symbols"].get(str(expression.value)):
            return False
        source = self._effect_source(expression)
        return (
            source is not None
            and id(source) not in self._decorator_chains
            and not self._function_has_perform(source)
            and not self._function_has_indirect_effect(source)
        )

    def _cps_clause_loop_flow_supported(self, statement, clause, bound):
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_type = effect.operations[clause.value[1]][1]
        body = statement.children[len(statement.value) + 1 :]
        if any(self._cps_clause_sequential_finally(child) for child in body):
            flattened = [
                nested
                for child in body
                for nested in (child.value if self._cps_clause_sequential_finally(child) else (child,))
            ]
            loop = ASTNode(
                statement.type,
                statement.value,
                [*statement.children[: len(statement.value) + 1], *flattened],
                statement.token,
                dict(statement.metadata),
            )
            return self._cps_clause_loop_flow_supported(loop, clause, bound)
        if not any(
            child.type == ASTType.RESUME_EXPRESSION
            or child.type == ASTType.MATCH_STATEMENT
            and not self._cps_clause_arm_block_match(child)
            and not self._cps_clause_native_match(child)
            for child in body
        ) and any(self._cps_clause_staged_performs(child) for child in body):
            loop = ASTNode(ASTType.LOOP_STATEMENT, children=body)
            if self._cps_clause_pure_loop(
                statement, operation_type, bound, allow_match=True
            ) and self._cps_clause_condition_loop_supported(loop, clause, bound):
                return True
        if any(
            child.type == ASTType.MATCH_STATEMENT
            and any(self._cps_clause_guard_performs(arm) for arm in child.children)
            for child in body
        ):
            loop = ASTNode(ASTType.LOOP_STATEMENT, children=body)
            return self._cps_clause_pure_loop(
                statement, operation_type, bound, allow_match=True
            ) and self._cps_clause_condition_loop_supported(
                loop, clause, bound | {item.value for item in statement.value}
            )
        if (
            self._cps_clause_pure_loop(statement, operation_type, bound)
            and any(self._cps_clause_nested_resume(child) for child in body)
            and all(self._cps_clause_nested_loop_step_supported(child, operation_type, bound) for child in body)
        ):
            return True
        first_resume = next((i for i, child in enumerate(body) if self._cps_clause_loop_resume(child)), None)
        return (
            self._cps_clause_pure_loop(statement, operation_type, bound)
            and first_resume is not None
            and all(
                child.type in {ASTType.CALL_EXPRESSION, ASTType.RESUME_EXPRESSION, ASTType.ASSIGNMENT_EXPRESSION}
                or self._cps_clause_native_match(child)
                or self._cps_clause_loop_resume(child) is not None
                or self._cps_clause_perform_binding_supported(child)
                or self._cps_clause_pure_binding(child)
                or child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                and index > first_resume
                or child.type == ASTType.CONDITIONAL_STATEMENT
                and self._cps_clause_loop_control_supported(child, bound)
                for index, child in enumerate(body)
            )
            and all(child.children[0].value in bound for child in body if child.type == ASTType.ASSIGNMENT_EXPRESSION)
        )

    def _cps_clause_pure_loop(self, statement, operation_type=None, bound=frozenset(), *, allow_match=False):
        if statement.type != ASTType.FOR_STATEMENT or len(statement.value) not in {1, 2}:
            return False
        iterable = statement.children[len(statement.value)]
        iterable_type = self._node_semantic_type(iterable)
        if len(statement.value) == 2 and isinstance(iterable_type, RangeType):
            return False
        local_types = getattr(self, "_local_semantic_types", None)
        return (
            (
                isinstance(iterable_type, RangeType)
                and iterable_type.element in {BYTE, INT8, INT32, INT64}
                or (
                    iterable_type == STRING
                    or isinstance(iterable_type, CollectionType)
                    and iterable_type.name.startswith(("list[", "set["))
                    and iterable_type.element in {BOOL, INT32, INT64, STRING}
                    or isinstance(iterable_type, ArrayType)
                    and iterable_type.element in {BOOL, INT32}
                    or isinstance(iterable_type, IteratorType)
                    and iterable_type.element == INT32
                )
                and iterable.type == ASTType.IDENTIFIER
                and (local_types is None or iterable.value in local_types or iterable.value in bound)
            )
            and self._handle_computation_is_pure(iterable)
            and all(
                body.type == ASTType.ASSIGNMENT_EXPRESSION
                and body.children[0].type == ASTType.IDENTIFIER
                and self._cps_supported_operation_result(self._node_semantic_type(body.children[0]))
                and self._handle_computation_is_pure(body.children[1])
                or body.type == ASTType.CALL_EXPRESSION
                and self._cps_supported_operation_result(self._node_semantic_type(body))
                and self._handle_computation_is_pure(body)
                or operation_type is not None
                and (resumed := self._cps_clause_loop_resume(body)) is not None
                and self._cps_clause_value_supported(resumed.children[0], operation_type)
                or self._cps_clause_perform_binding_supported(body)
                or body.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                or body.type == ASTType.CONDITIONAL_STATEMENT
                or (allow_match or self._cps_clause_native_match(body))
                and body.type == ASTType.MATCH_STATEMENT
                or allow_match
                and self._cps_clause_perform_statement_supported(body)
                or self._cps_clause_pure_binding(body)
                or allow_match
                and self._cps_clause_simple_destructuring(body)
                for body in statement.children[len(statement.value) + 1 :]
            )
        )
