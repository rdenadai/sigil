"""Static class method entries that return tagged effect outcomes."""

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol
from src.analyzer.types import ClassType, FunctionType, GenericType, ProtocolType
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

from .constructors import ConstructorCPSCodegenMixin


class ClassCPSCodegenMixin(ConstructorCPSCodegenMixin):
    def _method_owner_symbol(self, call):
        """Return the class or protocol that defines a resolved method call.

        The owner is named as the receiver class sees it. A class imported
        through its module is not a top-level symbol, so it is found through
        the receiver class.
        """
        owner_name = call.metadata.get("resolved_method_owner")
        receiver_name = call.metadata.get("receiver_class")
        receiver = self._class_symbol_by_name(receiver_name) if receiver_name else None
        if receiver is not None and owner_name is not None:
            return self._class_mro_symbol(receiver, owner_name)
        return self._analysis["symbols"].get(owner_name)

    def _emit_cps_method_argument_handle(self, node):
        access = node.children[0]
        if access.type != ASTType.CLASS_MEMBER_ACCESS or not access.children or len(node.children) < 2:
            return None
        method = access.children[0]
        bound = method.metadata.get("bound_arguments", method.children)
        source_indices = method.metadata.get("bound_argument_source_indices", list(range(len(method.children))))
        omitted = method.metadata.get("bound_argument_defaults", [False] * len(bound))
        if (
            method.type != ASTType.CALL_EXPRESSION
            or not any(
                child.type == ASTType.PERFORM_EXPRESSION or self._cps_effectful_call(child) is not None
                for argument in bound
                for child in self._nodes(argument)
            )
            or len(source_indices) != len(method.children)
            or sorted(source_indices) != [index for index, used in enumerate(omitted) if not used]
        ):
            return None
        result_type = self._node_semantic_type(access)
        if not self._cps_supported_operation_result(result_type):
            return None
        referenced = {str(access.value)}
        referenced.update(
            str(child.value)
            for argument, used in zip(bound, omitted, strict=True)
            if not used
            for child in self._nodes(argument)
            if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
        )
        captures = [(name, kind) for name, kind in self._local_semantic_types.items() if name in referenced]
        name = f".sigil.effect.method.args.{len(self.module.globals)}"
        bindings = []
        identifiers = [None] * len(bound)
        effects = set()
        names = method.metadata.get("bound_argument_names", ())
        renamed = {"self": access.value}
        for index in [*source_indices, *[position for position, used in enumerate(omitted) if used]]:
            argument = bound[index]
            if omitted[index]:
                argument = self._rename_parent_parameter(argument, renamed)
            kind = method.metadata["bound_argument_types"][index]
            binding_name = f"{name}.argument.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, binding_name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(binding_name, None), [argument])
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
            if self._cps_normalized_prefix(argument):
                bindings.append(binding)
            else:
                staged = self._cps_normalize_statement(binding, f"{name}.{index}")
                if staged is None:
                    return None
                bindings.extend(staged)
            for child in self._nodes(argument):
                if child.type == ASTType.PERFORM_EXPRESSION:
                    effects.add(str(child.metadata.get("resolved_effect", child.value[0])))
                elif (effectful := self._cps_effectful_call(child)) is not None:
                    effects.update(effectful.effects)
            identifiers[index] = identifier
            if index < len(names):
                renamed[names[index]] = binding_name
        owner = self._method_owner_symbol(method)
        method_symbol = (
            owner.methods.get(str(method.value)) if isinstance(owner, (ClassSymbol, ProtocolSymbol)) else None
        )
        if method_symbol is None:
            return None
        method_signature = method.metadata.get("specialized_signature") or method_symbol.type
        effects.update(method_signature.effects)
        rebound = ASTNode(
            ASTType.CALL_EXPRESSION,
            method.value,
            identifiers,
            method.token,
            {
                **method.metadata,
                "specialized_signature": method_signature,
                "bound_arguments": identifiers,
                "bound_argument_defaults": [False] * len(identifiers),
                "bound_argument_source_indices": list(range(len(identifiers))),
            },
        )
        self._synthetic_node_types[self._keep_synthetic_node(rebound)] = result_type
        self._analysis["node_types"][self._keep_synthetic_node(rebound)] = result_type
        expression = ASTNode(ASTType.CLASS_MEMBER_ACCESS, access.value, [rebound], access.token, dict(access.metadata))
        self._synthetic_node_types[self._keep_synthetic_node(expression)] = result_type
        self._analysis["node_types"][self._keep_synthetic_node(expression)] = result_type
        signature = FunctionType(
            name,
            tuple(kind for _, kind in captures),
            result_type,
            parameter_names=tuple(capture for capture, _ in captures),
            effects=frozenset(effects),
        )
        returned = ASTNode(ASTType.RETURN_STATEMENT, children=[expression])
        tail = self._cps_normalize_statement(returned, f"{name}.return") or [returned]
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(name, [ASTTypeValue(capture, None) for capture, _ in captures], None),
            [*bindings, *tail],
            metadata={"cps_normalized": True},
        )
        function = ir.Function(self.module, self._callable_function_type(signature), name=name)
        if not self._emit_simple_effect_entry(source, function, signature):
            return None
        arguments = []
        for capture, kind in captures:
            argument = ASTNode(ASTType.IDENTIFIER, capture)
            self._synthetic_node_types[self._keep_synthetic_node(argument)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(argument)] = kind
            arguments.append(argument)
        call = ASTNode(
            ASTType.CALL_EXPRESSION, name, arguments, metadata={"resolved_symbol": FunctionSymbol(name, signature)}
        )
        self._synthetic_node_types[self._keep_synthetic_node(call)] = result_type
        self._analysis["node_types"][self._keep_synthetic_node(call)] = result_type
        handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[call, *node.children[1:]], token=node.token)
        self._synthetic_node_types[self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        self._analysis["node_types"][self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        return self._emit_runtime_effect_handle(handled)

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

    def _cps_class_field_assignment_is_pure(self, statement):
        return (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and statement.children[0].type == ASTType.CLASS_MEMBER_ACCESS
            and isinstance(self._local_semantic_types.get(str(statement.children[0].value)), ClassType)
            and self._handle_computation_is_pure(statement.children[1])
        )

    def _emit_pure_method_handle(self, node):
        access = node.children[0]
        if access.type != ASTType.CLASS_MEMBER_ACCESS or not access.children:
            return None
        member = access.children[0]
        if member.type != ASTType.CALL_EXPRESSION:
            return None
        receiver = self._analysis["symbols"].get(str(access.value))
        receiver_type = self._local_semantic_types.get(str(access.value)) or getattr(receiver, "type", None)
        owner_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
        owner = self._analysis["symbols"].get(getattr(owner_type, "name", None))
        if not isinstance(owner, (ClassSymbol, ProtocolSymbol)):
            return None
        method = owner.methods.get(str(member.value))
        if method is None:
            return None
        signature = member.metadata.get("specialized_signature") or method.type
        if not isinstance(signature, FunctionType) or signature.effects - {"Blocking"}:
            return None
        if any(not self._handle_computation_is_pure(argument) for argument in member.children):
            return None
        omitted = member.metadata.get("bound_argument_defaults")
        if (
            omitted is None
            and any(signature.default_effects)
            or omitted is not None
            and any(used and effects for used, effects in zip(omitted, signature.default_effects, strict=False))
        ):
            return None
        return self._emit_expression(access)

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

    def _emit_static_effect_entry(self, node, function, signature):
        """Lower a static effectful method, whose parameters start the LLVM arguments: no receiver, no environment."""
        return self._emit_scalar_expression_entry(
            node, function, signature, argument_offset=0
        ) or self._emit_linear_cps_entry(node, function, signature, argument_offset=0)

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
        if node.metadata.get("module_member_call"):
            symbol = member.metadata.get("resolved_symbol")
            if isinstance(symbol, ClassSymbol):
                return self._runtime_cps_constructor_signature(member)
            signature = member.metadata.get("specialized_signature") or getattr(symbol, "type", None)
            return signature if isinstance(signature, FunctionType) and signature.effects - {"Blocking"} else None
        receiver = self._analysis["symbols"].get(str(node.value))
        receiver_type = (
            (getattr(self, "_local_semantic_types", None) or {}).get(str(node.value))
            or node.metadata.get("receiver_type")
            or self._cps_member_receiver_type(member)
            or getattr(receiver, "type", None)
        )
        protocol_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
        if isinstance(protocol_type, ProtocolType):
            protocol = self._analysis["symbols"].get(protocol_type.name)
            method = protocol.methods.get(str(member.value)) if isinstance(protocol, ProtocolSymbol) else None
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
        omitted = member.metadata.get("bound_argument_defaults")
        if (
            omitted is None
            and any(signature.default_effects)
            or omitted is not None
            and any(used and effects for used, effects in zip(omitted, signature.default_effects, strict=False))
        ):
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
