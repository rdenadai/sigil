"""Inline value-layout and construction lowering for records."""

from __future__ import annotations

from typing import Any, cast

from llvmlite import ir

from src.analyzer.symbols import RecordSymbol
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    GenericType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    is_json,
)
from src.codegen.record_cells import RecordCellType
from src.codegen.statements.ownership.shared import memoized_by_type
from src.parser.schema import ASTNode, ASTType
from src.specialization.types import type_arguments_key


class RecordCodegenMixin:
    def _declare_record_types(self) -> None:
        self._layout_types: dict[int, SemanticType] = {}
        layouts: dict[str, tuple[ASTNode, tuple[SemanticType, ...]]] = {}
        for node in self._ast.get("body", []):
            if node.type != ASTType.RECORD_DECLARATION:
                continue
            symbol = self._analysis["symbols"].get(node.value)
            specializations: list[tuple[SemanticType, ...]] = [()]
            if getattr(symbol, "type_parameters", ()):
                specializations = self._record_specializations(node.value)
            for arguments in specializations:
                base_name = getattr(symbol, "codegen_name", None) or str(node.value)
                name = self._specialized_record_name(base_name, arguments) if arguments else base_name
                layouts[name] = (node, tuple(arguments))
        pending = list(layouts.values())
        for alias, symbol in self._analysis["symbols"].items():
            if isinstance(symbol, RecordSymbol):
                if symbol.declaration is not None:
                    base_name = symbol.codegen_name or alias
                    imported_specializations: list[tuple[SemanticType, ...]] = (
                        self._record_specializations(base_name) if symbol.type_parameters else [()]
                    )
                    record_node = self._record_declaration_node(base_name)
                    for arguments in imported_specializations:
                        name = self._specialized_record_name(base_name, tuple(arguments)) if arguments else base_name
                        if name not in layouts:
                            layouts[name] = (record_node, tuple(arguments))
                            pending.append((record_node, tuple(arguments)))
                for field in symbol.fields.values():
                    self._collect_record_layouts(field.type, {}, layouts, pending)
            elif hasattr(symbol, "attributes"):
                for field in symbol.attributes.values():
                    self._collect_record_layouts(field.type, {}, layouts, pending)
                for method in symbol.methods.values():
                    self._collect_record_layouts(method.type, {}, layouts, pending)
            elif hasattr(symbol, "type"):
                self._collect_record_layouts(symbol.type, {}, layouts, pending)
        for alias, symbol in self._analysis_class_symbols():  # type: ignore[attr-defined]
            specializations = self._class_specializations(alias) if symbol.type_parameters else [()]  # type: ignore[attr-defined]
            for arguments in specializations:
                substitutions = dict(zip(symbol.type_parameters, arguments, strict=True))
                for field in symbol.attributes.values():
                    self._collect_record_layouts(field.type, substitutions, layouts, pending)
                for method in symbol.methods.values():
                    self._collect_record_layouts(method.type, substitutions, layouts, pending)
                    if symbol.type_parameters and not method.type_parameters and method.declaration is not None:
                        for child in self._nodes(method.declaration):  # type: ignore[attr-defined]
                            child_type = self._analysis["node_types"].get(id(child))  # type: ignore[attr-defined]
                            if isinstance(child_type, SemanticType):
                                self._collect_record_layouts(child_type, substitutions, layouts, pending)
                    if not method.type_parameters:
                        continue
                    for method_arguments in self._generic_method_arguments(symbol, method.name):  # type: ignore[attr-defined]
                        method_bindings = {
                            **substitutions,
                            **dict(zip(method.type_parameters, method_arguments, strict=True)),
                        }
                        self._collect_record_layouts(method.type, method_bindings, layouts, pending)
                        if method.declaration is not None:
                            for child in self._nodes(method.declaration):  # type: ignore[attr-defined]
                                child_type = self._analysis["node_types"].get(id(child))  # type: ignore[attr-defined]
                                if isinstance(child_type, SemanticType):
                                    self._collect_record_layouts(child_type, method_bindings, layouts, pending)
        for semantic_type in self._analysis["node_types"].values():  # type: ignore[attr-defined]
            if isinstance(semantic_type, SemanticType):
                self._collect_record_layouts(semantic_type, {}, layouts, pending)
        generic_specializations = None
        for node in self._ast.get("body", []):  # type: ignore[attr-defined]
            if node.type != ASTType.FUNCTION_DECLARATION or not node.value.type_parameters:
                continue
            if generic_specializations is None:
                generic_specializations = self._all_generic_function_specializations()  # type: ignore[attr-defined]
            for arguments in generic_specializations.get(node.value.name, {}):
                substitutions = dict(zip(node.value.type_parameters, arguments, strict=True))
                for child in self._nodes(node):  # type: ignore[attr-defined]
                    semantic_type = self._analysis["node_types"].get(id(child))  # type: ignore[attr-defined]
                    if isinstance(semantic_type, SemanticType):
                        self._collect_record_layouts(semantic_type, substitutions, layouts, pending)
        for node in self._nodes(self._ast):  # type: ignore[attr-defined]
            if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
                semantic_type = self._analysis["node_types"].get(id(node))  # type: ignore[attr-defined]
                if isinstance(semantic_type, SemanticType):
                    self._collect_record_layouts(semantic_type, {}, layouts, pending)
        while pending:
            node, arguments = pending.pop()
            symbol = self._symbol_by_codegen_name(node.metadata.get("codegen_name", ""))  # type: ignore[attr-defined]
            if not isinstance(symbol, RecordSymbol):
                symbol = self._analysis["symbols"].get(node.value)
            substitutions = dict(zip(getattr(symbol, "type_parameters", ()), arguments, strict=True))
            for field in symbol.fields.values() if isinstance(symbol, RecordSymbol) else ():
                self._collect_record_layouts(field.type, substitutions, layouts, pending)
        for name in layouts:
            self._record_types.setdefault(name, self.module.context.get_identified_type(f"sigil.record.{name}"))
        for name, (node, arguments) in layouts.items():
            self._emit_record_layout(node, name, arguments)
        # The layout of a record depends on the size of its fields, so on the fields of other records.
        for name in layouts:
            record_type = self._record_types[name]  # type: ignore[attr-defined]
            if record_type.is_opaque:
                record_type.set_body(
                    *(self._result_payload_llvm_type(kind) for _, _, kind in self._stored_fields(name))  # type: ignore[attr-defined]
                )  # type: ignore[attr-defined]

    def _collect_record_layouts(
        self,
        semantic_type: SemanticType,
        substitutions: dict[str, SemanticType],
        layouts: dict[str, tuple[ASTNode, tuple[SemanticType, ...]]],
        pending: list[tuple[ASTNode, tuple[SemanticType, ...]]],
    ) -> None:
        if substitutions:
            semantic_type = self._substitute_type(semantic_type, substitutions)
        if id(semantic_type) in self._layout_types:
            return
        # Kept by identity: a deep literal holds the type of each part once, and the types of its parts share it.
        self._layout_types[id(semantic_type)] = semantic_type
        if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType):
            if self._has_type_parameter(semantic_type.arguments):  # type: ignore[attr-defined]
                return
            name = self._specialized_record_name(semantic_type.base.name, tuple(semantic_type.arguments))
            if name not in layouts:
                record_node = self._record_declaration_node(semantic_type.base.name)
                layouts[name] = (record_node, tuple(semantic_type.arguments))
                pending.append((record_node, tuple(semantic_type.arguments)))
        elif isinstance(semantic_type, EnumType):
            if self._has_type_parameter(semantic_type.arguments):
                return
            for variant in semantic_type.variants():
                self._collect_record_layouts(semantic_type.variant(variant), {}, layouts, pending)
        elif isinstance(semantic_type, RecordType):
            if semantic_type.name in layouts:
                return
            symbol = self._symbol_by_codegen_name(semantic_type.name)  # type: ignore[attr-defined]
            if isinstance(symbol, RecordSymbol) and symbol.type_parameters:
                return
            record_node = self._record_declaration_node(semantic_type.name)
            layouts[semantic_type.name] = (record_node, ())
            pending.append((record_node, ()))
        if is_json(semantic_type):
            return
        for attribute in ("inner", "success", "error", "element", "key", "value", "returns"):
            nested = getattr(semantic_type, attribute, None)
            if isinstance(nested, SemanticType):
                self._collect_record_layouts(nested, {}, layouts, pending)
        for attribute in ("elements", "arguments", "parameters"):
            for nested in getattr(semantic_type, attribute, ()):
                if isinstance(nested, SemanticType):
                    self._collect_record_layouts(nested, {}, layouts, pending)

    def _record_declaration_node(self, name: str) -> ASTNode:
        for node in self._ast.get("body", []):
            if node.type == ASTType.RECORD_DECLARATION:
                symbol = self._analysis["symbols"].get(node.value)
                if getattr(symbol, "codegen_name", node.value) == name:
                    return node
        for alias, symbol in self._analysis["symbols"].items():
            if not isinstance(symbol, RecordSymbol) or symbol.codegen_name != name or symbol.declaration is None:
                continue
            declaration = symbol.declaration
            return ASTNode(
                type=ASTType.RECORD_DECLARATION,
                value=alias,
                children=declaration.children,
                token=declaration.token,
                metadata=declaration.metadata,
            )
        symbol = self._analysis.get("module_record_symbols", {}).get(name)
        if isinstance(symbol, RecordSymbol) and symbol.declaration is not None:
            declaration = symbol.declaration
            return ASTNode(
                type=ASTType.RECORD_DECLARATION,
                value=symbol.name,
                children=declaration.children,
                token=declaration.token,
                metadata={**declaration.metadata, "codegen_name": symbol.codegen_name},
            )
        raise self._error(f"Missing record declaration '{name}'")

    def _record_specializations(self, record_name: str) -> list[tuple[SemanticType, ...]]:
        specializations: set[tuple[SemanticType, ...]] = set(self._extra_record_specializations.get(record_name, ()))
        for node in self._nodes(self._ast):
            # A specialization may appear only inside another type, such as a union member.
            for semantic_type in _component_types(self._analysis["node_types"].get(id(node))):
                if (
                    isinstance(semantic_type, GenericType)
                    and isinstance(semantic_type.base, RecordType)
                    and semantic_type.base.name == record_name
                ):
                    arguments = tuple(semantic_type.arguments)
                    if not any(isinstance(argument, TypeParameterType) for argument in arguments):
                        specializations.add(arguments)
            arguments = node.metadata.get("resolved_type_arguments")
            if node.type == ASTType.RECORD_LITERAL and node.value == record_name and arguments:
                if not any(isinstance(argument, TypeParameterType) for argument in arguments):
                    specializations.add(tuple(arguments))
        return sorted(specializations, key=type_arguments_key)

    @staticmethod
    def _specialized_record_name(record_name: str, type_arguments: tuple[object, ...]) -> str:
        suffix = ".".join(RecordCodegenMixin._mangle_type_argument(argument) for argument in type_arguments)
        return f"{record_name}.{suffix}"

    @staticmethod
    def _mangle_type_argument(argument: object) -> str:
        text = str(argument)
        if getattr(argument, "name", None) in {
            "bool",
            "byte",
            "int8",
            "int32",
            "int64",
            "float32",
            "float64",
            "string",
        }:
            return text
        escaped = text.replace("[", "_b").replace("]", "_e").replace(", ", "_c").replace(" ", "_s")
        return f"{type(argument).__name__[:1]}{len(text)}_{escaped}"

    def _emit_record_layout(self, node: ASTNode, layout_name: str, type_arguments: tuple[SemanticType, ...]) -> None:
        symbol = self._symbol_by_codegen_name(node.metadata.get("codegen_name", "")) or self._analysis["symbols"].get(
            node.value
        )
        if not isinstance(symbol, RecordSymbol):
            symbol = symbol or self._symbol_by_codegen_name(layout_name.split(".", 1)[0])
        if not isinstance(symbol, RecordSymbol):
            raise self._error(f"Missing record symbol '{node.value}'")
        substitutions = dict(zip(symbol.type_parameters, type_arguments, strict=True))
        fields = {
            member.value.name: self._substitute_type(symbol.fields[member.value.name].type, substitutions)
            for member in node.children
        }
        record_type = self.module.context.get_identified_type(f"sigil.record.{layout_name}")
        self._record_types[layout_name] = record_type
        self._record_fields[layout_name] = {name: index for index, name in enumerate(fields)}
        self._record_field_types[layout_name] = fields
        self._record_arguments[layout_name] = type_arguments  # type: ignore[attr-defined]
        self._record_defaults[layout_name] = {
            member.value.name: member.children[0] for member in node.children if member.children
        }

    def _record_layout_name(self, semantic_type: object) -> str:
        if isinstance(semantic_type, GenericType):
            return self._specialized_record_name(semantic_type.base.name, tuple(semantic_type.arguments))
        if isinstance(semantic_type, RecordType):
            return semantic_type.name
        raise self._error(f"Expected record type, got {semantic_type}")

    def _record_llvm_type(self, semantic_type: object) -> ir.Type:
        layout = self._record_types.get(self._record_layout_name(semantic_type))
        if layout is None:
            raise self._error(f"Missing record layout for '{semantic_type}'")
        return layout

    def _emit_record_literal(self, node: ASTNode, semantic_type: object) -> ir.Value:
        if any(field.type == ASTType.SPREAD_EXPRESSION for field in node.children):
            return self._emit_record_spread(node, semantic_type)
        layout_name = self._record_layout_name(semantic_type)
        fields = self._record_fields[layout_name]
        field_types = self._record_field_types[layout_name]
        supplied = {str(field.value): field.children[0] for field in node.children}
        value = ir.Constant(self._record_types[layout_name], None)
        substitutions = {}
        if isinstance(semantic_type, GenericType):
            symbol = self._analysis["symbols"].get(semantic_type.base.name) or self._symbol_by_codegen_name(
                semantic_type.base.name
            )  # type: ignore[attr-defined]
            if not isinstance(symbol, RecordSymbol):
                raise self._error(f"Missing record symbol '{semantic_type.base.name}'")
            substitutions = dict(zip(symbol.type_parameters, semantic_type.arguments, strict=True))
        previous = self._type_substitutions
        temporary_start = len(getattr(self, "_expression_temporaries", ()))
        owned_fields: list[tuple[ASTNode, ir.Value, SemanticType]] = []
        try:
            # Written fields run in source order, as calls and spreads do; defaults follow.
            for field_name in dict.fromkeys((*supplied, *fields)):
                first_owner = len(owned_fields)
                field_node = supplied.get(field_name, self._record_defaults[layout_name].get(field_name))
                if field_node is None:
                    raise self._error(f"Record '{layout_name}' has required field '{field_name}'")
                field_node.metadata.pop("tuple_transferred", None)
                # A written value belongs to the enclosing body, and a default to the record.
                self._type_substitutions = previous if field_name in supplied else substitutions
                field_value = self._emit_expression(field_node, field_types[field_name])
                field_value, retyped = self._retype_junction_value(field_node, field_value, field_types[field_name])
                source_value = field_value
                field_value = self._copy_frozen_record_field(
                    field_value,
                    field_types[field_name],
                    retain_borrowed=self._record_field_requires_copy(field_types[field_name]),
                )
                copied_collection = self._record_field_requires_copy(field_types[field_name])
                nested_owners = getattr(self, "_pending_tuple_owners", {}).pop(id(field_node), [])
                if not copied_collection:
                    for owner_node, owner_value, owner_type in nested_owners:
                        self._track_expression_temporary(owner_value, owner_type)  # type: ignore[attr-defined]
                        owned_fields.append((owner_node, owner_value, owner_type))
                if copied_collection and self._type_ops_contains_complex(field_types[field_name]):  # type: ignore[attr-defined]
                    snapshot = field_value
                    field_value = self._acquire_value(snapshot, field_types[field_name])  # type: ignore[attr-defined]
                    self._release_managed(snapshot, field_types[field_name])
                if (
                    self._operand_is_borrowed(field_node)  # type: ignore[attr-defined]
                    and not copied_collection
                    and not retyped
                    and not field_node.metadata.get("owned_typeops_result")
                ):
                    self._retain_managed(field_value, field_types[field_name])
                if copied_collection:
                    if field_node.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(source_value, field_types[field_name])  # type: ignore[attr-defined]
                    elif not self._junction_expression_is_borrowed(field_node):
                        self._release_raw_typeops_argument(field_node, source_value, field_types[field_name])  # type: ignore[attr-defined]
                    self._track_expression_temporary(field_value, field_types[field_name])  # type: ignore[attr-defined]
                    owned_fields.append((field_node, field_value, field_types[field_name]))
                elif field_node.metadata.get("owned_typeops_result"):
                    owned_fields.append((field_node, source_value, field_types[field_name]))
                elif (
                    not nested_owners
                    and not self._type_ops_contains_complex(field_types[field_name])  # type: ignore[attr-defined]
                    and (
                        self._managed_runtime(field_types[field_name], "release") is not None  # type: ignore[attr-defined]
                        or self._managed_value_needs_traversal(field_types[field_name])  # type: ignore[attr-defined]
                    )
                ):
                    self._track_expression_temporary(field_value, field_types[field_name])  # type: ignore[attr-defined]
                    owned_fields.append((field_node, field_value, field_types[field_name]))
                stored = self._stored_field_type(field_types[field_name])  # type: ignore[attr-defined]
                if isinstance(stored, RecordCellType):
                    # The cell takes over the references of the field.
                    for _, owner, _ in owned_fields[first_owner:]:
                        self._forget_expression_temporary(owner)  # type: ignore[attr-defined]
                    field_value = self._new_cell(field_value, stored)  # type: ignore[attr-defined]
                    self._track_expression_temporary(field_value, stored)  # type: ignore[attr-defined]
                    owned_fields[first_owner:] = [(field_node, field_value, stored)]
                value = self._builder.insert_value(value, field_value, fields[field_name], name=f"record_{field_name}")
            self._handoff_aggregate_owners(node, owned_fields, start=temporary_start)  # type: ignore[attr-defined]
        finally:
            self._type_substitutions = previous
        return value

    def _emit_record_spread(self: Any, node: ASTNode, semantic_type: object) -> ir.Value:
        layout = self._record_layout_name(semantic_type)
        fields = self._record_fields[layout]
        kinds = cast(dict[str, SemanticType], self._record_field_types[layout])
        owned: dict[str, ir.Value] = {}
        temporary_start = len(getattr(self, "_expression_temporaries", ()))
        for contribution in node.children:
            spread = contribution.type == ASTType.SPREAD_EXPRESSION
            source = contribution.children[0]
            name = str(contribution.value)
            kind = cast(SemanticType, semantic_type) if spread else kinds[name]
            source_type = self._substitute_type(self._node_semantic_type(source), self._type_substitutions)
            convert = not spread and self._value_conversion_allocates(source_type, kind)
            if convert:
                kind = source_type
            raw = self._emit_expression(source, kind)
            contributions = fields if spread else {name: fields[name]}
            for field_name, index in contributions.items():
                field_type = kinds[field_name]
                stored = self._stored_field_type(field_type)
                field_value = self._builder.extract_value(raw, index) if spread else raw
                converted_owner = None
                if not spread:
                    if convert:
                        field_value = self._prepare_destructuring_assignment_value(field_value, source_type, field_type)
                        converted_owner = field_value
                    else:
                        field_value = self._coerce_junction_argument(
                            self._builder, field_value, source_type, field_type
                        )
                if not spread and self._record_field_requires_copy(field_type):
                    field_value = self._copy_frozen_record_field(field_value, field_type, retain_borrowed=True)
                    if self._type_ops_contains_complex(field_type):  # type: ignore[attr-defined]
                        snapshot = field_value
                        field_value = self._acquire_value(snapshot, field_type)  # type: ignore[attr-defined]
                        self._release_managed(snapshot, field_type)  # type: ignore[attr-defined]
                else:
                    # The new record shares the cell of a spread field.
                    field_value = self._acquire_value(field_value, stored if spread else field_type)  # type: ignore[attr-defined]
                if converted_owner is not None:
                    self._release_expression_temporary(converted_owner, field_type)  # type: ignore[attr-defined]
                if not spread and isinstance(stored, RecordCellType):
                    field_value = self._new_cell(field_value, stored)
                if field_name in owned:
                    self._release_expression_temporary(owned[field_name], stored)  # type: ignore[attr-defined]
                owned[field_name] = field_value
                self._track_expression_temporary(field_value, stored)  # type: ignore[attr-defined]
            if source.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(raw, kind)  # type: ignore[attr-defined]
            elif source.type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            } or self._member_access_returns_call(source):
                if self._is_raw_typeops_literal(source):  # type: ignore[attr-defined]
                    self._release_raw_typeops_argument(source, raw, kind)  # type: ignore[attr-defined]
                else:
                    self._release_managed(raw, kind)  # type: ignore[attr-defined]
        result = ir.Constant(self._record_types[layout], None)
        for name, index in fields.items():
            result = self._builder.insert_value(result, owned[name], index)
        self._handoff_aggregate_owners(  # type: ignore[attr-defined]
            node, [(node, owned[name], kind) for name, _, kind in self._stored_fields(layout)], start=temporary_start
        )
        return result

    def _copy_frozen_record_field(
        self, value: ir.Value, semantic_type: SemanticType, *, retain_borrowed: bool = False
    ) -> ir.Value:
        if isinstance(semantic_type, UnionType) and self._record_field_requires_copy(semantic_type):
            return self._map_union_value(  # type: ignore[attr-defined]
                value,
                semantic_type,
                semantic_type,
                lambda payload, member: self._box_union_value(  # type: ignore[attr-defined]
                    self._copy_frozen_record_field(payload, member, retain_borrowed=retain_borrowed),
                    member,
                    semantic_type,
                ),
            )
        if isinstance(semantic_type, CollectionType):
            kind = semantic_type.name.split("[", 1)[0]
            if kind not in {"list", "set"}:
                return value
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),))
            name = f"sigil_{kind}_copy_frozen"
        elif isinstance(semantic_type, MapType):
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),))
            name = "sigil_map_copy_frozen"
        elif isinstance(semantic_type, MatrixType):
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),))
            name = "sigil_matrix_copy_frozen"
        elif isinstance(semantic_type, ArrayType):
            runtime = self.module.globals.get("sigil_array_copy_frozen") or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
                name="sigil_array_copy_frozen",
            )
            return self._builder.call(runtime, (value,), name="array_field_copy")
        elif isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                runtime = self.module.globals.get("sigil_tuple_copy_frozen") or ir.Function(  # type: ignore[attr-defined]
                    self.module,  # type: ignore[attr-defined]
                    ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(),)),
                    name="sigil_tuple_copy_frozen",
                )
                return self._builder.call(runtime, (value,), name="tuple_field_copy")  # type: ignore[attr-defined]
            held = self._copy_runs_methods(semantic_type)  # type: ignore[attr-defined]
            if held:
                self._retain_managed(value, semantic_type)  # type: ignore[attr-defined]
            result = ir.Constant(self._llvm_type(semantic_type), None)
            for index, child_type in enumerate(semantic_type.elements):
                child = self._builder.extract_value(value, index)
                result = self._builder.insert_value(
                    result, self._copy_frozen_record_field(child, child_type, retain_borrowed=retain_borrowed), index
                )
            if held:
                self._release_managed(value, semantic_type)  # type: ignore[attr-defined]
            return result
        elif isinstance(semantic_type, OptionType):
            if not self._record_field_requires_copy(semantic_type.inner):
                if retain_borrowed:
                    self._retain_managed(value, semantic_type)  # type: ignore[attr-defined]
                return value
            result_slot = self._builder.alloca(self._llvm_type(semantic_type), name="record_option_copy")
            self._builder.store(value, result_slot)
            present = self._builder.extract_value(value, 0)
            copy_block = self._builder.function.append_basic_block("record_option_copy_present")
            continue_block = self._builder.function.append_basic_block("record_option_copy_continue")
            self._builder.cbranch(present, copy_block, continue_block)
            self._builder.position_at_end(copy_block)
            payload = self._builder.extract_value(value, 1)
            copied_payload = self._copy_frozen_record_field(
                payload, semantic_type.inner, retain_borrowed=retain_borrowed
            )
            copied = self._builder.insert_value(ir.Constant(self._llvm_type(semantic_type), None), copied_payload, 1)
            copied = self._builder.insert_value(copied, present, 0)
            self._builder.store(copied, result_slot)
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return self._builder.load(result_slot, name="record_option_copy_result")
        elif isinstance(semantic_type, ResultType):
            if not self._record_field_requires_copy(semantic_type):
                if retain_borrowed:
                    self._retain_managed(value, semantic_type)  # type: ignore[attr-defined]
                return value
            result_slot = self._builder.alloca(self._llvm_type(semantic_type), name="record_result_copy")
            self._builder.store(value, result_slot)
            tag = self._builder.extract_value(value, 0)
            success_block = self._builder.function.append_basic_block("record_result_copy_success")
            error_block = self._builder.function.append_basic_block("record_result_copy_error")
            continue_block = self._builder.function.append_basic_block("record_result_copy_continue")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), success_block, error_block
            )
            self._builder.position_at_end(success_block)
            success_payload = self._copy_frozen_record_field(
                self._builder.extract_value(value, 1), semantic_type.success, retain_borrowed=retain_borrowed
            )
            success_result = ir.Constant(self._llvm_type(semantic_type), None)
            success_result = self._builder.insert_value(success_result, ir.Constant(ir.IntType(8), 1), 0)
            success_result = self._builder.insert_value(success_result, success_payload, 1)
            self._builder.store(success_result, result_slot)
            self._builder.branch(continue_block)
            self._builder.position_at_end(error_block)
            error_payload = self._copy_frozen_record_field(
                self._builder.extract_value(value, 2), semantic_type.error, retain_borrowed=retain_borrowed
            )
            error_result = ir.Constant(self._llvm_type(semantic_type), None)
            error_result = self._builder.insert_value(error_result, ir.Constant(ir.IntType(8), 0), 0)
            error_result = self._builder.insert_value(error_result, error_payload, 2)
            self._builder.store(error_result, result_slot)
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return self._builder.load(result_slot, name="record_result_copy_result")
        elif (
            isinstance(semantic_type, ClassType)
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, ClassType)
            or isinstance(semantic_type, JunctionType)
            or self._protocol_value_type(semantic_type)  # type: ignore[attr-defined]
        ):
            value_type = self._llvm_type(semantic_type)
            source_slot = self._builder.alloca(value_type, name="class_snapshot_source")
            destination_slot = self._builder.alloca(value_type, name="class_snapshot_destination")
            self._builder.store(value, source_slot)
            callbacks = self._emit_type_ops_callbacks(semantic_type)
            self._builder.call(
                callbacks[0],
                (
                    self._builder.bitcast(destination_slot, ir.IntType(8).as_pointer()),
                    self._builder.bitcast(source_slot, ir.IntType(8).as_pointer()),
                ),
            )
            frozen_slot = self._builder.bitcast(destination_slot, ir.IntType(8).as_pointer())  # type: ignore[attr-defined]
            self._builder.call(callbacks[3], (frozen_slot,))  # type: ignore[attr-defined]
            return self._builder.load(destination_slot, name="class_snapshot")
        elif isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            if not self._record_field_requires_copy(semantic_type):
                if retain_borrowed:
                    self._retain_managed(value, semantic_type)  # type: ignore[attr-defined]
                return value
            result = ir.Constant(self._record_types[layout_name], None)
            for _, index, stored in self._stored_fields(layout_name):  # type: ignore[attr-defined]
                child = self._builder.extract_value(value, index)
                if not isinstance(stored, RecordCellType):
                    child = self._copy_frozen_record_field(child, stored, retain_borrowed=retain_borrowed)
                elif retain_borrowed:
                    self._retain_managed(child, stored)  # type: ignore[attr-defined]
                result = self._builder.insert_value(result, child, index)
            return result
        else:
            if retain_borrowed:
                self._retain_managed(value, semantic_type)  # type: ignore[attr-defined]
            return value
        runtime = self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)
        pointer = (
            value
            if value.type == ir.IntType(8).as_pointer()
            else self._builder.bitcast(value, ir.IntType(8).as_pointer())
        )
        copied = self._builder.call(runtime, (pointer,), name="record_field_copy")
        if isinstance(semantic_type, CollectionType):
            return copied
        return copied

    @memoized_by_type
    def _record_field_requires_copy(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, UnionType):
            return any(self._record_field_requires_copy(member) for member in semantic_type.members)
        if isinstance(semantic_type, (CollectionType, MapType, ArrayType, MatrixType, JunctionType)):
            return True
        if self._protocol_value_type(semantic_type):  # type: ignore[attr-defined]
            return True
        if isinstance(semantic_type, OptionType):
            return self._record_field_requires_copy(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return self._record_field_requires_copy(semantic_type.success) or self._record_field_requires_copy(
                semantic_type.error
            )
        if isinstance(semantic_type, TupleType):
            return semantic_type.variadic or any(
                self._record_field_requires_copy(element) for element in semantic_type.elements
            )
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return any(
                self._record_field_requires_copy(field)
                for field in self._record_field_types[self._record_layout_name(semantic_type)].values()
            )
        if isinstance(semantic_type, ClassType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return True
        return False

    def _emit_record_field_access(self, receiver: ir.Value, receiver_type: object, field_name: str) -> ir.Value:
        layout_name = self._record_layout_name(receiver_type)
        if field_name not in self._record_fields[layout_name]:
            raise self._error(f"Unknown record field '{field_name}'")
        return self._record_field(receiver, layout_name, field_name)  # type: ignore[attr-defined]


def _component_types(semantic_type: object):
    """Yield a type and every type nested in its members, elements, and arguments."""
    if semantic_type is None:
        return
    yield semantic_type
    if is_json(semantic_type):
        return
    if isinstance(semantic_type, GenericType):
        children: tuple[object, ...] = tuple(semantic_type.arguments)
    elif isinstance(semantic_type, (UnionType, TupleType)):
        children = semantic_type.members if isinstance(semantic_type, UnionType) else semantic_type.elements
    elif isinstance(semantic_type, OptionType):
        children = (semantic_type.inner,)
    elif isinstance(semantic_type, (CollectionType, ArrayType)):
        children = (semantic_type.element,)
    elif isinstance(semantic_type, MapType):
        children = (semantic_type.key, semantic_type.value)
    elif isinstance(semantic_type, ResultType):
        children = (semantic_type.success, semantic_type.error)
    else:
        children = ()
    for child in children:
        yield from _component_types(child)
