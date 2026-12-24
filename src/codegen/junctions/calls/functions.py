"""Distribution over arguments to a function, constructor, or closure."""

from __future__ import annotations

from typing import Any

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, VariableSymbol
from src.analyzer.types import FunctionType, JunctionType, NONE, SemanticType
from src.codegen.junctions.calls.shared import JunctionCallSupportCodegenMixin
from src.parser.schema import ASTNode, ASTType


class JunctionFunctionCallsCodegenMixin(JunctionCallSupportCodegenMixin):
    def _emit_distributed_member_call(self, access: ASTNode) -> ir.Value | None:
        """Emit a call through a class or a module, as `Door.open(any(1, 2))`, that runs for each member."""
        call = access
        while call.type == ASTType.CLASS_MEMBER_ACCESS and call.children:
            call = call.children[0]
        if not call.metadata.get("junction_static_call") and not (
            access.metadata.get("module_member_call") and call.metadata.get("junction_distributed_arguments")
        ):
            return None
        return self._emit_distributed_call(call, access)

    def _emit_distributed_call(self, node: ASTNode, access: ASTNode | None = None) -> ir.Value:
        """Emit a call for each member; ``access`` names the class or the module of the function."""
        symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
        result_type = self._node_semantic_type(node)
        is_constructor = isinstance(symbol, ClassSymbol)
        is_closure = access is None and (
            bool(node.metadata.get("local_function")) or isinstance(symbol, VariableSymbol)
        )
        if is_closure:
            node.metadata["local_function"] = True
        signature: Any = node.metadata.get("specialized_signature", getattr(symbol, "type", None))
        if is_constructor:
            if not isinstance(result_type, JunctionType):
                raise self._error("Distributed constructor has no junction result type")
            signature = FunctionType(
                "new", tuple(node.metadata.get("bound_argument_types", ())), result_type.members[0]
            )
        elif access is None and not isinstance(signature, FunctionType):
            raise self._error(f"Cannot distribute unresolved function '{node.value}'")
        function_name = node.metadata.get("codegen_name", getattr(symbol, "codegen_name", None) or str(node.value))
        type_arguments = tuple(
            self._substitute_type(argument, self._type_substitutions)  # type: ignore[attr-defined]
            for argument in node.metadata.get("resolved_type_arguments", ())
        )
        if type_arguments:
            function_name = (
                self._specialized_class_name(function_name, type_arguments)
                if is_constructor
                else self._specialized_function_name(function_name, type_arguments)
            )
        if is_constructor:
            function_name = f"{function_name}.new"
        no_function = is_closure or access is not None
        function = None if no_function else self.module.globals.get(function_name)
        if not no_function and not isinstance(function, ir.Function):
            function_type = (
                ir.FunctionType(
                    self._llvm_type(signature.returns),
                    [self._llvm_type(parameter) for parameter in signature.parameters],
                )
                if is_constructor
                else self._callable_function_type(signature)
            )
            function = ir.Function(self.module, function_type, name=function_name)

        bound_arguments = node.metadata.get("bound_arguments", node.children)
        parameter_types = [
            self._substitute_type(kind, self._type_substitutions)  # type: ignore[attr-defined]
            for kind in node.metadata.get("bound_argument_types") or signature.parameters
        ]
        distributed_indices = set(node.metadata["junction_distributed_arguments"])
        mode = node.metadata.get("junction_result_mode", "any")
        prepared = [None] * len(bound_arguments)
        temporaries = []
        source_indices = node.metadata.get("bound_argument_source_indices", range(len(node.children)))
        source_index = 0
        for source in node.children:
            spread = source.type == ASTType.SPREAD_EXPRESSION
            if spread:
                items = source.metadata["spread_items"]
                values, owned = self._emit_call_arguments(  # type: ignore[attr-defined]
                    [source],
                    items,
                    argument_types=tuple(
                        self._node_semantic_type(item)  # type: ignore[attr-defined]
                        if source_indices[source_index + offset] in distributed_indices
                        else parameter_types[source_indices[source_index + offset]]
                        for offset, item in enumerate(items)
                    ),
                    source_indices=list(range(len(items))),
                )
                temporaries.extend(owned)
            else:
                items = [source.children[0] if source.type == ASTType.NAMED_ARGUMENT else source]
                values = [None]
            for argument, value in zip(items, values, strict=True):
                index = source_indices[source_index]
                source_index += 1
                argument_type = self._node_semantic_type(argument)
                parameter_type = parameter_types[index]
                if index in distributed_indices:
                    if not isinstance(argument_type, JunctionType):
                        raise self._error("Distributed call argument is missing its junction type")
                    if not spread:
                        value = self._emit_expression(argument, argument_type)
                        self._track_junction_call_temporary(argument, value, argument_type, temporaries)
                    prepared[index] = (value, argument_type, None, True)
                else:
                    if not spread:
                        value = self._emit_expression(argument, parameter_type)
                    else:
                        argument_type = parameter_type
                    value = self._coerce_junction_argument(self._builder, value, argument_type, parameter_type)
                    slot = self._entry_alloca(self._result_payload_llvm_type(parameter_type), "junction_call_argument")
                    self._builder.store(value, slot)
                    prepared[index] = (None, parameter_type, slot, False)
                    if not spread:
                        self._track_junction_call_temporary(argument, value, parameter_type, temporaries)
        runtime_order = list(source_indices)
        runtime_order.extend(index for index in range(len(bound_arguments)) if index not in runtime_order)

        for index, argument in enumerate(bound_arguments):
            if prepared[index] is not None:
                continue
            parameter_type = parameter_types[index]
            argument_type = self._node_semantic_type(argument)
            if index in distributed_indices:
                if not isinstance(argument_type, JunctionType):
                    raise self._error("Distributed default argument is missing its junction type")
                value = self._emit_expression(argument, argument_type)
                prepared[index] = (value, argument_type, None, True)
                self._track_junction_call_temporary(argument, value, argument_type, temporaries)
            else:
                value = self._emit_expression(argument, parameter_type)
                value = self._coerce_junction_argument(self._builder, value, argument_type, parameter_type)
                slot = self._entry_alloca(self._result_payload_llvm_type(parameter_type), "junction_call_argument")
                self._builder.store(value, slot)
                prepared[index] = (None, parameter_type, slot, False)
                self._track_junction_call_temporary(argument, value, parameter_type, temporaries)

        prepared = list(prepared)
        closure_slots = None
        if is_closure:
            closure = self._generic_local_closure(node)  # type: ignore[attr-defined]
            if closure is None:
                closure_slot = self._junction_receiver_slot(str(node.value))
                if closure_slot is None:
                    raise self._error(f"Cannot lower unresolved local function '{node.value}'")
                closure = self._builder.load(closure_slot, name="junction_closure")
            closure_function = self._builder.extract_value(closure, 0, name="junction_closure_function")
            closure_environment = self._builder.extract_value(closure, 1, name="junction_closure_environment")
            function_slot = self._entry_alloca(closure_function.type, "junction_closure_function_value")
            environment_slot = self._entry_alloca(closure_environment.type, "junction_closure_environment_value")
            self._builder.store(closure_function, function_slot)
            self._builder.store(closure_environment, environment_slot)
            closure_slots = (function_slot, environment_slot)

        combinations = [()]
        for parameter_index in runtime_order:
            _, argument_type, _, is_distributed = prepared[parameter_index]
            if is_distributed:
                combinations = [(*combo, member) for combo in combinations for member in argument_type.members]

        pointer = ir.IntType(8).as_pointer()
        argument_type = self.module.context.get_identified_type("sigil.junction_call_argument")
        if argument_type.is_opaque:
            argument_type.set_body(pointer, pointer, pointer, pointer)
        runtime_argument_count = len(prepared) + (2 if is_closure else 0)
        argument_array = self._entry_alloca(
            ir.ArrayType(argument_type, runtime_argument_count), "junction_call_arguments"
        )
        for index, parameter_index in enumerate(runtime_order):
            junction, semantic_type, slot, is_distributed = prepared[parameter_index]
            descriptor = self._junction_type_ops_descriptor(semantic_type)
            entry = ir.Constant(argument_type, None)
            fields = (
                junction if is_distributed else ir.Constant(pointer, None),
                descriptor.bitcast(pointer),
                self._emit_string(str(semantic_type)),
                ir.Constant(pointer, None) if is_distributed else self._void_pointer(slot),
            )
            for field_index, value in enumerate(fields):
                entry = self._builder.insert_value(entry, value, field_index)
            item_pointer = self._builder.gep(
                argument_array, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            self._builder.store(entry, item_pointer)
        if closure_slots is not None:
            for offset, (slot, type_name) in enumerate(
                zip(closure_slots, ("__closure_function", "__closure_environment"), strict=True),
                start=len(prepared),
            ):
                entry = ir.Constant(argument_type, None)
                values = (
                    ir.Constant(pointer, None),
                    ir.Constant(pointer, None),
                    self._emit_string(type_name),
                    self._void_pointer(slot),
                )
                for field_index, value in enumerate(values):
                    entry = self._builder.insert_value(entry, value, field_index)
                self._builder.store(
                    entry,
                    self._builder.gep(
                        argument_array,
                        [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), offset)],
                        inbounds=True,
                    ),
                )

        result_type = self._node_semantic_type(node)
        if not isinstance(result_type, JunctionType):
            raise self._error("Distributed call has no junction result type")
        case_type = self.module.context.get_identified_type("sigil.junction_call_case")
        if case_type.is_opaque:
            case_type.set_body(ir.IntType(64), pointer, pointer, pointer, pointer, pointer)
        cases = self._entry_alloca(ir.ArrayType(case_type, len(combinations)), "junction_call_cases")
        for case_index, members in enumerate(combinations):
            parameter_member_types = [None] * len(prepared)
            member_cursor = 0
            for parameter_index in runtime_order:
                _, semantic_type, _, is_distributed = prepared[parameter_index]
                if is_distributed:
                    parameter_member_types[parameter_index] = members[member_cursor]
                    member_cursor += 1
                else:
                    parameter_member_types[parameter_index] = semantic_type
            runtime_member_types = [parameter_member_types[index] for index in runtime_order]
            output_type = result_type.members[case_index]
            nested_argument = any(
                index in distributed_indices and isinstance(member_type, JunctionType)
                for index, member_type in enumerate(parameter_member_types)
            )
            if nested_argument and isinstance(output_type, JunctionType):
                callback = self._emit_nested_distributed_call_callback(
                    node, parameter_member_types, output_type, parameter_types, runtime_order, access
                )
            elif access is not None:
                callback = self._emit_member_call_callback(
                    access, runtime_member_types, parameter_types, output_type, runtime_order
                )
            else:
                callback = self._emit_junction_call_callback(
                    function,
                    parameter_member_types,
                    output_type,
                    has_environment=not is_constructor,
                    signature=signature,
                    expected_argument_types=parameter_types,
                    dynamic_callable=is_closure,
                    argument_order=runtime_order,
                )
            case_type_count = len(runtime_member_types) + (2 if is_closure else 0)
            type_names = self._entry_alloca(ir.ArrayType(pointer, case_type_count), "junction_call_types")
            for index, member_type in enumerate(runtime_member_types):
                name_pointer = self._builder.gep(
                    type_names, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                self._builder.store(self._emit_string(str(member_type)), name_pointer)
            if is_closure:
                for offset, type_name in enumerate(
                    ("__closure_function", "__closure_environment"), start=len(runtime_member_types)
                ):
                    name_pointer = self._builder.gep(
                        type_names,
                        [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), offset)],
                        inbounds=True,
                    )
                    self._builder.store(self._emit_string(type_name), name_pointer)
            ops = self._junction_type_ops_descriptor(result_type.members[case_index])
            printer = self._junction_print_callback(result_type.members[case_index])
            fields = (
                ir.Constant(ir.IntType(64), case_type_count),
                self._void_pointer(type_names),
                ops.bitcast(pointer),
                self._emit_string(str(result_type.members[case_index])),
                printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                callback.bitcast(pointer),
            )
            entry = ir.Constant(case_type, None)
            for field_index, value in enumerate(fields):
                entry = self._builder.insert_value(entry, value, field_index)
            entry_pointer = self._builder.gep(
                cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), case_index)], inbounds=True
            )
            self._builder.store(entry, entry_pointer)

        runtime = self.module.globals.get("sigil_junction_map_call") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (ir.IntType(64), pointer, ir.IntType(8), pointer, ir.IntType(64))),
            name="sigil_junction_map_call",
        )
        result = self._builder.call(
            runtime,
            (
                ir.Constant(ir.IntType(64), runtime_argument_count),
                self._void_pointer(argument_array),
                ir.Constant(ir.IntType(8), int(mode == "all")),
                self._void_pointer(cases),
                ir.Constant(ir.IntType(64), len(combinations)),
            ),
            name="junction_call_result",
        )
        self._release_junction_call_temporaries(temporaries)
        return result

    def _emit_member_call_callback(
        self,
        access: ASTNode,
        member_types: list[SemanticType],
        parameter_types: list[SemanticType],
        result_type: SemanticType,
        runtime_order: list[int],
    ) -> ir.Function:
        index = getattr(self, "_junction_call_callback_index", 0)
        self._junction_call_callback_index = index + 1
        arguments = [
            ASTNode(type=ASTType.IDENTIFIER, value=f"__member_call_argument_{index}_{i}")
            for i in range(len(parameter_types))
        ]
        return self._emit_source_call_callback(
            f".sigil.junction.call.{index}",
            self._access_with(access, arguments),
            arguments,
            member_types,
            parameter_types,
            result_type,
            runtime_order,
        )

    @classmethod
    def _access_with(cls, node: ASTNode, arguments: list[ASTNode]) -> ASTNode:
        """Copy the access and its call, with one value for each parameter."""
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            children = [cls._access_with(node.children[0], arguments)]
            return ASTNode(node.type, node.value, children, node.token, dict(node.metadata))
        metadata = {
            **node.metadata,
            "bound_arguments": arguments,
            "bound_argument_source_indices": range(len(arguments)),
            "bound_argument_defaults": [False] * len(arguments),
            "junction_static_call": False,
        }
        return ASTNode(node.type, node.value, arguments, node.token, metadata)

    def _emit_nested_distributed_call_callback(
        self,
        node: ASTNode,
        argument_types: list[SemanticType],
        result_type: JunctionType,
        parameter_types: list[SemanticType],
        runtime_order: list[int],
        access: ASTNode | None = None,
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_call_callback_index", 0)
        self._junction_call_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=self._module_symbol_name(f".sigil.junction.call.{index}"),
        )
        arguments = [
            ASTNode(type=ASTType.IDENTIFIER, value=f"__nested_call_argument_{index}_{i}")
            for i in range(len(argument_types))
        ]
        synthetic = ASTNode(type=ASTType.CALL_EXPRESSION, value=node.value, children=arguments)
        synthetic.metadata = {
            **node.metadata,
            "bound_arguments": arguments,
            "bound_argument_types": parameter_types,
            "bound_argument_source_indices": tuple(range(len(arguments))),
            "function_declaration_id": None
            if node.metadata.get("local_function")
            else node.metadata.get("function_declaration_id"),
            "junction_distributed_arguments": tuple(
                i
                for i in node.metadata["junction_distributed_arguments"]
                if isinstance(argument_types[i], JunctionType)
            ),
            "junction_result_mode": result_type.mode,
        }
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._locals = {}
            self._local_semantic_types = {}
            self._analysis["node_types"][self._keep_synthetic_node(synthetic)] = result_type  # type: ignore[attr-defined]
            for i, argument in enumerate(arguments):
                runtime_index = runtime_order.index(i)
                address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
                )
                self._locals[str(argument.value)] = self._builder.bitcast(
                    address, self._junction_member_slot_type(argument_types[i])
                )
                self._local_semantic_types[str(argument.value)] = argument_types[i]
                self._analysis["node_types"][self._keep_synthetic_node(argument)] = argument_types[i]  # type: ignore[attr-defined]
            if node.metadata.get("local_function"):
                symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
                signature = node.metadata.get("specialized_signature", getattr(symbol, "type", None))
                if not isinstance(signature, FunctionType):
                    raise self._error(f"Cannot lower unresolved local function '{node.value}'")
                function_type = self._callable_function_type(signature).as_pointer()
                function_address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), len(arguments))])
                )
                function = self._builder.load(self._builder.bitcast(function_address, function_type.as_pointer()))
                environment_address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), len(arguments) + 1)])
                )
                environment = self._builder.load(self._builder.bitcast(environment_address, pointer.as_pointer()))
                closure_type = self._callable_value_type(signature)
                closure = ir.Constant(closure_type, None)
                closure = self._builder.insert_value(closure, function, 0)
                closure = self._builder.insert_value(closure, environment, 1)
                slot = self._builder.alloca(closure_type, name="nested_call_closure")
                self._builder.store(closure, slot)
                self._locals[str(node.value)] = slot
            value = self._emit_distributed_call(synthetic, access)
            self._builder.store(
                value, self._builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer())
            )
            self._builder.ret_void()
        finally:
            for argument in arguments:
                self._analysis["node_types"].pop(id(argument), None)
            self._analysis["node_types"].pop(id(synthetic), None)
            self._builder = previous_builder
            self._locals = previous_locals
            self._local_semantic_types = previous_types
        return callback

    def _emit_junction_call_callback(
        self,
        function: ir.Function | None,
        argument_types: list[SemanticType],
        result_type: SemanticType,
        *,
        has_environment: bool = True,
        signature: FunctionType,
        expected_argument_types: list[SemanticType],
        dynamic_callable: bool = False,
        argument_order: list[int] | None = None,
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_call_callback_index", 0)
        self._junction_call_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=self._module_symbol_name(f".sigil.junction.call.{index}"),
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        arguments = [None] * len(argument_types)
        owned: list[tuple[ir.Value, SemanticType]] = []
        order = argument_order or list(range(len(argument_types)))
        for runtime_index, parameter_index in enumerate(order):
            semantic_type = argument_types[parameter_index]
            address = builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
            address = builder.load(address)
            typed_address = builder.bitcast(address, self._junction_member_slot_type(semantic_type))
            value = builder.load(typed_address)
            arguments[parameter_index] = self._enter_junction_parameter(
                builder, value, semantic_type, expected_argument_types[parameter_index], owned
            )
        if dynamic_callable:
            function_type = self._callable_function_type(signature)
            function_address = builder.load(
                builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), len(argument_types))])
            )
            function_pointer = builder.load(builder.bitcast(function_address, function_type.as_pointer().as_pointer()))
            environment_address = builder.load(
                builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), len(argument_types) + 1)])
            )
            environment = builder.load(builder.bitcast(environment_address, ir.IntType(8).as_pointer().as_pointer()))
            callable_function = builder.bitcast(function_pointer, function_type.as_pointer())
            result = builder.call(callable_function, [environment, *arguments], name="distributed_closure_call")
        else:
            function_arguments = [self._null_environment(), *arguments] if has_environment else arguments
            result = builder.call(function, function_arguments, name="distributed_call")
        self._leave_junction_parameters(builder, owned)
        if result_type == NONE:
            builder.store(ir.Constant(ir.IntType(8), 0), builder.bitcast(callback.args[1], ir.IntType(8).as_pointer()))
        else:
            result_llvm_type = self._llvm_type(result_type)
            if result.type != result_llvm_type and isinstance(result.type, ir.PointerType):
                result = builder.bitcast(result, result_llvm_type, name="distributed_result_cast")
            builder.store(result, builder.bitcast(callback.args[1], result_llvm_type.as_pointer()))
        builder.ret_void()
        return callback
