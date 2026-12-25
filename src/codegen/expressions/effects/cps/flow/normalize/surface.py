"""Rewrite effectful surface forms into shapes the CPS lowering already handles.

A ternary whose branch performs becomes a `match` on its condition, so only
the chosen branch runs. A `match` subject that performs and that its statement
evaluates first is bound to a local before the statement. A string template
that performs binds its interpolations to locals before the statement that uses
it, in their order, so the lowering sees a plain template of locals.
"""

from itertools import count

from src.analyzer.contracts.loops import checks_of
from src.analyzer.types import (
    BOOL,
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    FunctionType,
    OptionType,
)
from src.codegen.statements.ownership import DISCARDED_EXPRESSIONS
from src.lexer import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

# Statements that only drop a value; the lowering handles the other ones, which run a call, itself.
DROPPED_VALUES = DISCARDED_EXPRESSIONS - {
    ASTType.AWAIT_EXPRESSION,
    ASTType.CLASS_MEMBER_ACCESS,
    ASTType.HANDLE_EXPRESSION,
    ASTType.SAFE_MEMBER_EXPRESSION,
    ASTType.TRY_EXPRESSION,
}
_LITERALS = {
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.BYTE_LITERAL,
}
# Expressions that evaluate every child, left to right, before their own work.
_EAGER = {
    ASTType.ABORT_EXPRESSION,
    ASTType.BINARY_EXPRESSION,
    ASTType.CAST_EXPRESSION,
    ASTType.PERFORM_EXPRESSION,
    ASTType.RESUME_EXPRESSION,
    ASTType.TRY_EXPRESSION,
    ASTType.UNARY_EXPRESSION,
    ASTType.TUPLE_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.MATRIX_LITERAL,
    ASTType.RANGE_EXPRESSION,
    ASTType.JUNCTION_LITERAL,
    ASTType.INDEX_EXPRESSION,
    ASTType.RECORD_LITERAL,
    ASTType.CALL_EXPRESSION,
}
# Nodes that may perform or hold code that performs. A subtree without them has nothing to rewrite. The check
# is syntactic because record and class layouts are not registered yet when this pass runs.
_ACTIVE = {
    ASTType.PERFORM_EXPRESSION,
    ASTType.RESUME_EXPRESSION,
    ASTType.ABORT_EXPRESSION,
    ASTType.HANDLE_EXPRESSION,
    ASTType.HANDLER_CLAUSE,
    ASTType.LAMBDA_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.SAFE_MEMBER_EXPRESSION,
    ASTType.PIPE_EXPRESSION,
    ASTType.STRING_TEMPLATE,
    ASTType.RECORD_LITERAL,
    ASTType.CUSTOM_NUMERIC_LITERAL,
}
_SUSPENDING = {
    ASTType.ABORT_EXPRESSION,
    ASTType.PERFORM_EXPRESSION,
    ASTType.RESUME_EXPRESSION,
    ASTType.TRY_EXPRESSION,
}
_ARMS = {ASTType.IF_STATEMENT, ASTType.ELSE_IF_STATEMENT, ASTType.ELSE_STATEMENT}
_BLOCKS = {
    ASTType.FUNCTION_DECLARATION,
    ASTType.CLASS_METHOD,
    ASTType.LOOP_STATEMENT,
    ASTType.HANDLER_CLAUSE,
    ASTType.CATCH_CLAUSE,
    *_ARMS,
}
_TEMPLATE_STATEMENTS = {
    ASTType.VARIABLE_DECLARATION,
    ASTType.CONSTANT_DECLARATION,
    ASTType.RETURN_STATEMENT,
    ASTType.ASSIGNMENT_EXPRESSION,
    ASTType.CALL_EXPRESSION,
}


