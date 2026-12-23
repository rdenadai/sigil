"""Cleanup scopes and frame ownership in CPS sequences."""

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    RangeType,
)
from src.codegen.statements.ownership import DISCARDED_EXPRESSIONS
from src.parser.schema import ASTType


def _cps_cleanup_capture_types(self, statements, outer_types):
    available = outer_types.copy()
    for statement in statements:
        if statement.type not in {
            ASTType.VARIABLE_DECLARATION,
            ASTType.CONSTANT_DECLARATION,
            ASTType.DESTRUCTURING_DECLARATION,
        } or not (statement.children and self._handle_computation_is_pure(statement.children[0])):
            break
        if statement.type == ASTType.DESTRUCTURING_DECLARATION:
            for leaf in self._nodes(statement.children[1]):
                if leaf.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and leaf.value != "_":
                    available[str(leaf.value)] = self._node_semantic_type(leaf)
        else:
            available[statement.value.name] = self._node_semantic_type(statement)
    return available


def _cps_cleanup_operand_supported(self, expression, types):
    return self._cps_sequence_pure_expression(expression, types) or self._cps_cleanup_expression_is_synchronous(
        expression
    )


def _cleanup_names_available(self, nodes, available_types):
    """Report whether cleanup reads only frame variables, module variables and its own lambda parameters."""
    available = set(available_types)
    read = set()
    for child in self._nodes(nodes):
        if child.type == ASTType.LAMBDA_EXPRESSION:
            available.update(parameter.name for parameter in child.value.params)
        elif child.type == ASTType.IDENTIFIER and "codegen_name" not in child.metadata:
            read.add(child.value)
    return read <= available


def _cps_catches_all(self, statement):
    """Report whether the last `catch` of a `try` takes any error."""
    catches = [child for child in statement.children if child.type == ASTType.CATCH_CLAUSE]
    last = self._catch_payload_pattern(catches[-1].value) if catches else None
    while last is not None and last.type == ASTType.BINDING_PATTERN:
        last = last.children[0]
    return last is not None and last.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN}


