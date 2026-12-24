"""Calls on junctions of callable values."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import FunctionType, JunctionType, NONE, SemanticType
from src.codegen.junctions.calls.shared import JunctionCallSupportCodegenMixin
from src.parser.schema import ASTNode, ASTType


class JunctionClosureCallsCodegenMixin(JunctionCallSupportCodegenMixin):
    def _emit_junction_callable_call(self, node: ASTNode) -> ir.Value:
        pointer = ir.IntType(8).as_pointer()
        symbol = node.metadata["resolved_symbol"]
        receiver_type = node.metadata.get("junction_callable_receiver_type", symbol.type)
        signature = node.metadata["junction_callable_signature"]
        receiver_node = ASTNode(type=ASTType.IDENTIFIER, value=node.value, token=node.token)
        receiver_node.metadata["resolved_symbol"] = symbol
        self._analysis["node_types"][self._keep_synthetic_node(receiver_node)] = receiver_type  # type: ignore[attr-defined]
        try:
            receiver = self._emit_expression(receiver_node, receiver_type)
        finally:
            self._analysis["node_types"].pop(id(receiver_node), None)
        self._retain_managed(receiver, receiver_type)
        arguments = node.metadata["bound_arguments"]
        distributed_indices = set(node.metadata["junction_callable_distributed_arguments"])
        prepared = [(receiver, receiver_type, None, True), *([None] * len(arguments))]
        temporaries = []
        source_indices = tuple(node.metadata.get("bound_argument_source_indices", range(len(node.children))))
        source_index = 0

        def prepare(index, argument, value=None):
            parameter_type = signature.parameters[index]
            argument_type = self._node_semantic_type(argument)
            if index in distributed_indices:
                if value is None:
                    value = self._emit_expression(argument, argument_type)
                    self._track_junction_call_temporary(argument, value, argument_type, temporaries)
                prepared[index + 1] = (value, argument_type, None, True)
            else:
                if value is None:
                    value = self._emit_expression(argument, parameter_type)
                    value = self._coerce_junction_argument(self._builder, value, argument_type, parameter_type)
                    self._track_junction_call_temporary(argument, value, parameter_type, temporaries)
                slot = self._entry_alloca(self._result_payload_llvm_type(parameter_type), "junction_callable_argument")
                self._builder.store(value, slot)
                prepared[index + 1] = (None, parameter_type, slot, False)

        for source in node.children:
            if source.type == ASTType.SPREAD_EXPRESSION:
                items = source.metadata["spread_items"]
                values, owned = self._emit_call_arguments(  # type: ignore[attr-defined]
                    [source],
                    items,
                    argument_types=tuple(
                        self._node_semantic_type(item)
                        if source_indices[source_index + offset] in distributed_indices
                        else signature.parameters[source_indices[source_index + offset]]
                        for offset, item in enumerate(items)
                    ),
                    source_indices=list(range(len(items))),
                )
                temporaries.extend(owned)
            else:
                items = [source.children[0] if source.type == ASTType.NAMED_ARGUMENT else source]
                values = [None]
            for argument, value in zip(items, values, strict=True):
                prepare(source_indices[source_index], argument, value)
                source_index += 1
        for index, argument in enumerate(arguments):
            if index not in source_indices:
                prepare(index, argument)

        argument_type = self.module.context.get_identified_type("sigil.junction_call_argument")
        if argument_type.is_opaque:
            argument_type.set_body(pointer, pointer, pointer, pointer)
        arguments_array = self._entry_alloca(ir.ArrayType(argument_type, len(prepared)), "junction_callable_arguments")
        ordered_parameters = list(source_indices)
        ordered_parameters.extend(index for index in range(len(arguments)) if index not in ordered_parameters)
        runtime_order = [0, *(index + 1 for index in ordered_parameters)]
        for index, parameter_index in enumerate(runtime_order):
            value, semantic_type, slot, is_distributed = prepared[parameter_index]
            fields = (
                value if is_distributed else ir.Constant(pointer, None),
                self._junction_type_ops_descriptor(semantic_type).bitcast(pointer),
                self._emit_string(str(semantic_type)),
                ir.Constant(pointer, None) if slot is None else self._void_pointer(slot),
            )
            entry = ir.Constant(argument_type, None)
            for field_index, field in enumerate(fields):
                entry = self._builder.insert_value(entry, field, field_index)
            self._builder.store(
                entry,
                self._builder.gep(
                    arguments_array, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
                ),
            )

        combinations = [(member,) for member in receiver_type.members]
        distributed_order = [index for index in ordered_parameters if index in distributed_indices]
        for parameter_index in distributed_order:
            argument_type = prepared[parameter_index + 1][1]
            combinations = [(*combo, member) for combo in combinations for member in argument_type.members]
        result_type = self._node_semantic_type(node)
        case_type = self.module.context.get_identified_type("sigil.junction_call_case")
        if case_type.is_opaque:
            case_type.set_body(ir.IntType(64), pointer, pointer, pointer, pointer, pointer)
        cases = self._entry_alloca(ir.ArrayType(case_type, len(combinations)), "junction_callable_cases")
        for case_index, members in enumerate(combinations):
            member_types = [members[0], *signature.parameters]
            for cursor, parameter_index in enumerate(distributed_order, start=1):
                member_types[parameter_index + 1] = members[cursor]
            output_type = result_type.members[case_index]
            if isinstance(output_type, JunctionType) and (
                isinstance(member_types[0], JunctionType)
                or any(isinstance(member_types[index + 1], JunctionType) for index in distributed_order)
            ):
                callback = self._emit_nested_junction_callable_callback(node, member_types, output_type, runtime_order)
            else:
                callback = self._emit_junction_callable_callback(signature, member_types, runtime_order)
            type_names = self._entry_alloca(ir.ArrayType(pointer, len(prepared)), "junction_callable_types")
            for index, parameter_index in enumerate(runtime_order):
                member_type = member_types[parameter_index]
                address = self._builder.gep(
                    type_names, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
                )
                self._builder.store(self._emit_string(str(member_type)), address)
            printer = self._junction_print_callback(output_type)
            fields = (
                ir.Constant(ir.IntType(64), len(prepared)),
                self._void_pointer(type_names),
                self._junction_type_ops_descriptor(output_type).bitcast(pointer),
                self._emit_string(str(output_type)),
                printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                callback.bitcast(pointer),
            )
            case = ir.Constant(case_type, None)
            for index, field in enumerate(fields):
                case = self._builder.insert_value(case, field, index)
            self._builder.store(
                case,
                self._builder.gep(cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), case_index)]),
            )
        runtime = self.module.globals.get("sigil_junction_map_call") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (ir.IntType(64), pointer, ir.IntType(8), pointer, ir.IntType(64))),
            name="sigil_junction_map_call",
        )
        result = self._builder.call(
            runtime,
            (
                ir.Constant(ir.IntType(64), len(prepared)),
                self._void_pointer(arguments_array),
                ir.Constant(ir.IntType(8), int(receiver_type.mode == "all")),
                self._void_pointer(cases),
                ir.Constant(ir.IntType(64), len(combinations)),
            ),
        )
        self._release_junction_call_temporaries(temporaries)
        self._release_managed(receiver, receiver_type)
        return result

    def _emit_nested_junction_callable_callback(
        self, node: ASTNode, member_types: list[SemanticType], result_type: JunctionType, runtime_order: list[int]
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_call_callback_index", 0)
        self._junction_call_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=self._module_symbol_name(f".sigil.junction.call.{index}"),
        )
        receiver_name = f"__junction_callable_{index}"
        arguments = [
            ASTNode(type=ASTType.IDENTIFIER, value=f"__junction_callable_argument_{index}_{i}")
            for i in range(len(member_types) - 1)
        ]
        receiver_type = member_types[0]
        if not isinstance(receiver_type, JunctionType):
            nested_mode = next(member.mode for member in member_types[1:] if isinstance(member, JunctionType))
            receiver_type = JunctionType(nested_mode, (receiver_type,))
        source_order = [index - 1 for index in runtime_order[1:]]
        synthetic = ASTNode(
            type=ASTType.CALL_EXPRESSION,
            value=receiver_name,
            children=[arguments[index] for index in source_order],
        )
        synthetic.metadata = {
            **node.metadata,
            "bound_arguments": arguments,
            "bound_argument_source_indices": tuple(source_order),
            "junction_callable_receiver_type": receiver_type,
            "junction_callable_distributed_arguments": tuple(
                i
                for i, member_type in enumerate(member_types[1:])
                if i in node.metadata["junction_callable_distributed_arguments"]
                and isinstance(member_type, JunctionType)
            ),
        }
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._locals = {}
            self._local_semantic_types = {}
            self._analysis["node_types"][self._keep_synthetic_node(synthetic)] = result_type  # type: ignore[attr-defined]
            temporary_receiver = None
            for i, (name, semantic_type) in enumerate(
                [
                    (receiver_name, member_types[0]),
                    *[(str(arg.value), kind) for arg, kind in zip(arguments, member_types[1:], strict=True)],
                ]
            ):
                address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_order.index(i))])
                )
                if i == 0 and not isinstance(semantic_type, JunctionType):
                    callable_value = self._builder.load(
                        self._builder.bitcast(address, self._llvm_type(semantic_type).as_pointer())
                    )
                    temporary_receiver = self._emit_junction_values(
                        receiver_type.mode, [(callable_value, semantic_type, False)], share=True
                    )
                    slot = self._builder.alloca(pointer, name="nested_callable_receiver")
                    self._builder.store(temporary_receiver, slot)
                    self._locals[name] = slot
                    self._local_semantic_types[name] = receiver_type
                    continue
                self._locals[name] = self._builder.bitcast(address, self._junction_member_slot_type(semantic_type))
                self._local_semantic_types[name] = semantic_type
                if i:
                    self._analysis["node_types"][self._keep_synthetic_node(arguments[i - 1])] = semantic_type  # type: ignore[attr-defined]
            value = self._emit_junction_callable_call(synthetic)
            if temporary_receiver is not None:
                self._release_managed(temporary_receiver, receiver_type)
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

    def _emit_junction_callable_callback(
        self, signature: FunctionType, member_types: list[SemanticType], runtime_order: list[int]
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
        address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), 0)]))
        closure = builder.load(builder.bitcast(address, self._llvm_type(signature).as_pointer()))
        callee = builder.extract_value(closure, 0)
        environment = builder.extract_value(closure, 1)
        call_arguments = []
        owned: list[tuple[ir.Value, SemanticType]] = []
        for argument_index, parameter_type in enumerate(signature.parameters, start=1):
            address = builder.load(
                builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_order.index(argument_index))])
            )
            argument = builder.load(
                builder.bitcast(address, self._junction_member_slot_type(member_types[argument_index]))
            )
            call_arguments.append(
                self._enter_junction_parameter(builder, argument, member_types[argument_index], parameter_type, owned)
            )
        value = builder.call(callee, (environment, *call_arguments))
        self._leave_junction_parameters(builder, owned)
        output_type = ir.IntType(8) if signature.returns == NONE else self._llvm_type(signature.returns)
        builder.store(
            ir.Constant(output_type, 0) if signature.returns == NONE else value,
            builder.bitcast(callback.args[1], output_type.as_pointer()),
        )
        builder.ret_void()
        return callback
