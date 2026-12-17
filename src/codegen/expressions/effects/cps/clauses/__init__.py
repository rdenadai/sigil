"""Clause operations that suspend to an enclosing handler."""

from src.analyzer.types import BOOL, INT32, RangeType
from src.parser.schema import ASTType

from .conditions import ClauseConditionCPSCodegenMixin
from .cleanup import ClauseTryCPSCodegenMixin
from .flow import ClauseFlowCPSCodegenMixin
from .matches import ClauseMatchCPSCodegenMixin
from .resumes import ClauseResumeCPSCodegenMixin


class ClauseCPSCodegenMixin(
    ClauseTryCPSCodegenMixin,
    ClauseMatchCPSCodegenMixin,
    ClauseConditionCPSCodegenMixin,
    ClauseFlowCPSCodegenMixin,
    ClauseResumeCPSCodegenMixin,
):
    def _cps_clause_scalar_assignment(self, statement):
        return (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and statement.children[0].type == ASTType.IDENTIFIER
            and statement.children[0].value in (self._local_semantic_types or {})
            and self._local_semantic_types[statement.children[0].value] == INT32
            and self._node_semantic_type(statement.children[1]) == INT32
            and self._handle_computation_is_pure(statement.children[1])
        )

    def _cps_clause_pure_assert(self, statement):
        return (
            statement.type == ASTType.ASSERT_STATEMENT
            and len(statement.children) == 1
            and self._node_semantic_type(statement.children[0]) == BOOL
            and self._handle_computation_is_pure(statement.children[0])
        )

    def _cps_clause_pure_step(self, statement):
        return (
            statement.type == ASTType.CALL_EXPRESSION
            and self._handle_computation_is_pure(statement)
            or self._effect_builtin_statement_is_pure(statement)
            or self._cps_clause_scalar_assignment(statement)
            or self._cps_clause_pure_assert(statement)
            or self._cps_clause_native_loop(statement)
        )

    def _cps_clause_native_loop(self, statement):
        """Report whether a loop neither resumes nor suspends, so it runs in place."""
        if statement.type == ASTType.FOR_STATEMENT:
            position = len(statement.value)
            iterable, body = statement.children[position], statement.children[position + 1 :]
            if iterable.type != ASTType.IDENTIFIER and not isinstance(self._node_semantic_type(iterable), RangeType):
                return False
        elif statement.type == ASTType.LOOP_STATEMENT:
            iterable, body = statement.value, statement.children
        else:
            return False
        return (iterable is None or self._handle_computation_is_pure(iterable)) and all(
            self._cps_clause_native_loop_step(child) for child in body
        )

    def _cps_clause_native_loop_step(self, statement):
        if statement.type == ASTType.CONDITIONAL_STATEMENT:
            return all(
                (arm.value is None or self._handle_computation_is_pure(arm.value))
                and all(self._cps_clause_native_loop_step(child) for child in arm.children)
                for arm in statement.children
            )
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            return self._cps_clause_pure_binding(statement) and self._cps_scalar_type(
                self._node_semantic_type(statement)
            )
        if statement.type == ASTType.ASSIGNMENT_EXPRESSION and statement.children[0].type == ASTType.IDENTIFIER:
            return self._node_semantic_type(statement.children[0]) == INT32 and self._handle_computation_is_pure(
                statement.children[1]
            )
        return statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT} or self._cps_clause_pure_step(
            statement
        )

    def _cps_clause_forwards_perform(self, clause):
        if len(clause.children) != 2:
            return False
        binding, returned = clause.children
        if (
            binding.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or not binding.children
            or returned.type != ASTType.RETURN_STATEMENT
            or not returned.children
        ):
            return False
        performed = binding.children[0]
        resumed = returned.children[0]
        if (
            performed.type != ASTType.PERFORM_EXPRESSION
            or performed.children
            or resumed.type != ASTType.RESUME_EXPRESSION
            or not resumed.children
            or resumed.children[0].type != ASTType.IDENTIFIER
            or resumed.children[0].value != binding.value.name
            or self._node_semantic_type(performed) != INT32
        ):
            return False
        return True
