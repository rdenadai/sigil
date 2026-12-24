"""Distributed member dispatch and callbacks for concrete, collection, and protocol methods."""

from __future__ import annotations

from typing import Any

from llvmlite import ir

from src.analyzer.expressions.builtin_members import has_builtin_methods
from src.analyzer.types import (
    ClassType,
    EntryType,
    GenericType,
    JunctionType,
    NONE,
    RecordType,
    SemanticType,
    TypeParameterType,
)
from src.codegen.junctions.calls.fields import JunctionFieldCallsCodegenMixin
from src.parser.schema import ASTNode, ASTType


class JunctionMethodCallsCodegenMixin(JunctionFieldCallsCodegenMixin):
    def _emit_scalar_receiver_distributed_method(self, node: ASTNode) -> ir.Value:
        receiver_type = self._substitute_type(  # type: ignore[attr-defined]
            node.metadata["junction_scalar_receiver_type"],
            self._type_substitutions,  # type: ignore[attr-defined]
        )
        result_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        if not isinstance(result_type, JunctionType):
            raise self._error("Distributed scalar method call has no resolved result type")
        previous_plan = node.metadata.get("junction_member_plan")
        # A junction would hold a copy of the object, and the method must change the object itself.
        node.metadata["junction_member_plan"] = ("junction", result_type.mode, (("member", receiver_type, node),))
        try:
            return self._emit_junction_member_call(node, receiver_type)
        finally:
            if previous_plan is None:
                node.metadata.pop("junction_member_plan", None)
            else:
                node.metadata["junction_member_plan"] = previous_plan

    def _emit_junction_member_call(self, node: ASTNode, object_type: SemanticType | None = None) -> ir.Value:
        """Call the member of each object of a junction, or of the one object that has the type `object_type`."""
        receiver_name = "self" if node.value == "super" else str(node.value)
        receiver_type = object_type or self._local_semantic_types.get(receiver_name)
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
        late = object_type is not None and plan[2][0][0] == "member" and self._resolves_method_late(plan[2][0][2])
        if object_type is not None:
            receiver_types: tuple[SemanticType, ...] = (object_type,)
        elif isinstance(receiver_type, JunctionType):
            receiver_types = receiver_type.members
        else:
            raise self._error("Junction method dispatch requires a junction")
        if (
            not isinstance(result_type, JunctionType)
            or member_call is None
            or plan[0] != "junction"
            or any(
                not isinstance(member_type, ClassType)
                and not (isinstance(member_type, GenericType) and isinstance(member_type.base, ClassType))
                and not isinstance(member_type, RecordType)
                and not (isinstance(member_type, GenericType) and isinstance(member_type.base, RecordType))
                and not self._protocol_value_type(member_type)
                and not isinstance(member_type, JunctionType)
                and not (is_method and (has_builtin_methods(member_type) or late))
                and not (not is_method and isinstance(member_type, EntryType))
                for member_type in receiver_types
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
                        if (
                            object_type is None
                            and argument_type.mode != result_type.mode
                            and all(branch[0] == "member" for branch in member_plans)
                        ):
                            wrapped_type = JunctionType(result_type.mode, (argument_type,))
                            value = self._emit_junction_values(
                                result_type.mode, [(value, argument_type, False)], share=True
                            )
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
        receiver_value = ir.Constant(pointer, None)
        if object_type is not None:
            # An argument can assign the variable of the receiver, so the calls read this value of it.
            object_slot = self._entry_alloca(receiver.type, "junction_method_object")
            self._builder.store(receiver, object_slot)
            receiver_value = self._void_pointer(object_slot)  # type: ignore[attr-defined]
        for field_index, value in enumerate(
            (
                receiver if object_type is None else ir.Constant(pointer, None),
                self._junction_type_ops_descriptor(receiver_type).bitcast(pointer),
                self._emit_string(str(receiver_type)),
                receiver_value,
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
        for member_type, member_plan in zip(receiver_types, member_plans, strict=True):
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
                elif has_builtin_methods(member_type) or self._resolves_method_late(analyzed_access):
                    callback = self._emit_junction_source_method_callback(
                        member_type, analyzed_access, runtime_member_types, parameter_types, output_type, runtime_order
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
                    receiver_name = member_type.base.name if isinstance(member_type, GenericType) else member_type.name
                    receiver_symbol = self._class_symbol_by_name(receiver_name.split(".", 1)[0])
                    owner_symbol = receiver_symbol.owner(owner_name) if receiver_symbol is not None else None
                    if owner_symbol is not None:
                        owner_name = self._owner_layout_name(layout_name, owner_name, owner_symbol)  # type: ignore[attr-defined]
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
                                        self._llvm_type(ClassType(owner_name)),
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
                        virtual_slot=(slot_key, virtual_slot) if virtual_slot is not None else None,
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

    @staticmethod
    def _resolves_method_late(access: ASTNode) -> bool:
        """Whether the type arguments or the class around a call decide its method, as for `T: Protocol` and `super`."""
        return access.value == "super" or isinstance(
            access.metadata.get("junction_scalar_receiver_type"), TypeParameterType
        )

    def _emit_junction_source_method_callback(
        self, receiver_type, analyzed_access, runtime_types, parameter_types, result_type, runtime_order
    ) -> ir.Function:
        """Emit the call as if the source had it with one value for each argument."""
        analyzed_call = analyzed_access.children[0]
        late = self._resolves_method_late(analyzed_access)
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_collection_callback_index", 0)
        self._junction_collection_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=self._module_symbol_name(f".sigil.junction.collection.{index}"),
        )
        on_super = analyzed_access.value == "super"
        receiver_name = "self" if on_super else f"__junction_collection_{index}"
        arguments = [
            ASTNode(type=ASTType.IDENTIFIER, value=f"__junction_collection_arg_{index}_{position}")
            for position in range(len(parameter_types))
        ]
        call = ASTNode(type=ASTType.CALL_EXPRESSION, value=analyzed_call.value, children=arguments)
        if late:
            call.metadata.update(analyzed_call.metadata)
            call.metadata["bound_argument_source_indices"] = range(len(arguments))
            call.metadata["bound_argument_defaults"] = [False] * len(arguments)
        call.metadata["bound_arguments"] = arguments
        # Whether `map.contains` searches keys or values is decided by a literal, not by an argument here.
        call.metadata["map_contains_by"] = analyzed_call.metadata.get("map_contains_by")
        access = ASTNode(
            type=ASTType.CLASS_MEMBER_ACCESS, value="super" if on_super else receiver_name, children=[call]
        )
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        previous_temporaries = getattr(self, "_expression_temporaries", [])
        previous_defaults = self._default_values  # type: ignore[has-type]
        self._default_values = {}  # One of them can have the name `self`.
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._expression_temporaries = []  # type: ignore[var-annotated]
            receiver_address = self._builder.load(callback.args[0])
            self._locals = {
                receiver_name: self._builder.bitcast(receiver_address, self._llvm_type(receiver_type).as_pointer())
            }
            self._local_semantic_types = {receiver_name: receiver_type}
            self._analysis["node_types"][self._keep_synthetic_node(access)] = result_type  # type: ignore[attr-defined]
            self._analysis["node_types"][self._keep_synthetic_node(call)] = result_type  # type: ignore[attr-defined]
            for position, argument in enumerate(arguments):
                runtime_index = runtime_order.index(position + 1)
                semantic_type = runtime_types[runtime_index]
                address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
                )
                slot = self._builder.bitcast(address, self._junction_member_slot_type(semantic_type))
                if semantic_type != parameter_types[position]:
                    value = self._enter_junction_parameter(
                        self._builder,
                        self._builder.load(slot),
                        semantic_type,
                        parameter_types[position],
                        self._expression_temporaries,
                    )
                    semantic_type = parameter_types[position]
                    slot = self._builder.alloca(value.type, name="junction_method_argument_value")
                    self._builder.store(value, slot)
                self._locals[str(argument.value)] = slot
                self._local_semantic_types[str(argument.value)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(argument)] = semantic_type  # type: ignore[attr-defined]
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
            self._default_values = previous_defaults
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
            name=self._module_symbol_name(f".sigil.junction.nested.field.{index}"),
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
        self._analysis["node_types"][self._keep_synthetic_node(synthetic)] = output_type  # type: ignore[attr-defined]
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
            name=self._module_symbol_name(f".sigil.junction.nested.{index}"),
        )
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        receiver_name = f"__nested_junction_{index}"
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
        self._analysis["node_types"][self._keep_synthetic_node(synthetic)] = output_type  # type: ignore[attr-defined]
        self._analysis["node_types"][self._keep_synthetic_node(synthetic_call)] = output_type  # type: ignore[attr-defined]
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            address = self._builder.load(callback.args[0])
            self._locals = {receiver_name: self._builder.bitcast(address, self._llvm_type(member_type).as_pointer())}
            self._local_semantic_types = {receiver_name: member_type}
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
                    value_address, self._junction_member_slot_type(semantic_type)
                )
                self._local_semantic_types[str(argument.value)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(argument)] = semantic_type  # type: ignore[attr-defined]
            value = self._emit_junction_member_call(
                synthetic, None if isinstance(member_type, JunctionType) else member_type
            )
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
            name=self._module_symbol_name(f".sigil.junction.protocol.method.{index}"),
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        arguments: list[Any] = [None] * len(expected_types)
        owned: list[tuple[ir.Value, SemanticType]] = []
        for input_index, expected_index in enumerate(argument_order):
            semantic_type = argument_types[input_index]
            address = builder.load(
                builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), input_index)], inbounds=True)
            )
            value = builder.load(builder.bitcast(address, self._junction_member_slot_type(semantic_type)))
            arguments[expected_index] = self._enter_junction_parameter(
                builder, value, semantic_type, expected_types[expected_index], owned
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
        self._leave_junction_parameters(builder, owned)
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
        virtual_slot: tuple[str, int] | None = None,
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_method_callback_index", 0)
        self._junction_method_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=self._module_symbol_name(f".sigil.junction.method.{index}"),
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        arguments: list[Any] = [None] * len(expected_types)
        owned: list[tuple[ir.Value, SemanticType]] = []
        for input_index, expected_index in enumerate(argument_order):
            semantic_type = argument_types[input_index]
            address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), input_index)]))
            typed_address = builder.bitcast(address, self._junction_member_slot_type(semantic_type))
            value = builder.load(typed_address)
            arguments[expected_index] = self._enter_junction_parameter(
                builder, value, semantic_type, expected_types[expected_index], owned
            )
        if arguments[0].type != function.function_type.args[0]:
            # The method is inherited, so it takes the object as a base of the class of the member.
            arguments[0] = builder.bitcast(arguments[0], function.function_type.args[0], name="base_receiver")
        if virtual_slot is None:
            result = builder.call(function, arguments, name="junction_method_call")
        else:
            receiver = arguments[0]
            callee = self._virtual_method(builder, receiver, *virtual_slot, function.function_type)  # type: ignore[attr-defined]
            result = builder.call(callee, arguments, name="junction_virtual_method_call")
        self._leave_junction_parameters(builder, owned)
        if result_type == NONE:
            builder.store(ir.Constant(ir.IntType(8), 0), builder.bitcast(callback.args[1], ir.IntType(8).as_pointer()))
        else:
            builder.store(result, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
        builder.ret_void()
        return callback
