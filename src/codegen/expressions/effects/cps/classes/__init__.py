"""Static class method entries that return tagged effect outcomes."""

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import ClassType, FunctionType, GenericType, ProtocolType
from src.parser.schema import ASTNode, ASTType

from .constructors import ConstructorCPSCodegenMixin


class ClassCPSCodegenMixin(ConstructorCPSCodegenMixin):
    def _method_owner_symbol(self, call):
        """Return the class or protocol that defines a resolved method call.

        The owner is named as the receiver class sees it. A class imported
        through its module is not a top-level symbol, so it is found through
        the receiver class.
        """
        owner_name = call.metadata.get("resolved_method_owner")
        receiver_name = call.metadata.get("receiver_class") or call.metadata.get("super_class")
        receiver = self._class_symbol_by_name(receiver_name) if receiver_name else None
        if receiver is not None and owner_name is not None:
            return self._class_mro_symbol(receiver, owner_name)
        return self._analysis["symbols"].get(owner_name)

    def _cps_pure_class_constructor(self, node):
        symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
        return (
            not node.children
            and isinstance(symbol, ClassSymbol)
            and all(
                "new" not in base.methods
                for owner in symbol.mro[1:]
                if (base := self._class_mro_symbol(symbol, owner)) is not None
            )
            and "new" not in symbol.methods
            and not self._constructor_effects(symbol) - {"Blocking"}
        )

    def _effectful_base_method_contract(self, class_name, method_name):
        concrete = self._class_symbol_by_name(class_name)
        if concrete is None:
            return None
        for base_name in concrete.mro[1:]:
            base = self._class_mro_symbol(concrete, base_name)
            method = base.methods.get(method_name) if base is not None else None
            if method is not None and method.type.effects - {"Blocking"}:
                return method
        return None

    def _emit_pure_effect_override_adapter(self, function, return_type, class_name, method_name):
        outcome_type = self._effect_outcome_type(return_type)
        if function.function_type.return_type == outcome_type:
            return function
        if function.function_type.return_type != self._llvm_type(return_type):
            raise self._error(f"Override '{class_name}.{method_name}' has incompatible return ABI")
        adapter = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, function.function_type.args),
            name=f"{class_name}.{method_name}.__effect_adapter",
        )
        adapter.linkage = "private"
        saved_builder = self._builder
        self._builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        try:
            value = self._builder.call(function, adapter.args)
            outcome = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 0), 0)
            if isinstance(function.function_type.return_type, ir.VoidType):
                value = ir.Constant(ir.IntType(8), 0)
            self._builder.ret(self._builder.insert_value(outcome, value, 1))
        finally:
            self._builder = saved_builder
        return adapter

    def _cps_member_receiver_type(self, member):
        """Read the receiver type the analyzer recorded, for a local receiver the frame does not track yet."""
        receiver_type = member.metadata.get("receiver_type")
        if receiver_type is not None and self._type_substitutions:
            receiver_type = self._substitute_type(receiver_type, self._type_substitutions)
        return receiver_type

    def _cps_module_static_call(self, node):
        """Return the call of a `module.Class.method(...)` access, or None for any other node."""
        if node.type != ASTType.CLASS_MEMBER_ACCESS or not node.metadata.get("module_class_static_call"):
            return None
        access = node
        while access.children and access.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
            access = access.children[0]
        call = access.children[0] if access.children else None
        return call if call is not None and call.type == ASTType.CALL_EXPRESSION else None

    def _receiver_layout_name(self, receiver_type):
        """Return the name of the class layout, which prefixes the methods a class inherits, or None."""
        if not isinstance(receiver_type, GenericType):
            return receiver_type.name if isinstance(receiver_type, ClassType) else None
        symbol = self._class_symbol_by_name(receiver_type.base.name)
        name = getattr(symbol, "codegen_name", None) or receiver_type.base.name
        return self._specialized_class_name(name, receiver_type.arguments)

    def _inherited_type_arguments(self, receiver_type, owner):
        """Return what the type parameters of a generic base stand for in the class of the receiver."""
        layout_name = self._receiver_layout_name(receiver_type)
        if layout_name is None:
            return {}
        own = self._class_type_substitutions.get(layout_name, {})
        return self._mro_substitutions(self._class_source_name(layout_name), own).get(owner.name, {})

    def _runtime_cps_method_signature(self, node):
        if node.type == ASTType.CALL_EXPRESSION:
            return self._runtime_cps_constructor_signature(node)
        static_call = self._cps_module_static_call(node)
        if static_call is not None:
            owner = node.metadata["module_class_static_symbol"]
            owner_name = node.metadata.get("module_class_static_owner")
            if owner.name != owner_name:
                owner = owner.base_symbols.get(owner_name) or owner
            method = owner.methods.get(str(static_call.value))
            signature = static_call.metadata.get("specialized_signature") or getattr(method, "type", None)
            if not isinstance(signature, FunctionType) or not signature.effects - {"Blocking"}:
                return None
            return signature if all(self._handle_computation_is_pure(item) for item in static_call.children) else None
        member = node.children[0] if node.children else None
        if member is None or member.type != ASTType.CALL_EXPRESSION:
            return None
        held = node.metadata.get("junction_receiver_expression")
        if isinstance(held, ASTNode) and not self._handle_computation_is_pure(held):
            return None
        if node.metadata.get("module_member_call"):
            symbol = member.metadata.get("resolved_symbol")
            if isinstance(symbol, ClassSymbol):
                return self._runtime_cps_constructor_signature(member)
            signature = member.metadata.get("specialized_signature") or getattr(symbol, "type", None)
            return signature if isinstance(signature, FunctionType) and signature.effects - {"Blocking"} else None
        receiver = self._analysis["symbols"].get(str(node.value))
        # The check of a function runs before its parameters are locals, so the analyzer's receiver comes first.
        local = getattr(node.metadata.get("resolved_local_receiver"), "type", None)
        receiver_type = (
            (self._substitute_type(local, self._type_substitutions) if local is not None else None)
            or (getattr(self, "_local_semantic_types", None) or {}).get(str(node.value))
            or node.metadata.get("receiver_type")
            or self._cps_member_receiver_type(member)
            or getattr(receiver, "type", None)
        )
        protocol_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
        if isinstance(protocol_type, ProtocolType):
            method = self._protocols[protocol_type.name].methods.get(str(member.value))
            signature = member.metadata.get("specialized_signature") or getattr(method, "type", None)
            if not isinstance(signature, FunctionType) or not signature.effects - {"Blocking"}:
                return None
            if any(not self._handle_computation_is_pure(argument) for argument in member.children):
                return None
            return signature
        class_symbol = (
            self._method_owner_symbol(member)
            if member.metadata.get("resolved_method_owner")
            else self._analysis["symbols"].get(str(node.value))
        )
        if not isinstance(class_symbol, ClassSymbol):
            return None
        method = class_symbol.methods.get(str(member.value))
        if method is None:
            return None
        signature = member.metadata.get("specialized_signature") or method.type
        if isinstance(receiver_type, GenericType) and receiver_type.base.name in {
            class_symbol.name,
            class_symbol.codegen_name,
        }:
            substitutions = dict(zip(class_symbol.type_parameters, receiver_type.arguments, strict=True))
            signature = self._substitute_type(signature, substitutions)
        elif class_symbol.type_parameters:
            signature = self._substitute_type(signature, self._inherited_type_arguments(receiver_type, class_symbol))
        if not isinstance(signature, FunctionType) or not signature.effects - {"Blocking"}:
            return None
        if any(not self._handle_computation_is_pure(argument) for argument in member.children):
            return None
        if self._cps_default_suspends(member, signature):
            return None
        class_name = class_symbol.codegen_name or class_symbol.name
        if isinstance(receiver_type, GenericType) and receiver_type.base.name in {
            class_symbol.name,
            class_symbol.codegen_name,
        }:
            class_name = self._specialized_class_name(class_name, receiver_type.arguments)
        function_name = f"{class_name}.{member.value}"
        type_arguments = member.metadata.get("resolved_type_arguments", ())
        if type_arguments:
            function_name += f".{self._specialized_function_suffix(type_arguments)}"
        function = self.module.globals.get(function_name)
        layout_name = self._receiver_layout_name(receiver_type)
        if not isinstance(function, ir.Function) and layout_name is not None:
            fallback = f"{layout_name}.{member.value}"
            if type_arguments:
                fallback += f".{self._specialized_function_suffix(type_arguments)}"
            function = self.module.globals.get(fallback)
        if isinstance(function, ir.Function) and function.function_type.return_type != self._effect_outcome_type(
            signature.returns
        ):
            return None
        return signature
