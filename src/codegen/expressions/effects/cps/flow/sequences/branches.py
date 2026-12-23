"""Conditional branches and shared continuation tails in CPS sequences."""

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    BYTE,
    INT8,
    INT32,
    INT64,
)
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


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
        if statement.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} or not statement.children:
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
    quiet=None,
):
    if names is None:
        names = tuple(self._locals)
    types = {name: self._local_semantic_types[name] for name in names}
    pointer = ir.IntType(8).as_pointer()
    flag = (ir.IntType(1),) if quiet is not None else ()
    tail = ir.Function(
        self.module,
        ir.FunctionType(
            function.function_type.return_type,
            (pointer, *(self._locals[name].type for name in names), *flag),
        ),
        name=f"{function.name}.effect.join.{len(self.module.globals)}",
    )
    tail.linkage = "private"
    if quiet is not None:
        self._cps_quiet_join(quiet, tail, names)
    pending, catch = self._cps_unattached_cleanups, self._cps_catch
    inherited = pending.get(id(parent_frame), ()) if parent_frame is not None else ()

    if inherited:
        self._cps_cleanup_joins.add(tail)

    def emit_tail():
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options, saved_lists = self._option_locals, self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        saved_catch, self._cps_catch = self._cps_catch, catch
        self._builder = ir.IRBuilder(tail.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals, self._list_locals = [], []
        if inherited:
            pending[id(tail.args[0])] = inherited
        try:
            for name, argument in zip(names, tail.args[1 : len(names) + 1], strict=True):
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
            self._cps_catch = saved_catch
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals, self._list_locals = saved_options, saved_lists

    if pending_tails is None:
        emit_tail()
    else:
        pending_tails.append(emit_tail)
    return tail, names


def emit_conditional(self, statement, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue):
    pointer = ir.IntType(8).as_pointer()
    branches = self._cps_conditional_arms(statement)
    condition = branches[0].value
    if condition.type == ASTType.PERFORM_EXPRESSION:
        name = f".sigil.effect.condition.{len(self.module.globals)}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, "bool"), [condition], condition.token)
        branch = ASTNode(ASTType.IF_STATEMENT, identifier, branches[0].children, branches[0].token)
        conditional = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[branch, *branches[1:]])
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = BOOL
        self._emit_cps_sequence(
            [binding, conditional, *suffix],
            function,
            on_fallthrough,
            cleanup=cleanup,
            parent_frame=parent_frame,
            on_break=on_break,
            on_continue=on_continue,
        )
        return
    quiet = self._cps_quiet_loop
    tail = (
        self._emit_cps_conditional_tail(
            suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue, quiet=quiet
        )
        if suffix
        else None
    )
    condition = self._emit_expression(branches[0].value)
    self._drain_expression_temporaries()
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
            self._cps_show_names(saved_locals)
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
                self._cps_return_join(continuation, arguments, frame, quiet)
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
