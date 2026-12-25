"""Operation suspension, resumption, and result emission in CPS sequences."""

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    INT32,
    NONE,
    FunctionType,
    JunctionType,
    OptionType,
    PrimitiveType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType

from ...dispatch.frames import ABORTED


def _cps_performed_expression(self, expression):
    if expression.type == ASTType.PERFORM_EXPRESSION:
        return expression
    if (
        expression.type == ASTType.MATCH_EXPRESSION
        and isinstance(expression.value, ASTNode)
        and expression.value.type == ASTType.PERFORM_EXPRESSION
        and self._node_semantic_type(expression) == INT32
        and all(self._handle_computation_is_pure(arm) for arm in expression.children)
    ):
        return expression.value
    if expression.type == ASTType.CALL_EXPRESSION and expression.children:
        symbol = expression.metadata.get("resolved_symbol")
        signature = expression.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        if (
            isinstance(signature, FunctionType)
            and not signature.effects - {"Blocking"}
            and not any(effects - {"Blocking"} for effects in signature.default_effects)
            and self._node_semantic_type(expression) == INT32
            and all(self._handle_computation_is_pure(argument) for argument in expression.children[1:])
            and self._node_semantic_type(expression.children[0]) == INT32
        ):
            return self._cps_performed_expression(expression.children[0])
        return None
    operator = (
        expression.value[1] if isinstance(expression.value, list) and len(expression.value) == 3 else expression.value
    )
    if (
        expression.type == ASTType.BINARY_EXPRESSION
        and isinstance(operator, str)
        and operator in {"+", "-", "*"}
        and self._node_semantic_type(expression) == INT32
        and len(expression.children) == 2
        and self._handle_computation_is_pure(expression.children[1])
    ):
        left = expression.children[0]
        if self._node_semantic_type(left) == INT32:
            return self._cps_performed_expression(left)
    if (
        expression.type == ASTType.LOGICAL_EXPRESSION
        and operator in {"==", "!=", "<", ">", "<=", ">="}
        and self._node_semantic_type(expression) == BOOL
        and len(expression.children) == 2
        and self._handle_computation_is_pure(expression.children[1])
    ):
        return self._cps_performed_expression(expression.children[0])
    return None


def _cps_aborted_value(self, statement):
    """Return the value of `abort value` or `return abort value`, or None for another statement."""
    if statement.type == ASTType.RETURN_STATEMENT and statement.children:
        statement = statement.children[0]
    return statement.children[0] if statement.type == ASTType.ABORT_EXPRESSION else None


def _emit_cps_sequence_return(self, value, expression, cleanup, parent_frame, outcome_type):
    source_value = value
    semantic_type = self._node_semantic_type(expression) if expression is not None else NONE
    if self._type_substitutions:
        semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
    return_type = self._cps_return_type
    if (
        isinstance(semantic_type, JunctionType)
        and isinstance(return_type, JunctionType)
        and semantic_type != return_type
    ):
        converted = self._emit_junction_retype(value, semantic_type, return_type)
        if converted is not None:
            if expression is not None and not self._junction_expression_is_borrowed(expression):
                self._release_expression_temporary(value, semantic_type)
            value = converted
            semantic_type = return_type
    if isinstance(semantic_type, PrimitiveType) and isinstance(return_type, PrimitiveType) and semantic_type != NONE:
        value = self._coerce_option_payload(value, return_type, source_type=semantic_type)
    elif isinstance(return_type, OptionType) and semantic_type != return_type and semantic_type != NONE:
        value = self._coerce_option_payload(value, return_type, source_type=semantic_type)
        semantic_type = return_type
    if (
        expression is not None
        and expression.type != ASTType.PERFORM_EXPRESSION
        and self._type_ops_contains_complex(return_type)
    ):
        source = value
        value = self._acquire_value(source, return_type)
        if expression.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(source, return_type)
        elif self._is_raw_typeops_literal(expression):
            self._release_raw_typeops_argument(expression, source, return_type)
            getattr(self, "_pending_tuple_owners", {}).pop(id(expression), None)
    elif (
        expression is not None
        and self._cps_owned_value_type(semantic_type)
        and self._effect_value_is_borrowed(expression)
    ):
        self._retain_managed(value, semantic_type)
    if expression is not None:
        # As in a plain return: release what the expression owned besides its value.
        self._forget_expression_temporary(source_value)
        self._drain_expression_temporaries()
    self._emit_cps_outcome(value, cleanup, parent_frame, outcome_type)


