"""Class layouts, their method declarations, and the type arguments of generic classes."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, overload

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    SemanticType,
    substitute_type,
)
from src.parser.schema import ASTNode, ASTType


def explicit_parameters(signature: FunctionType) -> tuple:
    """Return the parameters after the receiver; a method declared without `self` does not list it."""
    return signature.parameters[1:] if signature.parameter_names[:1] == ("self",) else signature.parameters


class ClassLayoutMixin:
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
                    owner_symbol = self._local_owner(symbol, owner_name)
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
                                if self._has_type_parameter(concrete_arguments):  # type: ignore[attr-defined]
                                    continue
                                self._register_generic_specialization(  # type: ignore[attr-defined]
                                    str(nested_call.value),
                                    concrete_arguments,
                                    self._substitute_type(nested_signature, method_substitutions),
                                )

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
                                [
                                    class_type.as_pointer(),
                                    *[self._llvm_type(p) for p in explicit_parameters(signature)],
                                ],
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
                    *[self._result_payload_llvm_type(parameter) for parameter in explicit_parameters(method_type)],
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
            # A method declared without `self` still takes the receiver, but its signature does not list it.
            method_parameters = (
                signature.parameters[1:] if signature.parameter_names[:1] == ("self",) else signature.parameters
            )
            argument_types = [self._result_payload_llvm_type(parameter) for parameter in method_parameters]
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
                base_name = symbol.name_of_base(base_symbol) if base_symbol is not None else base_name
                if isinstance(base_type, GenericType) and base_symbol is not None:
                    result[base_name] = dict(zip(base_symbol.type_parameters, base_type.arguments, strict=True))
                else:
                    result.setdefault(base_name, {})
        return result

    def _local_owner(self: Any, symbol: Any, owner_name: str) -> ClassSymbol | None:
        """Return a base that this module declares; an imported base may have the name of an unrelated local class."""
        owner = self._class_mro_symbol(symbol, owner_name)
        return owner if owner is not None and self._analysis["symbols"].get(owner_name) is owner else None

    def _owner_layout_name(self: Any, class_name: str, owner_name: str, owner: ClassSymbol) -> str:
        """Name the layout of a base of a concrete class; an import may give the base another name there."""
        name = owner.codegen_name or owner.name
        bindings = self._mro_substitutions(class_name, self._class_type_substitutions.get(class_name, {}))
        arguments = tuple(bindings.get(owner_name, {}).get(parameter) for parameter in owner.type_parameters)
        return self._specialized_class_name(name, arguments) if arguments else name

    def _default_bindings(self: Any, layout_name: str, field_name: str) -> dict[str, SemanticType]:
        """Return the type arguments of the class that declares a field, for its default value."""
        symbol = self._class_symbol_by_name(layout_name.split(".", 1)[0])
        own = self._class_type_substitutions.get(layout_name, {})
        for owner_name in getattr(symbol, "mro", ()):
            owner = self._class_mro_symbol(symbol, owner_name)
            if owner is not None and field_name in owner.attributes:
                return self._mro_substitutions(layout_name, own).get(owner_name, {})
        return own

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
            local = declarations.get(owner) if self._local_owner(symbol, owner) is not None else None
            class_node = local or getattr(owner_symbol, "declaration", None)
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

    @overload
    @staticmethod
    def _substitute_type(semantic_type: FunctionType, substitutions: dict[str, SemanticType]) -> FunctionType: ...

    @overload
    @staticmethod
    def _substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType: ...

    @staticmethod
    def _substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType:
        return substitute_type(semantic_type, substitutions)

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
