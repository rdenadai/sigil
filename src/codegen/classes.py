"""Class layout, vtable, and method lowering mixin."""

from __future__ import annotations

from dataclasses import replace

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import (
    AssociatedType,
    ArrayType,
    ClassType,
    CollectionType,
    EntryType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    NONE,
    OptionType,
    RangeType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType


class ClassCodegenMixin:
    def _collect_generic_method_specializations(self) -> None:
        """Register global calls made by concrete generic method bodies before lowering methods."""
        junction_specializations = self._analysis.setdefault("module_class_method_specializations", {})
        junction_slot_roots = self._analysis.setdefault("module_class_method_slot_roots", {})
        for call in self._nodes(self._ast):
            for receiver_name, method_name, arguments, _method_owner, slot_root in call.metadata.get(
                "junction_member_method_specializations", ()
            ):
                receiver_symbol = self._class_symbol_by_name(receiver_name) if receiver_name is not None else None
                receiver_class = getattr(receiver_symbol, "name", None) or receiver_name
                if receiver_class is None:
                    continue
                if receiver_symbol is not None and self._analysis["symbols"].get(receiver_class) is not receiver_symbol:
                    receiver_class = receiver_symbol.codegen_name or receiver_class
                method_arguments = tuple(arguments)
                if self._has_type_parameter(method_arguments):
                    continue
                junction_specializations.setdefault(receiver_class, {}).setdefault(method_name, set()).add(
                    method_arguments
                )
                junction_slot_roots.setdefault(receiver_class, {}).setdefault(method_name, {})[method_arguments] = (
                    slot_root or receiver_class
                )
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            source_name = str(node.value)
            symbol = self._analysis["symbols"].get(source_name)
            if symbol is None:
                continue
            class_specializations = {
                tuple(call.metadata["resolved_type_arguments"])
                for call in self._nodes(self._ast)
                if call.type == ASTType.CALL_EXPRESSION
                and call.value == source_name
                and "resolved_type_arguments" in call.metadata
            }
            for type_arguments in class_specializations:
                substitutions = dict(zip(getattr(symbol, "type_parameters", ()), type_arguments, strict=True))
                mro_substitutions = self._mro_substitutions(source_name, substitutions)
                for owner_name in getattr(symbol, "mro", ()) or (source_name,):
                    owner_symbol = self._analysis["symbols"].get(owner_name)
                    if owner_symbol is None:
                        continue
                    owner_bindings = mro_substitutions.get(owner_name, {})
                    for method_name, method_symbol in owner_symbol.methods.items():
                        if not method_symbol.type_parameters:
                            continue
                        method_calls = (
                            call
                            for call in self._nodes(self._ast)
                            if call.type == ASTType.CALL_EXPRESSION
                            and call.value == method_name
                            and call.metadata.get("resolved_method_owner") == owner_name
                        )
                        for call in method_calls:
                            method_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                            if not method_arguments:
                                continue
                            method_substitutions = {
                                **owner_bindings,
                                **dict(zip(method_symbol.type_parameters, method_arguments, strict=True)),
                            }
                            declaration = next(
                                (candidate for candidate in self._ast.get("body", []) if candidate.value == owner_name),
                                None,
                            )
                            member = next(
                                (
                                    candidate
                                    for candidate in (declaration.children if declaration is not None else ())
                                    if candidate.type == ASTType.CLASS_METHOD and candidate.value.fn.name == method_name
                                ),
                                None,
                            )
                            if member is None:
                                continue
                            for nested_call in self._nodes(member):
                                nested_arguments = tuple(nested_call.metadata.get("resolved_type_arguments", ()))
                                nested_signature = nested_call.metadata.get("specialized_signature")
                                if (
                                    nested_call.type != ASTType.CALL_EXPRESSION
                                    or not nested_arguments
                                    or nested_signature is None
                                ):
                                    continue
                                concrete_arguments = tuple(
                                    self._substitute_type(argument, method_substitutions)
                                    for argument in nested_arguments
                                )
                                if any(isinstance(argument, TypeParameterType) for argument in concrete_arguments):
                                    continue
                                self._extra_generic_specializations.setdefault(str(nested_call.value), {})[
                                    concrete_arguments
                                ] = self._substitute_type(nested_signature, method_substitutions)

    def _declare_class_layout(
        self, node: ASTNode, type_arguments: tuple[SemanticType, ...] = ()
    ) -> ir.IdentifiedStructType:
        """Declare class layout and vtable before emitting any class method body."""
        source_name = str(node.value)
        symbol = self._analysis["symbols"].get(node.value)
        class_base_name = getattr(symbol, "codegen_name", None) or source_name
        class_name = (
            self._specialized_class_name(class_base_name, type_arguments) if type_arguments else class_base_name
        )
        if class_name in self._class_fields:
            return self._class_types[class_name]
        substitutions = dict(zip(getattr(symbol, "type_parameters", ()), type_arguments, strict=True))
        class_type = self._class_types[class_name]
        attributes = self._class_layout_attributes(source_name, symbol, substitutions)
        vtable_type = self.module.context.get_identified_type(f"sigil.vtable.{class_name}")
        methods = self._class_method_order(symbol)
        if vtable_type.is_opaque:
            named = any(method.endswith("$effect") for method in methods)
            vtable_type.set_body(
                *([ir.IntType(8).as_pointer()] * (2 * len(methods) + 3 if named else len(methods) + 1))
            )
        if class_type.is_opaque:
            class_type.set_body(
                ir.IntType(64),
                vtable_type.as_pointer(),
                ir.IntType(64),
                *[self._llvm_type(attribute.type) for attribute in attributes.values()],
            )
        self._class_types[class_name] = class_type
        self._vtable_types[class_name] = vtable_type
        self._vtable_slots[class_name] = {name: index + 1 for index, name in enumerate(methods)}
        self._class_fields[class_name] = {name: index for index, name in enumerate(attributes)}
        self._class_field_types[class_name] = {name: attribute.type for name, attribute in attributes.items()}
        self._class_defaults[class_name] = self._class_layout_defaults(source_name, symbol, substitutions)
        for method_name, method in symbol.methods.items():
            if not method.is_abstract or method.is_static or method_name == "new":
                continue
            method_type = self._substitute_type(method.type, substitutions)
            if method.type_parameters:
                for call in self._nodes(self._ast):
                    arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                    signature = call.metadata.get("specialized_signature")
                    if (
                        call.type != ASTType.CALL_EXPRESSION
                        or call.value != method_name
                        or call.metadata.get("resolved_method_owner") != source_name
                        or not arguments
                        or not isinstance(signature, FunctionType)
                    ):
                        continue
                    name = f"{class_name}.{method_name}.{self._specialized_function_suffix(arguments)}"
                    if name not in self.module.globals:
                        ir.Function(
                            self.module,
                            ir.FunctionType(
                                self._effect_outcome_type(signature.returns)
                                if signature.effects - {"Blocking"}
                                else self._llvm_type(signature.returns),
                                [class_type.as_pointer(), *[self._llvm_type(p) for p in signature.parameters[1:]]],
                            ),
                            name=name,
                        )
                continue
            function_type = ir.FunctionType(
                self._effect_outcome_type(method_type.returns)
                if method_type.effects - {"Blocking"}
                else self._llvm_type(method_type.returns),
                [
                    class_type.as_pointer(),
                    *[self._result_payload_llvm_type(parameter) for parameter in method_type.parameters[1:]],
                ],
            )
            ir.Function(self.module, function_type, name=f"{class_name}.{method_name}")
        if not getattr(symbol, "is_abstract", False):
            vtable_global = self.module.globals.get(f"sigil.vtable.{class_name}")
            if vtable_global is None:
                vtable_global = ir.GlobalVariable(self.module, vtable_type, name=f"sigil.vtable.{class_name}")
            vtable_global.global_constant = True
            if self._module_name is None:
                vtable_global.linkage = "internal"
            vtable_global.initializer = ir.Constant(vtable_type, None)
            self._vtable_globals[class_name] = vtable_global
        self._emit_class_destructor(class_name, class_type)
        return class_type

    def _declare_imported_class_layout(
        self, alias: str, symbol: ClassSymbol, type_arguments: tuple[SemanticType, ...] = ()
    ) -> None:
        base_name = symbol.codegen_name or symbol.name
        class_name = self._specialized_class_name(base_name, type_arguments) if type_arguments else base_name
        if class_name in self._class_fields:
            return
        class_type = self._class_types[class_name]
        substitutions = dict(zip(symbol.type_parameters, type_arguments, strict=True))
        self._class_type_substitutions[class_name] = substitutions
        attributes = self._class_layout_attributes(base_name, symbol, substitutions)
        methods = self._class_method_order(symbol)
        vtable_type = self.module.context.get_identified_type(f"sigil.vtable.{class_name}")
        if vtable_type.is_opaque:
            named = any(method.endswith("$effect") for method in methods)
            vtable_type.set_body(
                *([ir.IntType(8).as_pointer()] * (2 * len(methods) + 3 if named else len(methods) + 1))
            )
        if class_type.is_opaque:
            class_type.set_body(
                ir.IntType(64),
                vtable_type.as_pointer(),
                ir.IntType(64),
                *[self._llvm_type(attribute.type) for attribute in attributes.values()],
            )
        self._vtable_types[class_name] = vtable_type
        self._vtable_slots[class_name] = {name: index + 1 for index, name in enumerate(methods)}
        self._class_fields[class_name] = {name: index for index, name in enumerate(attributes)}
        self._class_field_types[class_name] = {name: attribute.type for name, attribute in attributes.items()}
        self._class_defaults[class_name] = self._class_layout_defaults(base_name, symbol, substitutions)
        mro_substitutions = self._mro_substitutions(class_name, substitutions)
        vtable_global = self.module.globals.get(f"sigil.vtable.{class_name}")
        if not isinstance(vtable_global, ir.GlobalVariable):
            vtable_global = ir.GlobalVariable(self.module, vtable_type, name=f"sigil.vtable.{class_name}")
        vtable_global.global_constant = True
        self._vtable_globals[class_name] = vtable_global
        constructor = symbol.methods.get("new")
        factory_return = (
            self._effect_outcome_type(ClassType(class_name))
            if self._constructor_effects(symbol) - {"Blocking"}
            else class_type.as_pointer()
        )
        if constructor is not None:
            parameters = tuple(
                self._substitute_type(parameter, substitutions) for parameter in constructor.type.parameters
            )
            ir.Function(
                self.module,
                ir.FunctionType(
                    factory_return, [self._result_payload_llvm_type(parameter) for parameter in parameters]
                ),
                name=f"{class_name}.new",
            )
        else:
            ir.Function(self.module, ir.FunctionType(factory_return, ()), name=f"{class_name}.new")
        for method_name in methods:
            owner_entry = next(
                (
                    (owner, candidate)
                    for owner in getattr(symbol, "mro", ()) or (symbol.name,)
                    if (candidate := self._class_mro_symbol(symbol, owner)) is not None
                    and method_name in candidate.methods
                ),
                None,
            )
            owner_name, owner_symbol = owner_entry if owner_entry is not None else (None, None)
            if any(
                node.type == ASTType.CLASS_DECLARATION and self._analysis["symbols"].get(node.value) is owner_symbol
                for node in self._ast.get("body", [])
            ):
                continue
            method = owner_symbol.methods.get(method_name) if owner_symbol is not None else None
            if method is None or method.type_parameters:
                continue
            method_substitutions = substitutions if owner_symbol is symbol else mro_substitutions.get(owner_name, {})
            parameters = tuple(
                self._substitute_type(parameter, method_substitutions) for parameter in method.type.parameters
            )
            if not method.is_static and method.type.parameter_names[:1] == ("self",):
                parameters = parameters[1:]
            argument_types = [self._result_payload_llvm_type(parameter) for parameter in parameters]
            owner_class_name = class_name if owner_symbol is symbol else owner_symbol.codegen_name or owner_symbol.name
            owner_type_arguments = tuple(
                method_substitutions[name] for name in owner_symbol.type_parameters if name in method_substitutions
            )
            if owner_type_arguments and owner_symbol is not symbol:
                owner_class_name = self._specialized_class_name(owner_class_name, owner_type_arguments)
            if not method.is_static:
                argument_types.insert(0, self._class_types[owner_class_name].as_pointer())
            function_name = f"{owner_class_name}.{method_name}"
            if not isinstance(self.module.globals.get(function_name), ir.Function):
                ir.Function(
                    self.module,
                    ir.FunctionType(
                        self._effect_outcome_type(self._substitute_type(method.type.returns, method_substitutions))
                        if method.type.effects - {"Blocking"} and method_name != "new"
                        else self._llvm_type(self._substitute_type(method.type.returns, method_substitutions)),
                        argument_types,
                    ),
                    name=function_name,
                )
        for call in self._nodes(self._ast):
            receiver_class = call.metadata.get("receiver_class")
            if call.type != ASTType.CALL_EXPRESSION or receiver_class not in {
                symbol.name,
                symbol.codegen_name,
                class_name,
            }:
                continue
            receiver_type = call.metadata.get("receiver_type")
            if isinstance(receiver_type, GenericType):
                if tuple(receiver_type.arguments) != type_arguments:
                    continue
            elif type_arguments:
                continue
            method_type_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
            signature = call.metadata.get("specialized_signature")
            owner_name = call.metadata.get("resolved_method_owner")
            owner_symbol = symbol if owner_name == symbol.name else symbol.base_symbols.get(owner_name)
            method = owner_symbol.methods.get(str(call.value)) if owner_symbol is not None else None
            if (
                method is None
                or not method.type_parameters
                or not method_type_arguments
                or self._has_type_parameter(method_type_arguments)
                or not isinstance(signature, FunctionType)
            ):
                continue
            owner_class_name = class_name if owner_symbol is symbol else owner_symbol.codegen_name or owner_symbol.name
            owner_method_substitutions = (
                substitutions if owner_symbol is symbol else mro_substitutions.get(owner_name, {})
            )
            owner_type_arguments = tuple(
                owner_method_substitutions[name]
                for name in owner_symbol.type_parameters
                if name in owner_method_substitutions
            )
            if owner_type_arguments and owner_symbol is not symbol:
                owner_class_name = self._specialized_class_name(owner_class_name, owner_type_arguments)
            method_name = f"{owner_class_name}.{call.value}.{self._specialized_function_suffix(method_type_arguments)}"
            if isinstance(self.module.globals.get(method_name), ir.Function):
                continue
            parameters = signature.parameters if method.is_static else signature.parameters[1:]
            argument_types = [self._result_payload_llvm_type(parameter) for parameter in parameters]
            if not method.is_static:
                argument_types.insert(0, self._class_types[owner_class_name].as_pointer())
            ir.Function(
                self.module,
                ir.FunctionType(
                    self._effect_outcome_type(signature.returns)
                    if signature.effects - {"Blocking"}
                    else self._llvm_type(signature.returns),
                    argument_types,
                ),
                name=method_name,
            )

    def _emit_class(self, node: ASTNode, type_arguments: tuple[SemanticType, ...] = ()) -> None:
        """Emit class methods and construction support for a declared class."""
        source_name = str(node.value)
        symbol = self._analysis["symbols"].get(node.value)
        class_base_name = getattr(symbol, "codegen_name", None) or source_name
        class_name = (
            self._specialized_class_name(class_base_name, type_arguments) if type_arguments else class_base_name
        )
        substitutions = dict(zip(getattr(symbol, "type_parameters", ()), type_arguments, strict=True))
        self._class_type_substitutions[class_name] = substitutions
        specialized_inheritance = bool(
            type_arguments or any(isinstance(base_type, GenericType) for base_type in getattr(symbol, "base_types", ()))
        )
        emitted_methods = {member.value.fn.name for member in node.children if member.type == ASTType.CLASS_METHOD}
        if len(symbol.bases) > 1 and not specialized_inheritance:
            for owner_name in reversed(symbol.mro[1:]):
                owner_node = next(
                    (
                        candidate
                        for candidate in self._ast.get("body", [])
                        if candidate.type == ASTType.CLASS_DECLARATION and candidate.value == owner_name
                    ),
                    None,
                )
                if owner_node is None:
                    continue
                for member in owner_node.children:
                    if (
                        member.type == ASTType.CLASS_METHOD
                        and member.value.fn.name != "new"
                        and not member.value.is_abstract
                    ):
                        self._emit_class_method(
                            owner_name,
                            member,
                            layout_name=class_name,
                            function_name=f"{class_name}.__{owner_name}.{member.value.fn.name}",
                        )
        for method_name in self._class_method_order(symbol):
            owner_name = self._method_owner(source_name, method_name)
            if owner_name is None or owner_name == source_name or method_name in emitted_methods:
                continue
            owner_node = next(
                (
                    candidate
                    for candidate in self._ast.get("body", [])
                    if candidate.type == ASTType.CLASS_DECLARATION and candidate.value == owner_name
                ),
                None,
            )
            if owner_node is None or not specialized_inheritance:
                continue
            member = next(
                (
                    candidate
                    for candidate in owner_node.children
                    if candidate.type == ASTType.CLASS_METHOD and candidate.value.fn.name == method_name
                ),
                None,
            )
            if member is None:
                continue
            if method_name == "new":
                continue
            self._emit_class_method(
                owner_name,
                member,
                layout_name=class_name,
                function_name=(
                    f"{class_name}.{method_name}"
                    if specialized_inheritance
                    else f"{class_name}.__{owner_name}.{method_name}"
                ),
                substitutions=self._mro_substitutions(source_name, substitutions).get(owner_name, {}),
            )
        declarations = {
            candidate.value: candidate
            for candidate in self._ast.get("body", [])
            if candidate.type == ASTType.CLASS_DECLARATION
        }
        for owner_name in getattr(symbol, "mro", ()) or (source_name,):
            owner_symbol = self._analysis["symbols"].get(owner_name)
            owner_node = declarations.get(owner_name)
            if owner_symbol is None or owner_node is None:
                continue
            owner_bindings = self._mro_substitutions(source_name, substitutions).get(owner_name, {})
            for member in owner_node.children:
                if member.type != ASTType.CLASS_METHOD:
                    continue
                if member.value.is_abstract:
                    continue
                method = member.value.fn
                if owner_name == source_name and getattr(symbol, "is_abstract", False) and method.name == "new":
                    continue
                method_symbol = owner_symbol.methods.get(method.name)
                if method_symbol is None or not method_symbol.type_parameters:
                    if owner_name == source_name:
                        self._emit_class_method(
                            source_name, member, layout_name=class_name, substitutions=substitutions
                        )
                    continue
                if self._method_owner(source_name, method.name) != owner_name:
                    continue
                method_specializations: set[tuple[SemanticType, ...]] = set()
                for call in self._nodes(self._ast):
                    arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                    receiver_class = call.metadata.get("receiver_class")
                    if (
                        call.type != ASTType.CALL_EXPRESSION
                        or call.value != method.name
                        or receiver_class not in (getattr(symbol, "mro", ()) or (source_name,))
                        or not arguments
                    ):
                        continue
                    if any(isinstance(argument, TypeParameterType) for argument in arguments):
                        continue
                    method_specializations.add(arguments)
                method_specializations.update(
                    self._analysis.get("module_class_method_specializations", {})
                    .get(source_name, {})
                    .get(method.name, ())
                )
                for arguments in method_specializations:
                    method_substitutions = {
                        **owner_bindings,
                        **dict(zip(method_symbol.type_parameters, arguments, strict=True)),
                    }
                    for nested_call in self._nodes(member):
                        nested_arguments = tuple(nested_call.metadata.get("resolved_type_arguments", ()))
                        nested_signature = nested_call.metadata.get("specialized_signature")
                        if (
                            nested_call.type != ASTType.CALL_EXPRESSION
                            or not nested_arguments
                            or nested_signature is None
                        ):
                            continue
                        concrete_arguments = tuple(
                            self._substitute_type(argument, method_substitutions) for argument in nested_arguments
                        )
                        if any(isinstance(argument, TypeParameterType) for argument in concrete_arguments):
                            continue
                        concrete_signature = self._substitute_type(nested_signature, method_substitutions)
                        self._extra_generic_specializations.setdefault(str(nested_call.value), {})[
                            concrete_arguments
                        ] = concrete_signature
                    self._emit_class_method(
                        owner_name,
                        member,
                        layout_name=class_name,
                        substitutions=method_substitutions,
                        function_name=f"{class_name}.{method.name}.{self._specialized_function_suffix(arguments)}",
                    )
        has_required_fields = any(
            self._class_defaults.get(class_name, {}).get(name) is None and not isinstance(field_type, OptionType)
            for name, field_type in self._class_field_types[class_name].items()
            if name in symbol.attributes
        )
        if symbol.methods.get("new") is None and not symbol.is_abstract and not has_required_fields:
            if self._constructor_effects(symbol) - {"Blocking"}:
                self._emit_cps_implicit_constructor(class_name, self._class_types[class_name], symbol)
            elif self._module_name is not None:
                self._emit_implicit_class_constructor(class_name, symbol, substitutions)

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
                    if arguments and not any(isinstance(argument, TypeParameterType) for argument in arguments):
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
        named = any(key.endswith("$effect") for key in self._vtable_slots[class_name])
        if named:
            marker = self.module.globals.get("sigil_vtable_marker")
            if marker is None:
                marker = ir.GlobalVariable(self.module, ir.IntType(8), name="sigil_vtable_marker")
                marker.global_constant = True
            values.append(marker.bitcast(byte_pointer))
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
            owner_type_arguments = tuple(
                owner_bindings[name] for name in getattr(owner_symbol, "type_parameters", ()) if name in owner_bindings
            )
            owner_layout_name = (
                self._specialized_class_name(owner_codegen_name, owner_type_arguments)
                if owner_type_arguments
                else owner_codegen_name
            )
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
                            self._substitute_type(parameter, substitutions) for parameter in method.type.parameters
                        )
                        if not method.is_static and parameters:
                            parameters = parameters[1:]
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
        if named:
            values.append(ir.Constant(byte_pointer, None))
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

    def _class_layout_attributes(
        self, class_name: str, symbol: object, substitutions: dict[str, SemanticType] | None = None
    ) -> dict[str, object]:
        """Collect inherited and direct attributes for a concrete layout."""
        attributes: dict[str, object] = {}
        mro = getattr(symbol, "mro", ()) or (class_name,)
        for owner in reversed(mro):
            owner_symbol = self._class_mro_symbol(symbol, owner)
            if owner_symbol is not None:
                attributes.update(owner_symbol.attributes)
        owner_substitutions = self._mro_substitutions(class_name, substitutions or {})
        attributes = {
            name: replace(attribute, type=self._substitute_type(attribute.type, owner_substitutions.get(owner, {})))
            for owner in reversed(mro)
            for name, attribute in self._class_mro_symbol(symbol, owner).attributes.items()
        }
        return attributes

    def _mro_substitutions(
        self, class_name: str, substitutions: dict[str, SemanticType]
    ) -> dict[str, dict[str, SemanticType]]:
        """Compose concrete type arguments across every generic MRO edge."""
        source_name = self._class_source_name(class_name)
        result: dict[str, dict[str, SemanticType]] = {source_name: dict(substitutions)}
        symbol = self._symbol_by_codegen_name(class_name.split(".", 1)[0])
        if symbol is None:
            symbol = self._analysis["symbols"].get(source_name)
        if symbol is None:
            return {}
        for owner in getattr(symbol, "mro", ()):
            owner_symbol = self._class_mro_symbol(symbol, owner)
            owner_bindings = result.get(owner, {})
            if owner_symbol is None:
                continue
            for index, base_name in enumerate(owner_symbol.bases):
                if index >= len(owner_symbol.base_types):
                    continue
                base_type = self._substitute_type(owner_symbol.base_types[index], owner_bindings)
                base_symbol = self._class_mro_symbol(owner_symbol, base_name)
                if isinstance(base_type, GenericType) and base_symbol is not None:
                    result[base_name] = dict(zip(base_symbol.type_parameters, base_type.arguments, strict=True))
                else:
                    result.setdefault(base_name, {})
        return result

    def _class_source_name(self, class_name: str) -> str:
        base_name = class_name.split("[", 1)[0]
        return self._class_source_names.get(base_name, base_name)  # type: ignore[attr-defined]

    def _class_layout_defaults(
        self, class_name: str, symbol: object, substitutions: dict[str, SemanticType] | None = None
    ) -> dict[str, ASTNode]:
        """Collect inherited field default expressions for a class layout."""
        defaults: dict[str, ASTNode] = {}
        mro = getattr(symbol, "mro", ()) or (class_name,)
        declarations = {
            node.value: node for node in self._ast.get("body", []) if node.type == ASTType.CLASS_DECLARATION
        }
        for owner in reversed(mro):
            owner_symbol = self._class_mro_symbol(symbol, owner)
            class_node = declarations.get(owner) or getattr(owner_symbol, "declaration", None)
            if class_node is None:
                continue
            for member in class_node.children:
                if member.type != ASTType.CLASS_ATTRIBUTE or not member.children:
                    continue
                field_name = member.value.name
                default = member.children[0]
                if default.type == ASTType.NONE_LITERAL and default.token is None:
                    defaults.pop(field_name, None)
                else:
                    defaults[field_name] = default
        return defaults

    @staticmethod
    def _substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType:
        if isinstance(semantic_type, (TypeParameterType, AssociatedType)):
            return substitutions.get(semantic_type.name, semantic_type)
        if isinstance(semantic_type, ArrayType):
            return ArrayType(
                ClassCodegenMixin._substitute_type(semantic_type.element, substitutions), semantic_type.length
            )
        if isinstance(semantic_type, CollectionType):
            return CollectionType(
                semantic_type.name.split("[", 1)[0],
                ClassCodegenMixin._substitute_type(semantic_type.element, substitutions),
            )
        if isinstance(semantic_type, MapType):
            return MapType(
                ClassCodegenMixin._substitute_type(semantic_type.key, substitutions),
                ClassCodegenMixin._substitute_type(semantic_type.value, substitutions),
            )
        if isinstance(semantic_type, JunctionType):
            return JunctionType(
                semantic_type.mode,
                tuple(ClassCodegenMixin._substitute_type(member, substitutions) for member in semantic_type.members),
            )
        if isinstance(semantic_type, OptionType):
            return OptionType(ClassCodegenMixin._substitute_type(semantic_type.inner, substitutions))
        if isinstance(semantic_type, ResultType):
            return ResultType(
                ClassCodegenMixin._substitute_type(semantic_type.success, substitutions),
                ClassCodegenMixin._substitute_type(semantic_type.error, substitutions),
            )
        if isinstance(semantic_type, IteratorType):
            return IteratorType(ClassCodegenMixin._substitute_type(semantic_type.element, substitutions))
        if isinstance(semantic_type, EntryType):
            return EntryType(
                ClassCodegenMixin._substitute_type(semantic_type.elements[0], substitutions),
                ClassCodegenMixin._substitute_type(semantic_type.elements[1], substitutions),
            )
        if isinstance(semantic_type, TupleType):
            return TupleType(
                tuple(ClassCodegenMixin._substitute_type(item, substitutions) for item in semantic_type.elements),
                semantic_type.variadic,
            )
        if isinstance(semantic_type, RangeType):
            return RangeType(
                ClassCodegenMixin._substitute_type(semantic_type.element, substitutions), semantic_type.inclusive
            )
        if isinstance(semantic_type, UnionType):
            return UnionType(
                tuple(ClassCodegenMixin._substitute_type(item, substitutions) for item in semantic_type.members)
            )
        if isinstance(semantic_type, FunctionType):
            return FunctionType(
                semantic_type.name,
                tuple(ClassCodegenMixin._substitute_type(item, substitutions) for item in semantic_type.parameters),
                ClassCodegenMixin._substitute_type(semantic_type.returns, substitutions),
                semantic_type.parameter_names,
                semantic_type.defaults,
                semantic_type.effects,
                semantic_type.default_effects,
            )
        if isinstance(semantic_type, GenericType):
            return GenericType(
                semantic_type.base,
                tuple(
                    ClassCodegenMixin._substitute_type(argument, substitutions) for argument in semantic_type.arguments
                ),
                tuple(
                    (name, ClassCodegenMixin._substitute_type(value, substitutions))
                    for name, value in semantic_type.associated_bindings
                ),
            )
        return semantic_type

    def _emit_other_base_defaults(
        self,
        concrete_name: str,
        initialized: set[str],
    ) -> None:
        """Initialize defaults owned by uninitialized base classes."""
        for field_name, field_type in self._class_field_types[concrete_name].items():
            if field_name in self._analysis["symbols"][concrete_name].attributes or field_name in initialized:
                continue
            default = self._class_defaults.get(concrete_name, {}).get(field_name)
            if default is None and not isinstance(field_type, OptionType):
                continue
            field_pointer = self._builder.gep(
                self._builder.load(self._locals["self"], name="self"),
                [
                    ir.Constant(ir.IntType(32), 0),
                    ir.Constant(ir.IntType(32), self._class_fields[concrete_name][field_name] + 3),
                ],
                inbounds=True,
            )
            self._builder.store(
                self._emit_expression(
                    default or ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None), field_type
                ),
                field_pointer,
            )

    def _emit_constructor_owner(
        self,
        concrete_name: str,
        owner_index: int,
        values: dict[str | tuple[str, str], ASTNode],
    ) -> None:
        """Emit one owner constructor in a concrete class chain."""
        source_name = self._class_source_name(concrete_name)
        mro = self._analysis["symbols"][source_name].mro
        if owner_index in self._constructor_executed:
            return
        self._constructor_executed.add(owner_index)
        owner_name = mro[owner_index]
        owner = self._analysis["symbols"][owner_name]
        owner_substitutions = self._mro_substitutions(source_name, self._type_substitutions).get(owner_name, {})
        constructor = owner.methods.get("new") if hasattr(owner, "methods") else None
        if constructor is None:
            initialized = self._constructor_initialized_fields
            self._emit_other_base_defaults(concrete_name, initialized)
            return

        declaration = constructor.declaration.value.fn
        previous_class = self._current_class
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        previous_index = self._constructor_owner_index
        previous_inline = self._constructor_inline
        previous_values = self._constructor_values
        previous_exit = self._constructor_inline_exit
        self._current_class = source_name
        self._constructor_owner_index = owner_index
        self._constructor_inline = True
        self._constructor_values = values
        self._constructor_inline_exit = self._builder.function.append_basic_block("constructor_inline_exit")
        self._locals = dict(previous_locals)
        self._local_semantic_types = dict(previous_types)
        parameters = (
            declaration.params[1:]
            if declaration.params and declaration.params[0].name == "self"
            else declaration.params
        )
        parameter_types = (
            tuple(
                self._substitute_type(parameter, owner_substitutions) for parameter in constructor.type.parameters[1:]
            )
            if declaration.params and declaration.params[0].name == "self"
            else tuple(
                self._substitute_type(parameter, owner_substitutions) for parameter in constructor.type.parameters
            )
        )
        parameter_locals = self._locals
        parameter_slots = []
        for parameter, parameter_type in zip(parameters, parameter_types, strict=True):
            value = values.get((owner_name, parameter.name)) or values.get(parameter.name)
            # A supplied argument belongs to the caller, whose names the parameters must not hide.
            self._locals = parameter_locals if value is None else previous_locals
            value = value or parameter.default or self._class_defaults.get(owner_name, {}).get(parameter.name)
            if value is None:
                value = ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
            argument = self._widen_scalar(value, self._emit_expression(value, parameter_type), parameter_type)
            argument = self._own_expression_result(value, argument, parameter_type)
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            parameter_slots.append((slot, parameter_type))
            parameter_locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
        self._locals = parameter_locals
        previous_substitutions = self._type_substitutions
        self._type_substitutions = owner_substitutions
        try:
            emitted_return = self._emit_function_block(constructor.declaration.children, f"{owner_name}.new")
        finally:
            self._type_substitutions = previous_substitutions
        if not emitted_return and self._builder.block.terminator is None:
            self._builder.branch(self._constructor_inline_exit)
        self._builder.position_at_end(self._constructor_inline_exit)
        for slot, parameter_type in parameter_slots:
            self._release_expression_temporary(self._builder.load(slot), parameter_type)
        self._locals = previous_locals
        self._local_semantic_types = previous_types
        self._current_class = previous_class
        self._constructor_owner_index = previous_index
        self._constructor_inline = previous_inline
        self._constructor_values = previous_values
        self._constructor_inline_exit = previous_exit

    def _emit_constructor_chain(
        self, concrete_name: str, owner_index: int, values: dict[str | tuple[str, str], ASTNode]
    ) -> None:
        """Emit remaining constructors in concrete MRO order."""
        source_name = self._class_source_name(concrete_name)
        for index in range(owner_index, len(self._analysis["symbols"][source_name].mro)):
            self._emit_constructor_owner(concrete_name, index, values)

    def _emit_class_method(
        self,
        class_name: str,
        node: ASTNode,
        *,
        layout_name: str | None = None,
        function_name: str | None = None,
        substitutions: dict[str, SemanticType] | None = None,
    ) -> None:
        """Emit LLVM for a class method or constructor body."""
        declaration = node.value.fn
        layout_name = layout_name or class_name
        self._current_class = self._class_source_name(layout_name)
        class_type = self._class_types[layout_name]
        is_static = node.value.is_static
        is_constructor = declaration.name == "new"
        parameters = (
            declaration.params[1:]
            if not is_static and declaration.params and declaration.params[0].name == "self"
            else declaration.params
        )
        symbol_name = self._class_source_name(class_name)
        symbol = self._analysis["symbols"][symbol_name].methods[declaration.name]
        method_types = (
            tuple(self._substitute_type(parameter, substitutions or {}) for parameter in symbol.type.parameters[1:])
            if not is_static and declaration.params and declaration.params[0].name == "self"
            else tuple(self._substitute_type(parameter, substitutions or {}) for parameter in symbol.type.parameters)
        )
        argument_types = [self._result_payload_llvm_type(parameter) for parameter in method_types]
        if not is_static:
            argument_types.insert(0, class_type.as_pointer())
        semantic_return = self._substitute_type(symbol.type.returns, substitutions or {})
        constructor_signature = (
            replace(
                self._substitute_type(symbol.type, substitutions or {}),
                effects=self._constructor_effects(self._analysis["symbols"][symbol_name]),
            )
            if is_constructor
            else None
        )
        effectful_constructor = is_constructor and bool(constructor_signature.effects - {"Blocking"})
        return_type = (
            self._effect_outcome_type(ClassType(layout_name))
            if effectful_constructor
            else class_type.as_pointer()
            if is_constructor
            else self._effect_outcome_type(semantic_return)
            if symbol.type.effects - {"Blocking"}
            else self._llvm_type(semantic_return)
        )
        function_type = ir.FunctionType(return_type, argument_types)
        function_name = function_name or (
            f"{layout_name}.__construct" if is_constructor else f"{layout_name}.{declaration.name}"
        )
        function = ir.Function(self.module, function_type, name=function_name)
        if effectful_constructor:
            previous_substitutions = self._type_substitutions
            self._type_substitutions = substitutions or {}
            try:
                if not self._emit_cps_constructor_entry(node, function, constructor_signature, class_name, layout_name):
                    raise self._error("Continuation lowering requires a supported effectful constructor body")
            finally:
                self._type_substitutions = previous_substitutions
            self._emit_constructor_factory(layout_name, class_type, function, method_types)
            return
        if not is_constructor and symbol.type.effects - {"Blocking"}:
            signature = self._substitute_type(symbol.type, substitutions or {})
            if (
                not is_static
                and declaration.params
                and declaration.params[0].name == "self"
                and isinstance(signature, FunctionType)
            ):
                signature = FunctionType(
                    signature.name,
                    (ClassType(layout_name), *signature.parameters[1:]),
                    signature.returns,
                    signature.parameter_names,
                    signature.defaults,
                    signature.effects,
                    signature.default_effects,
                )
            previous_substitutions = self._type_substitutions
            previous_owner_index = self._method_owner_index
            layout_source = self._class_source_name(layout_name)
            self._method_owner_index = self._analysis["symbols"][layout_source].mro.index(class_name.split(".", 1)[0])
            self._type_substitutions = substitutions or {}
            try:
                references = list(self._nodes(node.children))
                for statement in node.children:
                    if statement.type == ASTType.TRY_STATEMENT:
                        references.extend(self._nodes(statement.value))
                if is_static or not any(
                    child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS} and child.value in {"self", "super"}
                    for child in references
                ):
                    method_signature = (
                        signature
                        if is_static
                        else replace(
                            signature,
                            parameters=method_types,
                            parameter_names=tuple(parameter.name for parameter in parameters),
                            defaults=signature.defaults[1:],
                            default_effects=signature.default_effects[1:],
                        )
                    )
                    source = ASTNode(
                        ASTType.FUNCTION_DECLARATION,
                        replace(declaration, params=list(parameters)),
                        node.children,
                        node.token,
                    )
                    if self._emit_simple_effect_entry(source, function, method_signature):
                        return
                else:
                    source = ASTNode(ASTType.FUNCTION_DECLARATION, declaration, node.children, node.token)
                    if self._emit_scalar_expression_entry(source, function, signature, argument_offset=0):
                        return
                    if self._emit_linear_cps_entry(source, function, signature, argument_offset=0):
                        return
            finally:
                self._type_substitutions = previous_substitutions
                self._method_owner_index = previous_owner_index
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = is_constructor
        self.__dict__["_current_return_type"] = self._substitute_type(symbol.type.returns, substitutions or {})
        layout_source = self._class_source_name(layout_name)
        layout_mro = self._analysis["symbols"][layout_source].mro
        self._method_owner_index = layout_mro.index(class_name.split(".", 1)[0])
        self._constructor_executed = {0} if is_constructor else set()
        self._constructor_initialized_fields = {
            name
            for name, field_type in self._class_field_types[layout_name].items()
            if name in self._class_defaults.get(layout_name, {}) or isinstance(field_type, OptionType)
        }
        argument_offset = 0
        if is_constructor:
            self_slot = self._builder.alloca(class_type.as_pointer(), name="self_slot")
            self._builder.store(function.args[0], self_slot)
            self._locals["self"] = self_slot
            self._local_semantic_types["self"] = ClassType(layout_name)
            argument_offset = 1
            for field_name, field_type in self._class_field_types[layout_name].items():
                default = self._class_defaults.get(layout_name, {}).get(field_name)
                if default is None and not isinstance(field_type, OptionType):
                    continue
                field_index = self._class_fields[layout_name][field_name] + 3
                field_pointer = self._builder.gep(
                    function.args[0],
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)],
                    inbounds=True,
                )
                default_node = default or ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
                value = self._emit_expression(default_node, field_type)
                value, _ = self._retype_junction_value(default_node, value, field_type)
                if self._type_ops_contains_complex(field_type):
                    source = value
                    value = self._acquire_value(value, field_type)  # type: ignore[attr-defined]
                    if self._is_raw_typeops_literal(default_node):
                        self._release_raw_typeops_argument(default_node, source, field_type)
                else:
                    self._forget_expression_temporary(value)  # type: ignore[attr-defined]
                self._builder.store(value, field_pointer)
            effective = [child for child in node.children if child.type != ASTType.NEWLINE]
            has_explicit_super = bool(
                effective and effective[0].type == ASTType.CALL_EXPRESSION and effective[0].value == "super"
            )
            if len(self._analysis["symbols"][symbol_name].mro) > 1 and not has_explicit_super:
                self._emit_constructor_chain(class_name, 1, {})
        elif not is_static:
            self_slot = self._builder.alloca(class_type.as_pointer(), name="self")
            self._builder.store(function.args[0], self_slot)
            self._locals["self"] = self_slot
            self._local_semantic_types["self"] = ClassType(layout_name)
            self._retain_managed(function.args[0], ClassType(class_name))
            self._track_managed_local(self_slot, ClassType(class_name))
            argument_offset = 1
        for parameter, argument, parameter_type in zip(
            parameters, function.args[argument_offset:], method_types, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            value = argument
            if self._type_ops_contains_complex(parameter_type):
                value = self._acquire_value(value, parameter_type)  # type: ignore[attr-defined]
            self._builder.store(value, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
            if not self._type_ops_contains_complex(parameter_type):
                self._retain_managed(argument, parameter_type)
            self._track_managed_local(slot, parameter_type)
        previous_substitutions = self._type_substitutions
        previous_effect_signature = getattr(self, "_current_effect_signature", None)
        self.__dict__["_current_effect_signature"] = (
            signature if not is_constructor and symbol.type.effects - {"Blocking"} else None
        )
        self._type_substitutions = substitutions or {}
        try:
            emitted_return = self._emit_function_block(node.children, f"{class_name}.{declaration.name}")
        finally:
            self._type_substitutions = previous_substitutions
            self.__dict__["_current_effect_signature"] = previous_effect_signature
        if not emitted_return:
            if is_constructor:
                self._release_lists()
                self._builder.ret(self._builder.load(self._locals["self"], name="implicit_self"))
            elif self._current_return_type == NONE:
                self._release_lists()
                if symbol.type.effects - {"Blocking"}:
                    outcome_type = self._effect_outcome_type(NONE)
                    outcome = self._builder.insert_value(
                        ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 0), 0
                    )
                    self._builder.ret(self._builder.insert_value(outcome, ir.Constant(ir.IntType(8), 0), 1))
                else:
                    self._builder.ret_void()
            else:
                raise self._error(f"Method '{class_name}.{declaration.name}' has no supported return")
        if is_constructor:
            self._emit_constructor_factory(layout_name, class_type, function, method_types)

    def _emit_constructor_factory(self, class_name, class_type, initializer, parameter_types) -> None:
        """Emit a constructor factory that allocates and initializes an instance."""
        return_type = initializer.function_type.return_type
        factory = ir.Function(
            self.module,
            ir.FunctionType(return_type, [self._result_payload_llvm_type(parameter) for parameter in parameter_types]),
            name=f"{class_name}.new",
        )
        self._builder = ir.IRBuilder(factory.append_basic_block("entry"))
        malloc_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(64),))
        malloc = self.module.globals.get("malloc") or ir.Function(self.module, malloc_type, name="malloc")
        class_size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(class_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
            ir.IntType(64),
        )
        raw = self._builder.call(malloc, (class_size,), name="class_alloc")
        instance = self._builder.bitcast(raw, class_type.as_pointer(), name="class")
        self._builder.store(
            ir.Constant(ir.IntType(64), 1),
            self._builder.gep(
                instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True
            ),
        )
        self._builder.store(
            self._vtable_globals[class_name],
            self._builder.gep(
                instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True
            ),
        )
        class_id = self.module.globals.get("sigil_class_new_id") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(64), ()), name="sigil_class_new_id"
        )
        self._builder.store(
            self._builder.call(class_id, ()),
            self._builder.gep(
                instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)], inbounds=True
            ),
        )
        if return_type != class_type.as_pointer():
            for field_name, field_type in self._class_field_types[class_name].items():
                index = self._class_fields[class_name][field_name] + 3
                slot = self._builder.gep(instance, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)))
                self._builder.store(ir.Constant(self._llvm_type(field_type), None), slot)
        arguments = [instance, *list(factory.args)]
        result = self._builder.call(initializer, arguments, name="construct")
        if return_type != class_type.as_pointer():
            self._release_managed(instance, ClassType(class_name))
        self._builder.ret(result)

    def _method_owner(self, class_name: str, method_name: str) -> str | None:
        """Find the first MRO owner defining a method."""
        source_name = self._class_source_name(class_name)
        symbol = self._analysis["symbols"].get(source_name) or self._symbol_by_codegen_name(class_name)
        if symbol is None:
            return None
        for owner in symbol.mro or (class_name, *symbol.bases):
            owner_symbol = self._class_mro_symbol(symbol, owner)
            if owner_symbol is not None and method_name in owner_symbol.methods:
                return owner
        return None

    def _specialized_function_suffix(self, type_arguments: tuple[SemanticType, ...]) -> str:
        return ".".join(self._mangle_type_argument(argument) for argument in type_arguments)
