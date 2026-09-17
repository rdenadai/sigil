"""Protocol fat values and dynamic witness-table lowering."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.types import ClassType, GenericType, OptionType, ProtocolType, TypeParameterType
from src.parser.schema import ASTNode, ASTType


class ProtocolCodegenMixin:
    def _declare_protocol_types(self) -> None:
        self._protocol_types: dict[str, ir.IdentifiedStructType] = {}
        self._protocol_witness_types: dict[str, ir.IdentifiedStructType] = {}
        self._protocol_slots: dict[str, dict[str, int]] = {}
        self._protocol_witness_globals: dict[tuple[str, str, str], ir.GlobalVariable] = {}
        byte_pointer = ir.IntType(8).as_pointer()
        for symbol in self._analysis["symbols"].values():
            if not isinstance(symbol, ProtocolSymbol):
                continue
            protocol_name = symbol.name
            witness_type = self.module.context.get_identified_type(f"sigil.witness.{protocol_name}")
            protocol_type = self.module.context.get_identified_type(f"sigil.protocol.{protocol_name}")
            members = list(symbol.methods) + [name for name in symbol.attributes for _ in (0, 1)]
            if witness_type.is_opaque:
                witness_type.set_body(*([byte_pointer] * len(members)))
            if protocol_type.is_opaque:
                protocol_type.set_body(byte_pointer, witness_type.as_pointer())
            self._protocol_types[protocol_name] = protocol_type
            self._protocol_witness_types[protocol_name] = witness_type
            self._protocol_slots[protocol_name] = {
                **{name: index for index, name in enumerate(symbol.methods)},
                **{
                    f"{name}.{operation}": len(symbol.methods) + index * 2 + offset
                    for index, name in enumerate(symbol.attributes)
                    for operation, offset in (("read", 0), ("write", 1))
                },
            }

    def _protocol_llvm_type(self, semantic_type: object) -> ir.Type:
        protocol = semantic_type if isinstance(semantic_type, ProtocolType) else semantic_type.base
        protocol_type = self._protocol_types.get(protocol.name)
        if protocol_type is None:
            raise self._error(f"Unknown protocol '{protocol.name}' in codegen")
        return protocol_type

    def _protocol_value_type(self, semantic_type: object) -> bool:
        return isinstance(semantic_type, ProtocolType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ProtocolType)
        )

    def _protocol_global_name(self, semantic_type: object) -> str:
        protocol = semantic_type if isinstance(semantic_type, ProtocolType) else semantic_type.base
        return protocol.name

    @staticmethod
    def _protocol_instance_key(semantic_type: object) -> str:
        if not isinstance(semantic_type, GenericType):
            return ""
        bindings = ",".join(f"{name}={value}" for name, value in semantic_type.associated_bindings)
        return f"{semantic_type}|{bindings}" if bindings else str(semantic_type)

    def _emit_protocol_witnesses(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            class_name = str(node.value)
            class_symbol = self._analysis["symbols"].get(class_name)
            if not isinstance(class_symbol, ClassSymbol):
                continue
            class_specializations = {()}
            if class_symbol.type_parameters:
                class_specializations = {
                    tuple(call.metadata["resolved_type_arguments"])
                    for call in self._nodes(self._ast)
                    if call.type == ASTType.CALL_EXPRESSION
                    and call.value == class_name
                    and "resolved_type_arguments" in call.metadata
                }
            for type_arguments in class_specializations:
                class_bindings = dict(zip(class_symbol.type_parameters, type_arguments, strict=True))
                specialized_class_name = (
                    self._specialized_class_name(class_name, type_arguments) if type_arguments else class_name
                )
                for protocol_name, template in class_symbol.protocol_implementations.items():
                    protocol = self._analysis["symbols"].get(protocol_name)
                    if not isinstance(protocol, ProtocolSymbol):
                        continue
                    implementation_type = class_symbol.protocol_specializations.get(protocol_name, {}).get(
                        type_arguments
                    ) or self._substitute_type(template, class_bindings)
                    instance_key = self._protocol_instance_key(implementation_type)
                    witness_type = self._protocol_witness_types[protocol_name]
                    global_value = ir.GlobalVariable(
                        self.module,
                        witness_type,
                        name=f"sigil.witness.{protocol_name}.{specialized_class_name}.{instance_key}",
                    )
                    global_value.global_constant = True
                    global_value.linkage = "internal"
                    global_value.initializer = ir.Constant(witness_type, None)
                    self._protocol_witness_globals[(protocol_name, specialized_class_name, instance_key)] = global_value
                    values: list[ir.Value] = []
                    for method_name, method in protocol.methods.items():
                        values.append(
                            self._protocol_method_adapter(
                                specialized_class_name,
                                class_symbol,
                                protocol,
                                method_name,
                                method,
                                implementation_type,
                            )
                        )
                    for field_name, field in protocol.attributes.items():
                        values.append(
                            self._emit_protocol_field_adapter(
                                specialized_class_name,
                                class_symbol,
                                protocol,
                                field_name,
                                field.type,
                                False,
                                implementation_type,
                            )
                        )
                        values.append(
                            self._emit_protocol_field_adapter(
                                specialized_class_name,
                                class_symbol,
                                protocol,
                                field_name,
                                field.type,
                                True,
                                implementation_type,
                            )
                        )
                    global_value.initializer = ir.Constant(witness_type, values)

    def _protocol_method_adapter(self, class_name, class_symbol, protocol, method_name, method, implementation_type):
        bindings = (
            dict(zip(protocol.type_parameters, implementation_type.arguments, strict=True))
            if isinstance(implementation_type, GenericType)
            else {}
        )
        if isinstance(implementation_type, GenericType):
            bindings.update(dict(implementation_type.associated_bindings))
        signature = self._substitute_type(method.type, bindings)
        if not signature.parameters or not isinstance(signature.parameters[0], TypeParameterType):
            raise self._error(f"Protocol method '{protocol.name}.{method_name}' must declare Self")
        source_class_name = class_name.split(".", 1)[0]
        implementation = next(
            (
                owner.methods[method_name]
                for owner_name in (source_class_name, *class_symbol.mro[1:])
                if isinstance(owner := self._analysis["symbols"].get(owner_name), ClassSymbol)
                and method_name in owner.methods
            ),
            None,
        )
        if implementation is None:
            raise self._error(f"Missing protocol method '{class_name}.{method_name}'")
        implementation_owner = next(
            (
                owner_name
                for owner_name in (source_class_name, *class_symbol.mro[1:])
                if isinstance(owner := self._analysis["symbols"].get(owner_name), ClassSymbol)
                and method_name in owner.methods
            ),
            source_class_name,
        )
        parameter_types = tuple(
            self._protocol_llvm_type(protocol.type)
            if isinstance(parameter, TypeParameterType)
            else self._llvm_type(parameter)
            for parameter in signature.parameters[1:]
        )
        return_type = self._protocol_return_llvm_type(signature.returns, protocol.type)
        adapter_type = ir.FunctionType(
            return_type,
            [ir.IntType(8).as_pointer(), *parameter_types],
        )
        adapter = ir.Function(
            self.module, adapter_type, name=f"sigil.protocol.{protocol.name}.{class_name}.{method_name}"
        )
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        function_name = f"{class_name}.{method_name}"
        function = self.module.globals.get(function_name)
        if not isinstance(function, ir.Function) and implementation_owner != source_class_name:
            if len(class_symbol.bases) > 1 and "." not in class_name:
                function_name = f"{class_name}.__{implementation_owner}.{method_name}"
                function = self.module.globals.get(function_name)
            else:
                function_name = f"{implementation_owner}.{method_name}"
                function = self.module.globals.get(function_name)
        if not isinstance(function, ir.Function):
            raise self._error(f"Missing protocol implementation '{class_name}.{method_name}'")
        implementation_class_type = self._class_types[
            class_name if function_name.startswith(f"{class_name}.") else implementation_owner
        ]
        receiver = builder.bitcast(adapter.args[0], implementation_class_type.as_pointer(), name="protocol_receiver")
        call_arguments = []
        expected_witness = self._protocol_witness_globals[
            (protocol.name, class_name, self._protocol_instance_key(implementation_type))
        ]
        for index, parameter in enumerate(signature.parameters[1:], start=1):
            argument = adapter.args[index]
            if isinstance(parameter, TypeParameterType):
                other_witness = builder.extract_value(argument, 1, name="self_witness")
                mismatch = builder.icmp_unsigned("!=", other_witness, expected_witness, name="self_mismatch")
                trap_block = adapter.append_basic_block(f"trap_self_mismatch_{index}")
                continue_block = adapter.append_basic_block(f"after_self_check_{index}")
                builder.cbranch(mismatch, trap_block, continue_block)
                trap_builder = ir.IRBuilder(trap_block)
                trap = self.module.globals.get("llvm.trap") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                )
                trap_builder.call(trap, ())
                trap_builder.unreachable()
                builder.position_at_end(continue_block)
                call_arguments.append(
                    builder.bitcast(builder.extract_value(argument, 0), implementation_class_type.as_pointer())
                )
            else:
                call_arguments.append(argument)
        result = builder.call(function, [receiver, *call_arguments], name="protocol_method")
        if isinstance(signature.returns, TypeParameterType) or (
            isinstance(signature.returns, OptionType) and isinstance(signature.returns.inner, TypeParameterType)
        ):
            result = self._protocol_from_class_result(builder, result, expected_witness, protocol, signature.returns)
        builder.ret(result)
        return adapter.bitcast(ir.IntType(8).as_pointer())

    def _protocol_return_llvm_type(self, semantic_type, protocol_type):
        if isinstance(semantic_type, TypeParameterType):
            return self._protocol_llvm_type(protocol_type)
        if isinstance(semantic_type, OptionType):
            return ir.LiteralStructType(
                [ir.IntType(1), self._protocol_return_llvm_type(semantic_type.inner, protocol_type)]
            )
        return self._llvm_type(semantic_type)

    def _protocol_from_class_result(self, builder, value, witness, protocol, semantic_type):
        if isinstance(semantic_type, TypeParameterType):
            result = ir.Constant(self._protocol_llvm_type(protocol.type), None)
            result = builder.insert_value(result, builder.bitcast(value, ir.IntType(8).as_pointer()), 0)
            return builder.insert_value(result, witness, 1)
        if isinstance(semantic_type, OptionType) and isinstance(semantic_type.inner, TypeParameterType):
            payload = builder.extract_value(value, 1, name="protocol_option_payload")
            protocol_payload = self._protocol_from_class_result(
                builder, payload, witness, protocol, semantic_type.inner
            )
            result = ir.Constant(self._protocol_return_llvm_type(semantic_type, protocol.type), None)
            result = builder.insert_value(result, builder.extract_value(value, 0), 0)
            return builder.insert_value(result, protocol_payload, 1)
        raise self._error(f"Unsupported nested protocol return type '{semantic_type}'")

    def _emit_protocol_field_adapter(
        self, class_name, class_symbol, protocol, field_name, field_type, write, implementation_type
    ):
        bindings = (
            dict(zip(protocol.type_parameters, implementation_type.arguments, strict=True))
            if isinstance(implementation_type, GenericType)
            else {}
        )
        if isinstance(implementation_type, GenericType):
            bindings.update(dict(implementation_type.associated_bindings))
        field_type = self._substitute_type(field_type, bindings)
        llvm_field_type = self._llvm_type(field_type)
        parameters = [ir.IntType(8).as_pointer()]
        return_type = ir.VoidType() if write else llvm_field_type
        if write:
            parameters.append(llvm_field_type)
        adapter = ir.Function(
            self.module,
            ir.FunctionType(return_type, parameters),
            name=f"sigil.protocol.{protocol.name}.{class_name}.{field_name}.{'write' if write else 'read'}",
        )
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        receiver = builder.bitcast(
            adapter.args[0], self._class_types[class_name].as_pointer(), name="protocol_receiver"
        )
        field_index = self._class_fields[class_name].get(field_name)
        if field_index is None:
            raise self._error(f"Missing protocol field '{class_name}.{field_name}'")
        pointer = builder.gep(receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 2)])
        if write:
            previous_builder = self._builder
            self._builder = builder
            try:
                self._retain_managed(adapter.args[1], field_type)
                self._release_managed(builder.load(pointer, name="protocol_field_to_release"), field_type)
            finally:
                self._builder = previous_builder
            builder.store(adapter.args[1], pointer)
            builder.ret_void()
        else:
            builder.ret(builder.load(pointer, name="protocol_field"))
        return adapter.bitcast(ir.IntType(8).as_pointer())

    def _emit_protocol_value(self, node: ASTNode, protocol_type: object) -> ir.Value:
        actual_type = self._analysis["node_types"].get(id(node))
        if not isinstance(actual_type, (ClassType, GenericType)) or (
            isinstance(actual_type, GenericType) and not isinstance(actual_type.base, ClassType)
        ):
            raise self._error(f"Protocol value requires a class value, got {actual_type}")
        class_name = (
            actual_type.name
            if isinstance(actual_type, ClassType)
            else self._specialized_class_name(actual_type.base.name, actual_type.arguments)
        )
        value = self._emit_expression(node, actual_type)
        witness = self._protocol_witness_globals.get(
            (self._protocol_global_name(protocol_type), class_name, self._protocol_instance_key(protocol_type))
        )
        if witness is None and isinstance(protocol_type, ProtocolType):
            matches = [
                value
                for (name, candidate_class, _), value in self._protocol_witness_globals.items()
                if name == self._protocol_global_name(protocol_type) and candidate_class == class_name
            ]
            if len(matches) == 1:
                witness = matches[0]
        if witness is None:
            raise self._error(
                f"Class '{class_name}' has no witness for protocol '{self._protocol_global_name(protocol_type)}'"
            )
        result = ir.Constant(self._protocol_llvm_type(protocol_type), None)
        result = self._builder.insert_value(result, self._builder.bitcast(value, ir.IntType(8).as_pointer()), 0)
        return self._builder.insert_value(result, witness, 1)