def _cps_cleanup_statements_supported(self, statements, available_types, *, in_loop=False):
    for statement in statements:
        if statement.type not in {
            ASTType.CONDITIONAL_STATEMENT,
            ASTType.FOR_STATEMENT,
            ASTType.FUNCTION_DECLARATION,
            ASTType.LOOP_STATEMENT,
            ASTType.MATCH_STATEMENT,
            ASTType.TRY_STATEMENT,
        } and not _cleanup_names_available(self, statement, available_types):
            return False
        if statement.type == ASTType.CALL_EXPRESSION:
            if not self._cps_cleanup_expression_is_synchronous(statement) or not self._cps_supported_operation_result(
                self._node_semantic_type(statement)
            ):
                return False
        elif statement.type in DISCARDED_EXPRESSIONS:
            if not self._cps_cleanup_expression_is_synchronous(statement) or not self._cps_supported_operation_result(
                self._node_semantic_type(statement)
            ):
                return False
        elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            kind = self._node_semantic_type(statement)
            if self._type_substitutions:
                kind = self._substitute_type(kind, self._type_substitutions)
            if (
                not statement.children
                or not self._cps_cleanup_expression_is_synchronous(statement.children[0])
                or not self._cps_supported_operation_result(kind)
            ):
                return False
            available_types[statement.value.name] = kind
        elif statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
            source, pattern = statement.children
            if not self._cps_cleanup_expression_is_synchronous(source):
                return False
            for leaf in self._nodes([pattern]):
                if leaf.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and leaf.value != "_":
                    if statement.type == ASTType.DESTRUCTURING_DECLARATION:
                        available_types[str(leaf.value)] = self._node_semantic_type(leaf)
                    elif leaf.value not in available_types:
                        return False
        elif statement.type == ASTType.FUNCTION_DECLARATION:
            if statement.value.type_parameters:
                return False
            available_types[statement.value.name] = self._node_semantic_type(statement)
        elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
            target, value = statement.children
            kind = self._node_semantic_type(target)
            if self._type_substitutions:
                kind = self._substitute_type(kind, self._type_substitutions)
            receiver = available_types.get(target.value)
            field_target = (
                target.type == ASTType.CLASS_MEMBER_ACCESS
                and (
                    isinstance(receiver, ClassType)
                    or isinstance(receiver, GenericType)
                    and isinstance(receiver.base, ClassType)
                )
                and len(target.children) == 1
                and target.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                and not target.children[0].children
            )
            if (
                not field_target
                and (target.type != ASTType.IDENTIFIER or target.value not in available_types)
                or not self._cps_cleanup_expression_is_synchronous(value)
                or not self._cps_supported_operation_result(kind)
            ):
                return False
        elif statement.type == ASTType.CONDITIONAL_STATEMENT:
            arms = self._cps_conditional_arms(statement)
            if (
                arms is None
                or not self._cps_cleanup_operand_supported(arms[0].value, available_types)
                or not _cleanup_names_available(self, arms[0].value, available_types)
                or any(
                    not self._cps_cleanup_statements_supported(arm.children, available_types.copy(), in_loop=in_loop)
                    for arm in arms
                )
            ):
                return False
        elif statement.type == ASTType.MATCH_STATEMENT:
            subject = statement.value
            subject_type = self._node_semantic_type(subject)
            if not self._cps_cleanup_operand_supported(subject, available_types) or not _cleanup_names_available(
                self, subject, available_types
            ):
                return False
            for arm in statement.children:
                pattern = arm.children[0]
                arm_types = available_types.copy()
                for name in self._pattern_binding_names(pattern):
                    arm_types[name] = self._match_binding_type(pattern, name, subject_type)
                if len(arm.children) == 3 and not self._cps_cleanup_operand_supported(arm.children[1], arm_types):
                    return False
                if not self._cps_cleanup_statements_supported([arm.children[-1]], arm_types, in_loop=in_loop):
                    return False
        elif statement.type == ASTType.FOR_STATEMENT:
            iterators = statement.value
            if not isinstance(iterators, list) or len(statement.children) <= len(iterators):
                return False
            iterable = statement.children[len(iterators)]
            kind = self._node_semantic_type(iterable)
            if (
                not self._cps_cleanup_operand_supported(iterable, available_types)
                or not _cleanup_names_available(self, iterable, available_types)
                or kind != STRING
                and not isinstance(kind, (RangeType, ArrayType, CollectionType))
                or not self._cps_cleanup_statements_supported(
                    statement.children[len(iterators) + 1 :],
                    self._cps_loop_binding_types(available_types, iterators),
                    in_loop=True,
                )
            ):
                return False
        elif statement.type == ASTType.LOOP_STATEMENT:
            condition = statement.value
            if (
                condition is not None
                and (
                    self._node_semantic_type(condition) != BOOL
                    or not self._cps_cleanup_operand_supported(condition, available_types)
                    or not _cleanup_names_available(self, condition, available_types)
                )
                or not self._cps_cleanup_statements_supported(statement.children, available_types.copy(), in_loop=True)
            ):
                return False
        elif statement.type == ASTType.TRY_STATEMENT:
            catches = [child for child in statement.children if child.type == ASTType.CATCH_CLAUSE]
            if not catches and len(statement.children) == 1 and statement.children[0].type == ASTType.FINALLY_CLAUSE:
                nested_types = available_types.copy()
                if (
                    self._try_error_type(statement.value) is not None
                    or not self._cps_cleanup_statements_supported(statement.value, nested_types, in_loop=in_loop)
                    or not self._cps_cleanup_statements_supported(
                        statement.children[0].children, nested_types, in_loop=in_loop
                    )
                ):
                    return False
                continue
            error_type = self._try_error_type(statement.value)
            if (
                error_type is None
                or not self._cps_catches_all(statement)
                or not self._cps_cleanup_statements_supported(statement.value, available_types.copy(), in_loop=in_loop)
            ):
                return False
            for clause in statement.children:
                if clause.type == ASTType.CATCH_CLAUSE:
                    if self._try_error_type(clause.children) is not None:
                        return False
                    pattern = self._catch_payload_pattern(clause.value)
                    catch_types = available_types.copy()
                    for name in self._pattern_binding_names(pattern):
                        catch_types[name] = self._match_binding_type(pattern, name, error_type)
                    if not self._cps_cleanup_statements_supported(clause.children, catch_types, in_loop=in_loop):
                        return False
                elif clause.type == ASTType.FINALLY_CLAUSE:
                    if self._try_error_type(clause.children) is not None or not self._cps_cleanup_statements_supported(
                        clause.children, available_types.copy(), in_loop=in_loop
                    ):
                        return False
                else:
                    return False
        elif statement.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
            if not in_loop:
                return False
        elif statement.type == ASTType.ASSERT_STATEMENT:
            if (
                len(statement.children) != 1
                or self._node_semantic_type(statement.children[0]) != BOOL
                or not self._cps_cleanup_operand_supported(statement.children[0], available_types)
            ):
                return False
        elif not self._effect_builtin_statement_is_pure(statement, available_types):
            return False
    return True


def _release_cps_managed_locals(self):
    for slot in reversed(tuple(self._closure_locals.values())):
        self._release_closure_slot(slot)
    self._closure_locals.clear()
    for slot, semantic_type in reversed(self._map_locals):
        self._release_managed(self._builder.load(slot), semantic_type)
    self._map_locals.clear()
    for slot, semantic_type in reversed(self._set_locals):
        self._release_managed(self._builder.load(slot), semantic_type)
    self._set_locals.clear()
    for slot, semantic_type in reversed(self._class_locals):
        self._release_managed(self._builder.load(slot), semantic_type)
    self._class_locals.clear()
    for slot, semantic_type in reversed(self._list_locals):
        self._release_managed(self._builder.load(slot), semantic_type)
    self._list_locals.clear()
    for slot, semantic_type in reversed(self._option_locals):
        value = self._builder.load(slot)
        if self._type_ops_contains_complex(semantic_type):
            self._release_typeops_value(value, semantic_type)
        else:
            self._release_managed(value, semantic_type)
    self._option_locals.clear()