def _emit_cps_abort(self, aborted, cleanup, parent_frame, outcome_type):
    """End the handle with a value, which gets the type of the handle."""
    kind = self._cps_return_type
    value = self._cps_resume_value(aborted, kind)
    if (
        self._cps_owned_value_type(kind)
        and not self._type_ops_contains_complex(kind)
        and self._effect_value_is_borrowed_as(aborted, kind)
    ):
        self._retain_managed(value, kind)
    self._forget_expression_temporary(value)
    self._drain_expression_temporaries()
    self._emit_cps_outcome(value, cleanup, parent_frame, outcome_type, ABORTED)


def _emit_cps_outcome(self, value, cleanup, parent_frame, outcome_type, tag=None):
    """Run the pending cleanups and return an owned value."""
    if cleanup is not None:
        # The frame holds the variables as they were when it was suspended; this function has their last values.
        if parent_frame is not None:
            self._cps_clear_frame_cleanup(parent_frame)
        self._emit_effect_cleanup(cleanup)
    self._release_cps_managed_locals()
    outcome = self._builder.insert_value(ir.Constant(outcome_type, None), value, 1)
    self._builder.ret(outcome if tag is None else self._builder.insert_value(outcome, tag, 0))


def _emit_cps_resumed_expression(self, expression, performed, value):
    previous_perform = getattr(self, "_active_effect_node", None)
    previous_value = getattr(self, "_active_effect_value", None)
    self._active_effect_node, self._active_effect_value = performed, value
    try:
        return self._emit_expression(expression)
    finally:
        self._active_effect_node, self._active_effect_value = previous_perform, previous_value


