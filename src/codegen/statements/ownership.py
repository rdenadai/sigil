"""Managed-value ownership statement lowering mixins."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import module_initializer_name
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    RangeType,
    ResultType,
    STRING,
    SemanticType,
    RecordType,
    TupleType,
    IteratorType,
    NONE,
)
from src.parser.schema import ASTType


class OwnershipCodegenMixin:
    def _entry_alloca(self, llvm_type, name: str):
        current_block = self._builder.block
        entry = self._builder.function.entry_basic_block
        builder = ir.IRBuilder(entry)
        if entry.terminator is not None:
            builder.position_before(entry.terminator)
        else:
            builder.position_at_end(entry)
        slot = builder.alloca(llvm_type, name=name)
        builder.store(ir.Constant(llvm_type, None), slot)
        self._builder.position_at_end(current_block)
        return slot

    def _save_managed_tracking(self):
        return (
            self._list_locals.copy(),
            self._set_locals.copy(),
            self._map_locals.copy(),
            self._class_locals.copy(),
            self._option_locals.copy(),
            self._closure_locals.copy(),
        )

    def _restore_managed_tracking(self, state) -> None:
        (
            self._list_locals,
            self._set_locals,
            self._map_locals,
            self._class_locals,
            self._option_locals,
            self._closure_locals,
        ) = state

    def _release_active_lambda_parameters(self) -> None:
        for slot, semantic_type in getattr(self, "_active_lambda_parameters", []):
            self._release_managed(self._builder.load(slot, name="lambda_parameter_to_release"), semantic_type)
        if hasattr(self, "_active_lambda_parameters"):
            self._active_lambda_parameters.clear()

    def _dispatch_result_arm(self, value, semantic_type, operation, action: str) -> bool:
        if not self._managed_value_needs_traversal(semantic_type):
            return False
        tag = self._builder.extract_value(value, 0, name=f"result_tag_to_{action}")
        success_value = self._builder.extract_value(value, 1, name=f"result_success_to_{action}")
        error_value = self._builder.extract_value(value, 2, name=f"result_error_to_{action}")
        success_block = self._builder.function.append_basic_block(f"{action}_result_success")
        error_block = self._builder.function.append_basic_block(f"{action}_result_error")
        merge_block = self._builder.function.append_basic_block(f"after_{action}_result")
        self._builder.cbranch(
            self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), success_block, error_block
        )
        self._builder.position_at_end(success_block)
        operation(success_value, semantic_type.success)
        self._builder.branch(merge_block)
        self._builder.position_at_end(error_block)
        operation(error_value, semantic_type.error)
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        return True

    def _track_expression_temporary(self, value: ir.Value, semantic_type: SemanticType) -> None:
        if not hasattr(self, "_expression_temporaries"):
            self._expression_temporaries = []
        self._expression_temporaries.append((value, semantic_type))

    def _forget_expression_temporary(self, value: ir.Value) -> None:
        tracked = getattr(self, "_expression_temporaries", [])
        for index, (tracked_value, _) in enumerate(tracked):
            if tracked_value is value:
                del tracked[index]
                break

    def _release_expression_temporary(self, value: ir.Value, semantic_type: SemanticType) -> None:
        if self._type_ops_contains_complex(semantic_type):
            self._release_typeops_value(value, semantic_type)
        else:
            self._release_managed(value, semantic_type)
        self._forget_expression_temporary(value)

    def _release_expression_temporaries(self, temporaries: list[tuple[ir.Value, SemanticType]]) -> None:
        for value, semantic_type in temporaries:
            self._release_expression_temporary(value, semantic_type)

    def _drain_expression_temporaries(self) -> None:
        tracked = getattr(self, "_expression_temporaries", [])
        for value, semantic_type in reversed(tracked.copy()):
            self._release_expression_temporary(value, semantic_type)

    def _cleanup_snapshot(self) -> tuple[int, int, int, int, int, set[str]]:
        """Capture managed-local tracking state."""
        return (
            len(self._list_locals),
            len(self._set_locals),
            len(self._map_locals),
            len(self._class_locals),
            len(self._option_locals),
            set(self._closure_locals),
        )

    def _release_tracked_since(self, snapshot: tuple[int, int, int, int, int, set[str]]) -> None:
        """Release managed locals tracked after a snapshot."""
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        for slot, semantic_type in self._list_locals[list_count:]:
            self._release_managed(self._builder.load(slot, name="branch_list_to_release"), semantic_type)
        for slot, semantic_type in self._set_locals[set_count:]:
            self._release_managed(self._builder.load(slot, name="branch_set_to_release"), semantic_type)
        for slot, semantic_type in self._map_locals[map_count:]:
            self._release_managed(self._builder.load(slot, name="branch_map_to_release"), semantic_type)
        for slot, semantic_type in self._class_locals[class_count:]:
            self._release_managed(self._builder.load(slot, name="branch_class_to_release"), semantic_type)
        for slot, semantic_type in self._option_locals[option_count:]:
            value = self._builder.load(slot, name="branch_option_to_release")
            if self._type_ops_contains_complex(semantic_type):
                self._release_typeops_value(value, semantic_type)
            else:
                self._release_managed(value, semantic_type)
        for name in set(self._closure_locals) - closure_names:
            self._release_closure_slot(self._closure_locals[name])

    def _tracked_resources_since(self, snapshot: tuple[int, int, int, int, int, set[str]]):
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        resources = []
        for tracked in (
            self._list_locals[list_count:],
            self._set_locals[set_count:],
            self._map_locals[map_count:],
            self._class_locals[class_count:],
            self._option_locals[option_count:],
        ):
            resources.extend((slot, semantic_type, False) for slot, semantic_type in tracked)
        resources.extend((slot, None, True) for name, slot in self._closure_locals.items() if name not in closure_names)
        return resources

    def _release_saved_resources(self, resources) -> None:
        for slot, semantic_type, is_closure in resources:
            if is_closure:
                self._release_closure_slot(slot)
            elif self._type_ops_contains_complex(semantic_type):
                self._release_typeops_value(
                    self._builder.load(slot, name="terminal_resource_to_release"), semantic_type
                )
            else:
                self._release_managed(self._builder.load(slot, name="terminal_resource_to_release"), semantic_type)

    def _track_saved_resources(self, resources) -> None:
        for index, (slot, semantic_type, is_closure) in enumerate(resources):
            if is_closure:
                self._closure_locals[f"terminal.{index}"] = slot
            else:
                self._track_managed_local(slot, semantic_type)

    def _discard_tracked_since(self, snapshot: tuple[int, int, int, int, int, set[str]]) -> None:
        """Discard managed-local tracking added after a snapshot."""
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        del self._list_locals[list_count:]
        del self._set_locals[set_count:]
        del self._map_locals[map_count:]
        del self._class_locals[class_count:]
        del self._option_locals[option_count:]
        for name in set(self._closure_locals) - closure_names:
            del self._closure_locals[name]

    def _emit_main(self, node):
        """Emit the program main function."""
        int32 = ir.IntType(32)
        function = ir.Function(self.module, ir.FunctionType(int32, ()), name="main")
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._builder = builder
        self._locals = {}
        self._current_class = None
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._expression_temporaries = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        self._is_main = True
        for module_name in self._module_initializers:
            function_name = module_initializer_name(module_name)
            initializer = self.module.globals.get(function_name)
            if not isinstance(initializer, ir.Function):
                initializer = ir.Function(self.module, ir.FunctionType(ir.VoidType(), ()), name=function_name)
            self._builder.call(initializer, ())
        main_returns_result = node.value.return_type_name == "Result"
        self._current_return_type = ResultType(NONE, ClassType("PipelineError")) if main_returns_result else None
        if not getattr(self, "_module_initializers", ()):
            self._emit_decorator_initializer_call()
        for statement in node.children:
            if statement.type == ASTType.FUNCTION_DECLARATION:
                self._emit_local_function_declaration(statement)
            elif statement.type == ASTType.DECORATOR:
                self._emit_local_decorator_declaration(statement)
            elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                self._emit_declaration(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                value = self._emit_assignment(statement)
                if statement.metadata.get("junction_member_write_result_owned"):
                    self._release_managed(value, self._analysis["node_types"].get(id(statement)))
                elif statement.metadata.get("junction_member_write_plan") and statement.children[1].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(value, self._analysis["node_types"].get(id(statement.children[1])))
            elif statement.type in {
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.CALL_EXPRESSION,
                ASTType.UNARY_EXPRESSION,
                ASTType.TERNARY_EXPRESSION,
                ASTType.TRY_EXPRESSION,
                ASTType.HANDLE_EXPRESSION,
            }:
                value = self._emit_expression(
                    statement, self._current_return_type if statement.type == ASTType.TRY_EXPRESSION else None
                )
                if (
                    statement.type != ASTType.CLASS_MEMBER_ACCESS
                    or self._junction_member_expression_owned(statement)
                    or self._member_access_returns_call(statement)
                ):
                    semantic_type = self._analysis["node_types"].get(id(statement))
                    if statement.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(value, semantic_type)
                    else:
                        self._release_managed(value, semantic_type)
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.MATCH_STATEMENT:
                if self._emit_match_statement(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.TRY_STATEMENT:
                if self._emit_try_statement(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.RETURN_STATEMENT:
                value = statement.children[0] if statement.children else None
                if value is not None:
                    if value.type == ASTType.NONE_LITERAL:
                        self._release_lists()
                        builder.ret(ir.Constant(int32, 0))
                        return
                    emitted = self._emit_expression(value, self._current_return_type if main_returns_result else None)
                    self._release_lists()
                    if main_returns_result:
                        builder.ret(self._main_result_status(emitted))
                    else:
                        builder.ret(emitted)
                    return
            elif statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
            elif statement.type == ASTType.FOR_STATEMENT:
                if self._emit_for(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.LOOP_STATEMENT:
                self._emit_loop(statement, "main", is_main=True)
                if self._builder.block.is_terminated:
                    return
            elif statement.type not in {ASTType.NEWLINE}:
                raise self._error(f"Unsupported statement in main: {statement.type}")
            self._drain_expression_temporaries()
        self._release_lists()
        builder.ret(ir.Constant(int32, 0))

    def _emit_module_initializer(self) -> None:
        function_name = module_initializer_name(self._module_name)
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), ()), name=function_name)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._expression_temporaries = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        self._is_main = False
        self._module_initializing = True
        try:
            for statement in self._ast.get("body", []):
                if statement.type in {ASTType.FUNCTION_DECLARATION, ASTType.CLASS_DECLARATION}:
                    self._emit_decorator_initializer_call(statement)
                elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    self._emit_declaration(statement)
                elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    value = self._emit_assignment(statement)
                    if statement.metadata.get("junction_member_write_result_owned"):
                        self._release_managed(value, self._analysis["node_types"].get(id(statement)))
                    elif statement.metadata.get("junction_member_write_plan") and statement.children[1].type not in {
                        ASTType.IDENTIFIER,
                        ASTType.CLASS_MEMBER_ACCESS,
                        ASTType.ASSIGNMENT_EXPRESSION,
                    }:
                        self._release_managed(value, self._analysis["node_types"].get(id(statement.children[1])))
                elif statement.type in {
                    ASTType.CALL_EXPRESSION,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.UNARY_EXPRESSION,
                    ASTType.TERNARY_EXPRESSION,
                }:
                    value = self._emit_expression(statement)
                    if (
                        statement.type != ASTType.CLASS_MEMBER_ACCESS
                        or self._junction_member_expression_owned(statement)
                        or self._member_access_returns_call(statement)
                    ):
                        semantic_type = self._analysis["node_types"].get(id(statement))
                        if statement.metadata.get("owned_typeops_result"):
                            self._release_expression_temporary(value, semantic_type)
                        else:
                            self._release_managed(value, semantic_type)
                self._drain_expression_temporaries()
            self._emit_decorator_initializer_call()
            self._builder.ret_void()
        finally:
            self._module_initializing = False

    def _managed_runtime(self, semantic_type, operation: str):
        if isinstance(semantic_type, TupleType) and semantic_type.variadic:
            name = f"sigil_tuple_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, IteratorType):
            name = f"sigil_iterator_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, RangeType):
            name = f"sigil_range_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, ArrayType):
            name = f"sigil_array_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, CollectionType):
            if not semantic_type.name.startswith(("list[", "set[")):
                return None
            kind = "set" if semantic_type.name.startswith("set[") else "list"
            name = f"sigil_{kind}_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, MapType):
            name = f"sigil_map_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif self._protocol_value_type(semantic_type):
            name = f"sigil_protocol_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
        elif isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            return None
        elif isinstance(semantic_type, (ClassType, GenericType)):
            name = f"sigil_class_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, FunctionType):
            name = f"sigil_closure_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif semantic_type == STRING:
            name = f"sigil_string_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        else:
            return None
        return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)

    def _retain_managed(self, value, semantic_type) -> None:
        """Retain a managed value when its runtime supports it."""
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                runtime = self._managed_runtime(semantic_type, "retain")
                self._builder.call(runtime, (value,))
                return
            for index, element_type in enumerate(semantic_type.elements):
                self._retain_managed(
                    self._builder.extract_value(value, index, name="tuple_element_to_retain"), element_type
                )
            return
        if isinstance(semantic_type, IteratorType):
            runtime = self._managed_runtime(semantic_type, "retain")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, ArrayType):
            runtime = self._managed_runtime(semantic_type, "retain")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            for field_name, field_type in self._record_field_types[layout_name].items():
                self._retain_managed(
                    self._builder.extract_value(value, self._record_fields[layout_name][field_name]), field_type
                )
            return
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "retain")
            if self._managed_value_needs_traversal(semantic_type.inner):
                present = self._builder.extract_value(value, 0, name="option_present")
                payload = self._builder.extract_value(value, 1, name="option_payload")
                retain_block = self._builder.function.append_basic_block("retain_option_payload")
                continue_block = self._builder.function.append_basic_block("after_retain_option_payload")
                self._builder.cbranch(present, retain_block, continue_block)
                self._builder.position_at_end(retain_block)
                self._retain_managed(payload, semantic_type.inner)
                self._builder.branch(continue_block)
                self._builder.position_at_end(continue_block)
                return
            if runtime is None:
                return
            present = self._builder.extract_value(value, 0, name="option_present")
            payload = self._builder.extract_value(value, 1, name="option_payload")
            retain_block = self._builder.function.append_basic_block("retain_option")
            continue_block = self._builder.function.append_basic_block("after_retain_option")
            self._builder.cbranch(present, retain_block, continue_block)
            self._builder.position_at_end(retain_block)
            if self._protocol_value_type(semantic_type.inner):
                payload_data = self._builder.extract_value(payload, 0, name="option_protocol_data_to_retain")
                payload_witness = self._builder.bitcast(
                    self._builder.extract_value(payload, 1, name="option_protocol_witness_to_retain"),
                    ir.IntType(8).as_pointer(),
                )
                self._builder.call(runtime, (payload_data, payload_witness))
            elif isinstance(semantic_type.inner, FunctionType):
                payload = self._builder.extract_value(payload, 1, name="option_callable_environment_to_retain")
            elif isinstance(semantic_type.inner, (ClassType, GenericType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return
        if isinstance(semantic_type, ResultType):
            self._dispatch_result_arm(value, semantic_type, self._retain_managed, "retain")
            return
        runtime = self._managed_runtime(semantic_type, "retain")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = self._builder.extract_value(value, 1, name="closure_environment_to_retain")
            self._builder.call(runtime, (value,))
            return
        if self._protocol_value_type(semantic_type):
            witness = self._builder.bitcast(self._builder.extract_value(value, 1), ir.IntType(8).as_pointer())
            self._builder.call(runtime, (self._builder.extract_value(value, 0), witness))
            return
        if isinstance(semantic_type, (ClassType, GenericType, RangeType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_retain")
        self._builder.call(runtime, (value,))

    def _release_managed(self, value, semantic_type) -> None:
        """Release a managed value when its runtime supports it."""
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                runtime = self._managed_runtime(semantic_type, "release")
                self._builder.call(runtime, (value,))
                return
            for index, element_type in enumerate(semantic_type.elements):
                self._release_managed(
                    self._builder.extract_value(value, index, name="tuple_element_to_release"), element_type
                )
            return
        if isinstance(semantic_type, IteratorType):
            runtime = self._managed_runtime(semantic_type, "release")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, ArrayType):
            runtime = self._managed_runtime(semantic_type, "release")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            for field_name, field_type in self._record_field_types[layout_name].items():
                self._release_managed(
                    self._builder.extract_value(value, self._record_fields[layout_name][field_name]), field_type
                )
            return
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "release")
            if self._managed_value_needs_traversal(semantic_type.inner):
                present = self._builder.extract_value(value, 0, name="option_present")
                payload = self._builder.extract_value(value, 1, name="option_payload")
                release_block = self._builder.function.append_basic_block("release_option_payload")
                continue_block = self._builder.function.append_basic_block("after_release_option_payload")
                self._builder.cbranch(present, release_block, continue_block)
                self._builder.position_at_end(release_block)
                self._release_managed(payload, semantic_type.inner)
                self._builder.branch(continue_block)
                self._builder.position_at_end(continue_block)
                return
            if runtime is None:
                return
            present = self._builder.extract_value(value, 0, name="option_present")
            payload = self._builder.extract_value(value, 1, name="option_payload")
            release_block = self._builder.function.append_basic_block("release_option")
            continue_block = self._builder.function.append_basic_block("after_release_option")
            self._builder.cbranch(present, release_block, continue_block)
            self._builder.position_at_end(release_block)
            if self._protocol_value_type(semantic_type.inner):
                payload_data = self._builder.extract_value(payload, 0, name="option_protocol_data_to_release")
                payload_witness = self._builder.bitcast(
                    self._builder.extract_value(payload, 1, name="option_protocol_witness_to_release"),
                    ir.IntType(8).as_pointer(),
                )
                self._builder.call(runtime, (payload_data, payload_witness))
            elif isinstance(semantic_type.inner, FunctionType):
                payload = self._builder.extract_value(payload, 1, name="option_callable_environment_to_release")
            elif isinstance(semantic_type.inner, (ClassType, GenericType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            if not self._protocol_value_type(semantic_type.inner):
                self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return
        if isinstance(semantic_type, ResultType):
            self._dispatch_result_arm(value, semantic_type, self._release_managed, "release")
            return
        runtime = self._managed_runtime(semantic_type, "release")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = self._builder.extract_value(value, 1, name="closure_environment_to_release")
            self._builder.call(runtime, (value,))
            return
        if self._protocol_value_type(semantic_type):
            witness = self._builder.bitcast(self._builder.extract_value(value, 1), ir.IntType(8).as_pointer())
            self._builder.call(runtime, (self._builder.extract_value(value, 0), witness))
            return
        if isinstance(semantic_type, (ClassType, GenericType, RangeType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_release")
        self._builder.call(runtime, (value,))

    def _managed_value_needs_traversal(self, semantic_type) -> bool:
        if isinstance(semantic_type, OptionType):
            return self._managed_runtime(
                semantic_type.inner, "release"
            ) is not None or self._managed_value_needs_traversal(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return any(
                self._managed_runtime(variant, "release") is not None or self._managed_value_needs_traversal(variant)
                for variant in (semantic_type.success, semantic_type.error)
            )
        if isinstance(semantic_type, TupleType):
            return any(
                self._managed_runtime(element, "release") is not None or self._managed_value_needs_traversal(element)
                for element in semantic_type.elements
            )
        return isinstance(semantic_type, ArrayType) or (
            isinstance(semantic_type, (RecordType, GenericType))
            and (isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType))
        )

    def _track_managed_local(self, slot, semantic_type) -> None:
        """Track a managed local for cleanup."""
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            self._list_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            self._set_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, MapType):
            self._map_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            return
        elif isinstance(semantic_type, ClassType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            self._class_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ArrayType):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, (RecordType, GenericType)) and (
            isinstance(semantic_type, RecordType) or isinstance(semantic_type.base, RecordType)
        ):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, TupleType) and semantic_type.variadic:
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, (IteratorType, RangeType)):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, TupleType) and self._managed_value_needs_traversal(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif self._protocol_value_type(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, FunctionType):
            self._closure_locals[str(len(self._closure_locals))] = slot
        elif semantic_type == STRING:
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, OptionType) and (
            self._managed_runtime(semantic_type.inner, "release") is not None
            or self._managed_value_needs_traversal(semantic_type.inner)
        ):
            self._option_locals.append((slot, semantic_type))
        elif self._type_ops_contains_complex(semantic_type):
            self._option_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ResultType) and self._managed_value_needs_traversal(semantic_type):
            self._option_locals.append((slot, semantic_type))
