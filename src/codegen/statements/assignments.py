"""Declaration and assignment statement lowering mixins."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    ArrayType,
    BYTE,
    ClassType,
    CollectionType,
    COMPLEX,
    FunctionType,
    GenericType,
    HandleType,
    INT64,
    IteratorType,
    JunctionType,
    MapType,
    NONE,
    OptionType,
    RecordType,
    ResultType,
    STRING,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTType
from src.specialization.types import type_arguments_key


class AssignmentsCodegenMixin:
    def _declaration_value_is_borrowed(self, value, declared_type):
        if not self._operand_is_borrowed(value):
            return False
        source_type = self._node_semantic_type(value)
        if source_type is not None and self._type_substitutions:
            source_type = self._substitute_type(source_type, self._type_substitutions)
        return not (
            self._protocol_value_type(declared_type)
            and (
                isinstance(source_type, RecordType)
                or isinstance(source_type, GenericType)
                and isinstance(source_type.base, RecordType)
            )
        )

    def _read_assignable(self, target):
        if target.type == ASTType.IDENTIFIER:
            slot = self._locals.get(str(target.value))
            if slot is None:
                capture = self._active_captures.get(str(target.value))
                if capture is None:
                    codegen_name = target.metadata.get("codegen_name")
                    global_value = self.module.globals.get(codegen_name) if codegen_name else None
                    if global_value is None and codegen_name and target.metadata.get("resolved_symbol") is not None:
                        symbol = target.metadata["resolved_symbol"]
                        global_value = ir.GlobalVariable(self.module, self._llvm_type(symbol.type), name=codegen_name)
                    if not isinstance(global_value, ir.GlobalVariable):
                        raise self._error(f"Cannot lower unresolved identifier '{target.value}'")
                    return self._builder.load(global_value, name="postfix_old")
                environment, _, index = capture
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                return self._builder.load(field_pointer, name="postfix_old")
            return self._builder.load(slot, name="postfix_old")
        if target.type == ASTType.CLASS_MEMBER_ACCESS:
            return self._emit_member_access(target)
        raise self._error("Only identifiers and fields are assignable")

    def _write_assignable(self, target, value, semantic_type) -> None:
        if target.type == ASTType.IDENTIFIER or target.metadata.get("module_member"):
            slot = self._locals.get(str(target.value))
            if slot is None:
                capture = self._active_captures.get(str(target.value))
                if capture is None:
                    codegen_name = target.metadata.get("codegen_name")
                    global_value = self.module.globals.get(codegen_name) if codegen_name else None
                    if global_value is None and codegen_name and target.metadata.get("resolved_symbol") is not None:
                        symbol = target.metadata["resolved_symbol"]
                        global_value = ir.GlobalVariable(self.module, self._llvm_type(symbol.type), name=codegen_name)
                    if not isinstance(global_value, ir.GlobalVariable):
                        raise self._error(f"Cannot lower unresolved identifier '{target.value}'")
                    if self._type_ops_contains_complex(semantic_type):
                        value = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
                        self._release_typeops_value(self._builder.load(global_value), semantic_type)
                    self._builder.store(value, global_value)
                    return
                environment, _, index = capture
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                if self._type_ops_contains_complex(semantic_type):
                    value = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
                    self._release_typeops_value(self._builder.load(field_pointer), semantic_type)
                self._builder.store(value, field_pointer)
                return
            if self._type_ops_contains_complex(semantic_type):
                value = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
                self._release_typeops_value(self._builder.load(slot), semantic_type)
            self._builder.store(value, slot)
            return
        if target.type != ASTType.CLASS_MEMBER_ACCESS:
            raise self._error("Only identifiers and fields are assignable")
        if target.children and target.children[0].children:
            raise self._error("Nested member assignment is not supported")
        receiver_name = str(target.value)
        receiver_slot = self._locals.get(receiver_name)
        receiver_type = self._local_semantic_types.get(receiver_name)
        if receiver_slot is None:
            capture = self._active_captures.get(receiver_name)
            if capture is not None:
                environment, receiver_type, index = capture
                receiver_slot = self._builder.gep(
                    environment,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)],
                    inbounds=True,
                )
        member_name = str(target.children[0].value)
        if receiver_slot is None:
            raise self._error("Cannot lower unresolved class field assignment")
        receiver = self._builder.load(receiver_slot, name=receiver_name)
        if self._protocol_value_type(receiver_type):
            protocol_name = self._protocol_global_name(receiver_type)
            witness = self._builder.extract_value(receiver, 1, name="protocol_witness")
            data = self._builder.extract_value(receiver, 0, name="protocol_data")
            write_slot = self._protocol_slots[protocol_name][f"{member_name}.write"]
            pointer = self._builder.gep(
                witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), write_slot)]
            )
            write_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), self._llvm_type(semantic_type)))
            callee = self._builder.bitcast(self._builder.load(pointer), write_type.as_pointer())
            self._builder.call(callee, (data, value), name="protocol_field_write")
            return
        layout_name = (
            self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
            if isinstance(receiver_type, GenericType)
            else receiver_type.name
        )
        if member_name not in self._class_fields.get(layout_name, {}):  # type: ignore[attr-defined]
            raise self._error(f"Unknown lowered field '{member_name}'")
        frozen_check = self.module.globals.get("sigil_class_is_frozen") or ir.Function(
            self.module,
            ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(),)),
            name="sigil_class_is_frozen",
        )
        self._trap_on_runtime_failure(
            self._builder.xor(
                self._builder.call(frozen_check, (self._builder.bitcast(receiver, ir.IntType(8).as_pointer()),)),
                ir.Constant(ir.IntType(8), 1),
            ),
            "class_field_write",
        )
        field_pointer = self._object_field_pointer(receiver, layout_name, member_name)  # type: ignore[attr-defined]
        if self._type_ops_contains_complex(semantic_type):
            value = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
            self._release_typeops_value(self._builder.load(field_pointer), semantic_type)
        self._builder.store(value, field_pointer)

    def _emit_none_declaration(self, node):
        """Run a None initializer for its effects; the binding holds the i8 placeholder a None literal lowers to."""
        name = node.value.name
        self._emit_expression(node.children[0], NONE)
        if self._module_initializing:
            slot = self.module.globals[self._analysis["symbols"][name].codegen_name]
        else:
            slot = self._entry_alloca(ir.IntType(8), name)
            self._locals[name] = slot
            self._local_semantic_types[name] = NONE
        self._builder.store(ir.Constant(ir.IntType(8), 0), slot)

    def _emit_declaration(self, node):
        """Emit LLVM for a local declaration."""
        declaration = node.value
        declared_type = self._substitute_type(self._analysis["node_types"][id(node)], self._type_substitutions)
        length = len(node.children[0].children) if node.children[0].type == ASTType.ARRAY_LITERAL else None
        # A name check: this runs for every declaration, and type equality costs a call.
        if declared_type.name == NONE.name:
            self._emit_none_declaration(node)
            return
        if self._module_initializing:
            symbol = self._analysis["symbols"].get(declaration.name)
            codegen_name = getattr(symbol, "codegen_name", None)
            global_value = self.module.globals.get(codegen_name) if codegen_name else None
            if not isinstance(global_value, ir.GlobalVariable):
                raise self._error(f"Missing module global for '{declaration.name}'")
            value = self._emit_expression(node.children[0], declared_type)
            source_type = self._substitute_type(self._node_semantic_type(node.children[0]), self._type_substitutions)
            retyped = False
            if (
                isinstance(source_type, JunctionType)
                and isinstance(declared_type, JunctionType)
                and source_type != declared_type
            ):
                converted = self._emit_junction_retype(value, source_type, declared_type)
                if converted is not None:
                    if not self._junction_expression_is_borrowed(node.children[0]):
                        self._release_expression_temporary(value, source_type)
                    value = converted
                    retyped = True
            if self._type_ops_contains_complex(declared_type):
                copied = self._acquire_value(value, declared_type)
                if self._is_raw_typeops_literal(node.children[0]):
                    self._release_raw_typeops_argument(node.children[0], value, declared_type)
                value = copied
            if (
                self._junction_expression_is_borrowed(node.children[0])
                and self._declaration_value_is_borrowed(node.children[0], declared_type)
                and not retyped
                and not self._type_ops_contains_complex(declared_type)
            ):
                self._retain_managed(value, declared_type)
            if (
                node.children[0].metadata.get("owned_typeops_result")
                and not retyped
                and not self._type_ops_contains_complex(declared_type)
            ):
                self._forget_expression_temporary(value)
            self._builder.store(value, global_value)
            return
        managed_slot = (
            isinstance(
                declared_type,
                (
                    CollectionType,
                    MapType,
                    ClassType,
                    ArrayType,
                    RecordType,
                    GenericType,
                    TupleType,
                    IteratorType,
                    HandleType,
                    FunctionType,
                ),
            )
            or isinstance(declared_type, (OptionType, ResultType, UnionType))
            and self._managed_value_needs_traversal(declared_type)
            or declared_type == STRING
            or self._protocol_value_type(declared_type)
            or self._type_ops_contains_complex(declared_type)
        )
        if managed_slot:
            llvm_type = self._llvm_type(declared_type, length=length)
            slot = self._entry_alloca(llvm_type, declaration.name)
            self._builder.store(ir.Constant(llvm_type, None), slot)
        value = self._emit_expression(node.children[0], declared_type)
        source_type = self._substitute_type(self._node_semantic_type(node.children[0]), self._type_substitutions)
        retyped = False
        if (
            isinstance(source_type, JunctionType)
            and isinstance(declared_type, JunctionType)
            and source_type != declared_type
        ):
            converted = self._emit_junction_retype(value, source_type, declared_type)
            if converted is not None:
                if not self._junction_expression_is_borrowed(node.children[0]):
                    self._release_expression_temporary(value, source_type)
                value = converted
                retyped = True
        junction_write_result_owned = (
            node.children[0].type == ASTType.ASSIGNMENT_EXPRESSION
            and node.children[0].metadata.get("junction_member_write_plan")
            and node.children[0].children[1].type
            not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}
        )
        if (
            node.children[0].type
            in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }
            and not self._junction_member_expression_owned(node.children[0])
            and not self._member_access_returns_call(node.children[0])  # type: ignore[attr-defined]
            and not node.children[0].metadata.get("owned_typeops_result")
            and not junction_write_result_owned
            and not node.children[0].metadata.get("junction_member_write_result_owned")
            and not retyped
            and not self._type_ops_contains_complex(declared_type)
            and self._declaration_value_is_borrowed(node.children[0], declared_type)
        ):
            self._retain_managed(value, declared_type)
        owned_result = node.children[0].metadata.get("owned_typeops_result", False)
        if owned_result and not self._type_ops_contains_complex(declared_type):
            self._forget_expression_temporary(value)
        if self._type_ops_contains_complex(declared_type):
            if owned_result:
                self._forget_expression_temporary(value)
            else:
                copied = self._acquire_value(value, declared_type)
                if self._is_raw_typeops_literal(node.children[0]):
                    self._release_raw_typeops_argument(node.children[0], value, declared_type)
                value = copied
        llvm_type = (
            value.type
            if node.children[0].type == ASTType.LAMBDA_EXPRESSION and isinstance(value.type, ir.LiteralStructType)
            else self._llvm_type(declared_type, length=length)
        )
        if not managed_slot:
            slot = self._entry_alloca(llvm_type, declaration.name, zero_initialize=False)
        self._builder.store(value, slot)
        self._locals[declaration.name] = slot
        self._local_semantic_types[declaration.name] = declared_type
        self._track_managed_local(slot, declared_type)

    def _emit_local_function_declaration(self, node) -> None:
        """Emit and bind a named local function closure."""
        declaration = node.value
        declared_type = self._substitute_type(self._analysis["node_types"][id(node)], self._type_substitutions)
        if declaration.type_parameters:
            specializations = {
                (tuple(call.metadata["resolved_type_arguments"]), call.metadata["specialized_signature"])
                for call in self._nodes(self._ast)
                if call.type in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}
                and call.value == declaration.name
                and call.metadata.get("function_declaration_id") == id(node)
                and "resolved_type_arguments" in call.metadata
                and "specialized_signature" in call.metadata
            }
            # Name local functions in emission order so the IR is the same on every run.
            local_names = self._generic_local_function_names  # type: ignore[attr-defined]
            module_name = self._module_name  # type: ignore[attr-defined]
            local_name = local_names.setdefault(
                id(node), qualified_codegen_name(module_name, f"{declaration.name}.local.{len(local_names)}")
            )
            for type_arguments, signature in sorted(specializations, key=lambda item: type_arguments_key(item[0])):
                function_name = self._specialized_function_name(local_name, type_arguments)
                slot = self._entry_alloca(self._llvm_type(signature), f"{declaration.name}.local")
                self._builder.store(ir.Constant(self._llvm_type(signature), None), slot)
                value = self._emit_local_function(node, signature=signature, function_name=function_name)
                self._builder.store(value, slot)
                resolved_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions) for argument in type_arguments
                )
                self._generic_local_names[(id(node), resolved_arguments)] = function_name  # type: ignore[attr-defined]
                self._locals[function_name] = slot  # type: ignore[attr-defined]
                self._local_semantic_types[function_name] = signature  # type: ignore[attr-defined]
                self._track_managed_local(slot, signature)
            return
        slot = self._entry_alloca(self._llvm_type(declared_type), declaration.name)
        self._builder.store(ir.Constant(self._llvm_type(declared_type), None), slot)
        value = self._emit_local_function(node)
        self._builder.store(value, slot)
        self._locals[declaration.name] = slot
        self._local_semantic_types[declaration.name] = declared_type
        self._track_managed_local(slot, declared_type)

    def _emit_assignment(self, node, *, discard=False):
        """Emit LLVM for an assignment expression."""
        node.metadata.pop("owned_typeops_result", None)
        target = node.children[0]
        if target.type == ASTType.CLASS_MEMBER_ACCESS and target.metadata.get("module_member"):
            return self._emit_module_global_assignment(node, target, discard=discard)
        if target.type == ASTType.CLASS_MEMBER_ACCESS:
            receiver_slot = self._locals.get(str(target.value))
            receiver_type = self._local_semantic_types.get(str(target.value))
            member = target.children[0]
            if receiver_slot is None:
                raise self._error("Cannot lower unresolved class field assignment")
            if self._protocol_value_type(receiver_type):
                protocol_name = self._protocol_global_name(receiver_type)
                field_name = str(member.value)
                protocol = self._protocols.get(protocol_name)
                if protocol is None:
                    raise self._error(f"Unknown protocol '{protocol_name}' in codegen")
                field = protocol.attributes.get(field_name)
                if field is None:
                    raise self._error(f"Unknown protocol field '{field_name}'")
                field_type = field.type
                if isinstance(receiver_type, GenericType):
                    bindings = dict(
                        zip(
                            protocol.type_parameters,
                            receiver_type.arguments,
                            strict=True,
                        )
                    )
                    bindings.update(dict(receiver_type.associated_bindings))
                    field_type = self._substitute_type(field_type, bindings)
                operator = node.token.value if node.token is not None else "="
                receiver = self._builder.load(receiver_slot, name=str(target.value))
                data = self._builder.extract_value(receiver, 0, name="protocol_data")
                witness = self._builder.extract_value(receiver, 1, name="protocol_witness")
                read_slot = self._protocol_slots[protocol_name][f"{field_name}.read"]
                read_pointer = self._builder.gep(
                    witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), read_slot)]
                )
                read_type = ir.FunctionType(self._llvm_type(field_type), (ir.IntType(8).as_pointer(),))
                read_callee = self._builder.bitcast(self._builder.load(read_pointer), read_type.as_pointer())
                current = self._builder.call(read_callee, (data,), name="protocol_field_read")
                if operator not in {"=", ":="}:
                    value = self._emit_compound_assignment_value(node, current, field_type)
                else:
                    value = self._emit_expression(node.children[1], field_type)
                retyped = False
                if operator in {"=", ":="}:
                    value, retyped = self._retype_junction_value(node.children[1], value, field_type)
                write_slot = self._protocol_slots[protocol_name][f"{field_name}.write"]
                write_pointer = self._builder.gep(
                    witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), write_slot)]
                )
                write_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), self._llvm_type(field_type)))
                write_callee = self._builder.bitcast(self._builder.load(write_pointer), write_type.as_pointer())
                self._builder.call(write_callee, (data, value), name="protocol_field_write")
                # A compound assignment computes its value in this frame, so there is no owner to release.
                if self._written_value_node(node) is node.children[1] and (
                    retyped or not self._junction_expression_is_borrowed(node.children[1])
                ):
                    if node.children[1].metadata.get("owned_typeops_result"):
                        if discard:
                            self._release_expression_temporary(value, field_type)  # type: ignore[attr-defined]
                        else:
                            node.metadata["owned_typeops_result"] = True
                    else:
                        self._release_managed(value, field_type)
                return value
            if not isinstance(receiver_type, (ClassType, GenericType)):
                raise self._error("Cannot lower unresolved class field assignment")
            layout_name = (
                self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
                if isinstance(receiver_type, GenericType)
                else receiver_type.name
            )
            if str(member.value) not in self._class_fields.get(layout_name, {}):
                raise self._error(f"Unknown lowered field '{member.value}'")
            receiver = self._builder.load(receiver_slot, name=str(target.value))
            field_pointer = self._object_field_pointer(receiver, layout_name, str(member.value))
            field_type = self._class_field_types[layout_name][str(member.value)]
            initializes = self._is_constructor and target.value == "self"
            operator = node.token.value if node.token is not None else "="
            if operator not in {"=", ":="}:
                current = self._builder.load(field_pointer, name="field_value")
                value = self._emit_compound_assignment_value(node, current, field_type)
            else:
                value = self._emit_expression(node.children[1], field_type)
            retyped = False
            if operator in {"=", ":="}:
                value, retyped = self._retype_junction_value(node.children[1], value, field_type)
            stored_value = value
            if self._type_ops_contains_complex(field_type):
                written = self._written_value_node(node)
                source_type = self._analysis["node_types"].get(id(written))
                source_value = value
                if source_type is not None and source_type != field_type:
                    value = self._coerce_junction_argument(self._builder, value, source_type, field_type)
                stored_value = self._acquire_value(value, field_type)
                result_value = stored_value if discard else self._acquire_value(value, field_type, track=True)
                if not discard:
                    node.metadata["owned_typeops_result"] = True
                if written.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(source_value, source_type or field_type)
                elif self._is_raw_typeops_literal(written):
                    self._release_raw_typeops_argument(written, source_value, field_type)
                if not initializes or str(member.value) in self._constructor_initialized_fields:
                    old_value = self._builder.load(field_pointer, name="field_to_release")
                    self._release_typeops_value(old_value, field_type)
                value = result_value
            else:
                if not retyped:
                    self._retain_managed(value, field_type)
                if not initializes or str(member.value) in self._constructor_initialized_fields:
                    self._release_managed(self._builder.load(field_pointer, name="field_to_release"), field_type)
            self._builder.store(stored_value, field_pointer)
            if initializes:
                self._constructor_initialized_fields.add(str(member.value))
            if (
                not self._type_ops_contains_complex(field_type)
                and not retyped
                and not self._operand_is_borrowed(node.children[1])
            ):
                if node.children[1].metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, field_type)
                else:
                    self._release_managed(value, field_type)
            return value
        if target.type != ASTType.IDENTIFIER:
            raise self._error("Only local identifier assignment is supported in main")
        slot = self._locals.get(str(target.value))
        target_type = self._analysis["node_types"].get(id(target))
        if slot is None and target.metadata.get("codegen_name"):
            slot = self.module.globals.get(target.metadata["codegen_name"])
            if not isinstance(slot, ir.GlobalVariable):
                slot = ir.GlobalVariable(
                    self.module, self._result_payload_llvm_type(target_type), name=target.metadata["codegen_name"]
                )
        if slot is None:
            raise self._error(f"Cannot assign unresolved identifier '{target.value}'")
        target_name = str(target.value)
        target_type = self._local_semantic_types.get(target_name, target_type)
        operator = node.token.value if node.token is not None else "="
        if operator not in {"=", ":="}:
            current = self._builder.load(slot, name="current_value")
            value = self._emit_compound_assignment_value(node, current, target_type)
        else:
            value = self._emit_expression(node.children[1], target_type)
        if target_type is not None and target_type.name == NONE.name:
            # A None slot holds the i8 placeholder, whatever the right side lowered to.
            self._builder.store(ir.Constant(ir.IntType(8), 0), slot)
            return value
        retyped = False
        source_type = self._node_semantic_type(node.children[1])
        if (
            operator in {"=", ":="}
            and isinstance(source_type, JunctionType)
            and isinstance(target_type, JunctionType)
            and source_type != target_type
        ):
            converted = self._emit_junction_retype(value, source_type, target_type)
            if converted is not None:
                if not self._junction_expression_is_borrowed(node.children[1]):
                    self._release_expression_temporary(value, source_type)
                value = converted
                retyped = True
        if self._type_ops_contains_complex(target_type):
            written = self._written_value_node(node)
            source_type = self._analysis["node_types"].get(id(written))
            source_value = value
            if source_type is not None and source_type != target_type:
                value = self._coerce_junction_argument(self._builder, value, source_type, target_type)
            stored_value = self._acquire_value(value, target_type)
            result_value = stored_value if discard else self._acquire_value(value, target_type, track=True)
            self._release_typeops_value(self._builder.load(slot, name="value_to_release"), target_type)
            self._builder.store(stored_value, slot)
            if written.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(source_value, source_type or target_type)
            elif self._is_raw_typeops_literal(written):
                self._release_raw_typeops_argument(written, source_value, target_type)
            if not discard:
                node.metadata["owned_typeops_result"] = True
            return result_value
        target_owned = self._assignment_target_owned(target_type)
        if (
            self._junction_expression_is_borrowed(node.children[1])
            or node.children[1].metadata.get("owned_typeops_result")
        ) and not retyped:
            self._retain_managed(value, target_type)
        if target_owned:
            self._release_managed(self._builder.load(slot, name="value_to_release"), target_type)
        self._builder.store(value, slot)
        return value

    def _emit_module_global_assignment(self, node, target, *, discard=False):
        node.metadata.pop("owned_typeops_result", None)
        codegen_name = target.metadata["codegen_name"]
        target_type = self._analysis["node_types"][id(target)]
        slot = self.module.globals.get(codegen_name)
        if not isinstance(slot, ir.GlobalVariable):
            slot = ir.GlobalVariable(self.module, self._result_payload_llvm_type(target_type), name=codegen_name)
        operator = node.token.value if node.token is not None else "="
        if operator not in {"=", ":="}:
            current = self._builder.load(slot, name="current_value")
            value = self._emit_compound_assignment_value(node, current, target_type)
        else:
            value = self._emit_expression(node.children[1], target_type)
        if target_type.name == NONE.name:
            self._builder.store(ir.Constant(ir.IntType(8), 0), slot)
            return value
        retyped = False
        if operator in {"=", ":="}:
            value, retyped = self._retype_junction_value(node.children[1], value, target_type)
        if self._type_ops_contains_complex(target_type):
            written = self._written_value_node(node)
            source_type = self._analysis["node_types"].get(id(written))
            source_value = value
            if source_type is not None and source_type != target_type:
                value = self._coerce_junction_argument(self._builder, value, source_type, target_type)
            stored_value = self._acquire_value(value, target_type)
            result_value = stored_value if discard else self._acquire_value(value, target_type, track=True)
            self._release_typeops_value(self._builder.load(slot, name="value_to_release"), target_type)
            self._builder.store(stored_value, slot)
            if written.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(source_value, source_type or target_type)
            if not discard:
                node.metadata["owned_typeops_result"] = True
            return result_value
        if (
            self._junction_expression_is_borrowed(node.children[1])
            or node.children[1].metadata.get("owned_typeops_result")
        ) and not retyped:
            self._retain_managed(value, target_type)
        if self._assignment_target_owned(target_type):
            self._release_managed(self._builder.load(slot, name="value_to_release"), target_type)
        self._builder.store(value, slot)
        return value

    def _assignment_target_owned(self, target_type) -> bool:
        return (
            self._managed_runtime(target_type, "release") is not None
            or (isinstance(target_type, OptionType) and self._managed_runtime(target_type.inner, "release") is not None)
            or (isinstance(target_type, OptionType) and self._managed_value_needs_traversal(target_type.inner))
            or (isinstance(target_type, ResultType) and self._managed_value_needs_traversal(target_type))
            or (isinstance(target_type, TupleType) and self._managed_value_needs_traversal(target_type))
            or isinstance(target_type, (ArrayType, UnionType))
            or (
                isinstance(target_type, (RecordType, GenericType))
                and (isinstance(target_type, RecordType) or isinstance(target_type.base, RecordType))
            )
        )

    @staticmethod
    def _written_value_node(node):
        """Return the expression whose value is stored; a compound assignment stores a value that it computes."""
        operator = node.token.value if node.token is not None else "="
        return node.children[1] if operator in {"=", ":="} else node

    def _emit_compound_assignment_value(self, node, left, target_type):
        operator, right_node = node.token.value, node.children[1]
        if (operand := node.metadata.get("compound_operand")) is not None:
            # A value that suspends: the target was read before it.
            left = self._emit_expression(operand)
        payload_type = target_type.inner if isinstance(target_type, OptionType) else target_type
        right_type = self._node_semantic_type(right_node)
        if right_type is not None and self._type_substitutions:
            right_type = self._substitute_type(right_type, self._type_substitutions)
        preserve_right_type = isinstance(self._llvm_type(payload_type), ir.IntType) and (
            operator in {"/=", "//=", "%=", "<<=", ">>="} or self._mixes_byte(payload_type, right_type)
        )
        if payload_type == COMPLEX:
            left = self._copy_complex_operand(left, target_type)
        right = self._emit_expression(right_node, None if preserve_right_type else payload_type)
        value = self._emit_compound_value(operator, left, right, target_type, right_type)
        if payload_type == COMPLEX and right_node.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(right, COMPLEX)
        return value

    def _copy_complex_operand(self, value, semantic_type):
        """Copy a complex operand into this frame: the right side can replace the target and free what it points to."""
        slot = self._entry_alloca(self._complex_type, "compound_complex")
        if not isinstance(semantic_type, OptionType):
            self._builder.store(self._builder.load(value), slot)
            return slot
        present = self._builder.extract_value(value, 0)
        with self._builder.if_then(present):
            self._builder.store(self._builder.load(self._builder.extract_value(value, 1)), slot)
        return self._builder.insert_value(value, slot, 1)

    @staticmethod
    def _mixes_byte(left_type, right_type) -> bool:
        return left_type != right_type and BYTE in {left_type, right_type}

    def _emit_compound_value(self, operator, left, right, semantic_type, right_type):
        """Emit the result of a compound assignment."""
        if isinstance(semantic_type, OptionType):
            present = self._builder.extract_value(left, 0, name="compound_option_present")
            payload = self._builder.extract_value(left, 1, name="compound_option_payload")
            present_block = self._builder.function.append_basic_block("compound_option_present")
            none_block = self._builder.function.append_basic_block("compound_option_none")
            merge_block = self._builder.function.append_basic_block("compound_option_merge")
            self._builder.cbranch(present, present_block, none_block)

            self._builder.position_at_end(present_block)
            payload_result = self._emit_scalar_compound_value(operator, payload, right, semantic_type.inner, right_type)
            present_value = self._builder.insert_value(
                ir.Constant(self._llvm_type(semantic_type), None),
                ir.Constant(ir.IntType(1), 1),
                0,
            )
            present_value = self._builder.insert_value(present_value, payload_result, 1)
            present_exit = self._builder.block
            self._builder.branch(merge_block)

            self._builder.position_at_end(none_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()

            self._builder.position_at_end(merge_block)
            result = self._builder.phi(self._llvm_type(semantic_type), name="compound_option_value")
            result.add_incoming(present_value, present_exit)
            return result
        return self._emit_scalar_compound_value(operator, left, right, semantic_type, right_type)

    def _emit_scalar_compound_value(self, operator, left, right, semantic_type, right_type):
        """Emit compound arithmetic for an initialized payload."""
        operator = operator[:-1]
        if semantic_type == COMPLEX:
            return self._emit_complex_binary(operator, left, right)
        if self._mixes_byte(semantic_type, right_type) and operator in {"+", "-", "*", "&", "|", "^", "**"}:
            return self._emit_mixed_byte_compound(operator, left, right, semantic_type, right_type)
        if isinstance(left.type, ir.IntType) and operator in {"+", "-", "*"}:
            return self._checked_integer_operation(operator, left, right, signed=semantic_type != BYTE)
        if isinstance(left.type, ir.IntType):
            if operator in {"/", "//", "%"}:
                return self._emit_compound_integer_division(operator, left, right, semantic_type, right_type)
            if operator in {"<<", ">>"}:
                is_byte = semantic_type == BYTE
                value = self._emit_integer_shift(operator, left, right, width=32 if is_byte else left.type.width)
                if is_byte:
                    self._guard_int_to_byte(value)
                    return self._builder.trunc(value, left.type, name="compound_byte_shift")
                return value
            if operator == "**":
                if semantic_type != BYTE:
                    return self._emit_integer_power(left, right)
                # A byte power runs in int32, then traps unless the result fits a byte again.
                wide = ir.IntType(32)
                value = self._emit_integer_power(self._builder.zext(left, wide), self._builder.zext(right, wide))
                self._guard_int_to_byte(value)
                return self._builder.trunc(value, left.type, name="compound_byte_power")
            operations = {
                "&": self._builder.and_,
                "|": self._builder.or_,
                "^": self._builder.xor,
            }
            operation = operations.get(operator)
            if operation is not None:
                return operation(left, right, name="compound_value")
        if isinstance(left.type, (ir.FloatType, ir.DoubleType)):
            return self._emit_float_operation(operator, left, right)
        raise self._error(f"Unsupported compound assignment operator '{operator}'")

    def _emit_compound_integer_division(self, operator, left, right, left_type, right_type):
        if left_type == right_type or (left.type == right.type and BYTE not in {left_type, right_type}):
            return self._emit_integer_division(operator, left, right, signed=left_type != BYTE)

        left_wide, right_wide = self._widen_mixed_operands(left, right, left_type, right_type)
        return self._narrow_compound(
            self._emit_integer_division(operator, left_wide, right_wide),
            left.type,
            left_type,
            "compound_division_overflow",
        )

    def _emit_mixed_byte_compound(self, operator, left, right, left_type, right_type):
        """Compute a byte with another integer in the wider type, then trap unless the target holds the result."""
        left_wide, right_wide = self._widen_mixed_operands(left, right, left_type, right_type)
        value = self._emit_scalar_compound_value(f"{operator}=", left_wide, right_wide, INT64, INT64)
        return self._narrow_compound(value, left.type, left_type, "compound_overflow")

    def _widen_mixed_operands(self, left, right, left_type, right_type):
        """Mixed byte and signed operands keep their own ranges in the calculation."""
        calculation_type = ir.IntType(max(32, left.type.width, right.type.width))
        if left.type != calculation_type:
            extend = self._builder.zext if left_type == BYTE else self._builder.sext
            left = extend(left, calculation_type)
        if right.type != calculation_type:
            extend = self._builder.zext if right_type == BYTE else self._builder.sext
            right = extend(right, calculation_type)
        return left, right

    def _narrow_compound(self, value, target, target_type, trap_name):
        if value.type == target:
            return value
        narrowed = self._builder.trunc(value, target, name="compound_narrowed")
        extend = self._builder.zext if target_type == BYTE else self._builder.sext
        self._trap_if(self._builder.icmp_signed("!=", value, extend(narrowed, value.type)), trap_name)
        return narrowed