def emit_perform(
    self,
    statement,
    initializer,
    performed,
    suffix,
    function,
    on_fallthrough,
    cleanup,
    parent_frame,
    on_break,
    on_continue,
):
    pointer = ir.IntType(8).as_pointer()
    outcome_type = function.function_type.return_type
    resumes = "cps_resume" in performed.metadata
    if resumes:
        resumed, copied = self._emit_cps_resume(self._cps_request, performed)
        if statement.type == ASTType.RETURN_STATEMENT and initializer is performed and cleanup is None:
            if performed.metadata["cps_last_resume"]:
                outcome = self._cps_continue(resumed)
            else:
                # Nothing runs after the resumed computation, so the loop keeps only the request, for its cleanups.
                request = self._builder.load(self._locals[self._cps_request])
                held = self._builder.call(self._cps_dispatch_hold(), (request,))
                outcome = self._cps_request_resume(resumed, copied, request=held)
            self._release_cps_managed_locals()
            self._builder.ret(outcome)
            return
    prepared = [] if resumes else self._cps_operation_arguments(performed)
    arguments = tuple(value for value, *_ in prepared)
    parameter_types = tuple(kind for _, kind, *_ in prepared)
    captures = [(name, self._builder.load(slot)) for name, slot in self._cps_frame_locals().items()]
    callback = ir.Function(
        self.module,
        ir.FunctionType(outcome_type, (pointer, self._result_payload_llvm_type(self._node_semantic_type(performed)))),
        name=f"{function.name}.effect.stage.{len(self.module.globals)}",
    )
    callback.linkage = "private"
    saved_builder = self._builder
    saved_locals = self._locals
    saved_types = self._local_semantic_types
    saved_options = self._option_locals
    saved_lists = self._list_locals
    saved_classes = self._class_locals
    saved_scope = self._cps_enter_runtime_scope()
    self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
    self._locals, self._local_semantic_types = {}, {}
    self._option_locals = []
    self._list_locals = []
    self._class_locals = []
    saved_exit, saved_temporaries = self._cps_error_exit, self._expression_temporaries
    self._cps_error_exit = callback, cleanup, callback.args[0]
    self._expression_temporaries = []
    try:
        frame_type = self._effect_frame_type(
            (pointer, pointer, *[value.type for value in arguments], *[value.type for _, value in captures])
        )
        frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
        zero = ir.Constant(ir.IntType(32), 0)
        for offset, (name, _) in enumerate(captures, start=2 + len(arguments)):
            self._locals[name] = self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), offset)))
            self._local_semantic_types[name] = saved_types[name]
        self._cps_bind_environments()
        if statement.type == ASTType.RETURN_STATEMENT:
            value = self._emit_cps_resumed_expression(initializer, performed, callback.args[1])
            self._emit_cps_sequence_return(value, initializer, cleanup, callback.args[0], outcome_type)
        else:
            if statement.type == ASTType.PERFORM_EXPRESSION and self._type_ops_contains_complex(
                self._node_semantic_type(performed)
            ):
                self._release_typeops_value(callback.args[1], self._node_semantic_type(performed))
            elif statement.type == ASTType.PERFORM_EXPRESSION and self._cps_owned_value_type(
                self._node_semantic_type(performed)
            ):
                self._release_managed(callback.args[1], self._node_semantic_type(performed))
            if statement.type != ASTType.PERFORM_EXPRESSION:
                value = self._emit_cps_resumed_expression(initializer, performed, callback.args[1])
                destination_type = self._node_semantic_type(statement)
                source_type = self._node_semantic_type(initializer)
                if self._type_substitutions:
                    destination_type = self._substitute_type(destination_type, self._type_substitutions)
                    source_type = self._substitute_type(source_type, self._type_substitutions)
                if source_type != destination_type and (
                    isinstance(source_type, UnionType) or isinstance(destination_type, UnionType)
                ):
                    converted = self._prepare_destructuring_assignment_value(value, source_type, destination_type)
                    if self._type_ops_contains_complex(source_type):
                        self._release_typeops_value(value, source_type)
                    else:
                        self._release_managed(value, source_type)
                    value = converted
                elif value.type != self._llvm_type(destination_type):
                    value = self._coerce_option_payload(value, destination_type, source_type=source_type)
                slot = self._entry_alloca(value.type, statement.value.name)
                self._builder.store(value, slot)
                self._locals[statement.value.name] = slot
                self._local_semantic_types[statement.value.name] = destination_type
                self._own_local(statement.value.name, slot, destination_type)
            self._drain_expression_temporaries()
            self._emit_cps_sequence(
                suffix,
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=callback.args[0],
                on_break=on_break,
                on_continue=on_continue,
            )
    finally:
        self._cps_error_exit, self._expression_temporaries = saved_exit, saved_temporaries
        self._cps_leave_runtime_scope(saved_scope)
        self._builder = saved_builder
        self._locals = saved_locals
        self._local_semantic_types = saved_types
        self._option_locals = saved_options
        self._list_locals = saved_lists
        self._class_locals = saved_classes

    if not resumes:
        self._cps_check_effects({str(performed.metadata.get("resolved_effect", performed.value[0]))}, performed)
    request = self._effect_step_request(
        performed,
        callback,
        *(value for _, value in captures),
        arguments=arguments,
        argument_types=parameter_types,
        capture_types=tuple(saved_types[name] for name, _ in captures),
    )
    for argument, (value, parameter_type, borrowed, emitted) in zip(performed.children, prepared):
        self._forget_expression_temporary(emitted)
        if self._type_ops_contains_complex(parameter_type) and argument.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(value, parameter_type)
        elif not borrowed:
            self._release_managed(value, parameter_type)
    # The request holds the arguments: release what they owned besides their values.
    self._drain_expression_temporaries()
    if cleanup is not None:
        release_callback = self._emit_cps_frame_cleanup(cleanup, frame_type, captures, len(arguments), saved_types)
        action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
        setter = self.module.globals.get("sigil_effect_frame_set_cleanup") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, action)),
            name="sigil_effect_frame_set_cleanup",
        )
        self._builder.call(setter, (request, release_callback))
        if parent_frame is not None:
            self._cps_clear_frame_cleanup(parent_frame)
    if resumes:
        if performed.metadata["cps_last_resume"]:
            copied = self._builder.call(self._cps_dispatch_hold(), (copied,))
        outcome = self._cps_request_resume(resumed, copied, environment=request, continuation=callback)
        self._release_cps_managed_locals()
        self._builder.ret(outcome)
        return
    self._release_cps_managed_locals()
    suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
    self._builder.ret(self._builder.insert_value(suspended, request, 2))
