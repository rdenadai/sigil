"""Short-circuit lowering for optional members and coalescing in CPS sequences."""

from llvmlite import ir

from src.analyzer.types import (
    COMPLEX,
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


def _cps_safe_perform(self, expression):
    if expression.type != ASTType.SAFE_MEMBER_EXPRESSION or len(expression.children) != 2:
        return None
    receiver, call = expression.children
    result_type = self._node_semantic_type(expression)
    access = expression.metadata.get("safe_member_access")
    effectful_method = access is not None and self._cps_effectful_call(access) is not None
    defaults = call.metadata.get("bound_arguments", ())
    omitted = call.metadata.get("bound_argument_defaults", ())
    omitted_indices = [index for index, used in enumerate(omitted) if used]
    omitted_values = [defaults[index] for index in omitted_indices]
    effectful_defaults = [
        default
        for default in omitted_values
        if default.type == ASTType.PERFORM_EXPRESSION
        or self._cps_effectful_call(default) is not None
        or self._cps_normalized_operands(default) is not None
    ]
    effectful_default = bool(effectful_defaults)
    if effectful_default and any(
        not self._cps_supported_operation_result(self._node_semantic_type(default))
        or not (
            self._handle_computation_is_pure(default)
            or default.type == ASTType.PERFORM_EXPRESSION
            and all(self._handle_computation_is_pure(arg) for arg in default.children)
            or self._cps_effectful_call(default) is not None
            or self._cps_normalized_operands(default) is not None
        )
        for default in omitted_values
    ):
        return None
    if (
        not isinstance(result_type, OptionType)
        or not self._cps_supported_operation_result(result_type.inner)
        or not self._handle_computation_is_pure(receiver)
        or call.type != ASTType.CALL_EXPRESSION
        or not call.children
        and not effectful_default
        and not effectful_method
        or "bound_arguments" not in call.metadata
        or any(
            omitted
            and not effectful_default
            and (
                not self._handle_computation_is_pure(default)
                or not self._cps_scalar_type(self._node_semantic_type(default))
            )
            for default, omitted in zip(
                call.metadata.get("bound_arguments", ()), call.metadata.get("bound_argument_defaults", ())
            )
        )
    ):
        return None
    values = [
        arg.children[0] if arg.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} else arg
        for arg in call.children
    ]
    performed = [
        arg
        for arg in values
        if arg.type == ASTType.PERFORM_EXPRESSION
        or self._cps_effectful_call(arg) is not None
        or self._cps_normalized_operands(arg) is not None
    ]
    if (
        not performed
        and not effectful_default
        and not effectful_method
        or any(
            item.type == ASTType.PERFORM_EXPRESSION
            and (
                not self._cps_supported_operation_result(self._node_semantic_type(item))
                or not all(self._handle_computation_is_pure(arg) for arg in item.children)
            )
            for item in performed
        )
        or any(
            not (self._handle_computation_is_pure(arg) or self._cps_pure_record_literal(arg))
            or not self._cps_supported_operation_result(self._node_semantic_type(arg))
            for arg in values
            if all(arg is not item for item in performed)
        )
    ):
        return None
    return receiver, call, [*performed, *effectful_defaults, *([access] if effectful_method else [])]


def _cps_coalesce_payload_supported(self, semantic_type):
    """Report whether a coalescing payload survives suspension as an owned value."""
    return (
        self._cps_scalar_type(semantic_type)
        or semantic_type == COMPLEX
        or self._supported_managed_effect_type(semantic_type)
        or isinstance(
            semantic_type,
            (
                ArrayType,
                ClassType,
                CollectionType,
                GenericType,
                MapType,
                OptionType,
                RecordType,
                ResultType,
                TupleType,
                UnionType,
            ),
        )
        and self._cps_supported_operation_result(semantic_type)
    )


def _cps_coalesce_option(self, left):
    """Evaluate a coalescing operand and keep its option value owned.

    Non-identifier operands are bound to a local so the option payload stays
    owned across suspension and is released with the frame.
    """
    option_type = self._node_semantic_type(left)
    if left.type == ASTType.IDENTIFIER:
        return self._emit_expression(left)
    name = f".sigil.effect.coalesce.left.{len(self.module.globals)}"
    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
    reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
    for item in (binding, reference):
        self._synthetic_node_types[self._keep_synthetic_node(item)] = option_type
        self._analysis["node_types"][self._keep_synthetic_node(item)] = option_type
    self._emit_declaration(binding)
    return self._builder.load(self._locals[name])


