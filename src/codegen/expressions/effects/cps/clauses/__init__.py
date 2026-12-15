"""Clause operations that suspend to an enclosing handler."""

from src.analyzer.types import BOOL, INT32
from src.parser.schema import ASTType

from .conditions import ClauseConditionCPSCodegenMixin
from .cleanup import ClauseTryCPSCodegenMixin
from .flow import ClauseFlowCPSCodegenMixin
from .matches import ClauseMatchCPSCodegenMixin


class ClauseCPSCodegenMixin(
    ClauseTryCPSCodegenMixin, ClauseMatchCPSCodegenMixin, ClauseConditionCPSCodegenMixin, ClauseFlowCPSCodegenMixin
):
    def _cps_clause_has_owned_condition(self, clause):
        return any(statement.type == ASTType.CONDITIONAL_STATEMENT for statement in clause.children) and any(
            self._cps_clause_pure_binding(statement) and self._cps_owned_value_type(self._node_semantic_type(statement))
            for statement in clause.children
        )

    def _cps_clause_scalar_assignment(self, statement):
        return (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and statement.children[0].type == ASTType.IDENTIFIER
            and statement.children[0].value in (self._local_semantic_types or {})
            and self._local_semantic_types[statement.children[0].value] == INT32
            and self._node_semantic_type(statement.children[1]) == INT32
            and self._handle_computation_is_pure(statement.children[1])
        )

    def _cps_clause_requires_stage(self, clause, signature, propagate_unmatched):
        return (
            propagate_unmatched
            or self._cps_clause_has_outer_perform(clause, signature.returns)
            or any(statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT} for statement in clause.children)
            or self._cps_clause_has_owned_condition(clause)
            or any(statement.type == ASTType.TRY_STATEMENT for statement in clause.children)
            or any(
                statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and statement.children
                and statement.children[0].type == ASTType.RESUME_EXPRESSION
                and self._cps_owned_value_type(self._node_semantic_type(statement))
                for statement in clause.children
            )
        ) and self._cps_clause_flow_supported(clause, signature)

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
            or self._effect_list_append_is_pure(statement)
            or self._cps_clause_scalar_assignment(statement)
            or self._cps_clause_pure_assert(statement)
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
