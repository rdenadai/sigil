"""Class vtables and destructors."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import GenericType, SemanticType
from src.codegen.classes.layout import explicit_parameters
from src.parser.schema import ASTType
from src.specialization.base_fields import class_owners, has_several_bases


class ClassVtableMixin:
    def _class_method_order(self, symbol: object) -> list[str]:
        """Return unique method names in concrete MRO order."""
        methods: list[str] = []
        for owner in reversed(getattr(symbol, "mro", ()) or (getattr(symbol, "name", ""),)):
            owner_symbol = self._class_mro_symbol(symbol, owner)
            if owner_symbol is None:
                continue
            for method_name, method in owner_symbol.methods.items():
                if method_name == "new":
                    continue
                if not method.type_parameters:
                    if method_name not in methods:
                        methods.append(method_name)
                    continue
                method_specializations: set[tuple[SemanticType, ...]] = set()
                slot_roots: dict[tuple[SemanticType, ...], str] = {}
                for call in self._nodes(self._ast):
                    if call.type != ASTType.CALL_EXPRESSION or call.value != method_name:
                        continue
                    receiver_class = call.metadata.get("receiver_class")
                    if receiver_class not in (
                        *(getattr(symbol, "mro", ()) or (getattr(symbol, "name", ""),)),
                        getattr(symbol, "codegen_name", None),
                    ):
                        continue
                    arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                    if arguments and not self._has_type_parameter(arguments):  # type: ignore[attr-defined]
                        method_specializations.add(arguments)
                        slot_roots.setdefault(arguments, call.metadata.get("virtual_slot_root", owner))
                owner_name = getattr(owner_symbol, "name", "")
                owner_codegen_name = getattr(owner_symbol, "codegen_name", None)
                specialization_key = (
                    owner_name if self._analysis["symbols"].get(owner_name) is owner_symbol else owner_codegen_name
                )
                external_specializations = (
                    self._analysis.get("module_class_method_specializations", {})
                    .get(specialization_key, {})
                    .get(method_name, ())
                )
                method_specializations.update(external_specializations)
                external_roots = (
                    self._analysis.get("module_class_method_slot_roots", {})
                    .get(specialization_key, {})
                    .get(method_name, {})
                )
                for arguments in sorted(method_specializations, key=self._specialized_function_suffix):
                    root = external_roots.get(arguments, slot_roots.get(arguments, owner))
                    slot = f"{root}::{method_name}.{self._specialized_function_suffix(arguments)}"
                    if slot not in methods:
                        methods.append(slot)
        effectful = any(
            method.type.effects - {"Blocking"}
            for owner in getattr(symbol, "mro", ()) or (getattr(symbol, "name", ""),)
            if (owner_symbol := self._class_mro_symbol(symbol, owner)) is not None
            for name, method in owner_symbol.methods.items()
            if name != "new" and not method.is_static
        )
        return [slot for method in methods for slot in (method, f"{method}$effect")] if effectful else methods

    def _class_mro_symbol(self, class_symbol: object, owner_name: str):
        if getattr(class_symbol, "name", None) == owner_name:
            return class_symbol
        base_symbols = getattr(class_symbol, "base_symbols", {})
        if owner_name in base_symbols:
            return base_symbols[owner_name]
        return self._analysis["symbols"].get(owner_name)

    def _vtable_method_key(self, name: str):
        data = bytearray(name.encode("utf-8")) + b"\0"
        array = ir.ArrayType(ir.IntType(8), len(data))
        key = ir.GlobalVariable(self.module, array, name=f".sigil.vtable.key.{len(self.module.globals)}")
        key.linkage = "private"
        key.global_constant = True
        key.initializer = ir.Constant(array, data)
        return key.bitcast(ir.IntType(8).as_pointer())

    @staticmethod
    def _cooperative_method_name(layout_name: str, owner_name: str, method_name: str) -> str:
        """Name an inherited method that a class with several bases emits again for its `super` calls."""
        return f"{layout_name}.__{owner_name}.{method_name}"

    @staticmethod
    def _vtable_is_named(symbol: ClassSymbol, methods: Iterable[str]) -> bool:
        """Tell whether calls find a method by name: its index depends on the base class that names the object."""
        return has_several_bases(symbol) or any(key.endswith("$effect") for key in methods)

    def _vtable_length(self: Any, symbol: ClassSymbol, methods: list[str]) -> int:
        """Count the entries of a vtable.

        An indexed one has the destructor and the methods. A named one has the destructor, the marker, the field
        offsets, a name and a function for each method, and a null.
        """
        if self._vtable_is_named(symbol, methods):
            return 2 * len(methods) + 4
        # The runtime looks for the marker in every object that a displaced field may belong to.
        displaced = self._displaced_fields.classes
        checked = any((owner.codegen_name or owner.name) in displaced for owner in class_owners(symbol))
        return max(len(methods) + 1, 2 if checked else 1)

    def _field_offset_table(self: Any, class_name: str, symbol: ClassSymbol) -> ir.Constant:
        """Return the byte offsets of the displaced fields in a class with several bases, or null."""
        pointer, integer = ir.IntType(8).as_pointer(), ir.IntType(64)
        entries = self._displaced_fields.entries
        fields = self._class_fields[class_name]
        if not has_several_bases(symbol) or not entries.keys() & fields.keys():
            return ir.Constant(pointer, None)
        offsets = [
            self._field_offset(class_name, name) if name in fields else ir.Constant(integer, 0) for name in entries
        ]
        kind = ir.ArrayType(integer, len(offsets))
        table = ir.GlobalVariable(self.module, kind, name=f"sigil.field_offsets.{class_name}")
        table.linkage = "private"
        table.global_constant = True
        table.initializer = ir.Constant(kind, offsets)
        return table.bitcast(pointer)

    def _field_offset(self: Any, class_name: str, field_name: str) -> ir.Constant:
        index = [
            ir.Constant(ir.IntType(32), 0),
            ir.Constant(ir.IntType(32), self._class_fields[class_name][field_name] + 3),
        ]
        return ir.Constant(self._class_types[class_name].as_pointer(), None).gep(index).ptrtoint(ir.IntType(64))

    def _object_field_pointer(
        self: Any, instance: ir.Value, class_name: str, field_name: str, builder: ir.IRBuilder | None = None
    ) -> ir.Value:
        """Point at a field of an object whose static class is `class_name`."""
        builder = builder or self._builder
        index = self._class_fields[class_name][field_name] + 3
        displaced = self._displaced_fields
        if field_name not in displaced.classes.get(class_name.split(".", 1)[0], ()):
            return builder.gep(
                instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
        pointer, integer = ir.IntType(8).as_pointer(), ir.IntType(64)
        lookup = self.module.globals.get("sigil_class_field_offset") or ir.Function(
            self.module, ir.FunctionType(integer, (pointer, integer, integer)), name="sigil_class_field_offset"
        )
        address = builder.bitcast(instance, pointer)
        entry = ir.Constant(integer, displaced.entries[field_name])
        offset = builder.call(lookup, (address, entry, self._field_offset(class_name, field_name)))
        field_type = self._class_types[class_name].elements[index]
        return builder.bitcast(builder.gep(address, [offset], inbounds=True), field_type.as_pointer())

    def _emit_vtable(self, class_name: str) -> None:
        """Emit a class vtable global."""
        source_name = self._class_source_name(class_name)
        vtable_type = self._vtable_types[class_name]
        values = []
        byte_pointer = ir.IntType(8).as_pointer()
        destructor = self.module.globals.get(f"{class_name}.__destroy")
        if not isinstance(destructor, ir.Function):
            raise self._error(f"Missing class destructor '{class_name}.__destroy'")
        values.append(destructor.bitcast(byte_pointer))
        class_symbol = self._class_symbol_by_name(source_name)  # type: ignore[attr-defined]
        named = self._vtable_is_named(class_symbol, self._vtable_slots[class_name])  # type: ignore[attr-defined]
        if named:
            marker = self.module.globals.get("sigil_vtable_marker")
            if marker is None:
                marker = ir.GlobalVariable(self.module, ir.IntType(8), name="sigil_vtable_marker")
                marker.global_constant = True
            values.append(marker.bitcast(byte_pointer))
            values.append(self._field_offset_table(class_name, class_symbol))
        for method_key in self._vtable_slots[class_name]:
            key = method_key
            effect_slot = method_key.endswith("$effect")
            if effect_slot:
                method_key = method_key.removesuffix("$effect")
            root, separator, method_key = method_key.partition("::")
            if not separator:
                method_key = root
            method_name, _, method_suffix = method_key.partition(".")
            owner = self._method_owner(source_name, method_name)
            owner_symbol = self._class_mro_symbol(self._class_symbol_by_name(source_name), owner) if owner else None
            owner_codegen_name = getattr(owner_symbol, "codegen_name", None) or owner
            class_bindings = self._class_type_substitutions.get(class_name, {})
            owner_bindings = self._mro_substitutions(source_name, class_bindings).get(owner, {})
            owner_layout_name = self._owner_layout_name(class_name, owner, owner_symbol) if owner_symbol else owner  # type: ignore[attr-defined]
            specialized = (
                f"{class_name}.__{owner_codegen_name}.{method_name}"
                if owner and owner != source_name and len(self._analysis["symbols"][source_name].bases) > 1
                else None
            )
            layout_function = self.module.globals.get(
                f"{class_name}.{method_name}.{method_suffix}" if method_suffix else f"{class_name}.{method_name}"
            )
            specialized_layout = class_name != source_name or any(
                isinstance(base_type, GenericType) for base_type in self._analysis["symbols"][source_name].base_types
            )
            function_name = (
                f"{class_name}.{method_name}.{method_suffix}"
                if method_suffix
                else f"{class_name}.{method_name}"
                if isinstance(layout_function, ir.Function) and (owner == source_name or specialized_layout)
                else f"{owner_layout_name}.{method_name}"
            )
            if method_suffix and owner and not specialized and not isinstance(layout_function, ir.Function):
                function_name = f"{owner_layout_name}.{method_name}.{method_suffix}"
            elif method_suffix and owner and not specialized:
                function_name = f"{class_name}.{method_name}.{method_suffix}"
            function = (
                self.module.globals.get(specialized or function_name)
                or self.module.globals.get(f"{owner_layout_name}.{method_name}")
                if owner
                else None
            )
            if function is None and owner and method_suffix:
                inherited_name = f"{owner_layout_name}.{method_name}.{method_suffix}"
                function = self.module.globals.get(inherited_name)
                if function is None and owner_symbol is not None:
                    method = owner_symbol.methods.get(method_name)
                    method_arguments = next(
                        (
                            arguments
                            for arguments in self._analysis.get("module_class_method_specializations", {})
                            .get(source_name, {})
                            .get(method_name, ())
                            if self._specialized_function_suffix(arguments) == method_suffix
                        ),
                        (),
                    )
                    if method is not None and method_arguments:
                        substitutions = {
                            **owner_bindings,
                            **dict(zip(method.type_parameters, method_arguments, strict=True)),
                        }
                        parameters = tuple(
                            self._substitute_type(parameter, substitutions)
                            for parameter in (
                                method.type.parameters if method.is_static else explicit_parameters(method.type)
                            )
                        )
                        argument_types = [self._result_payload_llvm_type(parameter) for parameter in parameters]
                        if not method.is_static:
                            argument_types.insert(0, self._class_types[owner_layout_name].as_pointer())
                        function = ir.Function(
                            self.module,
                            ir.FunctionType(
                                self._effect_outcome_type(self._substitute_type(method.type.returns, substitutions))
                                if method.type.effects - {"Blocking"} and method_name != "new"
                                else self._llvm_type(self._substitute_type(method.type.returns, substitutions)),
                                argument_types,
                            ),
                            name=inherited_name,
                        )
            if not isinstance(function, ir.Function):
                raise self._error(f"Missing vtable method '{class_name}.{method_name}'")
            selected = owner_symbol.methods.get(method_name) if owner_symbol is not None else None
            if (
                effect_slot
                and selected is not None
                and not selected.is_static
                and not selected.type.effects - {"Blocking"}
            ):
                inherited = self._effectful_base_method_contract(source_name, method_name)
                if inherited is not None:
                    source_symbol = self._class_symbol_by_name(source_name)
                    contract_owner = next(
                        base_name
                        for base_name in source_symbol.mro[1:]
                        if (base := self._class_mro_symbol(source_symbol, base_name)) is not None
                        and base.methods.get(method_name) is inherited
                    )
                    substitutions = self._mro_substitutions(source_name, class_bindings).get(contract_owner, {})
                    if method_suffix and inherited.type_parameters:
                        arguments = next(
                            (
                                tuple(call.metadata["resolved_type_arguments"])
                                for call in self._nodes(self._ast)
                                if call.type == ASTType.CALL_EXPRESSION
                                and call.value == method_name
                                and call.metadata.get("resolved_type_arguments")
                                and self._specialized_function_suffix(tuple(call.metadata["resolved_type_arguments"]))
                                == method_suffix
                            ),
                            next(
                                (
                                    arguments
                                    for arguments in self._analysis.get("module_class_method_specializations", {})
                                    .get(source_name, {})
                                    .get(method_name, ())
                                    if self._specialized_function_suffix(arguments) == method_suffix
                                ),
                                (),
                            ),
                        )
                        if arguments:
                            substitutions = {
                                **substitutions,
                                **dict(zip(inherited.type_parameters, arguments, strict=True)),
                            }
                    contract_return = self._substitute_type(inherited.type.returns, substitutions)
                    function = self._emit_pure_effect_override_adapter(
                        function, contract_return, class_name, method_key
                    )
            if named:
                values.append(self._vtable_method_key(key))
            values.append(function.bitcast(byte_pointer))
        values.extend([ir.Constant(byte_pointer, None)] * (len(vtable_type.elements) - len(values)))
        global_value = self._vtable_globals[class_name]
        global_value.initializer = ir.Constant(vtable_type, values)

    def _emit_class_destructor(self, class_name: str, class_type: ir.IdentifiedStructType) -> None:
        """Emit a destructor that releases managed class fields."""
        pointer_type = ir.IntType(8).as_pointer()
        function = ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer_type,)), name=f"{class_name}.__destroy"
        )
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        instance = self._builder.bitcast(function.args[0], class_type.as_pointer(), name="instance")
        for field_name, field_type in self._class_field_types[class_name].items():
            pointer = self._builder.gep(
                instance,
                [
                    ir.Constant(ir.IntType(32), 0),
                    ir.Constant(ir.IntType(32), self._class_fields[class_name][field_name] + 3),
                ],
                inbounds=True,
            )
            value = self._builder.load(pointer, name=f"destroy_{field_name}")
            if self._type_ops_contains_complex(field_type):
                self._release_typeops_value(value, field_type)
            else:
                self._release_managed(value, field_type)
        self._builder.ret_void()
