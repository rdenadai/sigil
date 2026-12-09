"""Managed outcomes for effectful Callable execution."""

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol, FunctionSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    ArrayType,
    INT32,
    INT64,
    NONE,
    STRING,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    OptionType,
    ProtocolType,
    RangeType,
    RecordType,
    ResultType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTType


class ManagedCPSCodegenMixin:
    def _cps_union_supported(self, semantic_type):
        return all(
            member in {BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
            or self._union_member_managed_handle(member)
            for member in semantic_type.members
        )

    def _cps_scalar_type(self, semantic_type):
        if semantic_type is None:
            return False
        if self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        return semantic_type == NONE or isinstance(
            self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType)
        )

    def _cps_complex_result_variant(self, semantic_type):
        return (
            semantic_type in {COMPLEX, STRING}
            or self._cps_scalar_type(semantic_type)
            or isinstance(semantic_type, OptionType)
            and self._cps_complex_aggregate_member(semantic_type)
            or isinstance(semantic_type, UnionType)
            and self._cps_union_supported(semantic_type)
            or isinstance(semantic_type, (TupleType, RecordType, CollectionType, MapType))
            and self._cps_supported_operation_result(semantic_type)
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, RecordType)
            and self._cps_supported_operation_result(semantic_type)
        )

    def _cps_complex_aggregate_member(self, kind):
        if isinstance(kind, OptionType):
            kind = kind.inner
            return (
                kind in {COMPLEX, STRING}
                or self._cps_scalar_type(kind)
                or isinstance(kind, OptionType)
                and self._cps_complex_aggregate_member(kind)
                or isinstance(kind, (TupleType, RecordType, ResultType))
                and self._cps_supported_operation_result(kind)
                or isinstance(kind, GenericType)
                and isinstance(kind.base, RecordType)
                and self._cps_supported_operation_result(kind)
                or isinstance(kind, CollectionType)
                and kind.name.startswith(("list[", "set["))
                or isinstance(kind, MapType)
                or isinstance(kind, UnionType)
                and self._cps_union_supported(kind)
            )
        return (
            kind in {COMPLEX, STRING}
            or self._cps_scalar_type(kind)
            or isinstance(kind, TupleType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, RecordType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, GenericType)
            and isinstance(kind.base, RecordType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, ResultType)
            and all(self._cps_complex_result_variant(variant) for variant in (kind.success, kind.error))
            or isinstance(kind, CollectionType)
            and kind.name.startswith(("list[", "set["))
            or isinstance(kind, MapType)
            or isinstance(kind, UnionType)
            and self._cps_union_supported(kind)
        )

    def _cps_runtime_result_type(self, semantic_type):
        return (
            self._cps_scalar_type(semantic_type)
            or semantic_type == COMPLEX
            or isinstance(semantic_type, OptionType)
            and semantic_type.inner == COMPLEX
            or isinstance(semantic_type, OptionType)
            and (
                isinstance(semantic_type.inner, (OptionType, TupleType, RecordType, ResultType))
                or isinstance(semantic_type.inner, GenericType)
                and isinstance(semantic_type.inner.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type.inner)
            and self._cps_supported_operation_result(semantic_type.inner)
            or isinstance(semantic_type, TupleType)
            and self._type_ops_contains_complex(semantic_type)
            and all(self._cps_complex_aggregate_member(kind) for kind in semantic_type.elements)
            or (
                isinstance(semantic_type, RecordType)
                or isinstance(semantic_type, GenericType)
                and isinstance(semantic_type.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type)
            and all(
                self._cps_complex_aggregate_member(kind)
                for kind in self._record_field_types.get(self._record_layout_name(semantic_type), {}).values()
            )
            or isinstance(semantic_type, UnionType)
            and self._cps_union_supported(semantic_type)
            or isinstance(semantic_type, ResultType)
            and all(self._cps_complex_result_variant(kind) for kind in (semantic_type.success, semantic_type.error))
            or isinstance(semantic_type, (OptionType, ResultType))
            and not self._cps_contains_unsupported_value(semantic_type)
        )

    def _cps_contains_unsupported_value(self, semantic_type):
        if semantic_type == COMPLEX:
            return True
        if isinstance(semantic_type, UnionType):
            return not self._cps_union_supported(semantic_type)
        if isinstance(semantic_type, OptionType):
            return self._cps_contains_unsupported_value(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return any(
                self._cps_contains_unsupported_value(variant)
                for variant in (semantic_type.success, semantic_type.error)
            )
        if isinstance(semantic_type, TupleType):
            return any(self._cps_contains_unsupported_value(element) for element in semantic_type.elements)
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            fields = self._record_field_types.get(self._record_layout_name(semantic_type), {})
            return any(self._cps_contains_unsupported_value(field) for field in fields.values())
        return False

    def _cps_supported_operation_result(self, semantic_type):
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        if isinstance(semantic_type, ResultType) and all(
            self._cps_complex_result_variant(kind) for kind in (semantic_type.success, semantic_type.error)
        ):
            return True
        if (
            isinstance(semantic_type, OptionType)
            and (
                isinstance(semantic_type.inner, (OptionType, TupleType, RecordType, ResultType))
                or isinstance(semantic_type.inner, GenericType)
                and isinstance(semantic_type.inner.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type.inner)
        ):
            return self._cps_supported_operation_result(semantic_type.inner)
        if isinstance(semantic_type, TupleType) and all(
            self._cps_complex_aggregate_member(kind) for kind in semantic_type.elements
        ):
            return True
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            fields = self._record_field_types.get(self._record_layout_name(semantic_type), {})
            if fields and all(self._cps_complex_aggregate_member(kind) for kind in fields.values()):
                return True
        if (
            self._cps_contains_unsupported_value(semantic_type)
            and semantic_type != COMPLEX
            and not (isinstance(semantic_type, OptionType) and semantic_type.inner == COMPLEX)
            and not (isinstance(semantic_type, UnionType) and self._cps_union_supported(semantic_type))
        ):
            return False
        return (
            semantic_type == COMPLEX
            or isinstance(semantic_type, OptionType)
            and semantic_type.inner == COMPLEX
            or self._cps_runtime_result_type(semantic_type)
            or self._cps_managed_result_type(semantic_type)
        )

    def _cps_owned_value_type(self, semantic_type):
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        return self._cps_managed_result_type(semantic_type) or self._managed_value_needs_traversal(semantic_type)

    def _cps_frame_has_managed_values(self, kinds):
        return any(
            self._managed_runtime(kind, "retain") is not None
            or self._managed_value_needs_traversal(kind)
            or self._type_ops_contains_complex(kind)
            for kind in kinds
        )

    def _cps_managed_result_type(self, semantic_type):
        if self._cps_contains_unsupported_value(semantic_type):
            return False
        return (
            isinstance(semantic_type, (RecordType, TupleType))
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, (ClassType, RecordType, ProtocolType))
            or self._supported_managed_effect_type(semantic_type)
            or isinstance(
                semantic_type,
                (
                    ArrayType,
                    ClassType,
                    CollectionType,
                    FunctionType,
                    IteratorType,
                    JunctionType,
                    MapType,
                    ProtocolType,
                    RangeType,
                ),
            )
            and self._managed_runtime(semantic_type, "retain") is not None
        )

    def _cps_retain_resumed_argument(self, value, semantic_type, argument):
        if self._type_ops_contains_complex(semantic_type):
            return
        if argument.metadata.get("owned_typeops_result"):
            self._forget_expression_temporary(value)
        elif self._cps_owned_value_type(semantic_type) and self._effect_value_is_borrowed_as(argument, semantic_type):
            self._retain_managed(value, semantic_type)

    def _emit_managed_template_entry(self, node, function, signature):
        if (
            signature.returns != STRING
            or signature.parameters != (STRING,)
            or len(node.value.params) != 1
            or len(node.children) != 1
        ):
            return False
        statements = node.children
        cleanup = ()
        if node.children[0].type == ASTType.TRY_STATEMENT:
            protected = node.children[0]
            if len(protected.children) != 1 or protected.children[0].type != ASTType.FINALLY_CLAUSE:
                return False
            statements = protected.value
            cleanup = protected.children[0].children
            if any(
                statement.type != ASTType.CALL_EXPRESSION
                or not self._handle_computation_is_pure(statement)
                or self._node_semantic_type(statement) != NONE
                or any(child.type == ASTType.IDENTIFIER for child in self._nodes(statement))
                for statement in cleanup
            ):
                return False
        if (
            len(statements) != 2
            or statements[0].type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or statements[1].type != ASTType.RETURN_STATEMENT
            or not statements[1].children
        ):
            return False
        binding, returned = statements
        perform = binding.children[0]
        template = returned.children[0]
        label = node.value.params[0].name
        if (
            perform.type != ASTType.PERFORM_EXPRESSION
            or perform.children
            or self._node_semantic_type(perform) != INT32
            or template.type != ASTType.STRING_TEMPLATE
            or self._node_semantic_type(template) != STRING
            or any(
                child.type not in {ASTType.IDENTIFIER, ASTType.STRING_LITERAL}
                or child.type == ASTType.IDENTIFIER
                and child.value not in {label, binding.value.name}
                for child in template.children
            )
        ):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(STRING)
        callback = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, ir.IntType(32))),
            name=f"{function.name}.effect.resume",
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            frame_type = ir.LiteralStructType((pointer, pointer, pointer))
            frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
            captured = self._builder.gep(frame, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)))
            picked = self._entry_alloca(ir.IntType(32), binding.value.name)
            self._builder.store(callback.args[1], picked)
            self._locals[label] = captured
            self._local_semantic_types[label] = STRING
            self._locals[binding.value.name] = picked
            self._local_semantic_types[binding.value.name] = INT32
            value = self._emit_expression(template)
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), value, 1))
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            frame = self._effect_step_request(
                perform, callback, function.args[1], capture_types=(STRING,), cleanup=cleanup
            )
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, frame, 2))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        return True

    def _emit_managed_frame_cleanup(self, release, statements, name):
        cleanup = self._emit_runtime_cleanup_callback(statements)
        combined = ir.Function(self.module, release.function_type, name=f"{name}.cleanup")
        combined.linkage = "private"
        saved_builder = self._builder
        self._builder = ir.IRBuilder(combined.append_basic_block("entry"))
        try:
            self._builder.call(cleanup, (combined.args[0],))
            self._builder.call(release, (combined.args[0],))
            self._builder.ret_void()
        finally:
            self._builder = saved_builder
        return combined

    def _emit_recursive_managed_handle(
        self, node, *, propagate_unmatched=False, propagate_clause=False, shared_environment=None
    ):
        result_type = self._node_semantic_type(node)
        if self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        if not self._cps_managed_result_type(result_type):
            return None
        signature = self._runtime_cps_signature(node.children[0])
        if signature is None:
            return None
        captures = self._cps_outer_handler_captures(node) if shared_environment is None else shared_environment[2]
        outer_names = {name for name, _, _ in captures}
        argument_types = None
        operation_types = {}
        layouts = {}
        mixed_arguments = False
        if propagate_unmatched:
            for name in signature.effects - {"Blocking"}:
                effect = self._effect_symbol(name)
                if not isinstance(effect, EffectSymbol) or any(
                    not self._cps_supported_operation_result(operation[1]) for operation in effect.operations.values()
                ):
                    return None
                for operation, (parameters, returned) in effect.operations.items():
                    current = tuple(self._llvm_type(parameter) for parameter in parameters)
                    operation_types[(name, operation)] = self._result_payload_llvm_type(returned)
                    layouts[(name, operation)] = (self._result_payload_llvm_type(returned), current)
                    if argument_types is not None and current != argument_types:
                        mixed_arguments = True
                    if argument_types is None:
                        argument_types = current
        clauses = node.children[1:]
        for clause in clauses:
            if not clause.children:
                return None
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            operation_signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
            if operation_signature is None or not self._cps_supported_operation_result(operation_signature[1]):
                return None
            if clause.value[2]:
                if any(
                    parameter == NONE or not self._cps_supported_operation_result(parameter)
                    for parameter in operation_signature[0]
                ):
                    return None
            if self._cps_clause_requires_stage(clause, signature, propagate_unmatched):
                continue
            locals_in_clause = set(clause.value[2]) | outer_names
            owned_names = set()
            for index, statement in enumerate(clause.children):
                if statement.type == ASTType.CONDITIONAL_STATEMENT:
                    if (
                        index != 0
                        or len(clause.children) != 1
                        or not self._cps_clause_conditional_supported(statement, result_type, operation_signature[1])
                    ):
                        return None
                    continue
                if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    action = statement.children[0]
                    if action.type != ASTType.RESUME_EXPRESSION and (
                        not self._handle_computation_is_pure(action) or self._node_semantic_type(action) != result_type
                    ):
                        return None
                    locals_in_clause.add(statement.value.name)
                    owned_names.add(statement.value.name)
                elif statement.type == ASTType.RETURN_STATEMENT and statement.children:
                    action = statement.children[0]
                elif self._cps_clause_scalar_assignment(statement):
                    continue
                elif (
                    statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    and statement.children[0].type == ASTType.IDENTIFIER
                    and statement.children[0].value in owned_names
                    and self._handle_computation_is_pure(statement.children[1])
                    and self._node_semantic_type(statement.children[1]) == result_type
                ):
                    if any(
                        child.type == ASTType.IDENTIFIER and child.value not in locals_in_clause
                        for child in self._nodes(statement.children[1])
                    ):
                        return None
                    continue
                elif statement.type == ASTType.CALL_EXPRESSION and (
                    self._cps_cleanup_expression_is_synchronous(statement)
                    or statement.value == "print"
                    and self._is_builtin_call("print", statement)
                    and all(self._handle_computation_is_pure(child) for child in statement.children)
                ):
                    if any(
                        child.type == ASTType.IDENTIFIER and child.value not in locals_in_clause
                        for child in self._nodes(statement)
                    ):
                        return None
                    continue
                else:
                    action = statement
                expression = (
                    action.children[0]
                    if action.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
                    else action
                )
                expected_type = operation_signature[1] if action.type == ASTType.RESUME_EXPRESSION else result_type
                expression_names = locals_in_clause | (
                    {parameter.name for parameter in expression.value.params}
                    if expression.type == ASTType.LAMBDA_EXPRESSION
                    else set()
                )
                if (
                    action.type not in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
                    and statement.type != ASTType.RETURN_STATEMENT
                    or not self._handle_computation_is_pure(expression)
                    or self._node_semantic_type(expression) != expected_type
                    and not (
                        isinstance(expected_type, FunctionType)
                        and isinstance(self._node_semantic_type(expression), FunctionType)
                        and self._llvm_type(self._node_semantic_type(expression)) == self._llvm_type(expected_type)
                        or self._protocol_value_type(expected_type)
                        or self._cps_clause_value_supported(expression, expected_type)
                    )
                    or expression.type == ASTType.IDENTIFIER
                    and expression.value not in locals_in_clause
                    and not isinstance(expression.metadata.get("resolved_symbol"), FunctionSymbol)
                    or any(
                        child.type == ASTType.IDENTIFIER
                        and child.value not in expression_names
                        and not isinstance(child.metadata.get("resolved_symbol"), FunctionSymbol)
                        for child in self._nodes(expression)
                    )
                ):
                    return None
        step = self._emit_expression(node.children[0])
        outcome_type = self._effect_outcome_type(result_type)
        if step.type != outcome_type:
            return None
        pointer = ir.IntType(8).as_pointer()
        if shared_environment is None:
            environment, layout = self._cps_handler_environment(captures)
        else:
            environment, layout, _ = shared_environment
        runner = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (outcome_type, pointer) if captures else (outcome_type,)),
            name=f".sigil.effect.run.managed.{len(self.module.globals)}",
        )
        runner.linkage = "private"
        boundary = self._cps_handler_boundary(runner) if propagate_unmatched or propagate_clause else None
        saved_builder = self._builder
        saved_locals = self._locals
        saved_types = self._local_semantic_types
        previous_shared_handler = getattr(self, "_cps_shared_handler", None)
        self._cps_shared_handler = (layout, captures) if shared_environment is not None else None
        self._builder = ir.IRBuilder(runner.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            self._cps_restore_handler_captures(runner, layout, captures)
            if shared_environment is not None:
                self._cps_shared_handler = (
                    layout,
                    {name: (index, self._locals[name]) for index, (name, _, _) in enumerate(captures)},
                )
            tag = self._builder.extract_value(runner.args[0], 0)
            complete = self._builder.or_(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)),
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)),
            )
            done = runner.append_basic_block("done")
            pending = runner.append_basic_block("pending")
            invalid = runner.append_basic_block("unhandled")
            self._builder.cbranch(complete, done, pending)
            self._builder.position_at_end(done)
            self._builder.ret(runner.args[0])
            self._builder.position_at_end(pending)
            active = runner.append_basic_block("active")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), active, invalid
            )
            self._builder.position_at_end(active)
            request = self._builder.extract_value(runner.args[0], 2)
            request_type = ir.LiteralStructType((pointer, pointer))
            frame = self._builder.bitcast(request, request_type.as_pointer())
            zero = ir.Constant(ir.IntType(32), 0)
            operation = self._builder.load(self._builder.gep(frame, (zero, zero)))
            callback = self._builder.load(self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), 1))))
            strcmp = self.module.globals.get("strcmp") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
            )
            clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
            )
            release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
            )
            for clause in clauses:
                effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
                callback_type = ir.FunctionType(
                    outcome_type, (pointer, self._result_payload_llvm_type(effect.operations[clause.value[1]][1]))
                )
                expected = self._effect_operation_name(
                    str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1])
                )
                same = self._builder.icmp_signed(
                    "==", self._builder.call(strcmp, (operation, expected)), ir.Constant(ir.IntType(32), 0)
                )
                matched = runner.append_basic_block("matched")
                next_clause = runner.append_basic_block("next_clause")
                self._builder.cbranch(same, matched, next_clause)
                self._builder.position_at_end(matched)
                if self._cps_clause_requires_stage(clause, signature, propagate_unmatched):
                    self._builder.ret(
                        self._emit_cps_clause_flow(
                            clause, runner, request, signature, runner.args[1] if captures else None
                        )
                    )
                    self._builder.position_at_end(next_clause)
                    continue
                clause_locals = self._locals
                clause_types = self._local_semantic_types
                self._locals, self._local_semantic_types = dict(clause_locals), dict(clause_types)
                owned = []
                try:
                    if clause.value[2]:
                        parameters = effect.operations[clause.value[1]][0]
                        request_layout = ir.LiteralStructType((pointer, pointer, *map(self._llvm_type, parameters)))
                        arguments = self._builder.bitcast(request, request_layout.as_pointer())
                        for index, (name, parameter_type) in enumerate(zip(clause.value[2], parameters, strict=True)):
                            argument = self._builder.load(
                                self._builder.gep(arguments, (zero, ir.Constant(ir.IntType(32), 2 + index)))
                            )
                            local = self._entry_alloca(argument.type, name)
                            self._builder.store(argument, local)
                            self._locals[name] = local
                            self._local_semantic_types[name] = parameter_type

                    def resume_with(argument):
                        operation_type = effect.operations[clause.value[1]][1]
                        value = self._cps_resume_value(argument, operation_type)
                        self._cps_retain_resumed_argument(value, operation_type, argument)
                        copied = self._builder.call(clone, (request,))
                        resumed = self._builder.call(
                            self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value)
                        )
                        routed = self._builder.call(runner, (resumed, runner.args[1]) if captures else (resumed,))
                        self._builder.call(release, (copied,))
                        aborted = self._builder.icmp_unsigned(
                            "==", self._builder.extract_value(routed, 0), ir.Constant(ir.IntType(8), 2)
                        )
                        abort_block = runner.append_basic_block("resume_aborted")
                        completed = runner.append_basic_block("resume_completed")
                        self._builder.cbranch(aborted, abort_block, completed)
                        self._builder.position_at_end(abort_block)
                        for local in reversed(owned):
                            self._release_managed(self._builder.load(local), result_type)
                        self._builder.call(release, (request,))
                        self._builder.ret(routed)
                        self._builder.position_at_end(completed)
                        ready = runner.append_basic_block("resume_ready")
                        self._builder.cbranch(
                            self._builder.icmp_unsigned(
                                "==", self._builder.extract_value(routed, 0), ir.Constant(ir.IntType(8), 0)
                            ),
                            ready,
                            invalid,
                        )
                        self._builder.position_at_end(ready)
                        return self._builder.extract_value(routed, 1)

                    for statement in clause.children:
                        if statement.type == ASTType.CONDITIONAL_STATEMENT:
                            self._cps_clause_emit_conditional(
                                statement, runner, resume_with, result_type, outcome_type, request, release
                            )
                            break
                        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                            initial = statement.children[0]
                            value = (
                                resume_with(initial.children[0])
                                if initial.type == ASTType.RESUME_EXPRESSION
                                else self._emit_expression(initial)
                            )
                            if initial.type != ASTType.RESUME_EXPRESSION and self._effect_value_is_borrowed(initial):
                                self._retain_managed(value, result_type)
                            local = self._entry_alloca(value.type, statement.value.name)
                            self._builder.store(value, local)
                            self._locals[statement.value.name] = local
                            self._local_semantic_types[statement.value.name] = result_type
                            owned.append(local)
                        elif statement.type == ASTType.CALL_EXPRESSION:
                            value = self._emit_expression(statement)
                            self._release_managed(value, self._node_semantic_type(statement))
                        elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                            self._emit_assignment(statement)
                        else:
                            action = statement.children[0] if statement.type == ASTType.RETURN_STATEMENT else statement
                            value = (
                                resume_with(action.children[0])
                                if action.type == ASTType.RESUME_EXPRESSION
                                else self._cps_resume_value(action.children[0], result_type)
                                if action.type == ASTType.ABORT_EXPRESSION
                                else self._cps_resume_value(action, result_type)
                            )
                            borrowed = action.children[0] if action.type == ASTType.ABORT_EXPRESSION else action
                            if action.type != ASTType.RESUME_EXPRESSION and self._effect_value_is_borrowed_as(
                                borrowed, result_type
                            ):
                                self._retain_managed(value, result_type)
                            for local in reversed(owned):
                                self._release_managed(self._builder.load(local), result_type)
                            self._builder.call(release, (request,))
                            result = ir.Constant(outcome_type, None)
                            if action.type == ASTType.ABORT_EXPRESSION:
                                result = self._builder.insert_value(result, ir.Constant(ir.IntType(8), 2), 0)
                            self._builder.ret(self._builder.insert_value(result, value, 1))
                finally:
                    self._locals = clause_locals
                    self._local_semantic_types = clause_types
                if not self._builder.block.is_terminated:
                    raise self._error("Continuation lowering requires a terminal handler clause")
                self._builder.position_at_end(next_clause)
            if propagate_unmatched or propagate_clause:
                wrapped = (
                    self._emit_heterogeneous_handler_bind(
                        boundary,
                        runner.args[0],
                        layouts,
                        runner.args[1] if captures else None,
                        share_environment=shared_environment is not None,
                    )
                    if mixed_arguments
                    else self._emit_cps_handler_bind(
                        boundary,
                        runner.args[0],
                        operation_types=operation_types,
                        argument_types=argument_types or (),
                        environment=runner.args[1] if captures else None,
                        share_environment=shared_environment is not None,
                    )
                )
                self._builder.ret(wrapped)
            else:
                self._builder.branch(invalid)
            self._builder.position_at_end(invalid)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
            self._cps_shared_handler = previous_shared_handler
        result = self._builder.call(boundary or runner, (step, environment) if captures else (step,))
        if shared_environment is None:
            self._cps_release_handler_environment(environment, layout, captures)
        return result if boundary is not None else self._builder.extract_value(result, 1)

    def _emit_managed_effect_entry(self, node, function, signature):
        result_type = signature.returns
        if (
            not self._supported_managed_effect_type(result_type)
            or len(node.children) != 1
            or node.children[0].type != ASTType.RETURN_STATEMENT
            or not node.children[0].children
        ):
            return False
        perform = node.children[0].children[0]
        if perform.type != ASTType.PERFORM_EXPRESSION or self._node_semantic_type(perform) != result_type:
            return False
        if node.value.params:
            if (
                len(node.value.params) != 1
                or signature.parameters != (result_type,)
                or len(perform.children) != 1
                or perform.children[0].type != ASTType.IDENTIFIER
                or perform.children[0].value != node.value.params[0].name
            ):
                return False
        elif perform.children:
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(result_type)
        callback = ir.Function(
            self.module, ir.FunctionType(outcome_type, (pointer, pointer)), name=f"{function.name}.effect.resume"
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), callback.args[1], 1))
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            arguments = (function.args[1],) if perform.children else ()
            frame = self._effect_step_request(
                perform, callback, arguments=arguments, argument_types=(result_type,) if arguments else ()
            )
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, frame, 2))
        finally:
            self._builder = saved_builder
        return True

    def _emit_managed_runtime_handle(self, node):
        result_type = self._node_semantic_type(node)
        if not self._supported_managed_effect_type(result_type):
            return None
        if len(node.children) != 2:
            return None
        clause = node.children[1]
        if not clause.children or len(clause.value[2]) > 1:
            return None
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
        if operation_signature is None or operation_signature[1] != result_type:
            return None
        if clause.value[2]:
            if operation_signature[0] != (result_type,):
                return None
        for statement in clause.children:
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                action = statement.children[0]
                if action.type != ASTType.RESUME_EXPRESSION:
                    return None
            elif statement.type == ASTType.RETURN_STATEMENT and statement.children:
                action = statement.children[0]
            elif statement.type == ASTType.CALL_EXPRESSION and self._handle_computation_is_pure(statement):
                continue
            elif self._effect_list_append_is_pure(statement):
                continue
            elif (
                statement.type == ASTType.ASSIGNMENT_EXPRESSION
                and statement.children[0].type == ASTType.IDENTIFIER
                and self._local_semantic_types.get(statement.children[0].value) == result_type
                and self._handle_computation_is_pure(statement.children[1])
            ):
                continue
            else:
                action = statement
            expression = (
                action.children[0] if action.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION} else action
            )
            if (
                action.type not in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
                and statement.type != ASTType.RETURN_STATEMENT
                or not self._handle_computation_is_pure(expression)
                or self._node_semantic_type(expression) != result_type
            ):
                return None
        pointer = ir.IntType(8).as_pointer()
        step = self._emit_expression(node.children[0])
        outcome_type = self._effect_outcome_type(result_type)
        if step.type != outcome_type:
            return None
        function = self._builder.function
        done = function.append_basic_block("effect_string_done")
        pending = function.append_basic_block("effect_string_pending")
        matched = function.append_basic_block("effect_string_match")
        invalid = function.append_basic_block("effect_string_invalid")
        merge = function.append_basic_block("effect_string_merge")
        tag = self._builder.extract_value(step, 0)
        complete = self._builder.or_(
            self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 0)),
            self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2)),
        )
        self._builder.cbranch(complete, done, pending)
        self._builder.position_at_end(done)
        completed_value = self._builder.extract_value(step, 1)
        self._builder.branch(merge)
        self._builder.position_at_end(pending)
        active = function.append_basic_block("effect_string_active")
        self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), active, invalid)
        self._builder.position_at_end(active)
        request = self._builder.extract_value(step, 2)
        request_type = ir.LiteralStructType((pointer, pointer, *[pointer for _ in clause.value[2]]))
        payload = self._builder.bitcast(request, request_type.as_pointer())
        zero = ir.Constant(ir.IntType(32), 0)
        operation = self._builder.load(self._builder.gep(payload, (zero, zero)))
        strcmp = self.module.globals.get("strcmp") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
        )
        expected = self._effect_operation_name(
            str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1])
        )
        same = self._builder.icmp_signed(
            "==", self._builder.call(strcmp, (operation, expected)), ir.Constant(ir.IntType(32), 0)
        )
        self._builder.cbranch(same, matched, invalid)
        self._builder.position_at_end(matched)
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        callback = self._builder.load(self._builder.gep(payload, (zero, ir.Constant(ir.IntType(32), 1))))
        clone = self.module.globals.get("sigil_effect_frame_clone") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_clone"
        )
        callback_type = ir.FunctionType(outcome_type, (pointer, pointer))
        saved_locals = self._locals
        saved_types = self._local_semantic_types
        self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
        owned = []
        try:
            for index, name in enumerate(clause.value[2]):
                argument = self._builder.load(
                    self._builder.gep(payload, (zero, ir.Constant(ir.IntType(32), 2 + index)))
                )
                local = self._entry_alloca(pointer, name)
                self._builder.store(argument, local)
                self._locals[name] = local
                self._local_semantic_types[name] = result_type

            def resume_with(argument):
                value = self._emit_expression(argument)
                if self._effect_value_is_borrowed(argument):
                    self._retain_managed(value, result_type)
                copied = self._builder.call(clone, (request,))
                resumed = self._builder.call(
                    self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value)
                )
                self._builder.call(release, (copied,))
                is_done = self._builder.icmp_unsigned(
                    "==", self._builder.extract_value(resumed, 0), ir.Constant(ir.IntType(8), 0)
                )
                success = function.append_basic_block("effect_string_resumed")
                self._builder.cbranch(is_done, success, invalid)
                self._builder.position_at_end(success)
                return self._builder.extract_value(resumed, 1)

            for statement in clause.children:
                if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    value = resume_with(statement.children[0].children[0])
                    slot = self._entry_alloca(pointer, statement.value.name)
                    self._builder.store(value, slot)
                    self._locals[statement.value.name] = slot
                    self._local_semantic_types[statement.value.name] = result_type
                    owned.append(slot)
                elif statement.type == ASTType.CALL_EXPRESSION:
                    value = self._emit_expression(statement)
                    self._release_managed(value, self._node_semantic_type(statement))
                elif self._effect_list_append_is_pure(statement):
                    self._emit_expression(statement)
                elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    self._emit_assignment(statement)
                else:
                    action = statement.children[0] if statement.type == ASTType.RETURN_STATEMENT else statement
                    value = (
                        resume_with(action.children[0])
                        if action.type == ASTType.RESUME_EXPRESSION
                        else self._emit_expression(action.children[0])
                        if action.type == ASTType.ABORT_EXPRESSION
                        else self._emit_expression(action)
                    )
                    source = action.children[0] if action.type == ASTType.ABORT_EXPRESSION else action
                    if action.type != ASTType.RESUME_EXPRESSION and self._effect_value_is_borrowed(source):
                        self._retain_managed(value, result_type)
                    for local in reversed(owned):
                        self._release_managed(self._builder.load(local), result_type)
                    self._builder.call(release, (request,))
                    resumed_value = value
            matched_exit = self._builder.block
        finally:
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        self._builder.branch(merge)
        self._builder.position_at_end(invalid)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(merge)
        result = self._builder.phi(pointer, "effect_string_result")
        result.add_incoming(completed_value, done)
        result.add_incoming(resumed_value, matched_exit)
        return result