class SurfaceCPSCodegenMixin:
    # Nodes known to hold an active node, and pipes whose nodes all have a type, by id. Both keep the node alive.
    _cps_active_nodes: dict[int, ASTNode] = {}
    _cps_typed_pipes: dict[int, ASTNode] = {}

    def _cps_rewrite_effect_surface(self, nodes):
        self._cps_active_nodes, self._cps_typed_pipes = {}, {}
        for node in nodes:
            self._cps_surface_children(node)

    def _cps_surface_children(self, node):
        # Statements first: a ternary that is a statement value becomes branches, whose blocks are visited below.
        start = len(node.value) + 1 if node.type == ASTType.FOR_STATEMENT else 0 if node.type in _BLOCKS else None
        if start is not None:
            node.children[start:] = [
                rewritten for statement in node.children[start:] for rewritten in self._cps_surface_statement(statement)
            ]
        if node.type == ASTType.TRY_STATEMENT:
            # The protected statements are the value of the node, not children.
            node.value[:] = [item for statement in node.value for item in self._cps_surface_statement(statement)]
            for statement in node.value:
                if not self._cps_surface_inert(statement):
                    self._cps_surface_children(statement)
        arguments = _arguments(node)
        for index, child in enumerate(node.children):
            if isinstance(child, ASTNode) and not self._cps_surface_inert(child):
                self._cps_surface_children(child)
                node.children[index] = self._cps_surface_expression(
                    child, condition_first=self._cps_runs_first(node, index)
                )
        if node.type == ASTType.MATCH_ARM and len(node.children) == 3:
            node.children[1] = self._cps_collapsed(node.children[1])
        bound = node.metadata.get("bound_arguments")
        if bound is not None:
            # A call emits its arguments from this list, so it must hold the rewritten arguments too.
            rewritten = {id(old): new for old, new in zip(arguments, _arguments(node), strict=True) if old is not new}
            node.metadata["bound_arguments"] = [rewritten.get(id(item), item) for item in bound]
        if isinstance(node.value, ASTNode) and not self._cps_surface_inert(node.value):
            self._cps_surface_children(node.value)
            node.value = self._cps_surface_expression(node.value)
        receiver = node.metadata.get("junction_receiver_expression")
        if isinstance(receiver, ASTNode) and not self._cps_surface_inert(receiver):
            node.metadata["junction_receiver_expression"] = self._cps_surface_tree(receiver)

    def _cps_runs_first(self, node, index):
        """Report whether child `index` of `node` may be bound before `node` runs: not a branch that may be skipped,
        and not a handle computation, which the handle lowering evaluates itself."""
        if node.type == ASTType.MATCH_ARM:
            return False
        if node.type == ASTType.HANDLE_EXPRESSION:
            return index != 0
        if node.type == ASTType.TERNARY_EXPRESSION:
            return index == 0
        return not (
            node.type == ASTType.LOGICAL_EXPRESSION
            and node.value in {TokenKeyword.AND, TokenKeyword.OR}
            and index
            and not self._cps_distributes(node)
        )

    def _cps_surface_inert(self, node):
        """Report a subtree with nothing to rewrite, without walking it recursively when it is deep.

        The way down to the active node is kept, so a deep chain is not searched again from each of its levels.
        """
        active = self._cps_active_nodes
        parents: dict[int, ASTNode] = {}
        pending = [node]
        while pending:
            current = pending.pop()
            if current.type in _ACTIVE or id(current) in active:
                while current is not node:
                    current = parents[id(current)]
                    active[id(current)] = current
                return False
            for child in _evaluated(current):
                parents[id(child)] = current
                pending.append(child)
        return True

    def _cps_surface_tree(self, node):
        """Rewrite an expression and everything below it."""
        self._cps_surface_children(node)
        return self._cps_surface_expression(node)

    def _cps_surface_expression(self, node, condition_first=True):
        if node.type == ASTType.CLASS_MEMBER_ACCESS and (
            "module_class_static_call" in node.metadata or "module_member_call" in node.metadata
        ):
            # In `module.Class.method(...)` only the call is evaluated, so nothing stands between it and its access.
            while node.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
                node.children = node.children[0].children
            return node
        if node.type == ASTType.HANDLE_EXPRESSION and self._handle_computation_is_pure(node.children[0]):
            return node.children[0]  # No clause can run.
        if node.type == ASTType.PIPE_EXPRESSION and not self._handle_computation_is_pure(node):
            return self._cps_surface_pipe(node)
        if node.type == ASTType.TERNARY_EXPRESSION and len(node.children) == 3 and not self._cps_chooses_function(node):
            condition, taken, skipped = node.children
            # A performing condition becomes a `match` subject, which the lowering binds before the match. That
            # binding runs first, so a ternary that may not run, or that a handle computation lowers itself, stays.
            if not (self._handle_computation_is_pure(taken) and self._handle_computation_is_pure(skipped)) or not (
                not condition_first or self._handle_computation_is_pure(condition)
            ):
                return self._cps_surface_bool_match(node, condition, taken, skipped)
        if (
            node.type == ASTType.LOGICAL_EXPRESSION
            and node.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(node.children) == 2
            and not self._cps_distributes(node)
            and not all(self._handle_computation_is_pure(child) for child in node.children)
        ):
            left, right = node.children
            if node.value == TokenKeyword.AND:
                return self._cps_surface_bool_match(node, left, right, self._cps_surface_bool(node, "false"))
            return self._cps_surface_bool_match(node, left, self._cps_surface_bool(node, "true"), right)
        return node

    def _cps_surface_pipe(self, node):
        """Lower a pipe to its call or placeholder expression, whose copied nodes need lasting types."""
        lowered = self._cps_expand_pipe(node)
        pending = [lowered]
        while pending:
            current = pending.pop()
            if id(current) in self._cps_typed_pipes:
                continue
            kind = self._node_semantic_type(current)
            if kind is not None and id(current) not in self._analysis["node_types"]:
                self._cps_surface_type(current, kind)
            pending.extend(child for child in current.children if isinstance(child, ASTNode))
        self._cps_typed_pipes[id(lowered)] = lowered
        return lowered

    def _cps_surface_bool_match(self, node, condition, taken, skipped):
        kind = self._node_semantic_type(node)
        arms = [
            ASTNode(ASTType.MATCH_ARM, children=[self._cps_surface_bool(node, "true"), taken], token=node.token),
            ASTNode(
                ASTType.MATCH_ARM,
                children=[ASTNode(ASTType.WILDCARD_PATTERN, token=node.token), skipped],
                token=node.token,
            ),
        ]
        match = ASTNode(ASTType.MATCH_EXPRESSION, self._cps_collapsed(condition), arms, node.token, dict(node.metadata))
        self._analysis["node_types"][self._keep_synthetic_node(match)] = kind
        return match

    def _cps_surface_bool(self, node, value):
        literal = ASTNode(ASTType.BOOLEAN_LITERAL, value, token=node.token)
        self._analysis["node_types"][self._keep_synthetic_node(literal)] = BOOL
        return literal

    def _cps_surface_statement(self, statement):
        """Bind what a statement evaluates first when the lowering needs it in a local."""
        optional = statement.type == ASTType.SAFE_MEMBER_EXPRESSION and not self._handle_computation_is_pure(statement)
        if optional or statement.type in DROPPED_VALUES:
            prefix = []
            self._cps_surface_bind(statement, prefix)
            return prefix
        if statement.type == ASTType.CONDITIONAL_STATEMENT:
            narrowed = self._cps_surface_narrowing(statement)
            if narrowed is not None:
                return narrowed
        branches = self._cps_surface_ternary_statement(statement)
        if branches is not None:
            return branches
        if (
            statement.type == ASTType.LOOP_STATEMENT
            and isinstance(statement.value, ASTNode)
            and statement.value.type not in {ASTType.PERFORM_EXPRESSION, ASTType.CALL_EXPRESSION}
            and not self._handle_computation_is_pure(statement.value)
        ):
            self._cps_surface_loop_condition(statement)
            return [statement]
        prefix = []
        if statement.type == ASTType.CONDITIONAL_STATEMENT and isinstance(statement.children[0].value, ASTNode):
            arm = statement.children[0]
            arm.value = self._cps_surface_leading(self._cps_surface_tree(arm.value), prefix)
            arm.value = self._cps_surface_spill_handles(arm.value, prefix) or arm.value
        elif statement.type == ASTType.MATCH_STATEMENT and isinstance(statement.value, ASTNode):
            subject = self._cps_surface_tree(statement.value)
            statement.value = self._cps_surface_spill_handles(subject, prefix) or subject
        elif statement.type == ASTType.ASSERT_STATEMENT:
            condition = self._cps_surface_tree(statement.children[0])
            statement.children[0] = self._cps_surface_spill_handles(condition, prefix) or condition
        elif statement.type in _TEMPLATE_STATEMENTS - {ASTType.CALL_EXPRESSION}:
            start = 1 if statement.type == ASTType.ASSIGNMENT_EXPRESSION else 0
            if len(statement.children) > start:
                # What this pass binds from the value runs before the statement, so it also binds the target.
                *staged, statement = self._cps_stage_assignment_target(statement)
                prefix.extend(staged)
                value = self._cps_surface_tree(statement.children[start])
                value = self._cps_surface_leading(value, prefix)
                if value.type not in {ASTType.HANDLE_EXPRESSION, ASTType.STRING_TEMPLATE}:
                    value = self._cps_surface_spill_handles(value, prefix) or value
                statement.children[start] = value
        elif (
            statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
            and statement.children[0].type == ASTType.TUPLE_LITERAL
            and not self._handle_computation_is_pure(statement.children[0])
        ):
            statement.children[0] = self._cps_surface_bind(self._cps_surface_tree(statement.children[0]), prefix)
        elif statement.type in _SUSPENDING or (
            statement.type == ASTType.CALL_EXPRESSION
            and any(
                child.type != ASTType.STRING_TEMPLATE and self._cps_surface_spills(child)
                for child in statement.children
            )
        ):
            statement = self._cps_surface_spill_handles(statement, prefix) or statement
        if statement.type in _TEMPLATE_STATEMENTS:
            self._cps_surface_templates(statement, prefix)
        return [*prefix, statement]

    def _cps_surface_ternary_statement(self, statement):
        """Lower `return c ? a : b`, `v := c ? a : b` and `let v = c ? a : b` to branches when a branch performs."""
        index = 1 if statement.type == ASTType.ASSIGNMENT_EXPRESSION else 0
        if statement.type not in _TEMPLATE_STATEMENTS - {ASTType.CALL_EXPRESSION} or len(statement.children) <= index:
            return None
        value = statement.children[index]
        if (
            value.type != ASTType.TERNARY_EXPRESSION
            or len(value.children) != 3
            or all(self._handle_computation_is_pure(branch) for branch in value.children[1:])
            and not (self._cps_chooses_function(value) and not self._handle_computation_is_pure(value))
        ):
            return None
        condition, taken, skipped = value.children
        prefix = []
        if statement.type == ASTType.RETURN_STATEMENT:
            bodies = [
                # `return abort value` means `abort value`.
                branch
                if branch.type == ASTType.ABORT_EXPRESSION
                else ASTNode(ASTType.RETURN_STATEMENT, statement.value, [branch], statement.token)
                for branch in (taken, skipped)
            ]
        else:
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                target = statement.children[0]
                if target.type != ASTType.IDENTIFIER:
                    return None
                operator, kind, token = statement.value, self._node_semantic_type(target), statement.token
            else:
                kind = self._node_semantic_type(statement)
                zero = self._cps_surface_zero(kind, value)
                if zero is None:
                    return None
                statement.children[0] = zero
                prefix.append(statement)
                target, operator, token = None, None, None
            bodies = []
            for branch in (taken, skipped):
                identifier = ASTNode(
                    ASTType.IDENTIFIER, target.value if target else statement.value.name, token=branch.token
                )
                if target:
                    identifier.metadata.update(target.metadata)  # A module variable is found by its own name.
                # The assignment operator is read from its token.
                assignment = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, operator, [identifier, branch], token)
                for item in (identifier, assignment):
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                bodies.append(assignment)
        conditional = ASTNode(
            ASTType.CONDITIONAL_STATEMENT,
            children=[
                ASTNode(ASTType.IF_STATEMENT, condition, [bodies[0]], value.token),
                ASTNode(ASTType.ELSE_STATEMENT, children=[bodies[1]], token=value.token),
            ],
            token=value.token,
        )
        return [*prefix, *self._cps_surface_statement(conditional)]

    def _cps_surface_zero(self, kind, node):
        """Return a value to declare a local of `kind` before the branch of `node` that assigns it, or None."""
        literals = {
            BOOL: (ASTType.BOOLEAN_LITERAL, "false"),
            STRING: (ASTType.STRING_LITERAL, ""),
            **{integer: (ASTType.INTEGER_LITERAL, "0") for integer in (BYTE, INT8, INT32, INT64)},
            **{real: (ASTType.FLOAT_LITERAL, "0.0") for real in (FLOAT32, FLOAT64)},
        }
        if isinstance(kind, OptionType):
            literal_type, text = ASTType.NONE_LITERAL, None
        elif kind in literals:
            literal_type, text = literals[kind]
        else:
            return self._cps_surface_named_branch(kind, node)
        literal = ASTNode(literal_type, text, token=node.token)
        self._analysis["node_types"][self._keep_synthetic_node(literal)] = kind
        return literal

    def _cps_surface_named_branch(self, kind, ternary):
        """Return a branch that only names a value of `kind`, such as a function, or None."""
        pending = list(ternary.children[1:])
        while pending:
            branch = pending.pop()
            if branch.type == ASTType.TERNARY_EXPRESSION:
                pending.extend(branch.children[1:])
            elif branch.type == ASTType.LAMBDA_EXPRESSION:
                return branch
            elif branch.type == ASTType.IDENTIFIER:
                named = self._node_semantic_type(branch)
                # The type of a function also has its name; the check has accepted every branch.
                if named == kind or isinstance(named, FunctionType) and isinstance(kind, FunctionType):
                    return branch
        return None

    def _cps_surface_leading(self, value, prefix):
        """Bind the subject of a `match` that a statement evaluates first, when the subject performs.

        The nodes above the subject are copied: the lowering of a guard or an arm reads its expression again.
        """
        path = []
        node = value
        while node.type in {ASTType.UNARY_EXPRESSION, ASTType.BINARY_EXPRESSION} or (
            node.type == ASTType.LOGICAL_EXPRESSION and node.value not in {TokenKeyword.AND, TokenKeyword.OR}
        ):
            if not node.children:
                return value
            path.append(node)
            node = node.children[0]
        if (
            node.type != ASTType.MATCH_EXPRESSION
            or not isinstance(node.value, ASTNode)
            or self._handle_computation_is_pure(node.value)
        ):
            return value
        bound = self._cps_rebuild(node, value=self._cps_surface_bind(node.value, prefix))
        for parent in reversed(path):
            bound = self._cps_rebuild(parent, children=[bound, *parent.children[1:]])
        return bound

    def _cps_surface_loop_condition(self, loop):
        """Run an effectful `loop` condition as the first statements of an unconditional loop."""
        prefix = []
        identifier = self._cps_surface_bind(self._cps_surface_tree(loop.value), prefix)
        negated = ASTNode(ASTType.UNARY_EXPRESSION, TokenKeyword.NOT, [self._cps_collapsed(identifier)], loop.token)
        self._analysis["node_types"][self._keep_synthetic_node(negated)] = BOOL
        exit = ASTNode(
            ASTType.CONDITIONAL_STATEMENT,
            children=[ASTNode(ASTType.IF_STATEMENT, negated, [ASTNode(ASTType.BREAK_STATEMENT)], loop.token)],
            token=loop.token,
        )
        loop.value = None
        start = len(checks_of(loop))
        loop.children[start:start] = [*prefix, exit]

    def _cps_surface_spills(self, node):
        """Report a `handle` or an effectful string template evaluated as part of `node`."""
        return _contains_handle(node) or any(
            not self._handle_computation_is_pure(nested)
            and (
                nested.type == ASTType.STRING_TEMPLATE
                or self._cps_chooses_function(nested)
                or self._cps_surface_spills(nested.children[0])
            )
            for nested in _nested(node, {ASTType.STRING_TEMPLATE, ASTType.TERNARY_EXPRESSION})
        )

    def _cps_chooses_function(self, node):
        """Report a ternary of functions with a named one, which gives the local for its result a first value."""
        if node.type != ASTType.TERNARY_EXPRESSION:
            return False
        kind = self._node_semantic_type(node)
        return isinstance(kind, FunctionType) and self._cps_surface_named_branch(kind, node) is not None

    def _cps_surface_spill_handles(self, node, prefix):
        """Bind each `handle` or effectful template nested in an eagerly evaluated `node`, and the operands
        evaluated before it.

        The lowering reaches a template's interpolations only when the template is a statement value, so a
        nested one is bound to a local first. A handler clause may assign locals of this function, so an
        operand read before the `handle` is bound too. Returns None when the `handle` or template sits under an
        operator that does not evaluate all its operands.
        """
        if not self._cps_surface_spills(node):
            return node
        if node.type in {ASTType.HANDLE_EXPRESSION, ASTType.STRING_TEMPLATE} or self._cps_chooses_function(node):
            return self._cps_surface_bind(node, prefix)
        node = self._cps_surface_expression(node)  # A choice becomes a `match`, which evaluates its subject.
        if node.type == ASTType.MATCH_EXPRESSION and isinstance(node.value, ASTNode):
            if not self._cps_surface_spills(node.value):
                return None
            return self._cps_rebuild(node, value=self._cps_surface_bind(node.value, prefix))
        if (
            node.type not in _EAGER
            and not (
                node.type == ASTType.LOGICAL_EXPRESSION
                and (node.value not in {TokenKeyword.AND, TokenKeyword.OR} or self._cps_distributes(node))
            )
            or any(child.type == ASTType.SPREAD_EXPRESSION for child in node.children)
        ):
            return None
        if any(
            omitted and not self._handle_computation_is_pure(argument)
            for argument, omitted in zip(
                node.metadata.get("bound_arguments") or (),
                node.metadata.get("bound_argument_defaults") or (),
                strict=False,
            )
        ):
            return None  # The lowering of a default that performs reads the arguments of the call.
        before = len(prefix)
        node = self._cps_surface_callee(node, prefix)
        last = max(index for index, child in enumerate(node.children) if self._cps_surface_spills(child))
        children = []
        for index, child in enumerate(node.children):
            field = child if child.type in {ASTType.RECORD_FIELD, ASTType.NAMED_ARGUMENT} else None
            if field is not None:
                child = field.children[0]
            if index < last and child.type not in _LITERALS:
                child = self._cps_surface_bind(child, prefix)
            elif index == last:
                child = self._cps_surface_spill_handles(child, prefix)
                if child is None:
                    del prefix[before:]  # The operands stay where they are.
                    return None
            if field is not None:
                child = ASTNode(field.type, field.value, [child], field.token, dict(field.metadata))
            children.append(child)
        rebuilt = ASTNode(node.type, node.value, children, node.token, dict(node.metadata))
        self._analysis["node_types"][self._keep_synthetic_node(rebuilt)] = self._node_semantic_type(node)
        bound = node.metadata.get("bound_arguments")
        if bound is not None:
            replacements = dict(zip(map(id, _arguments(node)), _arguments(rebuilt), strict=True))
            rebuilt.metadata["bound_arguments"] = [replacements.get(id(item), item) for item in bound]
        return rebuilt

    def _cps_surface_templates(self, statement, prefix):
        """Bind the interpolations of an effectful template that is the value or an argument of `statement`."""
        start = 1 if statement.type == ASTType.ASSIGNMENT_EXPRESSION else 0
        for index in range(start, len(statement.children)):
            template = statement.children[index]
            if template.type != ASTType.STRING_TEMPLATE or self._handle_computation_is_pure(template):
                continue
            if any(not self._handle_computation_is_pure(child) for child in statement.children[start:index]):
                # An earlier operand performs too; moving this template ahead of it would reorder the effects.
                return
            rendered = {i: self._cps_surface_stringable(part) for i, part in enumerate(template.children)}
            impure = [
                i
                for i, part in enumerate(template.children)
                if rendered[i] is not None or not self._handle_computation_is_pure(part)
            ]
            if not impure:
                continue
            if statement.type == ASTType.CALL_EXPRESSION:
                called = self._cps_surface_callee(statement, prefix)
                statement.value, statement.metadata = called.value, called.metadata
                self._cps_surface_earlier_arguments(statement, index, prefix)
            parts = [
                self._cps_surface_bind_stringable(part, rendered[i], prefix)
                if rendered[i] is not None
                else part
                if i > impure[-1] or part.type in _LITERALS
                else self._cps_surface_bind(part, prefix)
                for i, part in enumerate(template.children)
            ]
            rebuilt = ASTNode(template.type, template.value, parts, template.token, dict(template.metadata))
            self._cps_surface_type(rebuilt, STRING)
            statement.children[index] = rebuilt

    def _cps_surface_earlier_arguments(self, call, last, prefix):
        """Bind the arguments before the one at `last`, whose value something in that one can replace."""
        for index, child in enumerate(call.children[:last]):
            wrapped = child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}
            argument = child.children[0] if wrapped else child
            if argument.type in _LITERALS:
                continue
            identifier = self._cps_surface_bind(argument, prefix)
            call.children[index] = self._cps_rebuild(child, children=[identifier]) if wrapped else identifier
            if "bound_arguments" in call.metadata:
                call.metadata["bound_arguments"] = [
                    identifier if item is argument else item for item in call.metadata["bound_arguments"]
                ]

    def _cps_surface_stringable(self, part):
        """Return the class whose `to_string` renders an interpolated value when that method performs, or None."""
        owner, method = self._stringable_owner(self._node_semantic_type(part))
        return owner if method is not None and method.type.effects - {"Blocking"} else None

    def _cps_surface_bind_stringable(self, part, owner, prefix):
        """Bind the text of a class value whose `to_string` performs, as an explicit call of it would."""
        receiver = self._cps_surface_bind(part, prefix)
        call = ASTNode(
            ASTType.CALL_EXPRESSION, "to_string", token=part.token, metadata={"resolved_method_owner": owner.name}
        )
        member = ASTNode(ASTType.CLASS_MEMBER_ACCESS, receiver.value, [call], part.token)
        for item in (call, member):
            self._cps_surface_type(item, STRING)
        return self._cps_surface_bind(member, prefix)

    def _cps_surface_number(self):
        # Numbered for each module, so a program always gives the same LLVM IR.
        if (names := getattr(self, "_cps_surface_names", None)) is None:
            names = self._cps_surface_names = count()
        return next(names)

    def _cps_surface_bind(self, expression, prefix):
        kind = self._node_semantic_type(expression)
        name = f".sigil.effect.surface.{self._cps_surface_number()}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
        self._cps_surface_type(binding, kind)
        self._cps_surface_type(identifier, kind)
        prefix.extend(self._cps_surface_statement(binding))
        return identifier

    def _cps_surface_type(self, node, kind):
        """Record the type of a node this pass creates.

        The synthetic table is read first. Lowering may rebuild nodes after this pass, so a stale entry left
        there by a collected node with the same id must not shadow this one.
        """
        self._synthetic_node_types[self._keep_synthetic_node(node)] = kind
        self._analysis["node_types"][self._keep_synthetic_node(node)] = kind


