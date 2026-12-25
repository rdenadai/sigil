"""Class method bodies and constructors."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from llvmlite import ir

from src.analyzer.generators import GENERATOR_BODY_RESULT
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    NONE,
    OptionType,
    SemanticType,
    TaskType,
)
from src.codegen.contracts import place_of, split_contract
from src.parser.schema import ASTNode, ASTType
from src.specialization.base_fields import calls_super, has_several_bases


# Without parts, these do not name the object.
_LITERALS = {
    ASTType.BOOLEAN_LITERAL,
    ASTType.NUMBER_LITERAL,
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.NONE_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.MAP_LITERAL,
}


@dataclass(slots=True)
class DeclaredMethod:
    """A class method whose LLVM functions exist, but not yet their bodies."""

    # The name of the declaring class in the method resolution order of the layout.
    class_name: str
    owner: Any
    node: ASTNode
    layout_name: str
    substitutions: dict[str, SemanticType]
    method_types: tuple[SemanticType, ...]
    semantic_return: SemanticType
    constructor_signature: FunctionType | None
    function: ir.Function
    # The function that returns the cold Task of an async method.
    task_factory: ir.Function | None


class ClassMethodMixin:
    _in_task_body: bool

    def _emit_classes(self: Any) -> None:
        """Emit every class of the module. A body may use any of them, so every declaration comes first."""
        methods: list[DeclaredMethod] = []
        classes = []
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            symbol = self._analysis["symbols"].get(node.value)
            generic = bool(getattr(symbol, "type_parameters", ()))
            for type_arguments in self._class_specializations(node.value) if generic else [()]:
                methods.extend(self._declare_class_methods(node, type_arguments))
                classes.append((node, type_arguments))
        for node, type_arguments in classes:
            self._emit_default_constructor(node, type_arguments)
        for method in methods:
            self._emit_class_method(method)

    def _declare_class_methods(
        self, node: ASTNode, type_arguments: tuple[SemanticType, ...] = ()
    ) -> list[DeclaredMethod]:
        """Declare the methods and the constructor of a class, or of one specialization of it."""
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
        methods: list[DeclaredMethod] = []
        several_bases = has_several_bases(symbol)
        for owner_name in symbol.mro[1:] if several_bases else ():
            owner = self._class_mro_symbol(symbol, owner_name)  # type: ignore[attr-defined]
            bindings = self._mro_substitutions(class_name, substitutions).get(owner_name, {})  # type: ignore[attr-defined]
            for method in owner.methods.values() if owner is not None else ():
                # The next method of a `super` call depends on the class of the object.
                if not calls_super(method):
                    continue
                generic = bool(method.type_parameters)
                for arguments in self._generic_method_arguments(symbol, method.name, owner) if generic else [()]:  # type: ignore[attr-defined]
                    suffix = self._specialized_function_suffix(arguments) if generic else ""  # type: ignore[attr-defined]
                    methods.append(
                        self._declare_class_method(
                            owner_name,
                            method.declaration,
                            owner=owner,
                            layout_name=class_name,
                            function_name=self._cooperative_method_name(class_name, owner_name, method.name, suffix),  # type: ignore[attr-defined]
                            substitutions={**bindings, **dict(zip(method.type_parameters, arguments, strict=True))},
                        )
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
            if several_bases or not specialized_inheritance or self._local_owner(symbol, owner_name) is None:  # type: ignore[attr-defined]
                continue
            if owner_node is None:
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
            methods.append(
                self._declare_class_method(
                    owner_name,
                    member,
                    layout_name=class_name,
                    function_name=f"{class_name}.{method_name}",
                    substitutions=self._mro_substitutions(source_name, substitutions).get(owner_name, {}),
                )
            )
        declarations = {
            candidate.value: candidate
            for candidate in self._ast.get("body", [])
            if candidate.type == ASTType.CLASS_DECLARATION
        }
        for owner_name in getattr(symbol, "mro", ()) or (source_name,):
            owner_symbol = self._local_owner(symbol, owner_name)  # type: ignore[attr-defined]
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
                        methods.append(
                            self._declare_class_method(
                                source_name, member, layout_name=class_name, substitutions=substitutions
                            )
                        )
                    continue
                if self._method_owner(source_name, method.name) != owner_name:
                    continue
                for arguments in self._generic_method_arguments(symbol, method.name):  # type: ignore[attr-defined]
                    method_substitutions = {
                        **owner_bindings,
                        **dict(zip(method_symbol.type_parameters, arguments, strict=True)),
                    }
                    # The module graph already has these requests, by module and not only by name.
                    for nested_call in () if "generic_method_arguments" in self._analysis else self._nodes(member):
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
                        if self._has_type_parameter(concrete_arguments):  # type: ignore[attr-defined]
                            continue
                        concrete_signature = self._substitute_type(nested_signature, method_substitutions)
                        self._register_generic_specialization(  # type: ignore[attr-defined]
                            str(nested_call.value), concrete_arguments, concrete_signature
                        )
                    methods.append(
                        self._declare_class_method(
                            owner_name,
                            member,
                            layout_name=class_name,
                            substitutions=method_substitutions,
                            function_name=f"{class_name}.{method.name}.{self._specialized_function_suffix(arguments)}",
                        )
                    )
        return methods

    def _emit_default_constructor(self: Any, node: ASTNode, type_arguments: tuple[SemanticType, ...]) -> None:
        symbol = self._analysis["symbols"][node.value]
        class_name = symbol.codegen_name or symbol.name
        if type_arguments:
            class_name = self._specialized_class_name(class_name, type_arguments)
        required = {
            name
            for name, field_type in self._class_field_types[class_name].items()
            if self._class_defaults.get(class_name, {}).get(name) is None and not isinstance(field_type, OptionType)
        }
        if symbol.methods.get("new") is None and not symbol.is_abstract and not symbol.attributes.keys() & required:
            if self._constructor_effects(symbol) - {"Blocking"}:
                self._emit_cps_implicit_constructor(class_name, self._class_types[class_name], symbol)
            elif self._module_name is not None and not required:
                substitutions = dict(zip(symbol.type_parameters, type_arguments, strict=True))
                self._emit_implicit_class_constructor(class_name, symbol, substitutions)

    def _emit_other_base_defaults(
        self,
        layout_name: str,
        initialized: set[str],
    ) -> None:
        """Initialize defaults owned by uninitialized base classes."""
        own_attributes = self._analysis["symbols"][self._class_source_name(layout_name)].attributes  # type: ignore[attr-defined]
        for field_name, field_type in self._class_field_types[layout_name].items():
            if field_name in own_attributes or field_name in initialized:
                continue
            default = self._class_defaults.get(layout_name, {}).get(field_name)
            if default is None and not isinstance(field_type, OptionType):
                continue
            receiver = self._builder.load(self._locals["self"], name="self")
            self._store_field_default(receiver, layout_name, field_name, field_type)

    def _store_field_default(
        self: Any, receiver: ir.Value, layout_name: str, field_name: str, field_type: SemanticType
    ) -> None:
        """Evaluate the default of a field for one object, which owns the value; a field without one gets None."""
        field_pointer = self._builder.gep(
            receiver,
            [
                ir.Constant(ir.IntType(32), 0),
                ir.Constant(ir.IntType(32), self._class_fields[layout_name][field_name] + 3),
            ],
            inbounds=True,
        )
        default = self._class_defaults.get(layout_name, {}).get(field_name) or ASTNode(ASTType.NONE_LITERAL, None)
        previous_substitutions = self._type_substitutions
        previous = self._locals, self._local_semantic_types, self._default_values
        previous_class, previous_index = self._current_class, self._method_owner_index
        self._type_substitutions = self._default_bindings(layout_name, field_name)
        if default.children or default.type not in _LITERALS:
            # The default can use the object that it is for, and `super` follows the class that declares the field.
            slot = self._entry_alloca(receiver.type, "self")
            self._builder.store(receiver, slot)
            self._locals = {**self._locals, "self": slot}
            self._local_semantic_types = {**self._local_semantic_types, "self": ClassType(layout_name)}
            self._default_values = {name: value for name, value in self._default_values.items() if name != "self"}
            self._current_class = self._class_source_name(layout_name)
            self._method_owner_index = self._default_owner_index(layout_name, field_name)
        try:
            value = self._emit_expression(default, field_type)
            value, retyped = self._retype_junction_value(default, value, field_type)
            if retyped:
                self._forget_expression_temporary(value)
            else:
                value = self._own_expression_result(default, value, field_type)
        finally:
            self._type_substitutions = previous_substitutions
            self._locals, self._local_semantic_types, self._default_values = previous
            self._current_class, self._method_owner_index = previous_class, previous_index
        self._builder.store(value, field_pointer)

    def _emit_constructor_owner(
        self,
        concrete_name: str,
        owner_index: int,
        values: dict[str | tuple[str, str], ASTNode],
    ) -> None:
        """Emit one owner constructor in a concrete class chain; it takes the values of its parameters out of `values`.

        A constructor further up with a parameter of the same name uses its default, as when no class calls this one.
        """
        source_name = self._class_source_name(concrete_name)
        source_symbol = self._analysis["symbols"][source_name]
        mro = source_symbol.mro
        if owner_index in self._constructor_executed:
            return
        self._constructor_executed.add(owner_index)
        owner_name = mro[owner_index]
        owner = self._class_mro_symbol(source_symbol, owner_name)  # type: ignore[attr-defined]
        # Each `super` call runs with the type arguments of its own class, so start from the class being built.
        layout_name = self._local_semantic_types["self"].name  # type: ignore[has-type]
        concrete_bindings = self._class_type_substitutions[layout_name]  # type: ignore[attr-defined]
        owner_substitutions = self._mro_substitutions(source_name, concrete_bindings).get(owner_name, {})
        constructor = owner.methods.get("new") if hasattr(owner, "methods") else None
        if constructor is None:
            initialized = self._constructor_initialized_fields
            self._emit_other_base_defaults(layout_name, initialized)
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
            value = values.get((owner_name, parameter.name)) or values.pop(parameter.name, None)
            previous_substitutions = self._type_substitutions
            if value is None:
                self._type_substitutions = owner_substitutions
            # A supplied argument belongs to the caller, whose names the parameters must not hide.
            self._locals = parameter_locals if value is None else previous_locals
            value = value or parameter.default or self._class_defaults.get(owner_name, {}).get(parameter.name)
            if value is None:
                value = ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
            argument = self._widen_scalar(value, self._emit_expression(value, parameter_type), parameter_type)
            argument = self._own_expression_result(value, argument, parameter_type)
            self._type_substitutions = previous_substitutions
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

    def _declare_class_method(
        self: Any,
        class_name: str,
        node: ASTNode,
        *,
        layout_name: str,
        owner: Any = None,
        function_name: str | None = None,
        substitutions: dict[str, SemanticType] | None = None,
    ) -> DeclaredMethod:
        """Declare the LLVM functions of a class method or constructor; an imported class is given as its owner."""
        declaration = node.value.fn
        substitutions = substitutions or {}
        class_type = self._class_types[layout_name]
        is_static = node.value.is_static
        is_constructor = declaration.name == "new"
        has_receiver = not is_static and bool(declaration.params) and declaration.params[0].name == "self"
        owner = owner or self._analysis["symbols"][self._class_source_name(class_name)]
        symbol = owner.methods[declaration.name]
        method_types = tuple(
            self._substitute_type(parameter, substitutions) for parameter in symbol.type.parameters[int(has_receiver) :]
        )
        argument_types = [self._result_payload_llvm_type(parameter) for parameter in method_types]
        if not is_static:
            argument_types.insert(0, class_type.as_pointer())
        semantic_return = self._substitute_type(symbol.type.returns, substitutions)
        # An async method's body returns the eventual result; the method itself returns the cold Task.
        is_async = declaration.is_async and isinstance(semantic_return, TaskType)
        if is_async:
            semantic_return = semantic_return.result
        constructor_signature = (
            replace(
                self._substitute_type(symbol.type, substitutions),
                effects=self._constructor_effects(owner),
            )
            if is_constructor
            else None
        )
        return_type = (
            self._effect_outcome_type(ClassType(layout_name))
            if constructor_signature is not None and constructor_signature.effects - {"Blocking"}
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
        public_name = function_name
        if is_async:
            function_name = f"{function_name}.async"
        function = ir.Function(self.module, function_type, name=function_name)
        task_factory = None
        if is_async:
            factory_type = ir.FunctionType(ir.IntType(8).as_pointer(), argument_types)
            task_factory = ir.Function(self.module, factory_type, name=public_name)
        if is_constructor:
            self._declared_factory(layout_name, return_type, method_types)
        return DeclaredMethod(
            class_name,
            owner,
            node,
            layout_name,
            substitutions,
            method_types,
            semantic_return,
            constructor_signature,
            function,
            task_factory,
        )

    def _emit_class_method(self, method: DeclaredMethod) -> None:
        """Emit LLVM for a class method or constructor body."""
        class_name, node, layout_name = method.class_name, method.node, method.layout_name
        substitutions, method_types, function = method.substitutions, method.method_types, method.function
        semantic_return, constructor_signature = method.semantic_return, method.constructor_signature
        declaration = node.value.fn
        self._current_class = self._class_source_name(layout_name)
        class_type = self._class_types[layout_name]
        is_static = node.value.is_static
        is_constructor = declaration.name == "new"
        parameters = (
            declaration.params[1:]
            if not is_static and declaration.params and declaration.params[0].name == "self"
            else declaration.params
        )
        symbol = method.owner.methods[declaration.name]
        if constructor_signature is not None and constructor_signature.effects - {"Blocking"}:
            previous_substitutions = self._type_substitutions
            self._type_substitutions = substitutions
            try:
                if not self._emit_cps_constructor_entry(node, function, constructor_signature, class_name, layout_name):
                    raise self._error(
                        f"The constructor of '{class_name}' at {place_of(node)}, or one that it runs, performs an effect"
                        " in a form that is not supported yet"
                    )
            finally:
                self._type_substitutions = previous_substitutions
            self._emit_constructor_factory(layout_name, class_type, function, method_types)
            return
        if not is_constructor and symbol.type.effects - {"Blocking"}:
            signature = self._substitute_type(symbol.type, substitutions)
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
            self._method_owner_index = self._analysis["symbols"][layout_source].mro.index(class_name)  # type: ignore[attr-defined]
            self._type_substitutions = substitutions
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
                    # A static method has no receiver and no environment before its parameters.
                    if self._emit_linear_cps_entry(source, function, method_signature, 0 if is_static else 1):  # type: ignore[attr-defined]
                        return
                else:
                    source = ASTNode(ASTType.FUNCTION_DECLARATION, declaration, node.children, node.token)
                    if self._emit_linear_cps_entry(source, function, signature, argument_offset=0):
                        return
            finally:
                self._type_substitutions = previous_substitutions
                self._method_owner_index = previous_owner_index
        public = function
        element = self._generator_element(node, substitutions)  # type: ignore[attr-defined]
        if element is not None:
            function = self._generator_body(public, element)  # type: ignore[attr-defined]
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
        self.__dict__["_current_return_type"] = GENERATOR_BODY_RESULT if element is not None else semantic_return
        layout_source = self._class_source_name(layout_name)
        layout_mro = self._analysis["symbols"][layout_source].mro
        self._method_owner_index = layout_mro.index(class_name)
        self._constructor_executed = {0} if is_constructor else set()
        self._constructor_initialized_fields = {
            name
            for name, field_type in self._class_field_types[layout_name].items()
            if name in self._class_defaults.get(layout_name, {}) or isinstance(field_type, OptionType)
        }
        argument_offset = 0
        statements = node.children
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
                self._store_field_default(function.args[0], layout_name, field_name, field_type)
            effective = [
                child for child in node.children if child.type != ASTType.NEWLINE and "contract" not in child.metadata
            ]
            has_explicit_super = bool(
                effective and effective[0].type == ASTType.CALL_EXPRESSION and effective[0].value == "super"
            )
            if len(method.owner.mro) > 1 and not has_explicit_super:
                checks, unchecked = split_contract(node)
                if checks:  # They run before the parents, as with an explicit `super()`.
                    parents = ASTNode(ASTType.CALL_EXPRESSION, "super", token=node.token)
                    key = self._keep_synthetic_node(parents)  # type: ignore[attr-defined]
                    self._synthetic_node_types[key] = self._analysis["node_types"][key] = NONE  # type: ignore[attr-defined]
                    statements = [*checks, parents, *unchecked.children]
                else:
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
        self._type_substitutions = substitutions
        previous_task_body = self._in_task_body
        self._in_task_body = method.task_factory is not None
        try:
            emitted_return = self._emit_function_block(statements, f"{class_name}.{declaration.name}")
        finally:
            self._type_substitutions = previous_substitutions
            self.__dict__["_current_effect_signature"] = previous_effect_signature
            self._in_task_body = previous_task_body
        if element is not None:
            self._finish_generator(  # type: ignore[attr-defined]
                public,
                function,
                [*([] if is_static else [ClassType(class_name)]), *method_types],
                emitted_return=emitted_return,
                token=node.token,
                function_name=f"{class_name}.{declaration.name}",
            )
        elif not emitted_return:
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
        if method.task_factory is not None:
            kinds = [*([] if is_static else [ClassType(class_name)]), *method_types]
            self._emit_task_factory(method.task_factory, function, kinds, semantic_return)  # type: ignore[attr-defined]

    def _declared_factory(self: Any, class_name, return_type, parameter_types) -> ir.Function:
        """Return the constructor factory of a class, declaring it on first use."""
        name = f"{class_name}.new"
        return self.module.globals.get(name) or ir.Function(
            self.module,
            ir.FunctionType(return_type, [self._result_payload_llvm_type(parameter) for parameter in parameter_types]),
            name=name,
        )

    def _emit_new_object(self, class_name: str) -> ir.Value:
        """Allocate an object whose fields the caller stores."""
        class_type = self._class_types[class_name]
        class_size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(class_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
            ir.IntType(64),
        )
        raw = self._emit_malloc(class_size, "class_alloc")  # type: ignore[attr-defined]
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
        self._emit_object_begins(self._builder, instance, class_name)  # type: ignore[attr-defined]
        return instance

    def _emit_constructor_factory(self, class_name, class_type, initializer, parameter_types) -> None:
        """Emit a constructor factory that allocates and initializes an instance."""
        return_type = initializer.function_type.return_type
        factory = self._declared_factory(class_name, return_type, parameter_types)
        self._builder = ir.IRBuilder(factory.append_basic_block("entry"))
        instance = self._emit_new_object(class_name)
        if return_type != class_type.as_pointer():
            for field_name, field_type in self._class_field_types[class_name].items():
                index = self._class_fields[class_name][field_name] + 3
                slot = self._builder.gep(instance, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)))
                self._builder.store(ir.Constant(self._result_payload_llvm_type(field_type), None), slot)  # type: ignore[attr-defined]
        arguments = [instance, *list(factory.args)]
        result = self._builder.call(initializer, arguments, name="construct")
        if return_type != class_type.as_pointer():
            self._release_managed(instance, ClassType(class_name))
        self._builder.ret(result)