def _cps_coalesce_fallback_supported(self, fallback):
    """Report whether a coalescing fallback can suspend while it is evaluated."""
    if self._cps_effectful_call(fallback) is not None:
        return True
    if fallback.type == ASTType.MATCH_EXPRESSION and self._cps_embedded_conditional(fallback):
        return True
    if fallback.type == ASTType.COALESCE_EXPRESSION:
        return all(
            self._handle_computation_is_pure(item) or self._cps_coalesce_fallback_supported(item)
            for item in fallback.children
        )
    performed = self._cps_performed_expression(fallback)
    if performed is not None:
        return all(self._handle_computation_is_pure(argument) for argument in performed.children)
    operands = self._cps_normalized_operands(fallback)
    if operands is None:
        return False
    prefixes, performed, suffix = operands
    return (
        self._cps_supported_operation_result(self._node_semantic_type(performed))
        and all(
            self._handle_computation_is_pure(item) or self._cps_coalesce_fallback_supported(item) for item in prefixes
        )
        and all(self._handle_computation_is_pure(item) for item in suffix)
    )


def _cps_coalesce_fallback_plan(self, template, fallback, position):
    """Plan the evaluation of a coalescing fallback.

    Returns None when the fallback performs no effect, otherwise a pair of
    (supported, statements). The statements are None when the fallback is
    emitted as a single expression.
    """
    if self._cps_effectful_call(fallback) is not None:
        if template.type == ASTType.RETURN_STATEMENT:
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[fallback], token=template.token)
            statements = self._cps_normalize_statement(returned, position)
            return statements is not None, statements
        return True, None
    if (
        fallback.type == ASTType.MATCH_EXPRESSION
        and self._cps_embedded_conditional(fallback)
        or fallback.type == ASTType.COALESCE_EXPRESSION
        and self._cps_coalesce_fallback_supported(fallback)
        and not self._handle_computation_is_pure(fallback)
    ):
        candidate = ASTNode(template.type, template.value, [fallback], template.token, dict(template.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(candidate)] = self._node_semantic_type(template)
        self._analysis["node_types"][self._keep_synthetic_node(candidate)] = self._node_semantic_type(template)
        return True, self._cps_normalize_statement(candidate, position) or [candidate]
    performed = self._cps_performed_expression(fallback)
    if performed is None and self._cps_normalized_operands(fallback) is None:
        return None
    if performed is not None:
        return True, None
    candidate = ASTNode(template.type, template.value, [fallback], template.token, dict(template.metadata))
    self._synthetic_node_types[self._keep_synthetic_node(candidate)] = self._node_semantic_type(template)
    self._analysis["node_types"][self._keep_synthetic_node(candidate)] = self._node_semantic_type(template)
    statements = self._cps_normalize_statement(candidate, position)
    return statements is not None, statements


def _emit_coalesce_binding(
    self,
    statement,
    suffix,
    left,
    fallback,
    fallback_statements,
    function,
    on_fallthrough,
    cleanup,
    parent_frame,
    on_break,
    on_continue,
    pending_join_tails,
):
    pointer = ir.IntType(8).as_pointer()
    option = self._cps_coalesce_option(left)
    some = self._builder.function.append_basic_block("coalesce_binding_some")
    none = self._builder.function.append_basic_block("coalesce_binding_none")
    self._builder.cbranch(self._builder.extract_value(option, 0), some, none)
    saved_locals = self._locals.copy()
    saved_types = self._local_semantic_types.copy()
    tracking = self._save_managed_tracking()
    self._builder.position_at_end(some)
    value = self._builder.extract_value(option, 1)
    kind = self._node_semantic_type(statement)
    if self._type_ops_contains_complex(kind):
        value = self._acquire_value(value, kind)
    elif self._cps_owned_value_type(kind):
        self._retain_managed(value, kind)
    slot = self._entry_alloca(value.type, statement.value.name)
    self._builder.store(value, slot)
    self._locals[statement.value.name] = slot
    self._local_semantic_types[statement.value.name] = kind
    self._track_managed_local(slot, kind)
    names = None
    if (
        on_fallthrough is None
        and on_break is None
        and on_continue is None
        and cleanup is None
        and not getattr(self, "_cps_unattached_cleanups", {}).get(id(parent_frame))
    ):
        names = self._cps_straight_tail_names(suffix)
    pending_tails = None
    if names is not None:
        pending_tails = [] if pending_join_tails is None else pending_join_tails
    quiet = self._cps_quiet_loop
    tail, names = self._emit_cps_conditional_tail(
        suffix,
        function,
        on_fallthrough,
        cleanup,
        parent_frame,
        on_break,
        on_continue,
        names=names,
        pending_tails=pending_tails,
        quiet=quiet,
    )

    def after_binding(frame):
        arguments = (frame if frame is not None else ir.Constant(pointer, None),) + tuple(
            self._locals[name] for name in names
        )
        self._cps_return_join(tail, arguments, frame, quiet)

    after_binding(parent_frame)
    self._locals, self._local_semantic_types = saved_locals, saved_types
    self._restore_managed_tracking(tracking)
    self._builder.position_at_end(none)
    if fallback_statements is None:
        resumed = ASTNode(statement.type, statement.value, [fallback], statement.token, dict(statement.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(resumed)] = self._node_semantic_type(statement)
        self._analysis["node_types"][self._keep_synthetic_node(resumed)] = self._node_semantic_type(statement)
        fallback_statements = [resumed]
    self._emit_cps_sequence(
        fallback_statements,
        function,
        after_binding,
        cleanup=cleanup,
        parent_frame=parent_frame,
        on_break=on_break,
        on_continue=on_continue,
    )
    if pending_tails is not None and pending_join_tails is None:
        while pending_tails:
            pending_tails.pop()()


def _emit_safe_member(
    self,
    statement,
    suffix,
    expression,
    coalesce,
    safe,
    function,
    on_fallthrough,
    cleanup,
    parent_frame,
    on_break,
    on_continue,
    pending_join_tails,
):
    pointer = ir.IntType(8).as_pointer()
    outcome_type = function.function_type.return_type
    binding = statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
    pending_tails = None
    if binding:
        binding_name = statement.value.name
        result_slot_name = f".sigil.effect.safe.result.{len(self.module.globals)}"
        kind = self._node_semantic_type(statement)
        slot = self._entry_alloca(self._llvm_type(kind), result_slot_name)
        self._builder.store(ir.Constant(self._llvm_type(kind), None), slot)
        previous_locals, previous_types = self._locals, self._local_semantic_types
        self._locals = {**previous_locals, binding_name: slot}
        self._local_semantic_types = {**previous_types, binding_name: kind}
        try:
            live = None
            if (
                on_fallthrough is None
                and on_break is None
                and on_continue is None
                and cleanup is None
                and not getattr(self, "_cps_unattached_cleanups", {}).get(id(parent_frame))
            ):
                live = self._cps_straight_tail_names(suffix)
            if live is not None:
                pending_tails = [] if pending_join_tails is None else pending_join_tails
            quiet = self._cps_quiet_loop
            tail, names = self._emit_cps_conditional_tail(
                suffix,
                function,
                on_fallthrough,
                cleanup,
                parent_frame,
                on_break,
                on_continue,
                names=live,
                pending_tails=pending_tails,
                quiet=quiet,
            )
        finally:
            self._locals, self._local_semantic_types = previous_locals, previous_types
        self._locals[result_slot_name] = slot
        self._local_semantic_types[result_slot_name] = kind
        self._track_managed_local(slot, kind)

        def after_safe(frame):
            arguments = (frame if frame is not None else ir.Constant(pointer, None),) + tuple(
                self._locals[result_slot_name if name == binding_name else name] for name in names
            )
            self._cps_return_join(tail, arguments, frame, quiet)

    receiver, call, performed = safe
    receiver_type = self._node_semantic_type(receiver)
    receiver_name = f".sigil.effect.safe.receiver.{len(self.module.globals)}"
    receiver_binding = ASTNode(
        ASTType.VARIABLE_DECLARATION, ASTDeclaration(receiver_name, None), [receiver], receiver.token
    )
    receiver_ref = ASTNode(ASTType.IDENTIFIER, receiver_name, token=receiver.token)
    for item in (receiver_binding, receiver_ref):
        self._synthetic_node_types[self._keep_synthetic_node(item)] = receiver_type
        self._analysis["node_types"][self._keep_synthetic_node(item)] = receiver_type
    self._emit_declaration(receiver_binding)
    option = self._builder.load(self._locals[receiver_name])
    some = self._builder.function.append_basic_block("safe_effect_some")
    none = self._builder.function.append_basic_block("safe_effect_none")
    self._builder.cbranch(self._builder.extract_value(option, 0), some, none)
    tracking = self._save_managed_tracking()
    self._builder.position_at_end(none)
    if binding:
        after_safe(parent_frame)
    elif coalesce is None:
        self._emit_cps_sequence_return(
            ir.Constant(self._llvm_type(self._node_semantic_type(expression)), None),
            expression,
            cleanup,
            parent_frame,
            outcome_type,
        )
    else:
        self._emit_cps_sequence(
            [ASTNode(ASTType.RETURN_STATEMENT, children=[coalesce.children[1]])],
            function,
            cleanup=cleanup,
            parent_frame=parent_frame,
        )
    self._restore_managed_tracking(tracking)
    self._builder.position_at_end(some)
    name = f".sigil.effect.safe.argument.{len(self.module.globals)}"
    prefix = []
    arguments = []
    last_perform = performed[-1]
    past_performs = False
    for source in call.children:
        child = source.children[0] if source.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} else source
        pure_record = self._cps_pure_record_literal(child)
        original_child = child
        if pure_record:
            child = ASTNode(
                child.type,
                child.value,
                list(child.children),
                child.token,
                {**child.metadata, "cps_pure_record": True},
            )
            self._synthetic_node_types[self._keep_synthetic_node(child)] = self._node_semantic_type(original_child)
            self._analysis["node_types"][self._keep_synthetic_node(child)] = self._node_semantic_type(original_child)
        if past_performs:
            replacement = child
        else:
            prefix_name = f"{name}.prefix.{len(prefix)}"
            prefix_binding = ASTNode(
                ASTType.VARIABLE_DECLARATION,
                ASTDeclaration(prefix_name, None),
                [child],
                child.token,
            )
            prefix_ref = ASTNode(ASTType.IDENTIFIER, prefix_name, token=child.token)
            for item in (prefix_binding, prefix_ref):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(child)
                self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(child)
            if (
                child.type != ASTType.PERFORM_EXPRESSION
                and self._cps_effectful_call(child) is None
                and not pure_record
                and not self._handle_computation_is_pure(child)
            ):
                normalized = self._cps_normalize_statement(prefix_binding, prefix_name)
                if normalized is None:
                    raise self._error("Cannot normalize effectful optional method argument")
                prefix.extend(normalized)
            else:
                prefix.append(prefix_binding)
            replacement = prefix_ref
            if original_child is last_perform:
                past_performs = True
        if source.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
            replacement = ASTNode(source.type, source.value, [replacement], source.token, dict(source.metadata))
            self._synthetic_node_types[self._keep_synthetic_node(replacement)] = self._node_semantic_type(source)
            self._analysis["node_types"][self._keep_synthetic_node(replacement)] = self._node_semantic_type(source)
        arguments.append(replacement)
    call_metadata = dict(call.metadata)
    omitted = call_metadata.get("bound_argument_defaults", ())
    effectful_defaults = [
        index
        for index, used in enumerate(omitted)
        if used and any(call_metadata["bound_arguments"][index] is item for item in performed)
    ]
    if effectful_defaults:
        parameter_names = call_metadata.get("bound_argument_names", ())
        kinds = call_metadata["bound_argument_types"]
        indices = list(call_metadata.get("bound_argument_source_indices", range(len(call.children))))
        renamed = {}
        staged_arguments = []
        offset = 0
        for source in arguments:
            if source.type == ASTType.SPREAD_EXPRESSION:
                tuple_type = self._node_semantic_type(source)
                spread_indices = indices[offset : offset + len(tuple_type.elements)]
                projected, references = self._cps_method_spread_bindings(
                    source.children[0], spread_indices, kinds, f"{name}.spread.{offset}"
                )
                prefix.extend(projected)
                staged_arguments.extend(references)
                for parameter_index, reference in zip(spread_indices, references, strict=True):
                    renamed[parameter_names[parameter_index]] = reference.value
                offset += len(spread_indices)
            else:
                parameter_index = indices[offset]
                conversion, reference = self._cps_coerce_argument_binding(
                    source.children[0] if source.type == ASTType.NAMED_ARGUMENT else source,
                    kinds[parameter_index],
                )
                if conversion is not None:
                    prefix.append(conversion)
                staged_arguments.append(reference)
                renamed[parameter_names[parameter_index]] = reference.value
                offset += 1
        arguments = staged_arguments
        if any(
            node.value == "self" and node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            for index, used in enumerate(omitted)
            if used
            for node in self._nodes([call_metadata["bound_arguments"][index]])
        ):
            self_name = f"{name}.self"
            self_value = self._builder.extract_value(option, 1)
            self_type = receiver_type.inner
            self_slot = self._entry_alloca(self_value.type, self_name)
            self._retain_managed(self_value, self_type)
            self._builder.store(self_value, self_slot)
            self._locals[self_name] = self_slot
            self._local_semantic_types[self_name] = self_type
            self._track_managed_local(self_slot, self_type)
            renamed["self"] = self_name
        for default_index, used in enumerate(omitted):
            if not used:
                continue
            default = call_metadata["bound_arguments"][default_index]
            default = self._rename_parent_parameter(default, renamed)
            default_name = f"{name}.default.{default_index}"
            default_binding = ASTNode(
                ASTType.VARIABLE_DECLARATION, ASTDeclaration(default_name, None), [default], default.token
            )
            default_ref = ASTNode(ASTType.IDENTIFIER, default_name, token=default.token)
            for item in (default_binding, default_ref):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(default)
                self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(default)
            if (
                default.type != ASTType.PERFORM_EXPRESSION
                and self._cps_effectful_call(default) is None
                and not self._handle_computation_is_pure(default)
            ):
                normalized = self._cps_normalize_statement(default_binding, default_name)
                if normalized is None:
                    raise self._error("Cannot normalize effectful optional method default")
                prefix.extend(normalized)
            else:
                prefix.append(default_binding)
            arguments.append(default_ref)
            indices.append(default_index)
            renamed[parameter_names[default_index]] = default_name
        call_metadata["bound_argument_defaults"] = [False] * len(omitted)
        call_metadata["bound_argument_source_indices"] = indices
    indices = call_metadata.get("bound_argument_source_indices", range(len(arguments)))
    bound = list(call_metadata["bound_arguments"])
    offset = 0
    for source in arguments:
        if source.type == ASTType.SPREAD_EXPRESSION:
            offset += len(self._node_semantic_type(source).elements)
        else:
            bound[indices[offset]] = source.children[0] if source.type == ASTType.NAMED_ARGUMENT else source
            offset += 1
    call_metadata["bound_arguments"] = bound
    rewritten_call = ASTNode(call.type, call.value, arguments, call.token, call_metadata)
    self._synthetic_node_types[self._keep_synthetic_node(rewritten_call)] = self._node_semantic_type(call)
    self._analysis["node_types"][self._keep_synthetic_node(rewritten_call)] = self._node_semantic_type(call)
    access = expression.metadata["safe_member_access"]
    rewritten_access = ASTNode(access.type, access.value, [rewritten_call], access.token, dict(access.metadata))
    self._synthetic_node_types[self._keep_synthetic_node(rewritten_access)] = self._node_semantic_type(access)
    self._analysis["node_types"][self._keep_synthetic_node(rewritten_access)] = self._node_semantic_type(access)
    rewritten = ASTNode(
        expression.type,
        expression.value,
        [receiver_ref, rewritten_call],
        expression.token,
        {**expression.metadata, "safe_member_access": rewritten_access},
    )
    self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(expression)
    self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(expression)
    if self._cps_effectful_call(rewritten_access) is not None:
        self_name = f"{name}.self"
        if self_name not in self._locals:
            self_value = self._builder.extract_value(option, 1)
            self_type = receiver_type.inner
            self_slot = self._entry_alloca(self_value.type, self_name)
            self._retain_managed(self_value, self_type)
            self._builder.store(self_value, self_slot)
            self._locals[self_name] = self_slot
            self._local_semantic_types[self_name] = self_type
            self._track_managed_local(self_slot, self_type)
        method = ASTNode(access.type, self_name, [rewritten_call], access.token, dict(access.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(method)] = self._node_semantic_type(access)
        self._analysis["node_types"][self._keep_synthetic_node(method)] = self._node_semantic_type(access)
        result_name = f"{name}.result"
        result = ASTNode(ASTType.IDENTIFIER, result_name, token=expression.token)
        result_binding = ASTNode(
            ASTType.VARIABLE_DECLARATION, ASTDeclaration(result_name, None), [method], expression.token
        )
        for item in (result, result_binding):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
            self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(expression)
        prefix.append(result_binding)
        rewritten = result
    if coalesce is not None:
        rewritten = ASTNode(
            coalesce.type,
            coalesce.value,
            [rewritten, coalesce.children[1]],
            coalesce.token,
            dict(coalesce.metadata),
        )
        self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(coalesce)
        self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(coalesce)
    if binding:
        target = ASTNode(ASTType.IDENTIFIER, result_slot_name, token=statement.token)
        self._synthetic_node_types[self._keep_synthetic_node(target)] = kind
        self._analysis["node_types"][self._keep_synthetic_node(target)] = kind
        final = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[target, rewritten])
    else:
        final = ASTNode(ASTType.RETURN_STATEMENT, children=[rewritten])
    self._emit_cps_sequence(
        [*prefix, final],
        function,
        after_safe if binding else None,
        cleanup=cleanup,
        parent_frame=parent_frame,
    )
    if pending_tails is not None and pending_join_tails is None:
        while pending_tails:
            pending_tails.pop()()


def emit_optional_stage(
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
    """Lower short-circuiting optional expressions before general statement dispatch."""
    coalesce_position = f"coalesce.{index}"
    if (
        statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
        and statement.children
        and statement.children[0].type == ASTType.COALESCE_EXPRESSION
    ):
        left, fallback = statement.children[0].children
        plan = self._cps_coalesce_fallback_plan(statement, fallback, coalesce_position)
        if plan is not None and plan[0]:
            _emit_coalesce_binding(
                self,
                statement,
                statements[index + 1 :],
                left,
                fallback,
                plan[1],
                function,
                on_fallthrough,
                cleanup,
                parent_frame,
                on_break,
                on_continue,
                pending_join_tails,
            )
            return True
    expression = (
        statement.children[0]
        if statement.type in {ASTType.RETURN_STATEMENT, ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
        and statement.children
        else None
    )
    coalesce = (
        expression
        if statement.type == ASTType.RETURN_STATEMENT
        and expression is not None
        and expression.type == ASTType.COALESCE_EXPRESSION
        else None
    )
    safe_expression = coalesce.children[0] if coalesce is not None else expression
    if safe_expression is not None and (safe := self._cps_safe_perform(safe_expression)) is not None:
        _emit_safe_member(
            self,
            statement,
            statements[index + 1 :],
            safe_expression,
            coalesce,
            safe,
            function,
            on_fallthrough,
            cleanup,
            parent_frame,
            on_break,
            on_continue,
            pending_join_tails,
        )
        return True
    if (
        statement.type == ASTType.RETURN_STATEMENT
        and statement.children
        and statement.children[0].type == ASTType.COALESCE_EXPRESSION
        and (plan := self._cps_coalesce_fallback_plan(statement, statement.children[0].children[1], coalesce_position))
        is not None
    ):
        outcome_type = function.function_type.return_type
        expression = statement.children[0]
        left, fallback = expression.children
        supported, fallback_statements = plan
        if not supported:
            raise self._error("Continuation lowering is required for effectful coalescing")
        option = self._cps_coalesce_option(left)
        some = self._builder.function.append_basic_block("coalesce_some")
        none = self._builder.function.append_basic_block("coalesce_none")
        self._builder.cbranch(self._builder.extract_value(option, 0), some, none)
        tracking = self._save_managed_tracking()
        self._builder.position_at_end(some)
        value = self._builder.extract_value(option, 1)
        payload_type = self._node_semantic_type(expression)
        if self._cps_owned_value_type(payload_type):
            self._retain_managed(value, payload_type)
        self._emit_cps_sequence_return(value, expression, cleanup, parent_frame, outcome_type)
        self._restore_managed_tracking(tracking)
        self._builder.position_at_end(none)
        if fallback_statements is None:
            fallback_statements = [ASTNode(ASTType.RETURN_STATEMENT, children=[fallback])]
        self._emit_cps_sequence(
            fallback_statements,
            function,
            cleanup=cleanup,
            parent_frame=parent_frame,
        )
        return True
    return False