def _arguments(node):
    """Return the children of `node`, reading a named argument as its value."""
    return [
        child.children[0] if child.type == ASTType.NAMED_ARGUMENT and child.children else child
        for child in node.children
    ]


def _contains_handle(node):
    """Report a `handle` evaluated as part of `node`; a lambda body runs later."""
    return _contains(node, {ASTType.HANDLE_EXPRESSION}, skip={ASTType.LAMBDA_EXPRESSION})


def _nested(node, types):
    """Yield the outermost nodes of `types` evaluated as part of `node`; a lambda body runs later."""
    pending = [node]
    while pending:
        current = pending.pop()
        if current.type in types:
            yield current
            continue
        if current.type == ASTType.LAMBDA_EXPRESSION:
            continue
        nested = current.value if isinstance(current.value, ASTNode) else None
        pending.extend(child for child in (nested, *current.children) if isinstance(child, ASTNode))


def _contains(node, types, skip=frozenset()):
    """Report a node of one of `types` in `node`, without entering nodes of a `skip` type."""
    pending = [node]
    while pending:
        current = pending.pop()
        if current.type in types:
            return True
        if current.type in skip:
            continue
        pending.extend(_evaluated(current))
    return False


def _evaluated(node):
    """Return every node directly below `node`."""
    # A `try` keeps its protected statements in its value.
    nested = node.value if isinstance(node.value, list) else (node.value,)
    receiver = node.metadata.get("junction_receiver_expression")
    return [child for child in (*nested, *node.children, receiver) if isinstance(child, ASTNode)]
