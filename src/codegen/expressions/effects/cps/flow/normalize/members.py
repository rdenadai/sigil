"""Give a method call that suspends inside a larger expression a statement of its own."""

from src.analyzer.types import NONE
from src.lexer import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

# Expressions that evaluate every child, left to right, before their own work.
_EAGER = {
    ASTType.ABORT_EXPRESSION,
    ASTType.ARRAY_LITERAL,
    ASTType.BINARY_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.CAST_EXPRESSION,
    ASTType.INDEX_EXPRESSION,
    ASTType.JUNCTION_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.MATRIX_LITERAL,
    ASTType.PERFORM_EXPRESSION,
    ASTType.RANGE_EXPRESSION,
    ASTType.RECORD_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.STRING_TEMPLATE,
    ASTType.TRY_EXPRESSION,
    ASTType.TUPLE_LITERAL,
    ASTType.UNARY_EXPRESSION,
}
# Expressions that always evaluate their first child, and perhaps not the other ones.
_FIRST = {ASTType.COALESCE_EXPRESSION, ASTType.TERNARY_EXPRESSION}
# Expressions that suspend only as the whole value of a statement.
_STATEMENTS = {ASTType.ASSIGNMENT_EXPRESSION, ASTType.CHAINED_COMPARISON_EXPRESSION, ASTType.MAP_LITERAL}
_WRAPPERS = {ASTType.NAMED_ARGUMENT, ASTType.RECORD_FIELD, ASTType.SPREAD_EXPRESSION}
_CONSTANTS = {
    ASTType.BOOLEAN_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.INTEGER_LITERAL,
    ASTType.LAMBDA_EXPRESSION,
    ASTType.STRING_LITERAL,
}
# Where each statement holds the value that it evaluates.
VALUE_INDEX = {
    ASTType.ASSIGNMENT_EXPRESSION: 1,
    ASTType.CONSTANT_DECLARATION: 0,
    ASTType.DESTRUCTURING_ASSIGNMENT: 0,
    ASTType.DESTRUCTURING_DECLARATION: 0,
    ASTType.RETURN_STATEMENT: 0,
    ASTType.VARIABLE_DECLARATION: 0,
}


