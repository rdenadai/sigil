"""Calls and reads through a member access."""

from __future__ import annotations

from typing import Any

from llvmlite import ir

from src.analyzer.core_methods import ARITHMETIC
from src.analyzer.iterables import as_list
from src.analyzer.expressions.builtin_members import has_builtin_methods
from src.analyzer.expressions.text import PROVIDED_METHODS
from src.analyzer.json_methods import json_function
from src.codegen.expressions.lifetimes import REPLACED_CALLEE, REPLACED_RECEIVER, keep_value
from src.codegen.expressions.lowering.intrinsics import emit_native_intrinsic
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol
from src.analyzer.types import (
    ClassType,
    EntryType,
    FunctionType,
    GenericType,
    RecordType,
    OptionType,
    TypeParameterType,
)
from src.parser.schema import ASTNode, ASTType


class MemberAccessCodegenMixin:
    """Lowers `value.member` and `value.method(...)` for each kind of receiver."""

    def _static_method_function(
        self, class_symbol: ClassSymbol, owner: ClassSymbol, call: ASTNode, owner_name: str | None = None
    ):
        """Find the function of a static call; a generic owner has one for each specialization."""
        receiver_type = self._substitute_type(call.metadata["receiver_type"], self._type_substitutions)  # type: ignore[attr-defined]
        bindings = (
            dict(zip(class_symbol.type_parameters, receiver_type.arguments, strict=True))
            if isinstance(receiver_type, GenericType)
            else {}
        )
        if owner is not class_symbol:
            class_name = class_symbol.codegen_name or class_symbol.name
            owner_name = (
                owner_name or call.metadata.get("resolved_method_owner") or owner.name
            )  # an import may rename the base
            bindings = self._mro_substitutions(class_name, bindings).get(owner_name, {})  # type: ignore[attr-defined]
        name = owner.codegen_name or owner.name
        if owner.type_parameters:
            arguments = tuple(bindings[parameter] for parameter in owner.type_parameters)
            name = self._specialized_class_name(name, arguments)  # type: ignore[attr-defined]
        name = f"{name}.{call.value}"
        method_arguments = tuple(
            self._substitute_type(argument, self._type_substitutions)  # type: ignore[attr-defined]
            for argument in call.metadata.get("resolved_type_arguments", ())
        )
        if method_arguments:
            name = f"{name}.{self._specialized_function_suffix(method_arguments)}"
        function = self.module.globals.get(name)
        signature = call.metadata.get("specialized_signature")
        if function is None and method_arguments and isinstance(signature, FunctionType):
            # The class is imported, and only this specialization of the body around the call names its types.
            signature = self._substitute_type(signature, self._type_substitutions)  # type: ignore[attr-defined]
            kind = self._callable_function_type(signature)  # type: ignore[attr-defined]
            kind = ir.FunctionType(kind.return_type, kind.args[1:])  # Without the environment of a closure.
            function = ir.Function(self.module, kind, name=name)  # type: ignore[attr-defined]
        return function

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
        if "static_type" in node.metadata:
            return self._emit_static_requirement(node)  # type: ignore[attr-defined]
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
            function = self._static_method_function(class_symbol, owner_symbol, call)
            if not isinstance(function, ir.Function):
                raise self._error(f"Cannot lower unresolved static method '{call.value}'")
            arguments, temporaries = self._emit_call_arguments(
                call.children,
                call.metadata.get("bound_arguments"),
                call.metadata.get("bound_argument_names"),
                call.metadata.get("bound_argument_defaults"),
                argument_types=call.metadata.get("bound_argument_types"),
                source_indices=call.metadata.get("bound_argument_source_indices"),
                default_type_substitutions=call.metadata.get("default_type_substitutions"),
                call=call,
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
            type_arguments = tuple(
                self._substitute_type(argument, self._type_substitutions)  # type: ignore[attr-defined]
                for argument in member.metadata.get("resolved_type_arguments", ())
            )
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
                        default_type_substitutions=member.metadata.get("default_type_substitutions"),
                        call=member,
                    )
                    result = self._builder.call(constructor, arguments, name="module_constructor")
                    self._release_call_temporaries(temporaries)
                    return result
                if member.children:
                    raise self._error(f"Class '{member.value}' has no constructor accepting arguments")
                return self._emit_empty_class_instance(class_name, self._llvm_type(ClassType(class_name)))
            if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, FunctionType):
                global_value = self.module.globals.get(function_name)
                if not isinstance(global_value, ir.GlobalVariable):
                    global_value = ir.GlobalVariable(
                        self.module, self._callable_value_type(symbol.type), name=function_name
                    )
                closure = self._builder.load(global_value, name="module_callable")
                if REPLACED_CALLEE in member.metadata:
                    closure = keep_value(self, closure, symbol.type)
                function = self._builder.extract_value(closure, 0, name="module_callable_function")
                environment = self._builder.extract_value(closure, 1, name="module_callable_environment")
                arguments, temporaries = self._emit_call_arguments(
                    member.children,
                    member.metadata.get("bound_arguments"),
                    member.metadata.get("bound_argument_names"),
                    member.metadata.get("bound_argument_defaults"),
                    argument_types=member.metadata.get("bound_argument_types"),
                    source_indices=member.metadata.get("bound_argument_source_indices"),
                    default_type_substitutions=member.metadata.get("default_type_substitutions"),
                    call=member,
                )
                function_type = self._callable_function_type(symbol.type)
                callable_function = self._builder.bitcast(function, function_type.as_pointer())
                result = self._builder.call(callable_function, [environment, *arguments], name="module_callable_call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
            native_intrinsic = symbol.native_intrinsic if isinstance(symbol, FunctionSymbol) else None
            if native_intrinsic is None and not isinstance(function, ir.Function):
                if not isinstance(getattr(symbol, "type", None), FunctionType):
                    raise self._error(f"Cannot lower unresolved module function '{member.value}'")
                signature = member.metadata.get("specialized_signature", symbol.type)
                signature = self._substitute_type(signature, self._type_substitutions)  # type: ignore[attr-defined]
                function = ir.Function(self.module, self._callable_function_type(signature), name=function_name)
            arguments, temporaries = self._emit_call_arguments(
                member.children,
                member.metadata.get("bound_arguments"),
                member.metadata.get("bound_argument_names"),
                member.metadata.get("bound_argument_defaults"),
                argument_types=member.metadata.get("bound_argument_types"),
                source_indices=member.metadata.get("bound_argument_source_indices"),
                default_type_substitutions=member.metadata.get("default_type_substitutions"),
                call=member,
            )
            if native_intrinsic is not None and native_intrinsic.startswith("sigil_worker_"):
                result = self._emit_worker_native(symbol, arguments, temporaries, type_arguments)  # type: ignore[attr-defined]
                return self._mark_owned_typeops_result(node, result)  # type: ignore[attr-defined]
            if native_intrinsic is not None:
                result = emit_native_intrinsic(self, self._builder, symbol, arguments)
            elif isinstance(symbol, FunctionSymbol) and symbol.c_function is not None and symbol.c_function.variadic:
                result = self._emit_c_call(symbol, arguments, member.metadata["bound_argument_types"])  # type: ignore[attr-defined]
            else:
                assert isinstance(function, ir.Function)
                self._mark_matrix_call(function_name)  # type: ignore[attr-defined]
                result = self._builder.call(function, [self._null_environment(), *arguments], name="module_call")
                result = self._decided_result(member, result)  # type: ignore[attr-defined]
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
        class_symbol = node.metadata.get("static_class_symbol") or self._analysis["symbols"].get(receiver_name)
        if isinstance(class_symbol, ClassSymbol) and member.type == ASTType.CALL_EXPRESSION:
            method = class_symbol.methods.get(str(member.value))
            owner_symbol = class_symbol if method is not None else None
            for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
                base = self._class_mro_symbol(class_symbol, base_name)  # type: ignore[attr-defined]
                if method is None and isinstance(base, ClassSymbol) and str(member.value) in base.methods:
                    method = base.methods[str(member.value)]
                    owner_symbol = base
            if method is not None and method.is_static:
                function = self._static_method_function(class_symbol, owner_symbol, member)
                if not isinstance(function, ir.Function):
                    raise self._error(f"Cannot lower unresolved static method '{member.value}'")
                arguments, temporaries = self._emit_call_arguments(
                    member.children,
                    member.metadata.get("bound_arguments"),
                    member.metadata.get("bound_argument_names"),
                    member.metadata.get("bound_argument_defaults"),
                    argument_types=member.metadata.get("bound_argument_types"),
                    source_indices=member.metadata.get("bound_argument_source_indices"),
                    default_type_substitutions=member.metadata.get("default_type_substitutions"),
                    call=member,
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
            if receiver_name in self._default_values:  # type: ignore[attr-defined]
                receiver = self._default_values[receiver_name]  # type: ignore[attr-defined]
                receiver_type = self._default_types.get(receiver_name)  # type: ignore[attr-defined]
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
        if REPLACED_RECEIVER in node.metadata:
            receiver = keep_value(self, receiver, receiver_type)
        if member.value in {"contains", "get"}:
            receiver_type = as_list(receiver_type)  # type: ignore[arg-type]
        if (
            has_builtin_methods(receiver_type)
            and member.type == ASTType.CALL_EXPRESSION
            and any(child.type == ASTType.SPREAD_EXPRESSION for child in member.children)
        ):
            self._retain_managed(receiver, receiver_type)
            self._track_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
            with self._spread_arguments(member) as arguments:  # type: ignore[attr-defined]
                call = ASTNode(type=member.type, value=member.value, children=arguments, token=member.token)
                call.metadata = {**member.metadata, "bound_arguments": arguments}
                access = ASTNode(type=node.type, value=node.value, children=[call], token=node.token)
                access.metadata = dict(node.metadata)
                result = self._emit_member_access(
                    access, receiver, receiver_type, receiver_slot_override, borrowed_result=borrowed_result
                )
                if access.metadata.get("owned_typeops_result"):
                    node.metadata["owned_typeops_result"] = True
            self._release_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
            return result
        if "json_receiver" in member.metadata and json_function(receiver_type, "to_json") is not None:  # type: ignore[arg-type]
            return self._emit_to_json(node, receiver, receiver_type)  # type: ignore[attr-defined]
        if member.type == ASTType.CALL_EXPRESSION and member.value in PROVIDED_METHODS:
            provided = self._emit_provided_method(member, receiver, receiver_type)  # type: ignore[attr-defined]
            if provided is not None:
                if member.value == "clone" or member.value in ARITHMETIC:
                    self._mark_owned_typeops_result(node, provided)  # type: ignore[attr-defined]
                return provided
        if receiver_type is not None and self._protocol_value_type(receiver_type):
            protocol_name = self._protocol_global_name(receiver_type)
            protocol = self._protocols.get(protocol_name)  # type: ignore[attr-defined]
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
                function_type = ir.FunctionType(
                    self._result_payload_llvm_type(field_type),  # type: ignore[attr-defined]
                    (ir.IntType(8).as_pointer(),),
                )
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
                call=member,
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
            field_value = self._builder.extract_value(receiver, field_index, name=f"entry_{field_name}")
            if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                result = self._emit_member_access(
                    member, field_value, receiver_type.elements[field_index], borrowed_result=borrowed_result
                )
                if member.metadata.get("owned_typeops_result"):
                    node.metadata["owned_typeops_result"] = True
                return result
            return field_value
        if has_builtin_methods(receiver_type) and member.type == ASTType.CALL_EXPRESSION:
            return self._emit_builtin_member(node, member, receiver, receiver_type)  # type: ignore[attr-defined]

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
            if str(member.value) not in self._class_fields.get(layout_name, {}):  # type: ignore[attr-defined]
                raise self._error(f"Unknown lowered field '{member.value}'")
            field_pointer = self._object_field_pointer(receiver, layout_name, str(member.value))  # type: ignore[attr-defined]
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
        # `self` has the type of its layout, whose name also holds the type arguments.
        receiver_class_name = (
            receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name.split(".", 1)[0]
        )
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
                        if (candidate_symbol := self._class_mro_symbol(current_symbol, candidate)) is not None  # type: ignore[attr-defined]
                        and str(member.value) in candidate_symbol.methods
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
            self._cooperative_method_name(  # type: ignore[attr-defined]
                receiver_type.name, owner, str(member.value), method_suffix or ""
            )
            if node.value == "super" and owner and current_symbol is not None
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
                    else self._class_type_substitutions.get(receiver_type.name, {})  # type: ignore[attr-defined]
                )
                owner_substitutions = self._mro_substitutions(  # type: ignore[attr-defined]
                    dispatch_class_symbol.unique_name, class_substitutions
                ).get(owner, {})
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
                declared = member.metadata.get("specialized_signature")
                returned = (
                    self._effect_outcome_type(return_type)  # type: ignore[attr-defined]
                    if isinstance(declared, FunctionType) and declared.effects - {"Blocking"}
                    else self._llvm_type(return_type)
                )
                # The body is in the module of the owner. A name of the receiver would look like its own method.
                name = owner_codegen_name if owner else layout_name
                self_type = self._llvm_type(ClassType(name))  # type: ignore[attr-defined]
                parameters = [self._result_payload_llvm_type(parameter) for parameter in parameter_types]
                function = ir.Function(
                    self.module,
                    ir.FunctionType(returned, [self_type, *parameters]),
                    name=f"{name}.{member.value}.{method_suffix}",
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
            call=member,
        )
        # A bound names the type of the argument `Self`, and an inherited method takes the base class.
        arguments = [
            self._builder.bitcast(argument, expected)
            if argument.type != expected and isinstance(expected, ir.PointerType) and argument.type.is_pointer
            else argument
            for argument, expected in zip(arguments, function.function_type.args[1:], strict=True)
        ]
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
            method_pointer = self._emit_vtable_method(
                vtable, lookup, slot_key, self._vtable_slots[layout_name][slot_key]
            )
            method_address = self._builder.ptrtoint(method_pointer, ir.IntType(64), name="method_address")
            vtable_type = function.function_type
            callee = self._builder.inttoptr(method_address, vtable_type.as_pointer(), name="virtual_method")
            if not effect_slot and not method_suffix:
                callee = self._method_in_place(layout_name, member, callee, receiver)  # type: ignore[attr-defined]
            result = self._builder.call(callee, arguments, name="virtual_call")
        else:
            if static_method is not None and static_method.is_abstract and function.is_declaration:
                # Several bases need a copy of each method that calls `super`, also of one that no call reaches.
                function.linkage = "linkonce_odr"
                ir.IRBuilder(function.append_basic_block("entry")).unreachable()
            result = self._builder.call(function, arguments, name="method_call")
        self._release_call_temporaries(temporaries)
        if retain_receiver:
            self._release_expression_temporary(receiver, receiver_type)  # type: ignore[attr-defined]
        return self._mark_owned_typeops_result(node, result)

    def _emit_vtable_method(self: Any, vtable: ir.Value, lookup: ir.Function, slot_key: str, slot: int) -> ir.Value:
        """Indexed tables have stable slots. Named tables need lookup by key."""
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(64)
        entries = self._builder.bitcast(vtable, pointer.as_pointer(), name="vtable_entries")
        marker = self._vtable_marker()
        marker_slot = self._builder.gep(entries, [ir.Constant(integer, 1)], inbounds=True)
        marker_value = self._builder.load(marker_slot, name="vtable_marker_value")
        marker_address = self._builder.bitcast(marker, pointer, name="vtable_marker_address")
        named = self._builder.icmp_unsigned("==", marker_value, marker_address, name="vtable_named")
        named_block = self._builder.function.append_basic_block("vtable_named")
        indexed_block = self._builder.function.append_basic_block("vtable_indexed")
        join_block = self._builder.function.append_basic_block("vtable_join")
        self._builder.cbranch(named, named_block, indexed_block)
        self._builder.position_at_end(indexed_block)
        method_slot = self._builder.gep(entries, [ir.Constant(integer, slot)], inbounds=True)
        direct = self._builder.load(method_slot, name="vtable_method")
        self._builder.branch(join_block)
        self._builder.position_at_end(named_block)
        resolved = self._builder.call(
            lookup,
            (entries, self._vtable_method_key(slot_key), ir.Constant(integer, slot)),
            name="vtable_named_method",
        )
        self._builder.branch(join_block)
        self._builder.position_at_end(join_block)
        method = self._builder.phi(pointer, name="vtable_method_pointer")
        method.add_incoming(direct, indexed_block)
        method.add_incoming(resolved, named_block)
        return method


__all__ = ["MemberAccessCodegenMixin"]