def _emit_cps_frame_cleanup(self, statements, frame_type, captures, argument_count, semantic_types):
    pointer = ir.IntType(8).as_pointer()
    callback = ir.Function(
        self.module,
        ir.FunctionType(ir.VoidType(), (pointer,)),
        name=f".sigil.effect.finally.{len(self.module.globals)}",
    )
    callback.linkage = "private"
    saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
    self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
    self._locals, self._local_semantic_types = {}, {}
    try:
        frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
        zero = ir.Constant(ir.IntType(32), 0)
        for offset, (name, _) in enumerate(captures, start=2 + argument_count):
            self._locals[name] = self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), offset)))
            self._local_semantic_types[name] = semantic_types[name]
        self._emit_effect_cleanup(statements)
        self._builder.ret_void()
    finally:
        self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
    return callback


def _cps_joined_frame(self, join, frame):
    """Return the frame argument for a call of `join`.

    A function emitted inside a `try` that began after its frame was suspended runs that cleanup itself, next to what
    the frame runs when it is released. A frame suspended inside the `try` already holds all of it, so the call
    detaches it there and passes no frame: the function then runs every pending cleanup once.
    """
    if frame is None:
        return ir.Constant(ir.IntType(8).as_pointer(), None)
    if join in self._cps_cleanup_joins and not self._cps_unattached_cleanups.get(id(frame)):
        self._cps_clear_frame_cleanup(frame)
        return ir.Constant(ir.IntType(8).as_pointer(), None)
    return frame


def _cps_clear_frame_cleanup(self, frame):
    clear = self.module.globals.get("sigil_effect_frame_clear_cleanup") or ir.Function(
        self.module,
        ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
        name="sigil_effect_frame_clear_cleanup",
    )
    self._builder.call(clear, (frame,))


def _cps_enter_cleanup_scope(self, statements):
    """Record the variables that a `finally` sees, so that a block inside its `try` cannot hide them from it."""
    if statements:
        statements[0].metadata["cps_cleanup_scope"] = frozenset(self._locals)


def emit_try(self, statement, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue):
    self._cps_enter_cleanup_scope(statement.children[0].children)
    visible = self._locals.keys() | self._cps_try_variables(statement.value).keys()
    if suffix or on_fallthrough is not None or self._cps_catch is not None:
        pending_cleanups = self._cps_unattached_cleanups
        cleanup_key = id(parent_frame)
        previous_cleanups = pending_cleanups.get(cleanup_key, ())

        def finish_try(frame):
            if frame is not None:
                self._cps_clear_frame_cleanup(frame)
            self._emit_effect_cleanup(statement.children[0].children)

        def after_try(frame):
            self._locals, self._local_semantic_types = self._cps_outer_scope(visible)
            finish_try(frame)
            current = pending_cleanups.pop(cleanup_key, None)
            protected_catch, self._cps_catch = self._cps_catch, enclosing_catch
            if previous_cleanups:
                pending_cleanups[cleanup_key] = previous_cleanups
            try:
                self._emit_cps_sequence(
                    suffix,
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=None if cleanup is not None else frame,
                    on_break=on_break,
                    on_continue=on_continue,
                )
            finally:
                self._cps_catch = protected_catch
                if current is not None:
                    pending_cleanups[cleanup_key] = current

        def break_try(frame):
            finish_try(frame)
            on_break(None if cleanup is not None else frame)

        def continue_try(frame):
            finish_try(frame)
            (on_continue or on_fallthrough)(None if cleanup is not None else frame)

        enclosing_catch = self._cps_catch

        def catch_try(error, frame):
            finish_try(frame)
            enclosing_catch(error, None if cleanup is not None else frame)

        if parent_frame is not None:
            pending_cleanups[cleanup_key] = (*statement.children[0].children, *previous_cleanups)
        self._cps_catch = catch_try if enclosing_catch is not None else None
        try:
            self._emit_cps_sequence(
                statement.value,
                function,
                after_try,
                cleanup=[*statement.children[0].children, *(cleanup or ())],
                parent_frame=parent_frame,
                on_break=break_try if on_break is not None else None,
                on_continue=continue_try if on_fallthrough is not None else None,
            )
        finally:
            self._cps_catch = enclosing_catch
            if previous_cleanups:
                pending_cleanups[cleanup_key] = previous_cleanups
            else:
                pending_cleanups.pop(cleanup_key, None)
        return
    pending = self._cps_unattached_cleanups
    key = id(parent_frame)
    previous = pending.get(key, ())
    if parent_frame is not None:
        pending[key] = (*statement.children[0].children, *previous)
    try:
        self._emit_cps_sequence(
            statement.value,
            function,
            on_fallthrough,
            cleanup=[*statement.children[0].children, *(cleanup or ())],
            parent_frame=parent_frame,
            on_break=on_break,
            on_continue=on_continue,
        )
    finally:
        if previous:
            pending[key] = previous
        else:
            pending.pop(key, None)