class MemberCPSCodegenMixin:
    def _cps_evaluated(self, node):
        """Return the operands that `node` always evaluates, in order."""
        if node.type == ASTType.LOGICAL_EXPRESSION:
            chooses = node.value in {TokenKeyword.AND, TokenKeyword.OR} and not self._cps_distributes(node)
            return node.children[:1] if chooses else node.children
        if node.type in _FIRST:
            return node.children[:1]
        return node.children if node.type in _EAGER else ()

    def _cps_staged_member(self, node):
        """Report a method call that needs a statement of its own: it suspends before the method runs.

        That is in its receiver, in an argument or in a default. So does the call of a closure. The lowering of a
        statement handles each.
        """
        if node.type == ASTType.CALL_EXPRESSION:
            # A closure is read before the arguments, which may replace the variable that holds it.
            return self._cps_staged_default(node) or self._cps_closure_binding(node, None) is not None
        if node.type in _STATEMENTS:
            return not self._handle_computation_is_pure(node)
        if node.type != ASTType.CLASS_MEMBER_ACCESS or not node.children or self._handle_computation_is_pure(node):
            return False
        if isinstance(node.metadata.get("junction_receiver_expression"), ASTNode):
            return True
        return node.children[0].type != ASTType.CALL_EXPRESSION or self._cps_staged_arguments(node)

    def _cps_method_call(self, node):
        return (
            node.type == ASTType.CLASS_MEMBER_ACCESS
            and len(node.children) == 1
            and node.children[0].type == ASTType.CALL_EXPRESSION
        )

    def _cps_staged_default(self, call):
        """Report a call of a function that uses a default that performs.

        With pure arguments, an earlier pass already made it a call of a function that evaluates the default.
        """
        omitted = call.metadata.get("bound_argument_defaults")
        return (
            call.type == ASTType.CALL_EXPRESSION
            and bool(omitted)
            and any(
                used and not self._cps_cleanup_expression_is_synchronous(argument)
                for argument, used in zip(call.metadata["bound_arguments"], omitted, strict=True)
            )
        )

    def _cps_staged_arguments(self, node):
        call = node.children[0]
        if call.type != ASTType.CALL_EXPRESSION:
            return False
        return any(call.metadata.get("bound_argument_defaults") or ()) or any(
            not self._handle_computation_is_pure(argument) for argument in call.children
        )

    def _cps_holds_member(self, node):
        pending = [node]
        while pending:
            current = pending.pop()
            if current.type in _WRAPPERS:
                current = current.children[0]
            if self._cps_staged_member(current):
                return True
            pending.extend(self._cps_evaluated(current))
        return False

    def _cps_stage_members(self, statement, position):
        """Bind each such call below the value of a statement, and what the value evaluates before it.

        Returns None when the statement has none.
        """
        assigns = statement.type == ASTType.ASSIGNMENT_EXPRESSION
        if statement.type == ASTType.HANDLE_EXPRESSION or not assigns and self._cps_staged_member(statement):
            stages = []
            name = self._cps_bind_operand(statement, stages, position).value  # The program drops the value.
            last = stages[-1]
            if (
                self._node_semantic_type(statement) == NONE
                and last.type == ASTType.VARIABLE_DECLARATION
                and last.value.name == name
                and self._handle_computation_is_pure(last.children[0])
            ):
                stages[-1] = last.children[0]  # There is no value left to hold.
            return stages
        index = VALUE_INDEX.get(statement.type)
        if index is None:
            value = statement if statement.type in _EAGER else None
        else:
            value = statement.children[index] if len(statement.children) > index else None
        if value is None:
            return None
        stages = []
        if value.type == ASTType.ASSIGNMENT_EXPRESSION:
            if self._handle_computation_is_pure(value):
                return None
            rebuilt = self._cps_stage_assigned(value, stages, position)
        elif assigns and value.type in _STATEMENTS:
            if self._handle_computation_is_pure(value):
                return None
            rebuilt = self._cps_bind_operand(value, stages, position)
        elif any(self._cps_holds_member(operand) for operand in self._cps_evaluated(value)):
            rebuilt = self._cps_stage_operands(value, stages, position)
        else:
            return None
        if index is None:
            statement = rebuilt
        else:
            statement = self._cps_rebuild(
                statement, children=[*statement.children[:index], rebuilt, *statement.children[index + 1 :]]
            )
        return [*stages, *(self._cps_normalize_rest(statement, f"{position}.members") or [statement])]

    def _cps_stage_operands(self, node, stages, position):
        """Return a copy of `node` whose operands do not hold such a call. `stages` gets the statements before it."""
        operands = self._cps_evaluated(node)
        last = max((index for index, operand in enumerate(operands) if self._cps_holds_member(operand)), default=-1)
        children = list(node.children)
        replaced = {}
        for index, operand in enumerate(operands[: last + 1]):
            inner = operand.children[0] if operand.type in _WRAPPERS else operand
            if inner.type in _CONSTANTS:
                continue
            if index < last or self._cps_staged_member(inner):
                staged = self._cps_bind_operand(inner, stages, position)
            else:
                staged = self._cps_stage_operands(inner, stages, position)
            children[index] = staged if inner is operand else self._cps_rebuild(operand, children=[staged])
            replaced[id(inner)] = staged
        rebuilt = self._cps_rebuild(node, children=children)
        bound = rebuilt.metadata.get("bound_arguments")
        if bound is not None:
            # The list of arguments leaves out the name of a named argument.
            rebuilt.metadata["bound_arguments"] = [replaced.get(id(item), item) for item in bound]
        return rebuilt

    def _cps_stage_assigned(self, assignment, stages, position):
        """Make a statement of an assignment that gives a value, and return the read of its target."""
        *staged, assignment = self._cps_stage_assignment_target(assignment)
        kind = self._node_semantic_type(assignment)
        # The surface pass changes the statement in place, and a second lowering reads the original.
        statement = ASTNode(
            assignment.type,
            assignment.value,
            list(assignment.children),
            assignment.token,
            {**assignment.metadata, "cps_target_read": True},
        )
        self._cps_surface_type(statement, kind)
        for index, stage in enumerate([*staged, statement]):
            stages.extend(self._cps_stage_binding(stage, f"{position}.assigned.{index}"))
        return assignment.children[0]

    def _cps_bind_operand(self, expression, stages, position):
        name = f".sigil.effect.member.{position}.{len(stages)}"
        kind = self._node_semantic_type(expression)
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
        for item in (identifier, binding):
            self._cps_surface_type(item, kind)
        stages.extend(self._cps_stage_binding(binding, f"{position}.member.{len(stages)}"))
        return identifier

    def _cps_stage_binding(self, binding, position):
        """Normalize a declaration that this pass made. The surface pass did not see it as a statement."""
        return [
            staged
            for offset, statement in enumerate(self._cps_surface_statement(binding))
            for staged in self._cps_normalize_statement(statement, f"{position}.{offset}") or [statement]
        ]
