"""Class layout, vtable, and method lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import ClassType
from src.parser.schema import ASTNode, ASTType


class ClassCodegenMixin:
    def _emit_class(self, node: ASTNode) -> None:
        class_type = self.module.context.get_identified_type(f"sigil.class.{node.value}")
        symbol = self._analysis["symbols"].get(node.value)
        attributes = self._class_layout_attributes(node.value, symbol)
        vtable_type = self.module.context.get_identified_type(f"sigil.vtable.{node.value}")
        methods = self._class_method_order(symbol)
        if vtable_type.is_opaque:
            vtable_type.set_body(*([ir.IntType(8).as_pointer()] * len(methods)))
        if class_type.is_opaque:
            class_type.set_body(
                ir.IntType(64),
                vtable_type.as_pointer(),
                *[self._llvm_type(attribute.type) for attribute in attributes.values()],
            )
        self._class_types[node.value] = class_type
        self._vtable_types[node.value] = vtable_type
        self._vtable_slots[node.value] = {name: index for index, name in enumerate(methods)}
        self._class_fields[node.value] = {name: index for index, name in enumerate(attributes)}
        self._class_defaults[node.value] = self._class_layout_defaults(node.value, symbol)
        for member in node.children:
            if member.type == ASTType.CLASS_METHOD:
                self._emit_class_method(node.value, member)

    def _class_method_order(self, symbol: object) -> list[str]:
        methods: list[str] = []
        for owner in getattr(symbol, "mro", ()) or (getattr(symbol, "name", ""),):
            owner_symbol = self._analysis["symbols"].get(owner)
            if owner_symbol is None:
                continue
            for method_name in owner_symbol.methods:
                if method_name not in methods:
                    methods.append(method_name)
        return methods

    def _emit_vtable(self, class_name: str) -> None:
        vtable_type = self._vtable_types[class_name]
        values = []
        byte_pointer = ir.IntType(8).as_pointer()
        for method_name in self._vtable_slots[class_name]:
            owner = self._method_owner(class_name, method_name)
            function = self.module.globals.get(f"{owner}.{method_name}") if owner else None
            if not isinstance(function, ir.Function):
                raise self._error(f"Missing vtable method '{class_name}.{method_name}'")
            values.append(function.bitcast(byte_pointer))
        global_value = ir.GlobalVariable(self.module, vtable_type, name=f"sigil.vtable.{class_name}")
        global_value.global_constant = True
        global_value.linkage = "internal"
        global_value.initializer = ir.Constant(vtable_type, values)
        self._vtable_globals[class_name] = global_value

    def _class_layout_attributes(self, class_name: str, symbol: object) -> dict[str, object]:
        attributes: dict[str, object] = {}
        mro = getattr(symbol, "mro", ()) or (class_name,)
        for owner in reversed(mro):
            owner_symbol = self._analysis["symbols"].get(owner)
            if owner_symbol is not None:
                attributes.update(owner_symbol.attributes)
        return attributes

    def _class_layout_defaults(self, class_name: str, symbol: object) -> dict[str, ASTNode]:
        defaults: dict[str, ASTNode] = {}
        mro = getattr(symbol, "mro", ()) or (class_name,)
        declarations = {
            node.value: node for node in self._ast.get("body", []) if node.type == ASTType.CLASS_DECLARATION
        }
        for owner in reversed(mro):
            class_node = declarations.get(owner)
            if class_node is None:
                continue
            defaults.update(
                {
                    member.value.name: member.children[0]
                    for member in class_node.children
                    if member.type == ASTType.CLASS_ATTRIBUTE and member.children
                }
            )
        return defaults

    def _emit_class_method(self, class_name: str, node: ASTNode) -> None:
        declaration = node.value.fn
        self._current_class = class_name
        class_type = self._class_types[class_name]
        is_static = node.value.is_static
        parameters = (
            declaration.params[1:]
            if not is_static and declaration.params and declaration.params[0].name == "self"
            else declaration.params
        )
        symbol = self._analysis["symbols"][class_name].methods[declaration.name]
        method_types = (
            symbol.type.parameters[1:]
            if not is_static and declaration.params and declaration.params[0].name == "self"
            else symbol.type.parameters
        )
        argument_types = [self._llvm_type(parameter) for parameter in method_types]
        if not is_static:
            argument_types.insert(0, class_type.as_pointer())
        function_type = ir.FunctionType(self._llvm_type(symbol.type.returns), argument_types)
        function = ir.Function(self.module, function_type, name=f"{class_name}.{declaration.name}")
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._closure_locals = {}
        self._is_constructor = declaration.name == "new"
        argument_offset = 0
        if not is_static:
            self_slot = self._builder.alloca(class_type.as_pointer(), name="self")
            self._builder.store(function.args[0], self_slot)
            self._locals["self"] = self_slot
            self._local_semantic_types["self"] = ClassType(class_name)
            self._retain_managed(function.args[0], ClassType(class_name))
            self._track_managed_local(self_slot, ClassType(class_name))
            argument_offset = 1
        for parameter, argument, parameter_type in zip(
            parameters, function.args[argument_offset:], method_types, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
            self._retain_managed(argument, parameter_type)
            self._track_managed_local(slot, parameter_type)
        if not self._emit_function_block(node.children, f"{class_name}.{declaration.name}"):
            raise self._error(f"Method '{class_name}.{declaration.name}' has no supported return")

    def _method_owner(self, class_name: str, method_name: str) -> str | None:
        symbol = self._analysis["symbols"].get(class_name)
        if symbol is None:
            return None
        for owner in symbol.mro or (class_name, *symbol.bases):
            owner_symbol = self._analysis["symbols"].get(owner)
            if owner_symbol is not None and method_name in owner_symbol.methods:
                return owner
        return None
