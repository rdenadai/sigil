"""Distributed function, constructor, closure, method, and field access calls."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    ClassType,
    CollectionType,
    EntryType,
    FLOAT32,
    FLOAT64,
    FunctionType,
    GenericType,
    INT8,
    INT32,
    INT64,
    JunctionType,
    MapType,
    NONE,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    STRING,
    TupleType,
)
from src.parser.schema import ASTNode, ASTType


class JunctionCallsCodegenMixin:
    def _junction_receiver_slot(self, name: str, node: ASTNode | None = None) -> ir.Value | None:
        resolved = node.metadata.get("resolved_receiver_symbol") if node is not None else None
        if resolved is not None:
            global_value = self.module.globals.get(resolved.codegen_name)  # type: ignore[attr-defined]
            if not isinstance(global_value, ir.GlobalVariable):
                global_value = ir.GlobalVariable(
                    self.module,  # type: ignore[attr-defined]
                    self._llvm_type(resolved.type),  # type: ignore[attr-defined]
                    name=resolved.codegen_name,
                )
            return global_value
        if name in self._default_values:  # type: ignore[attr-defined]
            value = self._default_values[name]  # type: ignore[attr-defined]
            slot = self._entry_alloca(value.type, "junction_default_receiver")
            self._builder.store(value, slot)  # type: ignore[has-type]
            return slot
        slot = self._locals.get(name)
        if slot is not None:
            return slot
        capture = getattr(self, "_active_captures", {}).get(name)
        if capture is not None:
            environment, _, capture_index = capture
            return self._builder.gep(
                environment,
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), capture_index)],
                inbounds=True,
            )
        symbol = self._analysis["symbols"].get(name)
        codegen_name = getattr(symbol, "codegen_name", None)
        global_value = self.module.globals.get(codegen_name) if codegen_name else None
        if global_value is None and codegen_name and getattr(symbol, "type", None) is not None:
            global_value = ir.GlobalVariable(self.module, self._llvm_type(symbol.type), name=codegen_name)
        return global_value if isinstance(global_value, ir.GlobalVariable) else None

    @staticmethod
    def _junction_member_expression_owned(node: ASTNode) -> bool:
        return node.type == ASTType.CLASS_MEMBER_ACCESS and bool(
            node.metadata.get("junction_member_plan") or node.metadata.get("junction_scalar_receiver_distributed")
        )

    def _junction_member_write_result_owned(self, node: ASTNode) -> bool:
        if node.type != ASTType.ASSIGNMENT_EXPRESSION or not node.metadata.get("junction_member_write_plan"):
            return False
        if node.metadata.get("junction_member_write_result_owned"):
            return True
        source = node.children[1]
        if self._junction_member_expression_owned(source):
            return True
        if source.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._junction_member_write_result_owned(source)
        return source.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}

    def _junction_contains_only_bools(self, semantic_type: JunctionType) -> bool:
        return all(
            self._junction_contains_only_bools(member) if isinstance(member, JunctionType) else member == BOOL
            for member in semantic_type.members
        )

    def _junction_print_callback(self, semantic_type: SemanticType) -> ir.Function | None:
        if isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            printers = [self._junction_print_callback(member) for member in semantic_type.elements]
            if any(printer is None for printer in printers):
                return None
            pointer = ir.IntType(8).as_pointer()
            index = getattr(self, "_junction_tuple_print_index", 0)
            self._junction_tuple_print_index = index + 1
            callback = ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (pointer,)),
                name=f".sigil.junction.tuple.print.{index}",
            )
            builder = ir.IRBuilder(callback.append_basic_block("entry"))
            putchar = self.module.globals.get("putchar") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(32), (ir.IntType(32),)), name="putchar"
            )
            builder.call(putchar, (ir.Constant(ir.IntType(32), ord("[")),))
            tuple_value = builder.bitcast(callback.args[0], self._llvm_type(semantic_type).as_pointer())
            for member_index, printer in enumerate(printers):
                if member_index:
                    for character in ", ":
                        builder.call(putchar, (ir.Constant(ir.IntType(32), ord(character)),))
                member = builder.gep(
                    tuple_value, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), member_index)]
                )
                builder.call(printer, (builder.bitcast(member, pointer),))
            builder.call(putchar, (ir.Constant(ir.IntType(32), ord("]")),))
            builder.ret_void()
            return callback
        suffixes = {
            NONE: "none",
            BOOL: "bool",
            BYTE: "byte",
            INT8: "i8",
            INT32: "i32",
            INT64: "i64",
            CHAR: "char",
            FLOAT32: "f32",
            FLOAT64: "f64",
            COMPLEX: "complex",
            STRING: "string",
        }
        suffix = "nested" if isinstance(semantic_type, JunctionType) else suffixes.get(semantic_type)
        if suffix is None:
            return None
        name = f"sigil_junction_print_{suffix}"
        function = self.module.globals.get(name)
        return (
            function
            if isinstance(function, ir.Function)
            else ir.Function(self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name=name)
        )

    def _junction_print_supported(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, JunctionType):
            return all(self._junction_print_supported(member) for member in semantic_type.members)
        return self._junction_print_callback(semantic_type) is not None

    def _track_junction_call_temporary(self, node: ASTNode, value, semantic_type, temporaries) -> None:
        managed = isinstance(semantic_type, ArrayType) or self._managed_value_needs_traversal(semantic_type)
        if isinstance(semantic_type, OptionType):
            managed = managed or self._managed_value_needs_traversal(semantic_type.inner)
            managed = managed or self._managed_runtime(semantic_type.inner, "release") is not None
        if not managed and self._managed_runtime(semantic_type, "release") is None:
            return
        if self._junction_expression_is_borrowed(node):
            self._retain_managed(value, semantic_type)
        if managed or self._managed_runtime(semantic_type, "release") is not None:
            temporaries.append((value, semantic_type))
            if not any(tracked is value for tracked, _ in getattr(self, "_expression_temporaries", ())):
                self._track_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]

    def _release_junction_call_temporaries(self, temporaries) -> None:
        for value, semantic_type in temporaries:
            if any(tracked_value is value for tracked_value, _ in getattr(self, "_expression_temporaries", ())):
                self._release_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(value, semantic_type)

    def _emit_scalar_receiver_distributed_method(self, node: ASTNode) -> ir.Value:
        receiver_type = node.metadata["junction_scalar_receiver_type"]
        result_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        receiver_name = str(node.value)
        receiver_slot = self._junction_receiver_slot(receiver_name, node)
        if not isinstance(result_type, JunctionType):
            raise self._error("Distributed scalar method call has no resolved receiver or result type")
        if receiver_slot is None:
            raise self._error(f"Cannot lower unresolved class receiver '{receiver_name}'")
        receiver = self._builder.load(receiver_slot, name="scalar_method_receiver")
        junction_type = JunctionType(result_type.mode, (receiver_type,))
        junction = self._emit_junction_values(result_type.mode, [(receiver, receiver_type, False)])
        self._track_expression_temporary(junction, junction_type)  # type: ignore[attr-defined]
        slot = self._entry_alloca(self._llvm_type(junction_type), "scalar_method_receiver_junction")
        self._builder.store(junction, slot)
        index = getattr(self, "_junction_scalar_receiver_index", 0)
        self._junction_scalar_receiver_index = index + 1
        temporary_name = f".junction.scalar.receiver.{index}"
        original_value = node.value
        previous_plan = node.metadata.get("junction_member_plan")
        receiver_symbol = node.metadata.pop("resolved_receiver_symbol", None)
        self._locals[temporary_name] = slot
        self._local_semantic_types[temporary_name] = junction_type
        node.value = temporary_name
        node.metadata["junction_member_plan"] = (
            "junction",
            result_type.mode,
            (("member", receiver_type, node),),
        )
        try:
            result = self._emit_junction_member_call(node)
        finally:
            self._locals.pop(temporary_name, None)
            self._local_semantic_types.pop(temporary_name, None)
            node.value = original_value
            if receiver_symbol is not None:
                node.metadata["resolved_receiver_symbol"] = receiver_symbol
            if previous_plan is None:
                node.metadata.pop("junction_member_plan", None)
            else:
                node.metadata["junction_member_plan"] = previous_plan
        self._release_expression_temporary(junction, junction_type)  # type: ignore[attr-defined]
        return result

    def _emit_junction_member_call(self, node: ASTNode) -> ir.Value:
        receiver_name = str(node.value)
        receiver_type = self._local_semantic_types.get(receiver_name)
        if receiver_type is None:
            capture = getattr(self, "_active_captures", {}).get(receiver_name)
            receiver_type = (
                capture[1]
                if capture is not None
                else getattr(self._analysis["symbols"].get(receiver_name), "type", None)
            )
        result_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        member_call = node.children[0] if node.children else None
        plan = node.metadata["junction_member_plan"]
        is_method = member_call is not None and member_call.type == ASTType.CALL_EXPRESSION
        if (
            not isinstance(receiver_type, JunctionType)
            or not isinstance(result_type, JunctionType)
            or member_call is None
            or plan[0] != "junction"
            or any(
                not isinstance(member_type, ClassType)
                and not (isinstance(member_type, GenericType) and isinstance(member_type.base, ClassType))
                and not isinstance(member_type, RecordType)
                and not (isinstance(member_type, GenericType) and isinstance(member_type.base, RecordType))
                and not self._protocol_value_type(member_type)
                and not isinstance(member_type, JunctionType)
                and not (is_method and isinstance(member_type, (ArrayType, CollectionType, MapType)))
                and not (not is_method and isinstance(member_type, EntryType))
                for member_type in receiver_type.members
            )
        ):
            raise self._error("Junction method dispatch requires flat class members")

        receiver_slot = self._junction_receiver_slot(receiver_name, node)
        if receiver_slot is None:
            raise self._error(f"Cannot lower unresolved class receiver '{receiver_name}'")
        receiver = self._builder.load(receiver_slot, name="junction_method_receiver")
        self._retain_managed(receiver, receiver_type)
        self._track_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
        member_plans = plan[2]
        temporaries = []
        if is_method:
            first_member = member_plans[0]
            while first_member[0] == "junction":
                first_member = first_member[2][0]
            first_call = first_member[2].children[0]
            parameter_types = tuple(
                self._substitute_type(parameter, self._type_substitutions)
                for parameter in first_call.metadata.get("bound_argument_types", ())
            )
            bound_arguments = member_call.metadata.get(
                "junction_bound_arguments", first_call.metadata.get("bound_arguments", member_call.children)
            )
            distributed_indices = set(
                member_call.metadata.get(
                    "junction_distributed_arguments", first_call.metadata.get("junction_distributed_arguments", ())
                )
            )
            source_indices = member_call.metadata.get(
                "junction_source_indices",
                first_call.metadata.get("bound_argument_source_indices", range(len(member_call.children))),
            )
            prepared = [None] * len(bound_arguments)
            source_index = 0
            for source_argument in member_call.children:
                spread = source_argument.type == ASTType.SPREAD_EXPRESSION
                if spread:
                    items = source_argument.metadata["spread_items"]
                    values, owned = self._emit_call_arguments(  # type: ignore[attr-defined]
                        [source_argument],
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
                    items = [
                        source_argument.children[0]
                        if source_argument.type == ASTType.NAMED_ARGUMENT
                        else source_argument
                    ]
                    values = [None]
                for argument, value in zip(items, values, strict=True):
                    parameter_index = source_indices[source_index]
                    source_index += 1
                    argument_type = self._substitute_type(self._node_semantic_type(argument), self._type_substitutions)
                    parameter_type = parameter_types[parameter_index]
                    if parameter_index in distributed_indices:
                        if not isinstance(argument_type, JunctionType):
                            raise self._error("Distributed method argument is missing its junction type")
                        if not spread:
                            value = self._emit_expression(argument, argument_type)
                            self._track_junction_call_temporary(argument, value, argument_type, temporaries)
                        if argument_type.mode != result_type.mode and all(
                            branch[0] == "member" for branch in member_plans
                        ):
                            wrapped_type = JunctionType(result_type.mode, (argument_type,))
                            value = self._emit_junction_values(result_type.mode, [(value, argument_type, False)])
                            temporaries.append((value, wrapped_type))
                            argument_type = wrapped_type
                        prepared[parameter_index] = (value, argument_type, None, True)
                    else:
                        if not spread:
                            value = self._emit_expression(argument, parameter_type)
                        else:
                            argument_type = parameter_type
                        value = self._coerce_junction_argument(self._builder, value, argument_type, parameter_type)
                        slot = self._entry_alloca(
                            self._result_payload_llvm_type(parameter_type), "junction_method_argument_value"
                        )
                        self._builder.store(value, slot)
                        prepared[parameter_index] = (None, parameter_type, slot, False)
                        if not spread:
                            self._track_junction_call_temporary(argument, value, parameter_type, temporaries)
            for parameter_index, argument in enumerate(bound_arguments):
                if prepared[parameter_index] is not None:
                    continue
                parameter_type = parameter_types[parameter_index]
                argument_type = self._substitute_type(self._node_semantic_type(argument), self._type_substitutions)
                value = self._emit_expression(argument, parameter_type)
                value = self._coerce_junction_argument(self._builder, value, argument_type, parameter_type)
                slot = self._entry_alloca(
                    self._result_payload_llvm_type(parameter_type), "junction_method_argument_value"
                )
                self._builder.store(value, slot)
                prepared[parameter_index] = (None, parameter_type, slot, False)
                self._track_junction_call_temporary(argument, value, parameter_type, temporaries)
            runtime_order = list(source_indices)
            runtime_order.extend(index for index in range(len(prepared)) if index not in runtime_order)
        else:
            parameter_types = ()
            prepared = []
            runtime_order = []

        pointer = ir.IntType(8).as_pointer()
        argument_type = self.module.context.get_identified_type("sigil.junction_call_argument")
        if argument_type.is_opaque:
            argument_type.set_body(pointer, pointer, pointer, pointer)
        runtime_order = [0, *(index + 1 for index in runtime_order)]
        argument_array = self._entry_alloca(ir.ArrayType(argument_type, len(prepared) + 1), "junction_method_arguments")
        receiver_entry = ir.Constant(argument_type, None)
        for field_index, value in enumerate(
            (
                receiver,
                self._junction_type_ops_descriptor(receiver_type).bitcast(pointer),
                self._emit_string(str(receiver_type)),
                ir.Constant(pointer, None),
            )
        ):
            receiver_entry = self._builder.insert_value(receiver_entry, value, field_index)
        self._builder.store(
            receiver_entry,
            self._builder.gep(
                argument_array, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True
            ),
        )
        for runtime_index, parameter_index in enumerate(runtime_order[1:], start=1):
            junction, semantic_type, slot, is_distributed = prepared[parameter_index - 1]
            entry = ir.Constant(argument_type, None)
            for field_index, value in enumerate(
                (
                    junction if is_distributed else ir.Constant(pointer, None),
                    self._junction_type_ops_descriptor(semantic_type).bitcast(pointer),
                    self._emit_string(str(semantic_type)),
                    ir.Constant(pointer, None) if is_distributed else self._void_pointer(slot),
                )
            ):
                entry = self._builder.insert_value(entry, value, field_index)
            self._builder.store(
                entry,
                self._builder.gep(
                    argument_array,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), runtime_index)],
                    inbounds=True,
                ),
            )

        case_type = self.module.context.get_identified_type("sigil.junction_call_case")
        if case_type.is_opaque:
            case_type.set_body(ir.IntType(64), pointer, pointer, pointer, pointer, pointer)
        case_specs = []
        for member_type, member_plan in zip(receiver_type.members, member_plans, strict=True):
            argument_combinations = [()]
            if is_method:
                for runtime_index in runtime_order[1:]:
                    parameter_index = runtime_index - 1
                    _, argument_type, _, is_distributed = prepared[parameter_index]
                    if is_distributed:
                        argument_combinations = [
                            (*combination, argument_member)
                            for combination in argument_combinations
                            for argument_member in argument_type.members
                        ]
            for argument_combination in argument_combinations:
                parameter_member_types = [None] * len(prepared)
                combination_index = 0
                for parameter_index in runtime_order[1:]:
                    parameter_index -= 1
                    _, argument_type, _, is_distributed = prepared[parameter_index]
                    if is_distributed:
                        parameter_member_types[parameter_index] = argument_combination[combination_index]
                        combination_index += 1
                    else:
                        parameter_member_types[parameter_index] = argument_type
                runtime_member_types = [
                    member_type,
                    *(parameter_member_types[index - 1] for index in runtime_order[1:]),
                ]
                case_specs.append((member_type, member_plan, parameter_member_types, runtime_member_types))

        cases = self._entry_alloca(ir.ArrayType(case_type, len(case_specs)), "junction_method_cases")
        for index, (member_type, member_plan, parameter_member_types, runtime_member_types) in enumerate(case_specs):
            output_type = result_type.members[index]
            if member_plan[0] == "junction":
                callback = (
                    self._emit_nested_junction_method_callback(
                        member_type, member_plan, node, output_type, parameter_member_types, runtime_order
                    )
                    if is_method
                    else self._emit_nested_junction_field_callback(member_type, member_plan, node, output_type)
                )
                type_names = self._entry_alloca(
                    ir.ArrayType(pointer, len(runtime_member_types)), "junction_method_types"
                )
                for type_index, semantic_type in enumerate(runtime_member_types):
                    self._builder.store(
                        self._emit_string(str(semantic_type)),
                        self._builder.gep(
                            type_names,
                            [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), type_index)],
                            inbounds=True,
                        ),
                    )
                ops = self._junction_type_ops_descriptor(output_type)
                printer = self._junction_print_callback(output_type)
                fields = (
                    ir.Constant(ir.IntType(64), len(runtime_member_types)),
                    self._void_pointer(type_names),
                    ops.bitcast(pointer),
                    self._emit_string(str(output_type)),
                    printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                    callback.bitcast(pointer),
                )
                entry = ir.Constant(case_type, None)
                for field_index, value in enumerate(fields):
                    entry = self._builder.insert_value(entry, value, field_index)
                self._builder.store(
                    entry,
                    self._builder.gep(
                        cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                    ),
                )
                continue
            if member_plan[0] != "member":
                raise self._error("Junction method dispatch requires class members")
            analyzed_access = member_plan[2]
            if is_method:
                analyzed_call = analyzed_access.children[0]
                if isinstance(output_type, JunctionType) and any(
                    index in distributed_indices and isinstance(parameter, JunctionType)
                    for index, parameter in enumerate(parameter_member_types)
                ):
                    callback = self._emit_nested_junction_method_callback(
                        member_type,
                        ("junction", output_type.mode, (member_plan,)),
                        node,
                        output_type,
                        parameter_member_types,
                        runtime_order,
                    )
                elif isinstance(member_type, (ArrayType, CollectionType, MapType)):
                    callback = self._emit_junction_collection_method_callback(
                        member_type, analyzed_call, runtime_member_types, parameter_types, output_type, runtime_order
                    )
                elif self._protocol_value_type(member_type):
                    callback = self._emit_junction_protocol_method_callback(
                        member_type,
                        analyzed_call,
                        runtime_member_types,
                        output_type,
                        [member_type, *parameter_types],
                        self._junction_method_argument_order(member_call, analyzed_call, runtime_order),
                    )
                else:
                    if isinstance(member_type, RecordType) or (
                        isinstance(member_type, GenericType) and isinstance(member_type.base, RecordType)
                    ):
                        raise self._error("Records do not support methods on junction receivers")
                    owner_name = analyzed_call.metadata.get("resolved_method_owner") or (
                        member_type.base.name if isinstance(member_type, GenericType) else member_type.name
                    )
                    owner_symbol = self._class_symbol_by_name(owner_name)
                    owner_name = getattr(owner_symbol, "codegen_name", None) or owner_name
                    method_arguments = tuple(
                        self._substitute_type(argument, self._type_substitutions)
                        for argument in analyzed_call.metadata.get("resolved_type_arguments", ())
                    )
                    method_suffix = self._specialized_function_suffix(method_arguments) if method_arguments else None
                    layout_name = (
                        self._specialized_class_name(member_type.base.name, member_type.arguments)
                        if isinstance(member_type, GenericType)
                        else member_type.name
                    )
                    layout_function_name = (
                        f"{layout_name}.{member_call.value}.{method_suffix}"
                        if method_suffix
                        else f"{layout_name}.{member_call.value}"
                    )
                    function = self.module.globals.get(layout_function_name)
                    if not isinstance(function, ir.Function):
                        owner_function_name = (
                            f"{owner_name}.{member_call.value}.{method_suffix}"
                            if method_suffix
                            else f"{owner_name}.{member_call.value}"
                        )
                        function = self.module.globals.get(owner_function_name)
                        if not isinstance(function, ir.Function) and method_suffix:
                            function = ir.Function(
                                self.module,
                                ir.FunctionType(
                                    self._llvm_type(self._node_semantic_type(analyzed_call)),
                                    [
                                        self._llvm_type(member_type),
                                        *(self._llvm_type(parameter) for parameter in parameter_types),
                                    ],
                                ),
                                name=owner_function_name,
                            )
                    if not isinstance(function, ir.Function):
                        raise self._error(f"Cannot lower unresolved junction method '{member_call.value}'")
                    slot_key = str(member_call.value)
                    if method_suffix:
                        slot_root = analyzed_call.metadata.get("virtual_slot_root", owner_name)
                        slot_key = f"{slot_root}::{member_call.value}.{method_suffix}"
                    virtual_slot = self._vtable_slots.get(layout_name, {}).get(slot_key)
                    callback = self._emit_junction_method_callback(
                        function,
                        runtime_member_types,
                        output_type,
                        [member_type, *parameter_types],
                        self._junction_method_argument_order(member_call, analyzed_call, runtime_order),
                        virtual_slot=virtual_slot,
                    )
            else:
                callback = (
                    self._emit_junction_protocol_field_callback(member_type, analyzed_access.children[0], output_type)
                    if self._protocol_value_type(member_type)
                    else self._emit_junction_field_callback(member_type, analyzed_access.children[0], output_type)
                )
            type_names = self._entry_alloca(ir.ArrayType(pointer, len(runtime_member_types)), "junction_method_types")
            for type_index, semantic_type in enumerate(runtime_member_types):
                type_name_slot = self._builder.gep(
                    type_names,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), type_index)],
                    inbounds=True,
                )
                self._builder.store(self._emit_string(str(semantic_type)), type_name_slot)
            ops = self._junction_type_ops_descriptor(output_type)
            printer = self._junction_print_callback(output_type)
            fields = (
                ir.Constant(ir.IntType(64), len(runtime_member_types)),
                self._void_pointer(type_names),
                ops.bitcast(pointer),
                self._emit_string(str(output_type)),
                printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                callback.bitcast(pointer),
            )
            entry = ir.Constant(case_type, None)
            for field_index, value in enumerate(fields):
                entry = self._builder.insert_value(entry, value, field_index)
            entry_pointer = self._builder.gep(
                cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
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
                ir.Constant(ir.IntType(64), len(prepared) + 1),
                self._void_pointer(argument_array),
                ir.Constant(ir.IntType(8), int(result_type.mode == "all")),
                self._void_pointer(cases),
                ir.Constant(ir.IntType(64), len(case_specs)),
            ),
            name="junction_method_result",
        )
        self._release_junction_call_temporaries(temporaries)
        self._release_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
        return result

    def _emit_junction_collection_method_callback(
        self, receiver_type, analyzed_call, runtime_types, parameter_types, result_type, runtime_order
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_collection_callback_index", 0)
        self._junction_collection_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.collection.{index}",
        )
        receiver_name = f"__junction_collection_{index}"
        arguments = [
            ASTNode(type=ASTType.IDENTIFIER, value=f"__junction_collection_arg_{index}_{position}")
            for position in range(len(parameter_types))
        ]
        call = ASTNode(type=ASTType.CALL_EXPRESSION, value=analyzed_call.value, children=arguments)
        call.metadata["bound_arguments"] = arguments
        access = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=receiver_name, children=[call])
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        previous_temporaries = getattr(self, "_expression_temporaries", [])
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._expression_temporaries = []  # type: ignore[var-annotated]
            receiver_address = self._builder.load(callback.args[0])
            self._locals = {
                receiver_name: self._builder.bitcast(receiver_address, self._llvm_type(receiver_type).as_pointer())
            }
            self._local_semantic_types = {receiver_name: receiver_type}
            self._analysis["node_types"][id(access)] = result_type
            self._analysis["node_types"][id(call)] = result_type
            for position, argument in enumerate(arguments):
                runtime_index = runtime_order.index(position + 1)
                semantic_type = runtime_types[runtime_index]
                address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
                )
                self._locals[str(argument.value)] = self._builder.bitcast(
                    address, self._llvm_type(semantic_type).as_pointer()
                )
                self._local_semantic_types[str(argument.value)] = semantic_type
                self._analysis["node_types"][id(argument)] = semantic_type
            value = self._emit_member_access(access)
            output_type = ir.IntType(8) if result_type == NONE else self._llvm_type(result_type)
            if result_type == NONE:
                value = ir.Constant(output_type, 0)
            self._builder.store(value, self._builder.bitcast(callback.args[1], output_type.as_pointer()))
            self._forget_expression_temporary(value)  # type: ignore[attr-defined]
            self._drain_expression_temporaries()  # type: ignore[attr-defined]
            self._builder.ret_void()
        finally:
            for argument in arguments:
                self._analysis["node_types"].pop(id(argument), None)
            self._analysis["node_types"].pop(id(call), None)
            self._analysis["node_types"].pop(id(access), None)
            self._builder = previous_builder
            self._locals = previous_locals
            self._local_semantic_types = previous_types
            self._expression_temporaries = previous_temporaries
        return callback

    @staticmethod
    def _junction_method_argument_order(member_call, analyzed_call, runtime_order):
        if member_call.metadata.get("junction_named_binding") and "junction_parameter_names" in member_call.metadata:
            names = analyzed_call.metadata["bound_argument_names"]
            return [0, *(names.index(name) + 1 for name in member_call.metadata["junction_parameter_names"])]
        return analyzed_call.metadata.get("junction_method_argument_order", runtime_order)

    def _emit_nested_junction_field_callback(self, member_type, plan, node, output_type) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_nested_field_callback_index", 0)
        self._junction_nested_field_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.nested.field.{index}",
        )
        receiver_name = f"__nested_junction_field_{index}"
        synthetic = ASTNode(
            type=ASTType.CLASS_MEMBER_ACCESS,
            value=receiver_name,
            children=node.children,
            metadata={"junction_member_plan": plan},
        )
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        self._analysis["node_types"][id(synthetic)] = output_type
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            address = self._builder.load(callback.args[0])
            self._locals = {receiver_name: self._builder.bitcast(address, self._llvm_type(member_type).as_pointer())}
            self._local_semantic_types = {receiver_name: member_type}
            value = self._emit_junction_member_call(synthetic)
            self._builder.store(
                value, self._builder.bitcast(callback.args[1], self._llvm_type(output_type).as_pointer())
            )
            self._builder.ret_void()
        finally:
            self._analysis["node_types"].pop(id(synthetic), None)
            self._builder = previous_builder
            self._locals = previous_locals
            self._local_semantic_types = previous_types
        return callback

    def _emit_nested_junction_method_callback(
        self, member_type, plan, node, output_type, parameter_types, runtime_order
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_nested_callback_index", 0)
        self._junction_nested_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.nested.{index}",
        )
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        receiver_name = f"__nested_junction_{index}"
        receiver_type = (
            member_type if isinstance(member_type, JunctionType) else JunctionType(output_type.mode, (member_type,))
        )
        original_call = node.children[0]
        argument_nodes = [
            ASTNode(type=ASTType.IDENTIFIER, value=f"__nested_argument_{index}_{parameter_index}")
            for parameter_index in range(len(parameter_types))
        ]
        synthetic_call = ASTNode(type=ASTType.CALL_EXPRESSION, value=original_call.value, children=argument_nodes)
        synthetic_call.metadata["junction_bound_arguments"] = argument_nodes
        synthetic_call.metadata["junction_source_indices"] = tuple(range(len(argument_nodes)))
        synthetic_call.metadata["junction_distributed_arguments"] = ()
        if original_call.metadata.get("junction_named_binding"):
            synthetic_call.metadata["junction_named_binding"] = True
            synthetic_call.metadata["junction_parameter_names"] = original_call.metadata.get(
                "junction_parameter_names", original_call.metadata["bound_argument_names"]
            )
        synthetic = ASTNode(
            type=ASTType.CLASS_MEMBER_ACCESS,
            value=receiver_name,
            children=[synthetic_call],
            metadata={"junction_member_plan": plan},
        )
        self._analysis["node_types"][id(synthetic)] = output_type
        self._analysis["node_types"][id(synthetic_call)] = output_type
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            address = self._builder.load(callback.args[0])
            temporary_receiver = None
            if not isinstance(member_type, JunctionType):
                value = self._builder.load(self._builder.bitcast(address, self._llvm_type(member_type).as_pointer()))
                temporary_receiver = self._emit_junction_values(output_type.mode, [(value, member_type, False)])
                slot = self._builder.alloca(pointer, name="nested_method_receiver")
                self._builder.store(temporary_receiver, slot)
                address = self._builder.bitcast(slot, pointer)
            self._locals = {receiver_name: self._builder.bitcast(address, self._llvm_type(receiver_type).as_pointer())}
            self._local_semantic_types = {receiver_name: receiver_type}
            synthetic_call.metadata["junction_distributed_arguments"] = tuple(
                parameter_index
                for parameter_index, argument_type in enumerate(parameter_types)
                if parameter_index in original_call.metadata.get("junction_distributed_arguments", ())
                and isinstance(argument_type, JunctionType)
            )
            for parameter_index, argument in enumerate(argument_nodes):
                semantic_type = parameter_types[parameter_index]
                runtime_index = runtime_order.index(parameter_index + 1)
                pointer_address = self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
                value_address = self._builder.load(pointer_address)
                self._locals[str(argument.value)] = self._builder.bitcast(
                    value_address, self._llvm_type(semantic_type).as_pointer()
                )
                self._local_semantic_types[str(argument.value)] = semantic_type
                self._analysis["node_types"][id(argument)] = semantic_type
            value = self._emit_junction_member_call(synthetic)
            if temporary_receiver is not None:
                self._release_managed(temporary_receiver, receiver_type)
            self._builder.store(
                value, self._builder.bitcast(callback.args[1], self._llvm_type(output_type).as_pointer())
            )
            self._builder.ret_void()
        finally:
            for argument in argument_nodes:
                self._analysis["node_types"].pop(id(argument), None)
            self._analysis["node_types"].pop(id(synthetic_call), None)
            self._analysis["node_types"].pop(id(synthetic), None)
            self._builder = previous_builder
            self._locals = previous_locals
            self._local_semantic_types = previous_types
        return callback

    def _emit_junction_protocol_method_callback(
        self,
        protocol_type: SemanticType,
        analyzed_call: ASTNode,
        argument_types: list[SemanticType],
        result_type: SemanticType,
        expected_types: list[SemanticType],
        argument_order: list[int],
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_method_callback_index", 0)
        self._junction_method_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.protocol.method.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        arguments = [None] * len(expected_types)
        for input_index, expected_index in enumerate(argument_order):
            semantic_type = argument_types[input_index]
            address = builder.load(
                builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), input_index)], inbounds=True)
            )
            value = builder.load(builder.bitcast(address, self._llvm_type(semantic_type).as_pointer()))
            arguments[expected_index] = self._coerce_junction_argument(
                builder, value, semantic_type, expected_types[expected_index]
            )

        receiver = arguments[0]
        data = builder.extract_value(receiver, 0, name="junction_protocol_data")
        witness = builder.extract_value(receiver, 1, name="junction_protocol_witness")
        protocol_name = self._protocol_global_name(protocol_type)
        method_name = str(analyzed_call.value)
        slot = self._protocol_slots[protocol_name][method_name]
        method_pointer = builder.load(
            builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]),
            name="junction_protocol_method_pointer",
        )
        function_type = ir.FunctionType(
            self._llvm_type(result_type),
            (pointer, *(self._llvm_type(parameter) for parameter in expected_types[1:])),
        )
        callee = builder.bitcast(method_pointer, function_type.as_pointer())
        result = builder.call(callee, (data, *arguments[1:]), name="junction_protocol_method_call")
        if result_type == NONE:
            builder.store(ir.Constant(ir.IntType(8), 0), builder.bitcast(callback.args[1], ir.IntType(8).as_pointer()))
        else:
            builder.store(result, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_method_callback(
        self,
        function: ir.Function,
        argument_types: list[SemanticType],
        result_type: SemanticType,
        expected_types: list[SemanticType],
        argument_order: list[int],
        virtual_slot: int | None = None,
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_method_callback_index", 0)
        self._junction_method_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.method.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        arguments = [None] * len(expected_types)
        for input_index, expected_index in enumerate(argument_order):
            semantic_type = argument_types[input_index]
            address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), input_index)]))
            typed_address = builder.bitcast(address, self._result_payload_llvm_type(semantic_type).as_pointer())
            value = builder.load(typed_address)
            arguments[expected_index] = self._coerce_junction_argument(
                builder, value, semantic_type, expected_types[expected_index]
            )
        if virtual_slot is None:
            result = builder.call(function, arguments, name="junction_method_call")
        else:
            receiver = arguments[0]
            vtable_pointer = builder.load(
                builder.gep(receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True),
                name="junction_method_vtable",
            )
            method_pointer = builder.load(
                builder.gep(vtable_pointer, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), virtual_slot)])
            )
            method_address = builder.ptrtoint(method_pointer, ir.IntType(64), name="junction_method_address")
            callee = builder.inttoptr(
                method_address, function.function_type.as_pointer(), name="junction_virtual_method"
            )
            result = builder.call(callee, arguments, name="junction_virtual_method_call")
        if result_type == NONE:
            builder.store(ir.Constant(ir.IntType(8), 0), builder.bitcast(callback.args[1], ir.IntType(8).as_pointer()))
        else:
            builder.store(result, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_field_callback(
        self, receiver_type: SemanticType, member: ASTNode, result_type: SemanticType
    ) -> ir.Function:
        if self._protocol_value_type(receiver_type):
            return self._emit_junction_protocol_field_callback(receiver_type, member, result_type)
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_field_callback_index", 0)
        self._junction_field_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.field.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        receiver_address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), 0)]))
        receiver = builder.load(builder.bitcast(receiver_address, self._llvm_type(receiver_type).as_pointer()))
        current_type = receiver_type
        current_value = receiver
        current_member = member
        value_is_owned = False
        while True:
            if current_member.type == ASTType.CALL_EXPRESSION:
                raise self._error("Nested junction member calls are not supported yet")
            if isinstance(current_type, JunctionType):
                path = []
                while True:
                    path.append(str(current_member.value))
                    if not current_member.children:
                        break
                    current_member = current_member.children[0]
                current_value = self._emit_junction_nested_field_projection(builder, current_value, current_type, path)
                value_is_owned = True
                break
            class_type = current_type.base if isinstance(current_type, GenericType) else current_type
            field_name = str(current_member.value)
            if isinstance(class_type, EntryType):
                field_index = 0 if field_name == "key" else 1
                current_value = builder.extract_value(current_value, field_index)
                field_type = class_type.elements[field_index]
            elif isinstance(class_type, RecordType):
                layout_name = self._record_layout_name(current_type)
                field_index = self._record_fields[layout_name][field_name]
                current_value = builder.extract_value(current_value, field_index)
                field_type = self._record_field_types[layout_name][field_name]
            elif isinstance(class_type, ClassType):
                layout_name = (
                    self._specialized_class_name(current_type.base.name, current_type.arguments)
                    if isinstance(current_type, GenericType)
                    else class_type.name
                )
                field_index = self._class_fields[layout_name][field_name]
                field_pointer = builder.gep(
                    current_value,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 3)],
                    inbounds=True,
                )
                current_value = builder.load(field_pointer)
                field_type = self._class_field_types[layout_name][field_name]
            elif isinstance(class_type, ProtocolType):
                current_value, _ = self._emit_junction_project_value(builder, current_value, current_type, [field_name])
                field_type = self._junction_projected_type(current_type, [field_name])
            else:
                raise self._error(f"Cannot lower nested junction member access on '{current_type}'")
            if not current_member.children:
                break
            current_member = current_member.children[0]
            current_type = field_type
        value = current_value
        output_type = self._llvm_type(result_type)
        if (
            value.type != output_type
            and isinstance(value.type, ir.PointerType)
            and isinstance(output_type, ir.PointerType)
        ):
            value = builder.bitcast(value, output_type)
        owned_slot = builder.alloca(output_type, name="junction_field_result")
        builder.store(value, owned_slot)
        type_ops = self._emit_type_ops_callbacks(result_type)
        if not value_is_owned:
            if self._type_ops_contains_complex(result_type):
                value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
                builder.store(value, owned_slot)
            else:
                builder.call(type_ops[1], (builder.bitcast(owned_slot, pointer),))
        value = builder.load(owned_slot)
        builder.store(value, builder.bitcast(callback.args[1], output_type.as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_nested_field_projection(
        self, builder: ir.IRBuilder, value: ir.Value, junction_type: JunctionType, path: list[str]
    ) -> ir.Value:
        result_members = [self._junction_projected_type(item, path) for item in junction_type.members]
        pointer = ir.IntType(8).as_pointer()
        case_type = self.module.context.get_identified_type("sigil.junction_unary_case")
        if case_type.is_opaque:
            case_type.set_body(pointer, pointer, pointer, pointer, pointer)
        cases = builder.alloca(ir.ArrayType(case_type, len(junction_type.members)), name="nested_junction_field_cases")
        for index, (input_type, output_type) in enumerate(zip(junction_type.members, result_members, strict=True)):
            callback = self._emit_junction_projection_callback(input_type, path, output_type)
            printer = self._junction_print_callback(output_type)
            previous_builder = self._builder
            self._builder = builder
            try:
                fields = (
                    self._emit_string(str(input_type)),
                    self._junction_type_ops_descriptor(output_type).bitcast(pointer),
                    self._emit_string(str(output_type)),
                    printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                    callback.bitcast(pointer),
                )
            finally:
                self._builder = previous_builder
            entry = ir.Constant(case_type, None)
            for field_index, field in enumerate(fields):
                entry = builder.insert_value(entry, field, field_index)
            builder.store(
                entry,
                builder.gep(cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]),
            )
        runtime = self.module.globals.get("sigil_junction_map_unary") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(8), pointer, ir.IntType(64))),
            name="sigil_junction_map_unary",
        )
        return builder.call(
            runtime,
            (
                value,
                ir.Constant(ir.IntType(8), int(junction_type.mode == "all")),
                builder.bitcast(cases, pointer),
                ir.Constant(ir.IntType(64), len(junction_type.members)),
            ),
            name="nested_junction_field_result",
        )

    def _junction_projected_type(self, semantic_type: SemanticType, path: list[str]) -> SemanticType:
        if isinstance(semantic_type, JunctionType):
            return JunctionType(
                semantic_type.mode,
                tuple(self._junction_projected_type(member, path) for member in semantic_type.members),
            )
        field_name = path[0]
        class_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if isinstance(class_type, EntryType):
            field_type = class_type.elements[0 if field_name == "key" else 1]
        elif isinstance(class_type, RecordType):
            layout = self._record_layout_name(semantic_type)
            field_type = self._record_field_types[layout][field_name]
        elif isinstance(class_type, ClassType):
            layout = (
                self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
                if isinstance(semantic_type, GenericType)
                else class_type.name
            )
            field_type = self._class_field_types[layout][field_name]
        elif isinstance(class_type, ProtocolType):
            protocol = self._junction_protocol_symbol(class_type)
            if protocol is None or field_name not in protocol.attributes:
                raise self._error(f"Cannot project unknown protocol field '{field_name}'")
            bindings = (
                dict(zip(protocol.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            if isinstance(semantic_type, GenericType):
                bindings.update(dict(semantic_type.associated_bindings))
            field_type = self._substitute_type(protocol.attributes[field_name].type, bindings)
        else:
            raise self._error(f"Cannot project nested junction field from '{semantic_type}'")
        return field_type if len(path) == 1 else self._junction_projected_type(field_type, path[1:])

    def _junction_protocol_symbol(self, protocol_type: ProtocolType) -> ProtocolSymbol | None:
        protocol = self._analysis["symbols"].get(protocol_type.name)
        if isinstance(protocol, ProtocolSymbol):
            return protocol
        return next(
            (
                candidate
                for candidate in self._analysis["symbols"].values()
                if isinstance(candidate, ProtocolSymbol)
                and (candidate.name == protocol_type.name or candidate.codegen_name == protocol_type.name)
            ),
            None,
        )

    def _emit_junction_projection_callback(self, semantic_type: SemanticType, path: list[str], result_type):
        pointer = ir.IntType(8).as_pointer()
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name=f".sigil.junction.project.{getattr(self, '_junction_projection_callback_index', 0)}",
        )
        self._junction_projection_callback_index = getattr(self, "_junction_projection_callback_index", 0) + 1
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        source = builder.load(builder.bitcast(callback.args[0], self._llvm_type(semantic_type).as_pointer()))
        value, value_is_owned = self._emit_junction_project_value(builder, source, semantic_type, path)
        if not value_is_owned:
            if self._type_ops_contains_complex(result_type):
                value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
            else:
                value_slot = builder.alloca(self._llvm_type(result_type), name="junction_projection_value")
                builder.store(value, value_slot)
                callbacks = self._emit_type_ops_callbacks(result_type)
                builder.call(callbacks[1], (builder.bitcast(value_slot, pointer),))
        builder.store(value, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_project_value(
        self, builder: ir.IRBuilder, value: ir.Value, semantic_type: SemanticType, path: list[str]
    ) -> tuple[ir.Value, bool]:
        if isinstance(semantic_type, JunctionType):
            projected = self._emit_junction_nested_field_projection(builder, value, semantic_type, path)
            return projected, True
        field_name = path[0]
        class_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if isinstance(class_type, EntryType):
            index = 0 if field_name == "key" else 1
            field_value = builder.extract_value(value, index)
            field_type = class_type.elements[index]
        elif isinstance(class_type, RecordType):
            layout = self._record_layout_name(semantic_type)
            index = self._record_fields[layout][field_name]
            field_value = builder.extract_value(value, index)
            field_type = self._record_field_types[layout][field_name]
        elif isinstance(class_type, ClassType):
            layout = (
                self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
                if isinstance(semantic_type, GenericType)
                else class_type.name
            )
            index = self._class_fields[layout][field_name]
            field_pointer = builder.gep(
                value,
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index + 3)],
                inbounds=True,
            )
            field_value = builder.load(field_pointer)
            field_type = self._class_field_types[layout][field_name]
        elif isinstance(class_type, ProtocolType):
            protocol = self._junction_protocol_symbol(class_type)
            if protocol is None or field_name not in protocol.attributes:
                raise self._error(f"Cannot project unknown protocol field '{field_name}'")
            bindings = (
                dict(zip(protocol.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            if isinstance(semantic_type, GenericType):
                bindings.update(dict(semantic_type.associated_bindings))
            field_type = self._substitute_type(protocol.attributes[field_name].type, bindings)
            protocol_name = self._protocol_global_name(semantic_type)
            slot = self._protocol_slots[protocol_name][f"{field_name}.read"]
            data = builder.extract_value(value, 0)
            witness = builder.extract_value(value, 1)
            function_pointer = builder.load(
                builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)])
            )
            function_type = ir.FunctionType(self._llvm_type(field_type), (ir.IntType(8).as_pointer(),))
            callee = builder.bitcast(function_pointer, function_type.as_pointer())
            field_value = builder.call(callee, (data,))
        else:
            raise self._error(f"Cannot project nested junction field from '{semantic_type}'")
        if len(path) == 1:
            return field_value, False
        return self._emit_junction_project_value(builder, field_value, field_type, path[1:])

    def _emit_junction_protocol_field_callback(
        self, receiver_type: SemanticType, member: ASTNode, result_type: SemanticType
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_field_callback_index", 0)
        self._junction_field_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.protocol.field.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        receiver_address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), 0)]))
        receiver = builder.load(builder.bitcast(receiver_address, self._llvm_type(receiver_type).as_pointer()))
        if member.children:
            path = []
            while True:
                path.append(str(member.value))
                if not member.children:
                    break
                member = member.children[0]
            value, value_is_owned = self._emit_junction_project_value(builder, receiver, receiver_type, path)
            if not value_is_owned:
                value_slot = builder.alloca(self._llvm_type(result_type), name="junction_protocol_nested_field_value")
                builder.store(value, value_slot)
                callbacks = self._emit_type_ops_callbacks(result_type)
                if self._type_ops_contains_complex(result_type):
                    value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
                else:
                    builder.call(callbacks[1], (builder.bitcast(value_slot, ir.IntType(8).as_pointer()),))
            builder.store(value, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
            builder.ret_void()
            return callback
        protocol_name = self._protocol_global_name(receiver_type)
        field_name = str(member.value)
        slot = self._protocol_slots[protocol_name][f"{field_name}.read"]
        witness = builder.extract_value(receiver, 1, name="junction_protocol_witness")
        data = builder.extract_value(receiver, 0, name="junction_protocol_data")
        function_pointer = builder.load(
            builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]),
            name="junction_protocol_field_pointer",
        )
        function_type = ir.FunctionType(self._llvm_type(result_type), (pointer,))
        callee = builder.bitcast(function_pointer, function_type.as_pointer())
        value = builder.call(callee, (data,), name="junction_protocol_field_read")
        value_slot = builder.alloca(self._llvm_type(result_type), name="junction_protocol_field_value")
        builder.store(value, value_slot)
        callbacks = self._emit_type_ops_callbacks(result_type)
        if self._type_ops_contains_complex(result_type):
            value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
        else:
            builder.call(callbacks[1], (builder.bitcast(value_slot, pointer),))
        builder.store(value, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_callable_call(self, node: ASTNode) -> ir.Value:
        pointer = ir.IntType(8).as_pointer()
        symbol = node.metadata["resolved_symbol"]
        receiver_type = node.metadata.get("junction_callable_receiver_type", symbol.type)
        signature = node.metadata["junction_callable_signature"]
        receiver_node = ASTNode(type=ASTType.IDENTIFIER, value=node.value, token=node.token)
        receiver_node.metadata["resolved_symbol"] = symbol
        self._analysis["node_types"][id(receiver_node)] = receiver_type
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
            name=f".sigil.junction.call.{index}",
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
            self._analysis["node_types"][id(synthetic)] = result_type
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
                        receiver_type.mode, [(callable_value, semantic_type, False)]
                    )
                    slot = self._builder.alloca(pointer, name="nested_callable_receiver")
                    self._builder.store(temporary_receiver, slot)
                    self._locals[name] = slot
                    self._local_semantic_types[name] = receiver_type
                    continue
                self._locals[name] = self._builder.bitcast(address, self._llvm_type(semantic_type).as_pointer())
                self._local_semantic_types[name] = semantic_type
                if i:
                    self._analysis["node_types"][id(arguments[i - 1])] = semantic_type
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
            name=f".sigil.junction.call.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), 0)]))
        closure = builder.load(builder.bitcast(address, self._llvm_type(signature).as_pointer()))
        callee = builder.extract_value(closure, 0)
        environment = builder.extract_value(closure, 1)
        call_arguments = []
        for argument_index, parameter_type in enumerate(signature.parameters, start=1):
            address = builder.load(
                builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_order.index(argument_index))])
            )
            argument = builder.load(
                builder.bitcast(address, self._llvm_type(member_types[argument_index]).as_pointer())
            )
            call_arguments.append(
                self._coerce_junction_argument(builder, argument, member_types[argument_index], parameter_type)
            )
        value = builder.call(callee, (environment, *call_arguments))
        output_type = ir.IntType(8) if signature.returns == NONE else self._llvm_type(signature.returns)
        builder.store(
            ir.Constant(output_type, 0) if signature.returns == NONE else value,
            builder.bitcast(callback.args[1], output_type.as_pointer()),
        )
        builder.ret_void()
        return callback

    def _emit_distributed_call(self, node: ASTNode) -> ir.Value:
        symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
        result_type = self._node_semantic_type(node)
        is_constructor = isinstance(symbol, ClassSymbol)
        is_closure = bool(node.metadata.get("local_function")) or isinstance(symbol, VariableSymbol)
        if is_closure:
            node.metadata["local_function"] = True
        signature = node.metadata.get("specialized_signature", getattr(symbol, "type", None))
        if is_constructor:
            if not isinstance(result_type, JunctionType):
                raise self._error("Distributed constructor has no junction result type")
            signature = FunctionType(
                "new", tuple(node.metadata.get("bound_argument_types", ())), result_type.members[0]
            )
        elif not isinstance(signature, FunctionType):
            raise self._error(f"Cannot distribute unresolved function '{node.value}'")
        function_name = node.metadata.get("codegen_name", getattr(symbol, "codegen_name", None) or str(node.value))
        type_arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
        if type_arguments:
            function_name = (
                self._specialized_class_name(function_name, type_arguments)
                if is_constructor
                else self._specialized_function_name(function_name, type_arguments)
            )
        if is_constructor:
            function_name = f"{function_name}.new"
        function = None if is_closure else self.module.globals.get(function_name)
        if not is_closure and not isinstance(function, ir.Function):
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
        parameter_types = node.metadata.get("bound_argument_types", signature.parameters)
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
            type_arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
            declaration_id = node.metadata.get("function_declaration_id")
            specialized_arguments = tuple(
                self._substitute_type(argument, self._type_substitutions) for argument in type_arguments
            )
            generic_slot = self._generic_local_slots.get((declaration_id, specialized_arguments))
            closure_slot = generic_slot or self._junction_receiver_slot(str(node.value))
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
                    node, parameter_member_types, output_type, parameter_types, runtime_order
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

    def _emit_nested_distributed_call_callback(
        self,
        node: ASTNode,
        argument_types: list[SemanticType],
        result_type: JunctionType,
        parameter_types: list[SemanticType],
        runtime_order: list[int],
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_call_callback_index", 0)
        self._junction_call_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.call.{index}",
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
            self._analysis["node_types"][id(synthetic)] = result_type
            for i, argument in enumerate(arguments):
                runtime_index = runtime_order.index(i)
                address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
                )
                self._locals[str(argument.value)] = self._builder.bitcast(
                    address, self._llvm_type(argument_types[i]).as_pointer()
                )
                self._local_semantic_types[str(argument.value)] = argument_types[i]
                self._analysis["node_types"][id(argument)] = argument_types[i]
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
            value = self._emit_distributed_call(synthetic)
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
            name=f".sigil.junction.call.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        arguments = [None] * len(argument_types)
        order = argument_order or list(range(len(argument_types)))
        for runtime_index, parameter_index in enumerate(order):
            semantic_type = argument_types[parameter_index]
            address = builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
            address = builder.load(address)
            typed_address = builder.bitcast(address, self._result_payload_llvm_type(semantic_type).as_pointer())
            value = builder.load(typed_address)
            arguments[parameter_index] = self._coerce_junction_argument(
                builder, value, semantic_type, expected_argument_types[parameter_index]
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
        if result_type == NONE:
            builder.store(ir.Constant(ir.IntType(8), 0), builder.bitcast(callback.args[1], ir.IntType(8).as_pointer()))
        else:
            result_llvm_type = self._llvm_type(result_type)
            if result.type != result_llvm_type and isinstance(result.type, ir.PointerType):
                result = builder.bitcast(result, result_llvm_type, name="distributed_result_cast")
            builder.store(result, builder.bitcast(callback.args[1], result_llvm_type.as_pointer()))
        builder.ret_void()
        return callback

    def _coerce_junction_argument(self, builder, value, source_type: SemanticType, target_type: SemanticType):
        if source_type == target_type:
            return value
        if (
            target_type == BOOL
            and isinstance(source_type, JunctionType)
            and self._junction_contains_only_bools(source_type)
        ):
            if value.type == ir.IntType(1):
                return value
            pointer = ir.IntType(8).as_pointer()
            runtime = self.module.globals.get("sigil_junction_collapse_bool") or ir.Function(  # type: ignore[attr-defined]
                self.module,  # type: ignore[attr-defined]
                ir.FunctionType(ir.IntType(8), (pointer,)),
                name="sigil_junction_collapse_bool",
            )
            return builder.trunc(builder.call(runtime, (value,)), ir.IntType(1), name="junction_condition")
        target_llvm_type = self._llvm_type(target_type)
        if self._protocol_value_type(target_type) and (
            isinstance(source_type, ClassType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, ClassType)
        ):
            if value.type == target_llvm_type:
                return value
            protocol = ir.Constant(target_llvm_type, None)
            protocol = builder.insert_value(protocol, builder.bitcast(value, ir.IntType(8).as_pointer()), 0)
            return builder.insert_value(protocol, self._junction_protocol_witness(source_type, target_type), 1)
        if isinstance(source_type, ResultType) and isinstance(target_type, ResultType):
            previous_builder = self._builder
            self._builder = builder
            try:
                return self._coerce_result_value(value, source_type, target_type)
            finally:
                self._builder = previous_builder
        if isinstance(source_type, TupleType) and isinstance(target_type, TupleType):
            previous_builder = self._builder
            self._builder = builder
            try:
                return self._coerce_option_payload(value, target_type, source_type=source_type)
            finally:
                self._builder = previous_builder
        if isinstance(target_type, OptionType):
            if source_type == NONE:
                return ir.Constant(target_llvm_type, None)
            previous_builder = self._builder
            self._builder = builder
            try:
                return self._coerce_option_payload(value, target_type, source_type=source_type)
            finally:
                self._builder = previous_builder
        if isinstance(value.type, ir.IntType) and isinstance(target_llvm_type, ir.IntType):
            if value.type.width >= target_llvm_type.width:
                return value
            extension = "zext" if source_type == BYTE else "sext"
            return getattr(builder, extension)(value, target_llvm_type, name="junction_argument_integer_cast")
        if isinstance(value.type, ir.IntType) and isinstance(target_llvm_type, (ir.FloatType, ir.DoubleType)):
            conversion = "uitofp" if source_type == BYTE else "sitofp"
            return getattr(builder, conversion)(value, target_llvm_type, name="junction_argument_float_cast")
        if isinstance(value.type, ir.FloatType) and isinstance(target_llvm_type, ir.DoubleType):
            return builder.fpext(value, target_llvm_type, name="junction_argument_float_cast")
        if target_type == COMPLEX and isinstance(value.type, (ir.IntType, ir.FloatType, ir.DoubleType)):
            component = value
            if isinstance(value.type, ir.IntType):
                conversion = "uitofp" if source_type == BYTE else "sitofp"
                component = getattr(builder, conversion)(value, ir.DoubleType(), name="junction_complex_real")
            elif isinstance(value.type, ir.FloatType):
                component = builder.fpext(value, ir.DoubleType(), name="junction_complex_real")
            complex_value = ir.Constant(self._complex_type, None)
            complex_value = builder.insert_value(complex_value, component, 0)
            complex_value = builder.insert_value(complex_value, ir.Constant(ir.DoubleType(), 0.0), 1)
            slot = builder.alloca(self._complex_type, name="junction_complex_argument")
            builder.store(complex_value, slot)
            return slot
        if isinstance(value.type, ir.PointerType) and isinstance(target_llvm_type, ir.PointerType):
            return builder.bitcast(value, target_llvm_type, name="junction_argument_pointer_cast")
        return value
