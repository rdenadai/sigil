"""Stage effectful values within individual statements."""

from dataclasses import replace

from src.analyzer.types import NONE
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from ..callees import CalleeCPSCodegenMixin
from ..conversions import ConversionCPSCodegenMixin
from ..members import MemberCPSCodegenMixin
from ..operands import OperandCPSCodegenMixin
from .choices import ChoiceCPSCodegenMixin
from .defaults import DefaultCPSCodegenMixin
from .last_operand import LastOperandCPSCodegenMixin
from .printing import PrintCPSCodegenMixin


class StatementValueCPSCodegenMixin(
    DefaultCPSCodegenMixin,
    PrintCPSCodegenMixin,
    ChoiceCPSCodegenMixin,
    LastOperandCPSCodegenMixin,
    OperandCPSCodegenMixin,
    MemberCPSCodegenMixin,
    ConversionCPSCodegenMixin,
    CalleeCPSCodegenMixin,
):
    def _cps_normalize_statement(self, statement, position):
        """Split a statement where it suspends, or return None when nothing in it needs a stage of its own."""
        for stage in (self._cps_stage_conversion, self._cps_stage_callee, self._cps_stage_members):
            stages = stage(statement, position)
            if stages is not None:
                return stages
        staged = self._cps_stage_statement(statement, position)
        last = staged[-1] if staged else statement
        if (
            last is not statement
            and last.type in {ASTType.RETURN_STATEMENT, ASTType.ASSIGNMENT_EXPRESSION}
            and last.children
            and self._cps_effectful_call(last.children[-1]) is not None
        ):
            # Staging the arguments left a call that suspends too.
            staged[-1:] = self._cps_stage_statement(last, f"{position}.last") or [last]
        return staged and [
            converted
            for index, stage in enumerate(staged)
            for converted in self._cps_stage_conversion(stage, f"{position}.{index}") or [stage]
        ]

    def _cps_stage_statement(self, statement, position):
        aborted = self._cps_aborted_value(statement)
        if aborted is not None:
            if self._handle_computation_is_pure(aborted):
                return None
            name = f".sigil.effect.abort.{position}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=aborted.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [aborted], aborted.token)
            for item in (identifier, binding):
                self._cps_surface_type(item, self._node_semantic_type(aborted))
            staged = self._cps_normalize_statement(binding, position)
            return [
                *(staged or [binding]),
                ASTNode(ASTType.ABORT_EXPRESSION, None, [identifier], statement.token),
            ]
        if (
            statement.type == ASTType.RETURN_STATEMENT
            and statement.children
            and statement.children[0].type not in {ASTType.NONE_LITERAL, ASTType.PERFORM_EXPRESSION}
            and self._node_semantic_type(statement.children[0]) == NONE
        ):
            called = statement.children[0]
            if called.type == ASTType.MATCH_EXPRESSION:
                called = replace(called, type=ASTType.MATCH_STATEMENT)
            staged = self._cps_normalize_block([called], f"{position}.none")[0]
            return [*staged, ASTNode(ASTType.RETURN_STATEMENT, token=statement.token)]
        destructures = statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
        if (destructures or statement.type == ASTType.ASSIGNMENT_EXPRESSION) and len(statement.children) == 2:
            index = 0 if destructures else 1
            performed = statement.children[index]
            kind = self._node_semantic_type(performed)
            if (
                performed.type == ASTType.PERFORM_EXPRESSION or self._cps_effectful_call(performed) is not None
            ) and self._cps_supported_operation_result(kind):
                name = f".sigil.effect.{'destructure' if destructures else 'assignment'}.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (identifier, binding):
                    self._cps_surface_type(item, kind)
                operands = list(statement.children)
                operands[index] = identifier
                stored = self._cps_rebuild(statement, children=operands)
                # The arguments of the operation may perform too.
                staged = self._cps_normalize_statement(binding, position)
                return [*(staged or [binding]), stored]
        printed = self._cps_stage_print(statement, position)
        if printed is not None:
            return printed
        match_subject = self._cps_normalize_match_subject(statement, position)
        if match_subject is not None:
            return match_subject
        if (
            statement.type == ASTType.RETURN_STATEMENT
            and statement.children
            and statement.children[0].type == ASTType.PIPE_EXPRESSION
        ):
            expanded = self._cps_expand_pipe(statement.children[0])
            returned = ASTNode(ASTType.RETURN_STATEMENT, statement.value, [expanded], statement.token)
            return self._cps_normalize_statement(returned, position) or [returned]
        if (
            statement.type
            not in {
                ASTType.RETURN_STATEMENT,
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.DESTRUCTURING_DECLARATION,
                ASTType.DESTRUCTURING_ASSIGNMENT,
                ASTType.PERFORM_EXPRESSION,
            }
            or not statement.children
        ):
            return None
        expression = (
            statement
            if statement.type == ASTType.PERFORM_EXPRESSION
            else statement.children[1]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            else statement.children[0]
        )
        receiver = expression.metadata.get("junction_receiver_expression")
        if (
            expression.type == ASTType.CLASS_MEMBER_ACCESS
            and isinstance(receiver, ASTNode)
            and not self._handle_computation_is_pure(receiver)
        ):
            kind = self._node_semantic_type(receiver)
            name = f".sigil.effect.receiver.{position}"
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [receiver], receiver.token)
            self._cps_surface_type(binding, kind)
            staged = self._cps_stage_binding(binding, f"{position}.receiver")
            # A call whose effects are not known, such as one of a generic local function, may have none.
            if (
                len(staged) > 1
                or receiver.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(receiver)
                or self._cps_embedded_conditional(receiver)
            ):
                metadata = dict(expression.metadata)
                metadata.pop("junction_receiver_expression", None)
                metadata.pop("resolved_receiver_symbol", None)
                metadata.pop("scalar_temporary_receiver", None)
                member = ASTNode(expression.type, name, expression.children, expression.token, metadata)
                self._cps_surface_type(member, self._node_semantic_type(expression))
                children = (
                    [statement.children[0], member]
                    if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    else [member, *statement.children[1:]]
                )
                rewritten = ASTNode(
                    statement.type, statement.value, children, statement.token, dict(statement.metadata)
                )
                self._cps_surface_type(rewritten, self._node_semantic_type(statement))
                normalized = self._cps_normalize_statement(rewritten, f"{position}.member")
                return [*staged, *(normalized or [rewritten])]
        matched = self._cps_stage_match(statement, expression, position)
        if matched is not None:
            return matched
        if self._cps_short_circuits(statement, expression):
            return self._cps_stage_short_circuit(statement, expression, position)
        coalesced = self._cps_stage_coalesce(statement, expression, position)
        if coalesced is not None:
            return coalesced
        staged_method = self._cps_normalize_method_defaults(statement, expression, position)
        if staged_method is not None:
            return staged_method
        mapped = self._cps_normalize_statement_value(statement, expression, position)
        if mapped is not None:
            return mapped
        if statement.type == ASTType.RETURN_STATEMENT and self._cps_effectful_call(expression) is not None:
            semantic_type = self._node_semantic_type(expression)
            name = f".sigil.effect.returned.{position}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (identifier, binding):
                self._cps_surface_type(item, semantic_type)
            return [binding, ASTNode(ASTType.RETURN_STATEMENT, children=[identifier], token=statement.token)]
        return self._cps_stage_last_operand(statement, expression, position)
