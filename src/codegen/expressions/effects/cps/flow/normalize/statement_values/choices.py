"""Stage the choices that suspend: `match`, `and`, `or`, `??` and `?.`."""

from src.analyzer.types import BOOL
from src.lexer.token import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class ChoiceCPSCodegenMixin:
    def _cps_normalize_match_subject(self, statement, position):
        match = (
            statement
            if statement.type == ASTType.MATCH_STATEMENT
            else statement.children[1]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and len(statement.children) == 2
            and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and statement.children[1].type == ASTType.MATCH_EXPRESSION
            else statement.children[0]
            if statement.type in {ASTType.RETURN_STATEMENT, ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.children
            and statement.children[0].type == ASTType.MATCH_EXPRESSION
            else None
        )
        if match is not None and isinstance(match.value, ASTNode) and not self._handle_computation_is_pure(match.value):
            subject = match.value
            name = f".sigil.effect.match.subject.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=subject.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [subject], subject.token)
            for item in (reference, binding):
                self._cps_surface_type(item, self._node_semantic_type(subject))
            staged = self._cps_normalize_statement(binding, f"{position}.subject") or [binding]
            rewritten = ASTNode(match.type, reference, match.children, match.token, dict(match.metadata))
            self._cps_surface_type(rewritten, self._node_semantic_type(match))
            if match is statement:
                return [*staged, rewritten]
            children = (
                [statement.children[0], rewritten] if statement.type == ASTType.ASSIGNMENT_EXPRESSION else [rewritten]
            )
            result = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
            self._cps_surface_type(result, self._node_semantic_type(statement))
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                normalized = self._cps_normalize_statement(result, f"{position}.match")
                if normalized is not None:
                    return [*staged, *normalized]
            return [*staged, result]
        return None

    def _cps_stage_match(self, statement, expression, position):
        if (
            statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
            and expression.type == ASTType.MATCH_EXPRESSION
            and self._cps_embedded_conditional(expression)
        ):
            name = f".sigil.effect.match.destructure.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._cps_surface_type(item, self._node_semantic_type(expression))
            staged = self._cps_normalize_statement(binding, f"{position}.match")
            if staged is not None:
                result = ASTNode(
                    statement.type,
                    statement.value,
                    [reference, statement.children[1]],
                    statement.token,
                    dict(statement.metadata),
                )
                return [*staged, result]
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and expression.type == ASTType.MATCH_EXPRESSION
            and isinstance(expression.value, ASTNode)
            and self._handle_computation_is_pure(expression.value)
            and self._cps_embedded_conditional(expression)
        ):
            return [statement]
        if (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and expression.type == ASTType.MATCH_EXPRESSION
            and isinstance(expression.value, ASTNode)
            and self._handle_computation_is_pure(expression.value)
            and self._cps_embedded_conditional(expression)
        ):
            name = f".sigil.effect.match.assignment.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._cps_surface_type(item, self._node_semantic_type(expression))
            assignment = ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], reference],
                statement.token,
                dict(statement.metadata),
            )
            return [binding, assignment]
        return None

    def _cps_short_circuits(self, statement, expression):
        """Report a statement with the value of an `and` or `or` whose right operand suspends."""
        return (
            statement.type
            in {
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.RETURN_STATEMENT,
            }
            and expression.type == ASTType.LOGICAL_EXPRESSION
            and expression.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(expression.children) == 2
            and not self._cps_distributes(expression)
            and not self._handle_computation_is_pure(expression.children[1])
            and (
                not self._handle_computation_is_pure(expression.children[0])
                or statement.type != ASTType.ASSIGNMENT_EXPRESSION
                or statement.children[0].type == ASTType.IDENTIFIER
            )
        )

    def _cps_stage_short_circuit(self, statement, expression, position):
        left, right = expression.children
        if not self._handle_computation_is_pure(left):
            name = f".sigil.effect.short.left.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
            for item in (reference, binding):
                self._cps_surface_type(item, BOOL)
            staged = self._cps_normalize_statement(binding, f"{position}.left")
            if staged is None:
                return None
            logical = ASTNode(expression.type, expression.value, [reference, right], expression.token)
            self._cps_surface_type(logical, BOOL)
            children = (
                [statement.children[0], logical] if statement.type == ASTType.ASSIGNMENT_EXPRESSION else [logical]
            )
            rewritten = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
            self._cps_surface_type(rewritten, self._node_semantic_type(statement))
            normalized = self._cps_normalize_statement(rewritten, f"{position}.right")
            return [*staged, *normalized] if normalized is not None else None
        if statement.type != ASTType.RETURN_STATEMENT:
            # The right operand must still read an outer binding of the declared name.
            name = f".sigil.effect.short.value.{position}"
            temp = f".sigil.effect.short.{position}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.token)
            reference = ASTNode(ASTType.IDENTIFIER, temp, token=right.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], statement.token)
            staged = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(temp, None), [right], right.token)
            for node in (identifier, reference, binding, staged):
                self._cps_surface_type(node, BOOL)
            evaluated = self._cps_normalize_statement(staged, f"{position}.short") or [staged]
            evaluated.append(ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[identifier, reference]))
            taken = ASTNode(ASTType.IF_STATEMENT, identifier, evaluated if expression.value == TokenKeyword.AND else [])
            other = ASTNode(ASTType.ELSE_STATEMENT, children=[] if expression.value == TokenKeyword.AND else evaluated)
            rewritten = ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], identifier]
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                else [identifier],
                statement.token,
                dict(statement.metadata),
            )
            self._cps_surface_type(rewritten, self._node_semantic_type(statement))
            return [binding, ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, other]), rewritten]
        returned = ASTNode(ASTType.RETURN_STATEMENT, children=[right], token=statement.token)
        evaluated = self._cps_normalize_statement(returned, f"{position}.short") or [returned]
        literal = ASTNode(ASTType.BOOLEAN_LITERAL, expression.value == TokenKeyword.OR, token=expression.token)
        self._cps_surface_type(literal, BOOL)
        skipped = [ASTNode(ASTType.RETURN_STATEMENT, children=[literal], token=statement.token)]
        taken = ASTNode(
            ASTType.IF_STATEMENT,
            left,
            evaluated if expression.value == TokenKeyword.AND else skipped,
            expression.token,
        )
        other = ASTNode(ASTType.ELSE_STATEMENT, children=skipped if expression.value == TokenKeyword.AND else evaluated)
        return [ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, other], token=statement.token)]

    def _cps_stage_coalesce(self, statement, expression, position):
        if (
            (
                statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
                or statement.type == ASTType.ASSIGNMENT_EXPRESSION
                and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            )
            and expression.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            and not self._handle_computation_is_pure(expression)
            and (expression.type == ASTType.COALESCE_EXPRESSION or self._cps_safe_perform(expression) is not None)
        ):
            name = f".sigil.effect.coalesce.assignment.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._cps_surface_type(item, self._node_semantic_type(expression))
            staged = self._cps_normalize_statement(binding, position) or [binding]
            assignment = ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], reference]
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                else [reference, statement.children[1]],
                statement.token,
                dict(statement.metadata),
            )
            return [*staged, assignment]
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION, ASTType.RETURN_STATEMENT}
            and expression.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            and (
                not self._handle_computation_is_pure(expression.children[0])
                or expression.type == ASTType.COALESCE_EXPRESSION
                and expression.children[0].type == ASTType.SAFE_MEMBER_EXPRESSION
                and not self._handle_computation_is_pure(expression.children[1])
            )
            and not (
                expression.type == ASTType.COALESCE_EXPRESSION
                and self._cps_safe_perform(expression.children[0]) is not None
                and statement.type == ASTType.RETURN_STATEMENT
                and self._handle_computation_is_pure(expression.children[1])
            )
        ):
            left, fallback = expression.children
            name = f".sigil.effect.coalesce.left.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
            for item in (reference, binding):
                self._cps_surface_type(item, self._node_semantic_type(left))
            staged = self._cps_stage_binding(binding, f"{position}.left")
            coalesce = ASTNode(
                expression.type, expression.value, [reference, fallback], expression.token, dict(expression.metadata)
            )
            rewritten = ASTNode(statement.type, statement.value, [coalesce], statement.token, dict(statement.metadata))
            for item, kind in (
                (coalesce, self._node_semantic_type(expression)),
                (rewritten, self._node_semantic_type(statement)),
            ):
                self._cps_surface_type(item, kind)
            return [*staged, rewritten]
        return None
