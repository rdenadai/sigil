"""Continuation stages for dependent performed operations."""

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    NONE,
    STRING,
    IteratorType,
    RangeType,
)
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from . import branches, catches, cleanup as cleanup_flow, eligibility, options, stages
from ..calls import CallCPSCodegenMixin
from ..loops import LoopCPSCodegenMixin
from ..matches import MatchCPSCodegenMixin
from ..results import ResultCPSCodegenMixin


class SequenceCPSCodegenMixin(CallCPSCodegenMixin, LoopCPSCodegenMixin, MatchCPSCodegenMixin, ResultCPSCodegenMixin):
    # Bind shared lowering methods here to preserve the existing mixin hierarchy.
    _cps_safe_perform = options._cps_safe_perform
    _cps_coalesce_option = options._cps_coalesce_option
    _cps_coalesce_fallback_supported = options._cps_coalesce_fallback_supported
    _cps_coalesce_fallback_plan = options._cps_coalesce_fallback_plan

    _cps_cleanup_operand_supported = cleanup_flow._cps_cleanup_operand_supported
    _cps_catches_all = cleanup_flow._cps_catches_all
    _cps_cleanup_statements_supported = cleanup_flow._cps_cleanup_statements_supported
    _release_cps_managed_locals = cleanup_flow._release_cps_managed_locals
    _emit_cps_frame_cleanup = cleanup_flow._emit_cps_frame_cleanup
    _cps_clear_frame_cleanup = cleanup_flow._cps_clear_frame_cleanup

    _cps_sequence_pure_expression = eligibility._cps_sequence_pure_expression
    _cps_sequence_supported = eligibility._cps_sequence_supported

    _cps_conditional_arms = branches._cps_conditional_arms
    _cps_straight_tail_names = branches._cps_straight_tail_names
    _emit_cps_conditional_tail = branches._emit_cps_conditional_tail

    _cps_catch_supported = catches._cps_catch_supported
    _cps_outer_scope = catches._cps_outer_scope

    _cps_performed_expression = stages._cps_performed_expression
    _cps_aborted_value = stages._cps_aborted_value
    _emit_cps_abort = stages._emit_cps_abort
    _emit_cps_outcome = stages._emit_cps_outcome
    _emit_cps_sequence_return = stages._emit_cps_sequence_return
    _emit_cps_resumed_expression = stages._emit_cps_resumed_expression

    def _emit_sequence_cps_entry(self, node, function, signature, argument_offset=1):
        statements = node.children
        cleanup = ()
        parameter_types = dict(
            zip((parameter.name for parameter in node.value.params), signature.parameters, strict=True)
        )
        environments = node.metadata.get("cps_environments", ())
        shared = {name: kind for _, _, fields in environments for name, (_, kind) in fields.items()}
        if len(statements) == 1 and statements[0].type == ASTType.TRY_STATEMENT:
            protected = statements[0]
            if len(protected.children) == 1 and protected.children[0].type == ASTType.FINALLY_CLAUSE:
                statements = protected.value
                cleanup = protected.children[0].children
                if not self._cps_cleanup_statements_supported(cleanup, {**parameter_types, **shared}):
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
        performs += sum(
            self._cps_safe_perform(child) is not None
            for child in self._nodes(statements)
            if child.type == ASTType.SAFE_MEMBER_EXPRESSION
        )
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
            not performs
            and not effectful_loop
            and not node.metadata.keys() & {"cps_constructor", "cps_clause", "cps_captured", "cps_normalized"}
        ) or not self._cps_sequence_supported(
            statements,
            parameter_types.keys() | shared.keys(),
            result_type=signature.returns,
            allow_fallthrough=signature.returns == NONE,
            types={**parameter_types, **shared},
        ):
            return False
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        saved_constructor = getattr(self, "_is_constructor", None)
        saved_result_type = getattr(self, "_cps_return_type", None)
        saved_catch, self._cps_catch = self._cps_catch, None
        # A `handle` inside a `try` lowers its clauses while that `try` is open; they do not fail into it.
        saved_try = getattr(self, "_active_try_handler", None), getattr(self, "_pending_finally_values", [])
        self._active_try_handler, self._pending_finally_values = None, []
        saved_clause = self._cps_environments, self._cps_request
        self._cps_environments, self._cps_request = environments, node.metadata.get("cps_clause")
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
                value = function.args[argument_offset + index]
                if self._type_ops_contains_complex(semantic_type):
                    value = self._acquire_value(value, semantic_type)
                else:
                    self._retain_managed(value, semantic_type)
                self._builder.store(value, slot)
                self._locals[parameter.name] = slot
                self._local_semantic_types[parameter.name] = semantic_type
                self._track_managed_local(slot, semantic_type)
            self._cps_bind_environments()
            self._emit_cps_sequence(statements, function, cleanup=cleanup or None)
        finally:
            self._cps_catch = saved_catch
            self._cps_environments, self._cps_request = saved_clause
            self._active_try_handler, self._pending_finally_values = saved_try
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
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = BOOL
        return ASTNode(ASTType.LOOP_STATEMENT, children=[binding, branch], token=loop.token)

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
        pending_join_tails=None,
        match_suffix_liveness=None,
    ):
        outcome_type = function.function_type.return_type
        enclosing_exit, enclosing_temporaries = self._cps_error_exit, self._expression_temporaries
        self._cps_error_exit = self._builder.function, cleanup, parent_frame
        self._expression_temporaries = []
        try:
            for index, statement in enumerate(statements):
                if statement.type == ASTType.RETURN_STATEMENT and "cps_rethrow" in statement.metadata:
                    name = statement.metadata["cps_rethrow"]
                    error_type = self._local_semantic_types[name]
                    error = self._cps_clause_acquire(self._builder.load(self._locals[name]), error_type)
                    self._emit_cps_error(error, error_type)
                    return
                if statement.type == ASTType.RETURN_STATEMENT and "cps_match_tail" in statement.metadata:
                    self._emit_cps_match_tail(statement.metadata["cps_match_tail"], parent_frame)
                    return
                if (
                    statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    and statement.children
                    and statement.children[0].type == ASTType.MATCH_EXPRESSION
                    and self._handle_computation_is_pure(statement.children[0].value)
                    and self._cps_match_supported(
                        statement.children[0], set(self._locals), self._node_semantic_type(statement)
                    )
                ):
                    kind = self._node_semantic_type(statement)
                    result_name = f".sigil.effect.match.result.{len(self.module.globals)}.{statement.value.name}"
                    slot = self._entry_alloca(self._llvm_type(kind), result_name)
                    self._builder.store(ir.Constant(self._llvm_type(kind), None), slot)
                    self._locals[result_name] = slot
                    self._local_semantic_types[result_name] = kind
                    self._track_managed_local(slot, kind)
                    reference = ASTNode(ASTType.IDENTIFIER, result_name, token=statement.token)
                    publish = ASTNode(
                        statement.type, statement.value, [reference], statement.token, dict(statement.metadata)
                    )
                    for node in (reference, publish):
                        self._synthetic_node_types[self._keep_synthetic_node(node)] = kind
                        self._analysis["node_types"][self._keep_synthetic_node(node)] = kind
                    self._emit_cps_match_statement(
                        self._cps_match_binding_statement(statement, result_name),
                        [publish, *statements[index + 1 :]],
                        function,
                        on_fallthrough,
                        cleanup,
                        parent_frame,
                        on_break,
                        on_continue,
                        pending_tails=pending_join_tails,
                    )
                    return
                if options.emit_optional_stage(
                    self,
                    statement,
                    statements,
                    index,
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                    pending_join_tails,
                ):
                    return
                if (
                    statement.type == ASTType.RETURN_STATEMENT
                    and statement.children
                    and self._cps_match_supported(
                        statement.children[0], set(self._locals), self._node_semantic_type(statement.children[0])
                    )
                ):
                    self._emit_cps_match(statement.children[0], function, cleanup, parent_frame)
                    return
                aborted = self._cps_aborted_value(statement)
                if aborted is not None:
                    self._emit_cps_abort(aborted, cleanup, parent_frame, outcome_type)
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
                        if expression is None
                        or expression.type == ASTType.NONE_LITERAL
                        and self._cps_return_type == NONE
                        else self._emit_expression(expression, self._cps_return_type)
                        if expression.type == ASTType.NONE_LITERAL
                        else self._emit_expression(expression)
                    )
                    self._emit_cps_sequence_return(value, expression, cleanup, parent_frame, outcome_type)
                    return
                if statement.type == ASTType.TRY_STATEMENT:
                    emit = (
                        catches.emit_catch
                        if statement.children[0].type == ASTType.CATCH_CLAUSE
                        else cleanup_flow.emit_try
                    )
                    emit(
                        self,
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
                if statement.type == ASTType.CONDITIONAL_STATEMENT:
                    branches.emit_conditional(
                        self,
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
                if statement.type == ASTType.FOR_STATEMENT:
                    iterable = statement.children[len(statement.value)]
                    if (
                        iterable.type == ASTType.IDENTIFIER
                        and isinstance(self._node_semantic_type(iterable), RangeType)
                        and self._handle_computation_is_pure(statement)
                        and not any(
                            child.type in {ASTType.RETURN_STATEMENT, ASTType.TRY_STATEMENT}
                            for child in self._nodes(statement)
                        )
                    ):
                        self._emit_for(statement, self._builder.function.name)
                        continue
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
                if statement.type in {ASTType.FUNCTION_DECLARATION, ASTType.DECORATOR}:
                    self._emit_function_block([statement], function.name)
                    continue
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    self._emit_assignment(statement, discard=True)
                    # As in a plain block: release what the value expression owned, such as a match result.
                    self._drain_expression_temporaries()
                    continue
                if statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                    self._emit_destructuring(statement)
                    self._drain_expression_temporaries()
                    continue
                if statement.type == ASTType.ASSERT_STATEMENT:
                    self._emit_assert(statement)
                    self._drain_expression_temporaries()
                    continue
                if (
                    statement.type == ASTType.TRY_EXPRESSION
                    or self._member_access_returns_call(statement)
                    or self._effect_builtin_statement_is_pure(statement)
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
                    self._emit_effect_discarded(statement)
                    self._drain_expression_temporaries()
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
                        pending_tails=pending_join_tails,
                        suffix_liveness=match_suffix_liveness,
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
                    # As in a plain block: release what the value expression owned, such as a receiver call result.
                    self._emit_declaration(statement)
                    self._drain_expression_temporaries()
                    continue

                stages.emit_perform(
                    self,
                    statement,
                    initializer,
                    performed,
                    statements[index + 1 :],
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                )
                return
            if on_fallthrough is not None:
                on_fallthrough(parent_frame)
            elif function.function_type.return_type.elements[1] == ir.IntType(8):
                self._emit_cps_sequence_return(ir.Constant(ir.IntType(8), 0), None, cleanup, parent_frame, outcome_type)
        finally:
            self._cps_error_exit, self._expression_temporaries = enclosing_exit, enclosing_temporaries
