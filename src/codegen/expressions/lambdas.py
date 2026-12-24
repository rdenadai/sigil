"""Expression lowering mixin."""

from __future__ import annotations


from llvmlite import ir

from src.analyzer.types import (
    INT32,
    NONE,
    FunctionType,
    ResultType,
)
from src.analyzer.generators import GENERATOR_BODY_RESULT
from src.codegen.expressions.local_generics import LocalGenericsCodegenMixin
from src.codegen.statements.generators import ENVIRONMENT
from src.parser.schema import ASTNode, ASTType


class LambdasCodegenMixin(LocalGenericsCodegenMixin):
    _in_task_body: bool
    _constructor_inline: bool

    def _emit_local_function(
        self,
        node: ASTNode,
        signature: FunctionType | None = None,
        function_name: str | None = None,
        *,
        task_factory: ir.Function | None = None,
    ) -> ir.Value:
        """Emit a local function closure; with `task_factory`, the body of that async local function."""
        declaration = node.value
        signature = self._substitute_type(
            signature or self._analysis["node_types"].get(id(node)), self._type_substitutions
        )
        if not isinstance(signature, FunctionType):
            raise self._error(f"Function '{declaration.name}' is missing a callable signature")
        if declaration.is_async and task_factory is None:
            return self._emit_async_local_function(node, signature, function_name)  # type: ignore[attr-defined]
        parameter_names = {parameter.name for parameter in declaration.params}
        body_nodes = self._closure_body_nodes(node)
        captures = {
            identifier.value
            for identifier in body_nodes
            if identifier.type == ASTType.IDENTIFIER
            and identifier.value != declaration.name
            and identifier.value not in parameter_names
            and (identifier.value in self._local_semantic_types or identifier.value in self._active_captures)
        }
        captures.update(
            call.value
            for call in body_nodes
            if call.type == ASTType.CALL_EXPRESSION
            and call.value != declaration.name
            and (call.value in self._local_semantic_types or call.value in self._active_captures)
        )
        captures.update(
            access.value
            for access in body_nodes
            if access.type == ASTType.CLASS_MEMBER_ACCESS
            and (access.value in self._local_semantic_types or access.value in self._active_captures)
        )
        captures.update(
            leaf.value
            for assignment in body_nodes
            if assignment.type == ASTType.DESTRUCTURING_ASSIGNMENT
            for leaf in self._nodes(assignment.children[1])  # type: ignore[attr-defined]
            if leaf.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}
            and "resolved_symbol" in leaf.metadata
            and leaf.value not in parameter_names
            and (leaf.value in self._local_semantic_types or leaf.value in self._active_captures)  # type: ignore[has-type]
        )
        captures.update(self._generic_local_captures(body_nodes, id(node)))
        name = function_name or self._module_symbol_name(f"local.{self._lambda_counter}")  # type: ignore[attr-defined]
        self._lambda_counter += 1
        capture_names = sorted(captures)
        capture_types = [
            self._local_semantic_types[capture]
            if capture in self._local_semantic_types
            else self._active_captures[capture][1]
            for capture in capture_names
        ]
        environment_type = self.module.context.get_identified_type(f"sigil.env.{name}")
        if environment_type.is_opaque:
            environment_type.set_body(
                *[self._result_payload_llvm_type(capture_type) for capture_type in capture_types]  # type: ignore[attr-defined]
            )
        environment = None
        if capture_names:
            destructor = self._emit_closure_destructor(name, environment_type, capture_types)
            payload_size = self._builder.ptrtoint(
                self._builder.gep(ir.Constant(environment_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
                ir.IntType(64),
            )
            allocator_type = ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (ir.IntType(64), ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)).as_pointer()),
            )
            allocator = self.module.globals.get("sigil_closure_alloc") or ir.Function(
                self.module, allocator_type, name="sigil_closure_alloc"
            )
            environment = self._builder.bitcast(
                self._builder.call(allocator, (payload_size, destructor)), environment_type.as_pointer()
            )
            for index, capture_name in enumerate(capture_names):
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                capture_slot = self._locals.get(capture_name)
                if capture_slot is not None:
                    capture = self._builder.load(capture_slot, name=capture_name)
                else:
                    active_environment, _, active_index = self._active_captures[capture_name]
                    active_field = self._builder.gep(
                        active_environment,
                        [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), active_index)],
                        inbounds=True,
                    )
                    capture = self._builder.load(active_field, name=capture_name)
                capture_type = self._local_semantic_types.get(capture_name)
                if capture_type is None:
                    capture_type = self._active_captures[capture_name][1]
                if self._type_ops_contains_complex(capture_type):  # type: ignore[attr-defined]
                    capture = self._acquire_value(capture, capture_type)  # type: ignore[attr-defined]
                else:
                    self._retain_managed(capture, capture_type)
                self._builder.store(capture, field_pointer)
        function = self.module.globals.get(name) or ir.Function(  # type: ignore[attr-defined]
            self.module, self._callable_function_type(signature), name=name
        )
        public = function
        element = self._generator_element(node, self._type_substitutions)  # type: ignore[attr-defined]
        if element is not None:
            function = self._generator_body(public, element)  # type: ignore[attr-defined]
        if (
            element is None
            and not capture_names
            and signature.effects - {"Blocking"}
            and self._emit_simple_effect_entry(node, function, signature)
        ):
            closure_type = self._callable_value_type(signature)
            closure = self._builder.insert_value(ir.Constant(closure_type, None), function, 0, name="local_function")
            return self._builder.insert_value(closure, self._null_environment(), 1, name="local_closure")
        saved = (
            self._builder,
            self._locals,
            self._local_semantic_types,
            self._active_captures,
            self._list_locals,
            self._set_locals,
            self._map_locals,
            self._class_locals,
            self._option_locals,
            self._closure_locals,
            getattr(self, "_current_return_type", None),
            getattr(self, "_current_effect_signature", None),
            getattr(self, "_recursive_functions", {}),
            getattr(self, "_expression_temporaries", []),
        )
        saved_handler = getattr(self, "_active_try_handler", None)
        saved_task_body = self._in_task_body
        saved_pending_finally = getattr(self, "_pending_finally_values", [])
        saved_guard_snapshot = getattr(self, "_active_match_guard_snapshot", None)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._active_captures = {}
        self._list_locals, self._set_locals, self._map_locals = [], [], []
        self._class_locals, self._option_locals, self._closure_locals = [], [], {}
        self._expression_temporaries = []
        setattr(self, "_active_try_handler", None)
        setattr(self, "_pending_finally_values", [])
        setattr(self, "_active_match_guard_snapshot", None)
        self._current_return_type = signature.returns if element is None else GENERATOR_BODY_RESULT
        self._current_effect_signature = signature if signature.effects - {"Blocking"} else None
        if capture_names:
            environment_argument = function.args[0]
            self._active_captures = {
                capture: (
                    self._builder.bitcast(environment_argument, environment_type.as_pointer()),
                    capture_type,
                    index,
                )
                for index, (capture, capture_type) in enumerate(zip(capture_names, capture_types, strict=True))
            }
        # A recursive call to an async local function makes a new Task through its factory.
        self._recursive_functions = {
            declaration.name: (task_factory or public, function.args[0], signature),
        }
        self._bind_own_closure(node, body_nodes, function.args[0], task_factory or public)
        self._in_task_body = task_factory is not None
        saved_inline, self._constructor_inline = self._constructor_inline, False
        offset = 1
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args[offset:], signature.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            if self._type_ops_contains_complex(parameter_type):  # type: ignore[attr-defined]
                argument = self._acquire_value(argument, parameter_type)  # type: ignore[attr-defined]
            else:
                self._retain_managed(argument, parameter_type)  # type: ignore[attr-defined]
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
            self._track_managed_local(slot, parameter_type)  # type: ignore[attr-defined]
        emitted = False
        if (
            signature.effects - {"Blocking"}
            and len(node.children) == 1
            and node.children[0].type == ASTType.RETURN_STATEMENT
            and node.children[0].children
            and (
                node.children[0].children[0].type == ASTType.PERFORM_EXPRESSION
                or node.children[0].children[0].type == ASTType.BINARY_EXPRESSION
                and node.children[0].children[0].value == "+"
                and node.children[0].children[0].children[0].type == ASTType.PERFORM_EXPRESSION
            )
        ):
            operation = ASTNode(ASTType.LAMBDA_EXPRESSION, declaration, [node.children[0].children[0]], node.token)
            emitted = self._emit_lambda_cps_entry(operation, function, signature)
        if not emitted:
            emitted = self._emit_function_block(node.children, name)
        if element is not None:
            self._finish_generator(  # type: ignore[attr-defined]
                public,
                function,
                [ENVIRONMENT, *signature.parameters],
                emitted_return=emitted,
                token=node.token,
                function_name=name,
            )
        elif not emitted:
            if signature.returns == NONE:
                self._release_lists()
                if signature.effects - {"Blocking"}:
                    outcome_type = self._effect_outcome_type(NONE)
                    outcome = self._builder.insert_value(
                        ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 0), 0
                    )
                    self._builder.ret(self._builder.insert_value(outcome, ir.Constant(ir.IntType(8), 0), 1))
                else:
                    self._builder.ret_void()
            else:
                raise self._error(f"Function '{declaration.name}' has no supported return")
        self._constructor_inline = saved_inline
        (
            self._builder,
            self._locals,
            self._local_semantic_types,
            self._active_captures,
            self._list_locals,
            self._set_locals,
            self._map_locals,
            self._class_locals,
            self._option_locals,
            self._closure_locals,
            self._current_return_type,
            self._current_effect_signature,
            self._recursive_functions,
            self._expression_temporaries,
        ) = saved
        setattr(self, "_active_try_handler", saved_handler)
        self._in_task_body = saved_task_body
        setattr(self, "_pending_finally_values", saved_pending_finally)
        setattr(self, "_active_match_guard_snapshot", saved_guard_snapshot)
        closure_type = self._callable_value_type(signature)
        closure = self._builder.insert_value(ir.Constant(closure_type, None), public, 0, name="local_function")
        environment_value = (
            self._builder.bitcast(environment, ir.IntType(8).as_pointer())
            if environment is not None
            else self._null_environment()
        )
        return self._builder.insert_value(closure, environment_value, 1, name="local_closure")

    def _emit_lambda(self, node: ASTNode) -> ir.Value:
        declaration = node.value
        signature = self._analysis["node_types"].get(id(node))
        if not isinstance(signature, FunctionType):
            raise self._error("Lambda is missing a callable signature")
        signature = self._substitute_type(signature, self._type_substitutions)
        parameter_names = {parameter.name for parameter in declaration.params}
        body_nodes = self._closure_body_nodes(node)
        captures = {identifier.value for identifier in body_nodes if identifier.type == ASTType.IDENTIFIER}
        captures.update(
            call.value
            for call in body_nodes
            if call.type == ASTType.CALL_EXPRESSION
            and (call.value in self._local_semantic_types or call.value in self._active_captures)
        )
        captures.update(
            access.value
            for access in body_nodes
            if access.type == ASTType.CLASS_MEMBER_ACCESS
            and (access.value in self._local_semantic_types or access.value in self._active_captures)
        )
        captures.update(self._generic_local_captures(body_nodes))
        captures = {
            capture
            for capture in captures
            if capture not in parameter_names
            and (capture in self._local_semantic_types or capture in self._active_captures)
        }
        name = self._module_symbol_name(f"lambda.{self._lambda_counter}")  # type: ignore[attr-defined]
        self._lambda_counter += 1
        capture_names = sorted(captures)
        capture_types = [
            self._local_semantic_types[capture]
            if capture in self._local_semantic_types
            else self._active_captures[capture][1]
            for capture in capture_names
        ]
        environment_type = self.module.context.get_identified_type(f"sigil.env.{name}")
        if environment_type.is_opaque:
            environment_type.set_body(
                *[self._result_payload_llvm_type(capture_type) for capture_type in capture_types]  # type: ignore[attr-defined]
            )
        environment_pointer_type = environment_type.as_pointer()
        environment = None
        if capture_names:
            destructor = self._emit_closure_destructor(name, environment_type, capture_types)
            payload_size = self._builder.ptrtoint(
                self._builder.gep(
                    ir.Constant(environment_type.as_pointer(), None),
                    [ir.Constant(ir.IntType(32), 1)],
                    name="closure_payload_end",
                ),
                ir.IntType(64),
                name="closure_payload_size",
            )
            destructor_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
            allocator_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(64), destructor_type.as_pointer()))
            allocator = self.module.globals.get("sigil_closure_alloc") or ir.Function(
                self.module, allocator_type, name="sigil_closure_alloc"
            )
            environment = self._builder.bitcast(
                self._builder.call(allocator, (payload_size, destructor), name="closure_alloc"),
                environment_pointer_type,
                name="closure_environment",
            )
            for index, capture_name in enumerate(capture_names):
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                capture_slot = self._locals.get(capture_name)
                capture_type = self._local_semantic_types.get(capture_name)
                if capture_slot is not None:
                    capture = self._builder.load(capture_slot, name=capture_name)
                else:
                    active_capture = self._active_captures.get(capture_name)
                    if active_capture is None:
                        raise self._error(f"Cannot capture unresolved identifier '{capture_name}'")
                    active_environment, capture_type, active_index = active_capture
                    active_field = self._builder.gep(
                        active_environment,
                        [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), active_index)],
                        inbounds=True,
                    )
                    capture = self._builder.load(active_field, name=capture_name)
                if self._type_ops_contains_complex(capture_type):  # type: ignore[attr-defined]
                    capture = self._acquire_value(capture, capture_type)  # type: ignore[attr-defined]
                else:
                    self._retain_managed(capture, capture_type)
                self._builder.store(capture, field_pointer)
        outer_environment = environment
        function_type = self._callable_function_type(signature)
        function = ir.Function(self.module, function_type, name=name)
        node.metadata["effect_dispatch_function"] = function
        node.metadata["effect_captures"] = tuple(capture_names)
        node.metadata["effect_capture_types"] = tuple(capture_types)
        saved_builder = self._builder
        saved_locals = self._locals
        saved_types = self._local_semantic_types
        saved_captures = self._active_captures
        saved_list_locals = self._list_locals
        saved_set_locals = self._set_locals
        saved_map_locals = self._map_locals
        saved_class_locals = self._class_locals
        saved_option_locals = self._option_locals
        saved_closure_locals = self._closure_locals
        saved_current_return_type = getattr(self, "_current_return_type", None)
        saved_lambda_parameters = getattr(self, "_active_lambda_parameters", [])
        saved_handler = getattr(self, "_active_try_handler", None)
        saved_task_body = self._in_task_body
        saved_guard_snapshot = getattr(self, "_active_match_guard_snapshot", None)
        saved_pending_finally = getattr(self, "_pending_finally_values", [])
        saved_expression_temporaries = getattr(self, "_expression_temporaries", [])
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._active_captures = {}
        self._list_locals, self._set_locals, self._map_locals = [], [], []
        self._class_locals, self._option_locals, self._closure_locals = [], [], {}
        self._current_return_type = signature.returns
        self._active_lambda_parameters = []
        self._in_task_body = False
        setattr(self, "_active_try_handler", None)
        setattr(self, "_active_match_guard_snapshot", None)
        setattr(self, "_pending_finally_values", [])
        self._expression_temporaries = []
        environment_argument = function.args[0]
        argument_offset = 1
        if capture_names:
            environment = self._builder.bitcast(environment_argument, environment_pointer_type, name="environment")
            self._active_captures = {
                capture_name: (environment, capture_type, index)
                for index, (capture_name, capture_type) in enumerate(zip(capture_names, capture_types, strict=True))
            }
            argument_offset = 1
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args[argument_offset:], signature.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            if self._type_ops_contains_complex(parameter_type):  # type: ignore[attr-defined]
                argument = self._acquire_value(argument, parameter_type)  # type: ignore[attr-defined]
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
        managed_parameters = [
            (self._locals[parameter.name], parameter_type)
            for parameter, parameter_type in zip(declaration.params, signature.parameters, strict=True)
            if self._managed_runtime(parameter_type, "release") is not None
            or self._type_ops_contains_complex(parameter_type)  # type: ignore[attr-defined]
        ]
        for slot, parameter_type in managed_parameters:
            if not self._type_ops_contains_complex(parameter_type):  # type: ignore[attr-defined]
                self._retain_managed(self._builder.load(slot, name="lambda_parameter"), parameter_type)
            self._active_lambda_parameters.append((slot, parameter_type))
        body = node.children[0]
        called = body.metadata.get("resolved_symbol") if body.type == ASTType.CALL_EXPRESSION else None
        called_signature = body.metadata.get("specialized_signature") or getattr(called, "type", None)
        forwards_effect = (
            isinstance(called_signature, FunctionType)
            and bool(called_signature.effects - {"Blocking"})
            and all(self._handle_computation_is_pure(argument) for argument in body.children)
        )
        mapped_call = body.children[0] if body.type == ASTType.BINARY_EXPRESSION else None
        mapped_symbol = mapped_call.metadata.get("resolved_symbol") if mapped_call is not None else None
        mapped_signature = getattr(mapped_symbol, "type", None)
        mapped_source = self._effect_source(mapped_call) if mapped_call is not None else None
        mapped_function = (
            self.module.globals.get(mapped_symbol.codegen_name or mapped_symbol.name)
            if mapped_source is not None
            else None
        )
        maps_effect = (
            body.type == ASTType.BINARY_EXPRESSION
            and body.value == "+"
            and mapped_call.type == ASTType.CALL_EXPRESSION
            and isinstance(mapped_signature, FunctionType)
            and bool(mapped_signature.effects - {"Blocking"})
            and all(self._handle_computation_is_pure(argument) for argument in mapped_call.children)
            and (
                body.children[1].type in {ASTType.IDENTIFIER, ASTType.INTEGER_LITERAL}
                or body.children[1].type == ASTType.BINARY_EXPRESSION
                and self._handle_computation_is_pure(body.children[1])
                and all(
                    child.type != ASTType.IDENTIFIER or child.value in self._active_captures
                    for child in self._nodes(body.children[1])
                )
                and not any(child.type == ASTType.CALL_EXPRESSION for child in self._nodes(body.children[1]))
            )
            and self._node_semantic_type(body.children[1]) == INT32
            and isinstance(mapped_function, ir.Function)
            and bool(mapped_function.blocks)
        )
        if signature.effects - {"Blocking"} and (
            body.type == ASTType.PERFORM_EXPRESSION
            or body.type == ASTType.BINARY_EXPRESSION
            and body.children[0].type == ASTType.PERFORM_EXPRESSION
            or not self._handle_computation_is_pure(body)
            and not (forwards_effect or maps_effect)
        ):
            if not self._emit_lambda_cps_entry(node, function, signature):
                raise self._error("Continuation lowering does not support this effectful lambda")
        else:
            # As for the value of a return statement. The value of `try` is wrapped below.
            converts = body.type in {
                ASTType.LIST_LITERAL,
                ASTType.SET_LITERAL,
                ASTType.ARRAY_LITERAL,
                ASTType.MATRIX_LITERAL,
                ASTType.MAP_LITERAL,
                ASTType.TUPLE_LITERAL,
            } or (
                body.type != ASTType.TRY_EXPRESSION and self._converts_returned_value(body, signature.returns)  # type: ignore[attr-defined]
            )
            value = self._emit_expression(body, signature.returns if converts else None)
            self._forget_expression_temporary(value)
            discarded = isinstance(function.function_type.return_type, ir.VoidType)
            if discarded and not isinstance(value.type, ir.VoidType):
                # A `-> None` body is evaluated for its effects only: release the value it drops.
                body_type = self._node_semantic_type(body)  # type: ignore[attr-defined]
                owned = self._own_expression_result(body, value, body_type)  # type: ignore[attr-defined]
                self._release_expression_temporary(owned, body_type)  # type: ignore[attr-defined]
            value = self._widen_scalar(body, value, signature.returns)
            value = self._upcast_class(value, signature.returns)  # type: ignore[attr-defined]
            if body.type == ASTType.TRY_EXPRESSION and isinstance(signature.returns, ResultType):
                source_type = self._analysis["node_types"].get(id(body))
                value = self._coerce_option_payload(value, signature.returns.success, source_type=source_type)
                result = ir.Constant(self._llvm_type(signature.returns), None)
                result = self._builder.insert_value(result, ir.Constant(ir.IntType(8), 1), 0)
                value = self._builder.insert_value(result, value, 1)
            value = self._own_expression_result(body, value, signature.returns)
            self._drain_expression_temporaries()
            for slot, parameter_type in managed_parameters:
                parameter = self._builder.load(slot, name="lambda_parameter_to_release")
                if self._type_ops_contains_complex(parameter_type):
                    self._release_typeops_value(parameter, parameter_type)
                else:
                    self._release_managed(parameter, parameter_type)
            if signature.effects - {"Blocking"}:
                outcome_type = self._effect_outcome_type(signature.returns)
                if value.type != outcome_type:
                    outcome = self._builder.insert_value(
                        ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 0), 0
                    )
                    value = self._builder.insert_value(outcome, value, 1)
            if discarded:
                self._builder.ret_void()
            else:
                self._builder.ret(value)
        self._builder = saved_builder
        self._locals = saved_locals
        self._local_semantic_types = saved_types
        self._active_captures = saved_captures
        self._list_locals = saved_list_locals
        self._set_locals = saved_set_locals
        self._map_locals = saved_map_locals
        self._class_locals = saved_class_locals
        self._option_locals = saved_option_locals
        self._closure_locals = saved_closure_locals
        self._current_return_type = saved_current_return_type
        self._active_lambda_parameters = saved_lambda_parameters
        setattr(self, "_active_try_handler", saved_handler)
        self._in_task_body = saved_task_body
        setattr(self, "_active_match_guard_snapshot", saved_guard_snapshot)
        setattr(self, "_pending_finally_values", saved_pending_finally)
        self._expression_temporaries = saved_expression_temporaries
        closure_type = self._callable_value_type(signature)
        closure = self._builder.insert_value(ir.Constant(closure_type, None), function, 0, name="closure_function")
        closure_environment = (
            self._builder.bitcast(outer_environment, ir.IntType(8).as_pointer())
            if outer_environment is not None
            else self._null_environment()
        )
        return self._builder.insert_value(closure, closure_environment, 1, name="closure")

    def _emit_closure_destructor(self, name, environment_type, capture_types):
        function = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
            name=f"{name}.drop",
        )
        saved_builder = self._builder
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        environment = self._builder.bitcast(function.args[0], environment_type.as_pointer())
        for index, capture_type in enumerate(capture_types):
            field_pointer = self._builder.gep(
                environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            capture = self._builder.load(field_pointer)
            if self._type_ops_contains_complex(capture_type):  # type: ignore[attr-defined]
                self._release_typeops_value(capture, capture_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(capture, capture_type)
        self._builder.ret_void()
        self._builder = saved_builder
        return function
