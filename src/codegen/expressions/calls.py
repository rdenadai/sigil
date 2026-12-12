"""Expression lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    ArrayType,
    INT64,
    ClassType,
    EntryType,
    CollectionType,
    FunctionType,
    GenericType,
    JunctionType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType


class CallsCodegenMixin:
    def _emit_implicit_class_constructor(
        self, class_name: str, symbol: ClassSymbol, substitutions: dict[str, SemanticType]
    ) -> None:
        class_type = self._class_types[class_name]
        constructor = ir.Function(self.module, ir.FunctionType(class_type.as_pointer(), ()), name=f"{class_name}.new")
        state_names = (
            "_builder",
            "_locals",
            "_local_semantic_types",
            "_list_locals",
            "_set_locals",
            "_map_locals",
            "_class_locals",
            "_option_locals",
            "_expression_temporaries",
            "_closure_locals",
            "_loop_targets",
            "_is_constructor",
            "_is_main",
            "_current_class",
            "_current_return_type",
            "_type_substitutions",
        )
        missing = object()
        state = {name: getattr(self, name, missing) for name in state_names}
        self._builder = ir.IRBuilder(constructor.append_basic_block("entry"))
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
        self._current_class = symbol.name
        self._current_return_type = symbol.type
        self._type_substitutions = substitutions
        try:
            instance = self._emit_empty_class_instance(class_name, class_type.as_pointer(), substitutions)
            self._drain_expression_temporaries()  # type: ignore[attr-defined]
            self._builder.ret(instance)
        finally:
            for name, value in state.items():
                if value is missing:
                    delattr(self, name)
                else:
                    setattr(self, name, value)

    def _emit_member_access(
        self,
        node: ASTNode,
        receiver_override=None,
        receiver_type_override=None,
        receiver_slot_override=None,
        *,
        borrowed_result=False,
    ) -> ir.Value:
        """Emit LLVM for member access and method dispatch."""
        node.metadata.pop("owned_typeops_result", None)
        if node.metadata.get("module_value_access"):
            symbol = node.metadata["module_value_symbol"]
            codegen_name = symbol.codegen_name
            global_value = self.module.globals.get(codegen_name)
            if not isinstance(global_value, ir.GlobalVariable):
                global_value = ir.GlobalVariable(self.module, self._llvm_type(symbol.type), name=codegen_name)
            receiver = self._builder.load(global_value, name=str(node.value))
            access = node.metadata["module_value_access"]
            result = self._emit_member_access(access, receiver, symbol.type, borrowed_result=borrowed_result)
            if access.metadata.get("owned_typeops_result"):
                node.metadata["owned_typeops_result"] = True
            return result
        if node.metadata.get("module_class_static_call"):
            access = node
            while access.children and access.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
                access = access.children[0]
            call = access.children[0]
            owner_name = node.metadata["module_class_static_owner"]
            class_symbol = node.metadata["module_class_static_symbol"]
            owner_symbol = (
                class_symbol
                if class_symbol.name == owner_name
                else class_symbol.base_symbols.get(owner_name) or self._class_symbol_by_name(owner_name)
            )
            owner_name = getattr(owner_symbol, "codegen_name", None) or owner_name
            type_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
            suffix = self._specialized_function_suffix(type_arguments) if type_arguments else None
            function_name = f"{owner_name}.{call.value}.{suffix}" if suffix else f"{owner_name}.{call.value}"
            function = self.module.globals.get(function_name)
            if not isinstance(function, ir.Function):
                raise self._error(f"Cannot lower unresolved static method '{call.value}'")
            arguments, temporaries = self._emit_call_arguments(
                call.children,
                call.metadata.get("bound_arguments"),
                call.metadata.get("bound_argument_names"),
                call.metadata.get("bound_argument_defaults"),
                argument_types=call.metadata.get("bound_argument_types"),
                source_indices=call.metadata.get("bound_argument_source_indices"),
            )
            result = self._builder.call(function, arguments, name="module_static_call")
            self._release_call_temporaries(temporaries)
            return self._mark_owned_typeops_result(node, result)
        if node.metadata.get("module_member_call"):
            access = node
            while (
                access.children
                and access.children[0].type == ASTType.CLASS_MEMBER_ACCESS
                and access.children[0].children
            ):
                access = access.children[0]
            member = access.children[0]
            function_name = node.metadata["codegen_name"]
            function = self.module.globals.get(function_name)
            symbol = member.metadata.get("resolved_symbol")
            type_arguments = tuple(member.metadata.get("resolved_type_arguments", ()))
            if isinstance(getattr(symbol, "type", None), FunctionType) and type_arguments:
                function_name = self._specialized_function_name(function_name, type_arguments)
                function = self.module.globals.get(function_name)
            if isinstance(symbol, ClassSymbol):
                class_name = symbol.codegen_name or symbol.name
                if type_arguments:
                    class_name = self._specialized_class_name(class_name, type_arguments)
                constructor = self.module.globals.get(f"{class_name}.new")
                if isinstance(constructor, ir.Function):
                    arguments, temporaries = self._emit_call_arguments(
                        member.children,
                        member.metadata.get("bound_arguments"),
                        member.metadata.get("bound_argument_names"),
                        member.metadata.get("bound_argument_defaults"),
                        argument_types=member.metadata.get("bound_argument_types"),
                        source_indices=member.metadata.get("bound_argument_source_indices"),
                    )
                    result = self._builder.call(constructor, arguments, name="module_constructor")
                    self._release_call_temporaries(temporaries)
                    return result
                if member.children:
                    raise self._error(f"Class '{member.value}' has no constructor accepting arguments")
                semantic_type = self._node_semantic_type(node)
                substitutions = dict(zip(symbol.type_parameters, type_arguments, strict=True))
                return self._emit_empty_class_instance(class_name, self._llvm_type(semantic_type), substitutions)
            if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, FunctionType):
                global_value = self.module.globals.get(function_name)
                if not isinstance(global_value, ir.GlobalVariable):
                    global_value = ir.GlobalVariable(
                        self.module, self._callable_value_type(symbol.type), name=function_name
                    )
                closure = self._builder.load(global_value, name="module_callable")
                function = self._builder.extract_value(closure, 0, name="module_callable_function")
                environment = self._builder.extract_value(closure, 1, name="module_callable_environment")
                arguments, temporaries = self._emit_call_arguments(
                    member.children,
                    member.metadata.get("bound_arguments"),
                    member.metadata.get("bound_argument_names"),
                    member.metadata.get("bound_argument_defaults"),
                    argument_types=member.metadata.get("bound_argument_types"),
                    source_indices=member.metadata.get("bound_argument_source_indices"),
                )
                function_type = self._callable_function_type(symbol.type)
                callable_function = self._builder.bitcast(function, function_type.as_pointer())
                result = self._builder.call(callable_function, [environment, *arguments], name="module_callable_call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
            if not isinstance(function, ir.Function) and isinstance(getattr(symbol, "type", None), FunctionType):
                signature = member.metadata.get("specialized_signature", symbol.type)
                function = ir.Function(self.module, self._callable_function_type(signature), name=function_name)
            if not isinstance(function, ir.Function):
                raise self._error(f"Cannot lower unresolved module function '{member.value}'")
            arguments, temporaries = self._emit_call_arguments(
                member.children,
                member.metadata.get("bound_arguments"),
                member.metadata.get("bound_argument_names"),
                member.metadata.get("bound_argument_defaults"),
                argument_types=member.metadata.get("bound_argument_types"),
                source_indices=member.metadata.get("bound_argument_source_indices"),
            )
            result = self._builder.call(function, [self._null_environment(), *arguments], name="module_call")
            self._release_call_temporaries(temporaries)
            return self._mark_owned_typeops_result(node, result)
        if node.metadata.get("module_member"):
            symbol = node.metadata["resolved_symbol"]
            codegen_name = node.metadata["codegen_name"]
            if isinstance(symbol, FunctionSymbol):
                type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions)
                    for argument in node.metadata.get("resolved_type_arguments", ())
                )
                function_name = (
                    self._specialized_function_name(codegen_name, type_arguments) if type_arguments else codegen_name
                )
                signature = self._substitute_type(
                    node.metadata.get("specialized_signature", symbol.type), self._type_substitutions
                )
                function = self.module.globals.get(function_name)
                if not isinstance(function, ir.Function):
                    function = ir.Function(self.module, self._callable_function_type(signature), name=function_name)
                callable_type = self._callable_value_type(signature)
                value = self._builder.insert_value(
                    ir.Constant(callable_type, None), function, 0, name="module_callable_function"
                )
                return self._builder.insert_value(value, self._null_environment(), 1, name="module_callable")
            global_value = self.module.globals.get(codegen_name)
            if not isinstance(global_value, ir.GlobalVariable):
                global_value = ir.GlobalVariable(self.module, self._llvm_type(symbol.type), name=codegen_name)
            return self._builder.load(global_value, name=str(node.children[0].value))
        receiver_name = "self" if node.value == "super" else str(node.value)
        member = node.children[0]
        class_symbol = self._analysis["symbols"].get(receiver_name)
        if isinstance(class_symbol, ClassSymbol) and member.type == ASTType.CALL_EXPRESSION:
            method = class_symbol.methods.get(str(member.value))
            owner_name = class_symbol.name
            owner_symbol = class_symbol if method is not None else None
            for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
                base = self._analysis["symbols"].get(base_name) or class_symbol.base_symbols.get(base_name)
                if method is None and isinstance(base, ClassSymbol) and str(member.value) in base.methods:
                    method = base.methods[str(member.value)]
                    owner_name = base_name
                    owner_symbol = base
            if method is not None and method.is_static:
                owner = getattr(owner_symbol, "codegen_name", None) or owner_name
                method_arguments = tuple(member.metadata.get("resolved_type_arguments", ()))
                suffix = self._specialized_function_suffix(method_arguments) if method_arguments else None
                function_name = f"{owner}.{member.value}.{suffix}" if suffix else f"{owner}.{member.value}"
                function = self.module.globals.get(function_name) if owner else None
                if not isinstance(function, ir.Function):
                    raise self._error(f"Cannot lower unresolved static method '{member.value}'")
                arguments, temporaries = self._emit_call_arguments(
                    member.children,
                    member.metadata.get("bound_arguments"),
                    member.metadata.get("bound_argument_names"),
                    member.metadata.get("bound_argument_defaults"),
                    argument_types=member.metadata.get("bound_argument_types"),
                    source_indices=member.metadata.get("bound_argument_source_indices"),
                )
                result = self._builder.call(function, arguments, name="static_call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
        slot = self._locals.get(receiver_name)
        receiver_type = receiver_type_override or self._local_semantic_types.get(receiver_name)
        if receiver_type is not None and self._type_substitutions:
            receiver_type = self._substitute_type(receiver_type, self._type_substitutions)
        active_capture = self._active_captures.get(receiver_name)
        if receiver_override is not None:
            receiver = receiver_override
        elif (resolved_receiver := node.metadata.get("resolved_receiver_symbol")) is not None:
            receiver_type = resolved_receiver.type
            global_value = self.module.globals.get(resolved_receiver.codegen_name)  # type: ignore[attr-defined]
            if not isinstance(global_value, ir.GlobalVariable):
                global_value = ir.GlobalVariable(
                    self.module,  # type: ignore[attr-defined]
                    self._llvm_type(receiver_type),  # type: ignore[attr-defined]
                    name=resolved_receiver.codegen_name,
                )
            receiver = self._builder.load(global_value, name=receiver_name)
        else:
            if slot is None and active_capture is not None:
                receiver_type = active_capture[1]
            if receiver_name in self._default_values:  # type: ignore[has-type]
                receiver = self._default_values[receiver_name]
                receiver_type = self._default_types.get(receiver_name)
            elif slot is not None:
                receiver = self._builder.load(slot, name=str(node.value))
            elif receiver_name in self._active_captures:
                environment, _, index = active_capture
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                receiver = self._builder.load(field_pointer, name=str(node.value))
            elif isinstance(class_symbol, VariableSymbol) and class_symbol.codegen_name:
                receiver_type = class_symbol.type
                global_value = self.module.globals.get(class_symbol.codegen_name)  # type: ignore[attr-defined]
                if not isinstance(global_value, ir.GlobalVariable):
                    global_value = ir.GlobalVariable(
                        self.module,  # type: ignore[attr-defined]
                        self._llvm_type(receiver_type),  # type: ignore[attr-defined]
                        name=class_symbol.codegen_name,
                    )
                receiver = self._builder.load(global_value, name=receiver_name)
            else:
                raise self._error(f"Cannot lower unresolved class receiver '{node.value}'")
        if (
            isinstance(receiver_type, (ArrayType, CollectionType, MapType))
            and member.type == ASTType.CALL_EXPRESSION
            and any(child.type == ASTType.SPREAD_EXPRESSION for child in member.children)
        ):
            self._retain_managed(receiver, receiver_type)
            self._track_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
            arguments, temporaries = self._emit_call_arguments(
                member.children,
                member.metadata.get("bound_arguments"),
                member.metadata.get("bound_argument_names"),
                member.metadata.get("bound_argument_defaults"),
                argument_types=member.metadata.get("bound_argument_types"),
                source_indices=member.metadata.get("bound_argument_source_indices"),
            )
            types = member.metadata["bound_argument_types"]
            synthetic = []
            previous_defaults = self._default_values
            self._default_values = dict(previous_defaults)
            for index, (value, kind) in enumerate(zip(arguments, types, strict=True)):
                argument = ASTNode(type=ASTType.IDENTIFIER, value=f"$collection_spread_{index}")
                self._analysis["node_types"][id(argument)] = kind
                self._default_values[str(argument.value)] = value
                synthetic.append(argument)
            call = ASTNode(type=member.type, value=member.value, children=synthetic, token=member.token)
            call.metadata = {**member.metadata, "bound_arguments": synthetic}
            access = ASTNode(type=node.type, value=node.value, children=[call], token=node.token)
            access.metadata = dict(node.metadata)
            try:
                result = self._emit_member_access(
                    access, receiver, receiver_type, receiver_slot_override, borrowed_result=borrowed_result
                )
            finally:
                self._default_values = previous_defaults
                for argument in synthetic:
                    self._analysis["node_types"].pop(id(argument), None)
            if access.metadata.get("owned_typeops_result"):
                node.metadata["owned_typeops_result"] = True
            self._release_call_temporaries(temporaries)
            self._release_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
            return result
        if receiver_type is not None and self._protocol_value_type(receiver_type):
            protocol_name = self._protocol_global_name(receiver_type)
            protocol = self._analysis["symbols"].get(protocol_name) or self._symbol_by_codegen_name(protocol_name)
            if protocol is None:
                raise self._error(f"Unknown protocol '{protocol_name}' in codegen")
            data = self._builder.extract_value(receiver, 0, name="protocol_data")
            witness = self._builder.extract_value(receiver, 1, name="protocol_witness")
            if member.type != ASTType.CALL_EXPRESSION:
                field = protocol.attributes.get(str(member.value))
                if field is None:
                    raise self._error(f"Unknown protocol field '{member.value}'")
                bindings = (
                    dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
                    if isinstance(receiver_type, GenericType)
                    else {}
                )
                if isinstance(receiver_type, GenericType):
                    bindings.update(dict(receiver_type.associated_bindings))
                field_type = self._substitute_type(field.type, bindings)
                slot = self._protocol_slots[protocol_name][f"{member.value}.read"]
                slot_pointer = self._builder.gep(
                    witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]
                )
                pointer = self._builder.load(slot_pointer, name="protocol_field_read")
                function_type = ir.FunctionType(self._llvm_type(field_type), (ir.IntType(8).as_pointer(),))
                callee = self._builder.bitcast(pointer, function_type.as_pointer(), name="protocol_field_reader")
                field_value = self._builder.call(callee, (data,), name="protocol_field_read")
                if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                    return self._emit_member_access(member, field_value, field_type)
                return field_value
            method = protocol.methods.get(str(member.value))
            if method is None:
                raise self._error(f"Unknown protocol method '{member.value}'")
            bindings = (
                dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
                if isinstance(receiver_type, GenericType)
                else {}
            )
            if isinstance(receiver_type, GenericType):
                bindings.update(dict(receiver_type.associated_bindings))
            signature = self._substitute_type(method.type, bindings)
            if not signature.parameters or not isinstance(signature.parameters[0], TypeParameterType):
                raise self._error(f"Protocol method '{protocol_name}.{member.value}' must declare Self")
            argument_types = tuple(
                receiver_type if isinstance(parameter, TypeParameterType) else parameter
                for parameter in signature.parameters[1:]
            )
            retain_receiver = any(child.type == ASTType.SPREAD_EXPRESSION for child in member.children)
            if retain_receiver:
                self._retain_managed(receiver, receiver_type)
                self._track_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
            arguments, temporaries = self._emit_call_arguments(
                member.children,
                member.metadata.get("bound_arguments"),
                member.metadata.get("bound_argument_names"),
                member.metadata.get("bound_argument_defaults"),
                argument_types=argument_types,
                source_indices=member.metadata.get("bound_argument_source_indices"),
                default_type_substitutions=member.metadata.get("default_type_substitutions"),
            )
            slot = self._protocol_slots[protocol_name][str(member.value)]
            slot_pointer = self._builder.gep(
                witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]
            )
            pointer = self._builder.load(slot_pointer, name="protocol_method_pointer")
            return_type = signature.returns
            if isinstance(signature.returns, TypeParameterType):
                return_type = receiver_type
            elif isinstance(signature.returns, OptionType) and isinstance(signature.returns.inner, TypeParameterType):
                return_type = OptionType(receiver_type)
            function_type = ir.FunctionType(
                self._effect_outcome_type(return_type)
                if signature.effects - {"Blocking"}
                else self._protocol_return_llvm_type(signature.returns, protocol.type)
                if isinstance(signature.returns, (TypeParameterType, OptionType))
                else self._llvm_type(return_type),
                [
                    ir.IntType(8).as_pointer(),
                    *[self._result_payload_llvm_type(parameter) for parameter in argument_types],
                ],
            )
            callee = self._builder.bitcast(pointer, function_type.as_pointer(), name="protocol_method")
            result = self._builder.call(callee, [data, *arguments], name="protocol_call")
            self._release_call_temporaries(temporaries)
            if retain_receiver:
                self._release_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
            return result
        if isinstance(receiver_type, EntryType) and member.type != ASTType.CALL_EXPRESSION:
            field_name = str(member.value)
            field_index = 0 if field_name == "key" else 1
            return self._builder.extract_value(receiver, field_index, name=f"entry_{field_name}")
        if isinstance(receiver_type, ArrayType) and member.type == ASTType.CALL_EXPRESSION:
            call_arguments = member.metadata.get("bound_arguments", member.children)
            array_runtime = {
                "len": ("sigil_array_len", ir.IntType(64), (ir.IntType(8).as_pointer(),)),
                "get": (
                    "sigil_array_get",
                    ir.IntType(8),
                    (ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(8).as_pointer()),
                ),
                "set": (
                    "sigil_array_set",
                    ir.IntType(8),
                    (ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(8).as_pointer()),
                ),
                "contains": (
                    "sigil_array_contains",
                    ir.IntType(8),
                    (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()),
                ),
            }
            if member.value == "contains":
                needle = self._emit_expression(call_arguments[0], receiver_type.element)
                element_type = self._collection_element_llvm_type(receiver_type.element)
                if receiver_type.element == BOOL:
                    needle = self._builder.zext(needle, element_type, name="bool_array_value")
                value_slot = self._builder.alloca(element_type, name="array_contains_value")
                self._builder.store(needle, value_slot)
                runtime_name, return_type, argument_types = array_runtime["contains"]
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, ir.FunctionType(return_type, argument_types), name=runtime_name
                )
                result = self._builder.call(runtime, (receiver, self._void_pointer(value_slot)))
                return self._builder.icmp_unsigned("!=", result, ir.Constant(ir.IntType(8), 0), name="array_contains")
            if member.value == "len":
                if call_arguments:
                    raise self._error("array.len expects no arguments")
                runtime_name, return_type, argument_types = array_runtime["len"]
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, ir.FunctionType(return_type, argument_types), name=runtime_name
                )
                return self._builder.call(runtime, (receiver,), name="length")
            if member.value == "get":
                element_type = self._collection_element_llvm_type(receiver_type.element)
                index = self._emit_expression(call_arguments[0], INT64)
                if index.type.width < 64:
                    index = (
                        self._builder.zext(index, ir.IntType(64), name="array_index")
                        if self._analysis["node_types"].get(id(call_arguments[0])) == BYTE
                        else self._builder.sext(index, ir.IntType(64), name="array_index")
                    )
                value_slot = self._builder.alloca(element_type, name="array_get_value")
                runtime_name, return_type, argument_types = array_runtime["get"]
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, ir.FunctionType(return_type, argument_types), name=runtime_name
                )
                found = self._builder.call(runtime, (receiver, index, self._void_pointer(value_slot)))
                self._trap_on_runtime_failure(found, "array_get")
                value = self._builder.load(value_slot, name="array_element")
                return (
                    self._builder.trunc(value, ir.IntType(1), name="bool_array_element")
                    if receiver_type.element == BOOL
                    else value
                )
            if member.value == "set":
                index = self._emit_expression(call_arguments[0], INT64)
                if index.type.width < 64:
                    extension = (
                        self._builder.zext
                        if self._analysis["node_types"].get(id(call_arguments[0])) == BYTE
                        else self._builder.sext
                    )
                    index = extension(index, ir.IntType(64), name="array_index")
                value = self._emit_expression(call_arguments[1], receiver_type.element)
                element_type = self._collection_element_llvm_type(receiver_type.element)
                if receiver_type.element == BOOL:
                    value = self._builder.zext(value, element_type, name="bool_array_value")
                value_slot = self._builder.alloca(element_type, name="array_set_value")
                self._builder.store(value, value_slot)
                runtime_name, return_type, argument_types = array_runtime["set"]
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, ir.FunctionType(return_type, argument_types), name=runtime_name
                )
                success = self._builder.call(runtime, (receiver, index, self._void_pointer(value_slot)))
                self._trap_on_runtime_failure(success, "array_set")
                if call_arguments[1].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                    self._release_expression_temporary(value, receiver_type.element)  # type: ignore[attr-defined]
                return ir.Constant(ir.IntType(1), 0)
        if isinstance(receiver_type, CollectionType) and member.type == ASTType.CALL_EXPRESSION:
            call_arguments = member.metadata.get("bound_arguments", member.children)
            if receiver_type.name.startswith("list[") and member.value == "append":
                element_type = self._collection_element_llvm_type(receiver_type.element)
                runtime_type = ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
                runtime = self.module.globals.get("sigil_list_append") or ir.Function(
                    self.module, runtime_type, name="sigil_list_append"
                )
                value = self._emit_expression(call_arguments[0], receiver_type.element)
                if receiver_type.element == BOOL:
                    value = self._builder.zext(value, element_type, name="bool_value")
                value_slot = self._builder.alloca(element_type, name="list_append_value")
                self._builder.store(value, value_slot)
                success = self._builder.call(runtime, (receiver, self._void_pointer(value_slot)))
                self._trap_on_runtime_failure(success, "list_append")
                if call_arguments[0].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_expression_temporary(value, receiver_type.element)  # type: ignore[attr-defined]
                return ir.Constant(ir.IntType(1), 0)
            if receiver_type.name.startswith("list[") and member.value == "len":
                runtime_type = ir.FunctionType(ir.IntType(64), (ir.IntType(8).as_pointer(),))
                runtime = self.module.globals.get("sigil_list_len") or ir.Function(
                    self.module, runtime_type, name="sigil_list_len"
                )
                return self._builder.call(runtime, (receiver,), name="length")
            if receiver_type.name.startswith("list[") and member.value == "get":
                element_type = self._collection_element_llvm_type(receiver_type.element)
                runtime_type = ir.FunctionType(
                    ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(8).as_pointer())
                )
                runtime = self.module.globals.get("sigil_list_get") or ir.Function(
                    self.module, runtime_type, name="sigil_list_get"
                )
                index = self._emit_expression(call_arguments[0], INT64)
                if index.type.width != 64:
                    index = self._builder.sext(index, ir.IntType(64), name="index")
                value_slot = self._builder.alloca(element_type, name="list_get_value")
                found = self._builder.call(
                    runtime, (receiver, index, self._void_pointer(value_slot)), name="list_get_found"
                )
                found = self._builder.icmp_unsigned("!=", found, ir.Constant(ir.IntType(8), 0), name="list_get_ok")
                trap_block = self._builder.function.append_basic_block("list_get_trap")
                continue_block = self._builder.function.append_basic_block("list_get_continue")
                self._builder.cbranch(found, continue_block, trap_block)
                self._builder.position_at_end(trap_block)
                trap = self.module.globals.get("llvm.trap") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                )
                self._builder.call(trap, ())
                self._builder.unreachable()
                self._builder.position_at_end(continue_block)
                value = self._builder.load(value_slot, name="element")
                if receiver_type.element == BOOL:
                    value = self._builder.trunc(value, ir.IntType(1), name="bool_element")
                return value
            if receiver_type.name.startswith("set[") and member.value == "len":
                runtime_type = ir.FunctionType(ir.IntType(64), (ir.IntType(8).as_pointer(),))
                runtime = self.module.globals.get("sigil_set_len") or ir.Function(
                    self.module, runtime_type, name="sigil_set_len"
                )
                return self._builder.call(runtime, (receiver,), name="length")
            if receiver_type.name.startswith("set[") and member.value == "contains":
                kind = receiver_type.element
                element_type = self._collection_element_llvm_type(kind)
                runtime_type = ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
                runtime = self.module.globals.get("sigil_set_contains") or ir.Function(
                    self.module, runtime_type, name="sigil_set_contains"
                )
                argument = call_arguments[0]
                value = self._emit_expression(argument, kind)
                stored = self._builder.zext(value, element_type, name="bool_value") if kind == BOOL else value
                value_slot = self._builder.alloca(element_type, name="set_contains_value")
                self._builder.store(stored, value_slot)
                result = self._builder.call(runtime, (receiver, self._void_pointer(value_slot)))
                if argument.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, kind)  # type: ignore[attr-defined]
                elif not self._junction_expression_is_borrowed(argument) or self._member_access_returns_call(argument):  # type: ignore[attr-defined]
                    self._release_raw_typeops_argument(argument, value, kind)
                return self._builder.icmp_unsigned("!=", result, ir.Constant(ir.IntType(8), 0), name="set_contains")
        if isinstance(receiver_type, MapType) and member.type == ASTType.CALL_EXPRESSION:
            call_arguments = member.metadata.get("bound_arguments", member.children)
            key_type, value_type = receiver_type.key, receiver_type.value
            key_llvm_type = self._collection_element_llvm_type(key_type)
            value_llvm_type = self._collection_element_llvm_type(value_type)
            if member.value == "get":
                runtime_type = ir.FunctionType(
                    ir.IntType(8),
                    (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()),
                )
                runtime_name = "sigil_map_get"
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, runtime_type, name=runtime_name
                )
                key = self._emit_expression(call_arguments[0], key_type)
                fallback_type = self._substitute_type(  # type: ignore[attr-defined]
                    self._node_semantic_type(call_arguments[1]),
                    self._type_substitutions,  # type: ignore[attr-defined]
                )
                convert_result = (
                    isinstance(fallback_type, ResultType)
                    and isinstance(value_type, ResultType)
                    and fallback_type != value_type
                )
                if convert_result:
                    source = self._emit_expression(call_arguments[1])  # type: ignore[attr-defined]
                    fallback = self._prepare_destructuring_assignment_value(source, fallback_type, value_type)  # type: ignore[attr-defined]
                    if call_arguments[1].metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(source, fallback_type)  # type: ignore[attr-defined]
                else:
                    fallback = self._emit_expression(call_arguments[1], value_type)  # type: ignore[attr-defined]
                if key_type == BOOL:
                    key = self._builder.zext(key, key_llvm_type, name="bool_key")
                if value_type == BOOL:
                    fallback = self._builder.zext(fallback, value_llvm_type, name="bool_fallback")
                key_slot = self._builder.alloca(key_llvm_type, name="map_get_key")
                value_slot = self._builder.alloca(value_llvm_type, name="map_get_value")
                self._builder.store(key, key_slot)
                if not convert_result and call_arguments[1].type in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._retain_managed(fallback, value_type)
                elif call_arguments[1].metadata.get("owned_typeops_result"):
                    self._forget_expression_temporary(fallback)  # type: ignore[attr-defined]
                self._builder.store(fallback, value_slot)
                self._builder.call(runtime, (receiver, self._void_pointer(key_slot), self._void_pointer(value_slot)))
                value = self._builder.load(value_slot, name="map_value")
                if self._managed_runtime(value_type, "release") is not None or self._managed_value_needs_traversal(  # type: ignore[attr-defined]
                    value_type
                ):
                    node.metadata["owned_typeops_result"] = True
                    self._track_expression_temporary(value, value_type)  # type: ignore[attr-defined]
                else:
                    node.metadata.pop("owned_typeops_result", None)
                return self._builder.trunc(value, ir.IntType(1), name="bool_map_value") if value_type == BOOL else value
            if member.value == "set":
                runtime_type = ir.FunctionType(
                    ir.IntType(8),
                    (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()),
                )
                runtime_name = "sigil_map_set"
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, runtime_type, name=runtime_name
                )
                key = self._emit_expression(call_arguments[0], key_type)
                value = self._emit_expression(call_arguments[1], value_type)
                if key_type == BOOL:
                    key = self._builder.zext(key, key_llvm_type, name="bool_key")
                if value_type == BOOL:
                    value = self._builder.zext(value, value_llvm_type, name="bool_value")
                key_slot = self._builder.alloca(key_llvm_type, name="map_set_key")
                value_slot = self._builder.alloca(value_llvm_type, name="map_set_value")
                self._builder.store(key, key_slot)
                self._builder.store(value, value_slot)
                success = self._builder.call(
                    runtime, (receiver, self._void_pointer(key_slot), self._void_pointer(value_slot))
                )
                self._trap_on_runtime_failure(success, "map_set")
                if call_arguments[0].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_expression_temporary(key, key_type)  # type: ignore[attr-defined]
                if call_arguments[1].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_expression_temporary(value, value_type)  # type: ignore[attr-defined]
                return ir.Constant(ir.IntType(1), 0)
            raise self._error(f"Unknown map member '{member.value}'")

        if isinstance(receiver_type, (RecordType, GenericType)) and (
            isinstance(receiver_type, RecordType) or isinstance(receiver_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(receiver_type)
            field_name = str(member.value)
            field_type = self._record_field_types[layout_name][field_name]
            field_value = self._emit_record_field_access(receiver, receiver_type, field_name)
            if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                result = self._emit_member_access(member, field_value, field_type, borrowed_result=borrowed_result)
                if member.metadata.get("owned_typeops_result"):
                    node.metadata["owned_typeops_result"] = True
                else:
                    node.metadata.pop("owned_typeops_result", None)
                return result
            node.metadata.pop("owned_typeops_result", None)
            return field_value
        if not isinstance(receiver_type, (ClassType, GenericType)):
            raise self._error("Class member receiver is not a class")
        if member.type != ASTType.CALL_EXPRESSION:
            layout_name = (
                self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
                if isinstance(receiver_type, GenericType)
                else receiver_type.name
            )
            field_index = self._class_fields.get(layout_name, {}).get(str(member.value))
            if field_index is None:
                raise self._error(f"Unknown lowered field '{member.value}'")
            field_pointer = self._builder.gep(
                receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 3)], inbounds=True
            )
            field_value = self._builder.load(field_pointer, name=str(member.value))
            field_type = self._class_field_types[layout_name][str(member.value)]
            nested_access = member.type == ASTType.CLASS_MEMBER_ACCESS and bool(member.children)
            if self._type_ops_contains_complex(field_type) and not nested_access and not borrowed_result:
                field_value = self._acquire_value(field_value, field_type)  # type: ignore[attr-defined]
                self._track_expression_temporary(field_value, field_type)  # type: ignore[attr-defined]
                node.metadata["owned_typeops_result"] = True
            else:
                node.metadata.pop("owned_typeops_result", None)
            if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                result = self._emit_member_access(
                    member, field_value, field_type, field_pointer, borrowed_result=borrowed_result
                )
                if member.metadata.get("owned_typeops_result"):
                    node.metadata["owned_typeops_result"] = True
                else:
                    node.metadata.pop("owned_typeops_result", None)
                return result
            return field_value
        receiver_class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
        owner = (
            self._method_owner(self._current_class, str(member.value))
            if node.value == "super" and self._current_class
            else self._method_owner(receiver_class_name, str(member.value))
        )
        if node.value == "super":
            current_symbol = self._analysis["symbols"].get(self._current_class)
            owner_index = self._method_owner_index if self._method_owner_index is not None else 0
            if current_symbol:
                owner = next(
                    (
                        candidate
                        for candidate in current_symbol.mro[owner_index + 1 :]
                        if isinstance(self._analysis["symbols"].get(candidate), ClassSymbol)
                        and str(member.value) in self._analysis["symbols"][candidate].methods
                    ),
                    owner,
                )
        layout_name = (
            self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
            if isinstance(receiver_type, GenericType)
            else receiver_type.name
        )
        method_arguments = tuple(
            self._substitute_type(argument, self._type_substitutions)
            for argument in member.metadata.get("resolved_type_arguments", ())
        )
        method_suffix = self._specialized_function_suffix(method_arguments) if method_arguments else None
        parameter_types = tuple(
            self._substitute_type(parameter, self._type_substitutions)
            for parameter in member.metadata.get("bound_argument_types", ())
        )
        layout_function = self.module.globals.get(
            f"{layout_name}.{member.value}.{method_suffix}" if method_suffix else f"{layout_name}.{member.value}"
        )
        specialized = (
            f"{self._current_class}.__{owner}.{member.value}"
            if node.value == "super" and owner and current_symbol is not None and len(current_symbol.bases) > 1
            else (layout_function.name if node.value != "super" and isinstance(layout_function, ir.Function) else None)
        )
        function = self.module.globals.get(specialized) if specialized else None
        if function is None and owner:
            owner_codegen_name = owner
            dispatch_class_symbol = current_symbol if node.value == "super" else None
            if node.value == "super" and current_symbol is not None:
                owner_symbol = current_symbol.base_symbols.get(owner) or self._analysis["symbols"].get(owner)
                owner_codegen_name = getattr(owner_symbol, "codegen_name", None) or owner
            else:
                receiver_symbol = self._class_symbol_by_name(receiver_class_name)
                dispatch_class_symbol = receiver_symbol
                owner_symbol = (
                    receiver_symbol
                    if receiver_symbol is not None and receiver_symbol.name == owner
                    else (receiver_symbol.base_symbols.get(owner) if receiver_symbol is not None else None)
                    or self._class_symbol_by_name(owner)
                )
                owner_codegen_name = getattr(owner_symbol, "codegen_name", None) or owner
            if dispatch_class_symbol is not None and owner_symbol is not None:
                class_substitutions = (
                    dict(zip(dispatch_class_symbol.type_parameters, receiver_type.arguments, strict=True))
                    if isinstance(receiver_type, GenericType)
                    else self._type_substitutions
                )
                owner_substitutions = self._mro_substitutions(dispatch_class_symbol.name, class_substitutions).get(
                    owner, {}
                )
                owner_type_arguments = tuple(
                    owner_substitutions[name] for name in owner_symbol.type_parameters if name in owner_substitutions
                )
                if owner_type_arguments:
                    owner_codegen_name = self._specialized_class_name(owner_codegen_name, owner_type_arguments)
            function = self.module.globals.get(
                f"{owner_codegen_name}.{member.value}.{method_suffix}"
                if method_suffix
                else f"{owner_codegen_name}.{member.value}"
            )
        if function is None and method_suffix:
            return_type = self._analysis["node_types"].get(id(member))
            if return_type is not None:
                return_type = self._substitute_type(return_type, self._type_substitutions)
                function = ir.Function(
                    self.module,
                    ir.FunctionType(
                        self._llvm_type(return_type),
                        [receiver.type, *[self._result_payload_llvm_type(parameter) for parameter in parameter_types]],
                    ),
                    name=f"{layout_name}.{member.value}.{method_suffix}",
                )
        if not isinstance(function, ir.Function):
            raise self._error(f"Cannot lower unresolved method '{member.value}'")
        if receiver.type != function.function_type.args[0]:
            receiver = self._builder.bitcast(receiver, function.function_type.args[0], name="base_receiver")
        retain_receiver = any(child.type == ASTType.SPREAD_EXPRESSION for child in member.children)
        if retain_receiver:
            self._retain_managed(receiver, receiver_type)
            self._track_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
        arguments, temporaries = self._emit_call_arguments(
            member.children,
            member.metadata.get("bound_arguments"),
            member.metadata.get("bound_argument_names"),
            member.metadata.get("bound_argument_defaults"),
            receiver,
            receiver_type,
            argument_types=parameter_types,
            source_indices=member.metadata.get("bound_argument_source_indices"),
            default_type_substitutions=member.metadata.get("default_type_substitutions"),
        )
        arguments = [receiver, *arguments]
        slot_key = str(member.value)
        if method_suffix:
            root = member.metadata.get("virtual_slot_root", owner)
            slot_key = f"{root}::{member.value}.{method_suffix}"
        receiver_symbol = self._class_symbol_by_name(receiver_class_name)
        owner_symbol = self._class_mro_symbol(receiver_symbol, owner) if receiver_symbol is not None and owner else None
        static_method = owner_symbol.methods.get(str(member.value)) if owner_symbol is not None else None
        signature = member.metadata.get("specialized_signature") or getattr(static_method, "type", None)
        effect_slot = isinstance(signature, FunctionType) and bool(signature.effects - {"Blocking"})
        if effect_slot:
            slot_key += "$effect"
        if method_suffix and node.value != "super" and slot_key not in self._vtable_slots.get(layout_name, {}):
            result = self._builder.call(function, arguments, name="generic_method_call")
            self._release_call_temporaries(temporaries)
            if retain_receiver:
                self._release_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
            return self._mark_owned_typeops_result(node, result)
        if node.value != "super":
            pointer = ir.IntType(8).as_pointer()
            vtable = self._builder.load(
                self._builder.gep(
                    receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True
                ),
                name="vtable",
            )
            lookup = self.module.globals.get("sigil_vtable_lookup") or ir.Function(
                self.module,
                ir.FunctionType(pointer, (pointer.as_pointer(), pointer, ir.IntType(64))),
                name="sigil_vtable_lookup",
            )
            method_pointer = self._builder.call(
                lookup,
                (
                    self._builder.bitcast(vtable, pointer.as_pointer()),
                    self._vtable_method_key(slot_key),
                    ir.Constant(ir.IntType(64), self._vtable_slots[layout_name][slot_key]),
                ),
            )
            method_address = self._builder.ptrtoint(method_pointer, ir.IntType(64), name="method_address")
            vtable_type = function.function_type
            callee = self._builder.inttoptr(method_address, vtable_type.as_pointer(), name="virtual_method")
            result = self._builder.call(callee, arguments, name="virtual_call")
        else:
            result = self._builder.call(function, arguments, name="method_call")
        self._release_call_temporaries(temporaries)
        if retain_receiver:
            self._release_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
        return self._mark_owned_typeops_result(node, result)

    def _trap_on_runtime_failure(self, result, name: str) -> None:
        success = self._builder.icmp_unsigned("!=", result, ir.Constant(result.type, 0), name=f"{name}_ok")
        trap_block = self._builder.function.append_basic_block(f"{name}_trap")
        continue_block = self._builder.function.append_basic_block(f"{name}_continue")
        self._builder.cbranch(success, continue_block, trap_block)
        self._builder.position_at_end(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _retype_junction_value(self, node: ASTNode, value: ir.Value, expected_type: object):
        source_type = self._node_semantic_type(node)
        if not isinstance(source_type, JunctionType) or not isinstance(expected_type, JunctionType):
            return value, False
        if source_type == expected_type:
            return value, False
        converted = self._emit_junction_retype(value, source_type, expected_type)
        if converted is None:
            return value, False
        if not self._junction_expression_is_borrowed(node):
            self._release_expression_temporary(value, source_type)
        return converted, True

    def _is_raw_typeops_literal(self, node: ASTNode) -> bool:
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            expanded = node.metadata.get("expanded_expression")
            return isinstance(expanded, ASTNode) and self._is_raw_typeops_literal(expanded)
        return node.type in {ASTType.TUPLE_LITERAL, ASTType.RECORD_LITERAL} or (
            node.type == ASTType.CALL_EXPRESSION
            and node.value in {"Ok", "Err"}
            and self._is_builtin_call(node.value, node)
        )

    def _own_typeops_argument(self, node: ASTNode, value: ir.Value, semantic_type: object) -> ir.Value:
        if not self._is_raw_typeops_literal(node) or not self._type_ops_contains_complex(semantic_type):
            return value
        owned = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
        self._release_raw_typeops_argument(node, value, semantic_type)
        return owned

    def _release_raw_typeops_argument(self, node: ASTNode, value: ir.Value, semantic_type: object) -> None:
        if node.metadata.get("tuple_transferred"):
            if self._type_ops_contains_complex(semantic_type):  # type: ignore[attr-defined]
                self._release_typeops_value(value, semantic_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(value, semantic_type)  # type: ignore[attr-defined]
            return
        if node.metadata.get("owned_typeops_result"):
            return
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            self._release_raw_typeops_argument(node.metadata["expanded_expression"], value, semantic_type)
            return
        if isinstance(semantic_type, OptionType) and node.type in {ASTType.RECORD_LITERAL, ASTType.TUPLE_LITERAL}:
            payload = self._builder.extract_value(value, 1)
            self._release_raw_typeops_argument(node, payload, semantic_type.inner)
            return
        if node.type == ASTType.RECORD_LITERAL and (
            isinstance(semantic_type, RecordType)
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, RecordType)
        ):
            layout = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
            supplied = {str(field.value): field.children[0] for field in node.children}
            for name, index in self._record_fields[layout].items():  # type: ignore[attr-defined]
                field = supplied.get(name, self._record_defaults[layout].get(name))  # type: ignore[attr-defined]
                field_type = self._record_field_types[layout][name]  # type: ignore[attr-defined]
                field_value = self._builder.extract_value(value, index)
                if self._record_field_requires_copy(field_type):  # type: ignore[attr-defined]
                    if self._type_ops_contains_complex(field_type):  # type: ignore[attr-defined]
                        self._release_typeops_value(field_value, field_type)  # type: ignore[attr-defined]
                    else:
                        self._release_managed(field_value, field_type)  # type: ignore[attr-defined]
                elif field is not None:
                    self._release_raw_typeops_argument(field, field_value, field_type)
            return
        if node.type == ASTType.TUPLE_LITERAL and isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            for index, (child, child_type) in enumerate(zip(node.children, semantic_type.elements, strict=True)):
                self._release_raw_typeops_argument(child, self._builder.extract_value(value, index), child_type)
            return
        if (
            node.type == ASTType.CALL_EXPRESSION
            and isinstance(semantic_type, ResultType)
            and node.value in {"Ok", "Err"}
        ):
            is_ok = node.value == "Ok"
            child_type = semantic_type.success if is_ok else semantic_type.error
            self._release_raw_typeops_argument(
                node.children[0], self._builder.extract_value(value, 1 if is_ok else 2), child_type
            )
            return
        self._release_managed(value, semantic_type)

    def _acquire_member_argument(self, node: ASTNode, value: ir.Value, expected_type: object) -> ir.Value:
        if (
            node.type != ASTType.CLASS_MEMBER_ACCESS
            or node.metadata.get("owned_typeops_result")
            or self._junction_member_expression_owned(node)  # type: ignore[attr-defined]
        ):
            return value
        semantic_type = self._substitute_type(  # type: ignore[attr-defined]
            expected_type or self._node_semantic_type(node),  # type: ignore[attr-defined]
            self._type_substitutions,  # type: ignore[attr-defined]
        )
        if (
            self._type_ops_contains_complex(semantic_type)  # type: ignore[attr-defined]
            or self._managed_runtime(semantic_type, "release") is not None  # type: ignore[attr-defined]
            or self._managed_value_needs_traversal(semantic_type)  # type: ignore[attr-defined]
        ):
            value = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
            self._track_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
            node.metadata["owned_typeops_result"] = True
        return value

    def _emit_call_arguments(
        self,
        nodes: list[ASTNode],
        bound_arguments: list[ASTNode] | None = None,
        bound_names: tuple[str, ...] | None = None,
        bound_defaults: list[bool] | None = None,
        default_receiver: ir.Value | None = None,
        default_receiver_type: object | None = None,
        argument_types: tuple[SemanticType, ...] | None = None,
        source_indices: list[int] | None = None,
        default_type_substitutions: dict | None = None,
    ) -> tuple[list[ir.Value], list[tuple[ir.Value, SemanticType]]]:
        """Emit call arguments in their bound parameter order."""
        if argument_types is not None and self._type_substitutions:
            argument_types = tuple(self._substitute_type(kind, self._type_substitutions) for kind in argument_types)
        arguments = []
        temporaries = []
        source_nodes = nodes
        if bound_arguments is not None and source_indices is None:
            source_nodes = bound_arguments
        has_spread = any(node.type == ASTType.SPREAD_EXPRESSION for node in source_nodes)
        previous_defaults = self._default_values
        previous_default_types = self._default_types
        self._default_values = dict(previous_defaults)
        self._default_types = dict(previous_default_types)
        if default_receiver is not None:
            self._default_values["self"] = default_receiver
            self._default_types["self"] = default_receiver_type
        evaluated: list[ir.Value | None] = [None] * len(bound_arguments or source_nodes)
        source_offset = 0

        def emit_caller_expression(expression, expected=None):
            defaults, default_types = self._default_values, self._default_types
            self._default_values, self._default_types = previous_defaults, previous_default_types
            try:
                return self._emit_expression(expression, expected)
            finally:
                self._default_values, self._default_types = defaults, default_types

        def emit_default_expression(expression, index, expected=None):
            defaults, default_types = self._default_values, self._default_types
            unavailable = set(bound_names[index:]) if bound_names is not None else set()
            self._default_values = {name: value for name, value in defaults.items() if name not in unavailable}
            self._default_types = {name: kind for name, kind in default_types.items() if name not in unavailable}
            try:
                return self._emit_expression(expression, expected)
            finally:
                self._default_values, self._default_types = defaults, default_types

        for node in source_nodes:
            if node.type == ASTType.SPREAD_EXPRESSION:
                tuple_node = node.children[0]
                tuple_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
                tuple_value = emit_caller_expression(tuple_node)
                for offset, element_type in enumerate(tuple_type.elements):
                    parameter_index = source_indices[source_offset] if source_indices is not None else source_offset
                    source_offset += 1
                    element = self._builder.extract_value(tuple_value, offset)
                    element = self._acquire_value(element, element_type)  # type: ignore[attr-defined]
                    evaluated[parameter_index] = element
                    temporary = (element, element_type)
                    temporaries.append(temporary)
                    self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                    expected_type = (
                        self._substitute_type(argument_types[parameter_index], self._type_substitutions)  # type: ignore[attr-defined]
                        if argument_types is not None
                        else None
                    )
                    if expected_type == BOOL and isinstance(element_type, JunctionType):
                        reference = ASTNode(type=ASTType.IDENTIFIER, value="$spread_bool", token=node.token)
                        self._analysis["node_types"][id(reference)] = element_type  # type: ignore[attr-defined]
                        self._default_values[str(reference.value)] = element
                        try:
                            element = self._emit_expression(reference, BOOL)  # type: ignore[attr-defined]
                        finally:
                            self._default_values.pop(str(reference.value), None)
                            self._analysis["node_types"].pop(id(reference), None)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif (
                        isinstance(expected_type, TupleType)
                        and expected_type.variadic
                        and isinstance(element_type, TupleType)
                        and not element_type.variadic
                    ):
                        element = self._fixed_to_variadic_tuple(element, element_type, expected_type)
                        temporary = (element, expected_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif (
                        isinstance(expected_type, JunctionType)
                        and isinstance(element_type, JunctionType)
                        and expected_type != element_type
                    ):
                        converted = self._emit_junction_retype(element, element_type, expected_type)
                        if converted is None:
                            raise self._error("Cannot convert spread junction to parameter type")
                        element = converted
                        temporary = (element, expected_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif (
                        isinstance(expected_type, (OptionType, UnionType))
                        or isinstance(element_type, UnionType)
                        or isinstance(expected_type, CollectionType)
                        and isinstance(element_type, CollectionType)
                        or isinstance(expected_type, MapType)
                        and isinstance(element_type, MapType)
                        or isinstance(expected_type, ArrayType)
                        and isinstance(element_type, ArrayType)
                        or self._protocol_value_type(expected_type)  # type: ignore[attr-defined]
                        and (
                            isinstance(element_type, RecordType)
                            or isinstance(element_type, GenericType)
                            and isinstance(element_type.base, RecordType)
                        )
                    ) and element_type != expected_type:
                        element = self._prepare_destructuring_assignment_value(element, element_type, expected_type)  # type: ignore[attr-defined]
                        temporary = (element, expected_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif expected_type is not None and not isinstance(expected_type, TypeParameterType):
                        element = self._coerce_junction_argument(  # type: ignore[attr-defined]
                            self._builder, element, element_type, expected_type
                        )
                        evaluated[parameter_index] = element
                    if bound_names is not None:
                        self._default_values[bound_names[parameter_index]] = element
                        self._default_types[bound_names[parameter_index]] = expected_type or element_type
                if tuple_node.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(tuple_value, tuple_type)  # type: ignore[attr-defined]
                elif self._is_raw_typeops_literal(tuple_node):
                    self._release_raw_typeops_argument(tuple_node, tuple_value, tuple_type)
                elif self._member_access_returns_call(tuple_node) or tuple_node.type not in {  # type: ignore[attr-defined]
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(tuple_value, tuple_type)  # type: ignore[attr-defined]
                    getattr(self, "_pending_tuple_owners", {}).pop(id(tuple_node), None)
                continue
            if node.type == ASTType.NAMED_ARGUMENT:
                parameter_index = source_indices[source_offset] if source_indices is not None else source_offset
                node = node.children[0]
            else:
                parameter_index = source_indices[source_offset] if source_indices is not None else source_offset
            source_offset += 1
            expected_type = argument_types[parameter_index] if argument_types is not None else None
            source_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)  # type: ignore[attr-defined]
            source_payload = source_type.inner if isinstance(source_type, OptionType) else source_type
            deferred_option_tuple = (
                isinstance(source_payload, TupleType)
                and not source_payload.variadic
                and isinstance(expected_type, OptionType)
                and isinstance(expected_type.inner, TupleType)
                and expected_type.inner.variadic
            )
            emission_type = source_type if deferred_option_tuple else expected_type
            is_default = (
                source_nodes is bound_arguments and bound_defaults is not None and bound_defaults[parameter_index]
            )
            argument = (
                emit_default_expression(node, parameter_index, emission_type)
                if is_default
                else emit_caller_expression(node, emission_type)
            )
            argument = self._acquire_member_argument(node, argument, emission_type)
            argument, retyped = self._retype_junction_value(node, argument, expected_type)
            argument = self._own_typeops_argument(node, argument, emission_type or source_type)
            if deferred_option_tuple:
                original_argument = argument
                argument = self._prepare_destructuring_assignment_value(original_argument, source_type, expected_type)  # type: ignore[attr-defined]
                if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                    if self._is_raw_typeops_literal(node):
                        self._release_raw_typeops_argument(node, original_argument, source_type)
                    else:
                        self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                temporaries.append((argument, expected_type))
                self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
            elif (
                isinstance(source_type, TupleType)
                and not source_type.variadic
                and isinstance(expected_type, TupleType)
                and expected_type.variadic
                and argument.type != self._llvm_type(expected_type)  # type: ignore[attr-defined]
            ):
                original_argument = argument
                argument = self._fixed_to_variadic_tuple(original_argument, source_type, expected_type)  # type: ignore[attr-defined]
                if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                    if self._is_raw_typeops_literal(node):
                        self._release_raw_typeops_argument(node, original_argument, source_type)
                    else:
                        self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                temporaries.append((argument, expected_type))
                self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
            if expected_type is not None and not isinstance(expected_type, TypeParameterType):
                expected_llvm_type = self._llvm_type(expected_type)
                if isinstance(argument.type, ir.PointerType) and isinstance(expected_llvm_type, ir.PointerType):
                    if argument.type != expected_llvm_type:
                        original = argument
                        argument = self._builder.bitcast(argument, expected_llvm_type, name="argument_cast")
                        for index, (tracked, tracked_type) in enumerate(getattr(self, "_expression_temporaries", [])):
                            if tracked is original:
                                self._expression_temporaries[index] = (argument, tracked_type)
                                break
            if parameter_index >= len(evaluated):
                evaluated.extend([None] * (parameter_index + 1 - len(evaluated)))
            evaluated[parameter_index] = argument
            if (
                retyped
                or node.metadata.get("owned_typeops_result")
                or not self._junction_expression_is_borrowed(node)  # type: ignore[attr-defined]
                or self._junction_member_expression_owned(node)
            ):
                semantic_type = (
                    argument_types[parameter_index]
                    if argument_types is not None and parameter_index < len(argument_types)
                    else self._analysis["node_types"].get(id(node))
                )
                if (
                    isinstance(semantic_type, ArrayType)
                    or (
                        isinstance(semantic_type, OptionType)
                        and (
                            self._managed_runtime(semantic_type.inner, "release") is not None
                            or self._managed_value_needs_traversal(semantic_type.inner)
                        )
                    )
                    or self._managed_value_needs_traversal(semantic_type)
                    or self._managed_runtime(semantic_type, "release") is not None
                    or self._is_raw_typeops_literal(node)
                    and self._type_ops_contains_complex(semantic_type)
                ):
                    temporary = (argument, semantic_type)
                    if not any(value is argument for value, _ in temporaries):
                        temporaries.append(temporary)
                    if not any(value is argument for value, _ in getattr(self, "_expression_temporaries", ())):
                        self._track_expression_temporary(*temporary)
            if has_spread and not any(value is argument for value, _ in temporaries):
                semantic_type = expected_type or self._node_semantic_type(node)  # type: ignore[attr-defined]
                argument = self._acquire_value(argument, semantic_type)  # type: ignore[attr-defined]
                evaluated[parameter_index] = argument
                temporary = (argument, semantic_type)
                temporaries.append(temporary)
                self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
            if bound_names is not None and parameter_index < len(bound_names):
                self._default_values[bound_names[parameter_index]] = argument
                self._default_types[bound_names[parameter_index]] = expected_type or self._node_semantic_type(node)  # type: ignore[attr-defined]
        self._default_values = {}
        self._default_types = {}
        if default_receiver is not None:
            self._default_values["self"] = default_receiver
            self._default_types["self"] = default_receiver_type
        if bound_arguments is not None:
            for index, node in enumerate(bound_arguments):
                if evaluated[index] is None:
                    expected_type = argument_types[index] if argument_types is not None else None
                    if default_type_substitutions:
                        substitutions = {
                            name: self._substitute_type(kind, self._type_substitutions)  # type: ignore[attr-defined]
                            for name, kind in default_type_substitutions.items()
                        }
                        node = self._cps_specialize_method_default(node, substitutions)  # type: ignore[attr-defined]
                    source_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)  # type: ignore[attr-defined]
                    source_payload = source_type.inner if isinstance(source_type, OptionType) else source_type
                    deferred_option_tuple = (
                        isinstance(source_payload, TupleType)
                        and not source_payload.variadic
                        and isinstance(expected_type, OptionType)
                        and isinstance(expected_type.inner, TupleType)
                        and expected_type.inner.variadic
                    )
                    deferred_tuple = (
                        isinstance(source_type, TupleType)
                        and not source_type.variadic
                        and isinstance(expected_type, TupleType)
                        and expected_type.variadic
                    )
                    emission_type = source_type if deferred_option_tuple or deferred_tuple else expected_type
                    argument = emit_default_expression(node, index, emission_type)
                    argument = self._acquire_member_argument(node, argument, emission_type)
                    argument, retyped = self._retype_junction_value(node, argument, expected_type)
                    argument = self._own_typeops_argument(node, argument, emission_type or source_type)
                    if deferred_option_tuple:
                        original_argument = argument
                        argument = self._prepare_destructuring_assignment_value(  # type: ignore[attr-defined]
                            original_argument, source_type, expected_type
                        )
                        if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                            if self._is_raw_typeops_literal(node):
                                self._release_raw_typeops_argument(node, original_argument, source_type)
                            else:
                                self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                        temporaries.append((argument, expected_type))
                        self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
                    elif deferred_tuple:
                        original_argument = argument
                        argument = self._fixed_to_variadic_tuple(original_argument, source_type, expected_type)  # type: ignore[attr-defined]
                        if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                            if self._is_raw_typeops_literal(node):
                                self._release_raw_typeops_argument(node, original_argument, source_type)
                            else:
                                self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                        temporaries.append((argument, expected_type))
                        self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
                    evaluated[index] = argument
                    if (
                        retyped
                        or node.metadata.get("owned_typeops_result")
                        or not self._junction_expression_is_borrowed(node)  # type: ignore[attr-defined]
                        or self._junction_member_expression_owned(node)
                    ):
                        semantic_type = (
                            argument_types[index]
                            if argument_types is not None
                            else self._analysis["node_types"].get(id(node))
                        )
                        if (
                            isinstance(semantic_type, ArrayType)
                            or (
                                isinstance(semantic_type, OptionType)
                                and (
                                    self._managed_runtime(semantic_type.inner, "release") is not None
                                    or self._managed_value_needs_traversal(semantic_type.inner)
                                )
                            )
                            or self._managed_value_needs_traversal(semantic_type)
                            or self._managed_runtime(semantic_type, "release") is not None
                            or self._is_raw_typeops_literal(node)
                            and self._type_ops_contains_complex(semantic_type)
                        ):
                            temporary = (argument, semantic_type)
                            if not any(value is argument for value, _ in temporaries):
                                temporaries.append(temporary)
                            if not any(value is argument for value, _ in getattr(self, "_expression_temporaries", ())):
                                self._track_expression_temporary(*temporary)
                if bound_names is not None and index < len(bound_names):
                    self._default_values[bound_names[index]] = evaluated[index]
                    self._default_types[bound_names[index]] = (
                        argument_types[index] if argument_types is not None else self._node_semantic_type(node)
                    )
                arguments.append(evaluated[index])
        else:
            arguments = [value for value in evaluated if value is not None]
        self._default_values = previous_defaults
        self._default_types = previous_default_types
        return arguments, temporaries

    def _release_call_temporaries(self, temporaries: list[tuple[ir.Value, SemanticType]]) -> None:
        self._release_expression_temporaries(temporaries)
