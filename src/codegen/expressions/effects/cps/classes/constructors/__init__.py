"""CPS entry for a constructor that suspends while initializing a field."""

from dataclasses import replace

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, VariableSymbol
from src.analyzer.types import NONE, ClassType, FunctionType
from src.parser.schema import ASTClassMethod, ASTFunctionDeclaration, ASTNode, ASTType

from .entry import ConstructorEntryCPSCodegenMixin
from .returns import ConstructorReturnsCPSCodegenMixin


class ConstructorCPSCodegenMixin(ConstructorEntryCPSCodegenMixin, ConstructorReturnsCPSCodegenMixin):
    def _rename_parent_parameter(self, node, renamed):
        if isinstance(node.value, ASTFunctionDeclaration):
            # Its own parameters hide the renamed ones.
            own = {parameter.name for parameter in node.value.params}
            renamed = {name: value for name, value in renamed.items() if name not in own}
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            value = renamed.get(node.value, node.value)

            def rename_member(member):
                if member.type == ASTType.CALL_EXPRESSION:
                    return self._rename_parent_parameter(member, renamed)
                if member.type != ASTType.CLASS_MEMBER_ACCESS:
                    return member
                children = [rename_member(child) for child in member.children]
                if all(child is original for child, original in zip(children, member.children, strict=True)):
                    return member
                result = ASTNode(member.type, member.value, children, member.token, dict(member.metadata))
                semantic_type = self._node_semantic_type(member)
                if semantic_type is not None:
                    self._synthetic_node_types[self._keep_synthetic_node(result)] = semantic_type
                    self._analysis["node_types"][self._keep_synthetic_node(result)] = semantic_type
                return result

            children = [rename_member(child) for child in node.children]
            if value == node.value and all(child is original for child, original in zip(children, node.children)):
                return node
            result = ASTNode(node.type, value, children, node.token, dict(node.metadata))
            semantic_type = self._node_semantic_type(node)
            if semantic_type is not None:
                self._synthetic_node_types[self._keep_synthetic_node(result)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(result)] = semantic_type
            return result
        if node.type == ASTType.IDENTIFIER or (
            node.type == ASTType.CALL_EXPRESSION and isinstance(node.metadata.get("resolved_symbol"), VariableSymbol)
        ):
            value = renamed.get(node.value, node.value)
        elif isinstance(node.value, ASTNode):
            value = self._rename_parent_parameter(node.value, renamed)
        elif isinstance(node.value, list):
            value = [
                self._rename_parent_parameter(item, renamed) if isinstance(item, ASTNode) else item
                for item in node.value
            ]
        else:
            value = node.value
        children = [
            self._rename_parent_parameter(child, renamed) if isinstance(child, ASTNode) else child
            for child in node.children
        ]
        if value == node.value and all(
            child is original for child, original in zip(children, node.children, strict=True)
        ):
            return node
        metadata = dict(node.metadata)
        if "bound_arguments" in metadata:
            bound = list(metadata["bound_arguments"])
            indices = metadata.get("bound_argument_source_indices", ())
            if len(indices) == len(children):
                for index, child in zip(indices, children, strict=True):
                    bound[index] = child.children[0] if child.type == ASTType.NAMED_ARGUMENT else child
            metadata["bound_arguments"] = bound
        result = ASTNode(node.type, value, children, node.token, metadata)
        semantic_type = self._node_semantic_type(node)
        if semantic_type is not None:
            self._synthetic_node_types[self._keep_synthetic_node(result)] = semantic_type
            self._analysis["node_types"][self._keep_synthetic_node(result)] = semantic_type
        return result

    def _constructor_effects(self, symbol):
        constructor = symbol.methods.get("new")
        effects = (constructor.type.effects if constructor is not None else frozenset()) | frozenset(
            effect
            for field in self._class_layout_attributes(symbol.name, symbol).values()
            for effect in field.initializer_effects
        )
        if constructor is None:
            for owner in symbol.mro[1:]:
                base = self._class_mro_symbol(symbol, owner)
                inherited = base.methods.get("new") if base is not None else None
                if inherited is not None:
                    effects |= inherited.type.effects
                    effects |= frozenset().union(*inherited.type.default_effects)
        return effects

    def _runtime_cps_constructor_signature(self, node):
        if node.type != ASTType.CALL_EXPRESSION:
            return None
        symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
        if not isinstance(symbol, ClassSymbol):
            return None
        constructor = symbol.methods.get("new")
        if not self._constructor_effects(symbol) - {"Blocking"}:
            return None
        class_name = symbol.codegen_name or symbol.name
        type_arguments = tuple(
            self._substitute_type(argument, self._type_substitutions)
            for argument in node.metadata.get("resolved_type_arguments", ())
        )
        if type_arguments:
            class_name = self._specialized_class_name(class_name, type_arguments)
        name = f"{class_name}.new"
        factory = self.module.globals.get(name)
        if not isinstance(factory, ir.Function):
            return None
        if factory.function_type.return_type != self._effect_outcome_type(ClassType(class_name)):
            return None
        returned = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        parameters = dict(zip(symbol.type_parameters, type_arguments, strict=True))
        return (
            replace(
                self._substitute_type(constructor.type, parameters),
                returns=returned,
                effects=self._constructor_effects(symbol),
            )
            if constructor is not None
            else FunctionType("fn", (), returned, effects=self._constructor_effects(symbol))
        )

    def _emit_cps_implicit_constructor(self, class_name, class_type, symbol):
        signature = FunctionType("fn", (), NONE, effects=self._constructor_effects(symbol))
        declaration = ASTFunctionDeclaration("new", [], None)
        source = ASTNode(ASTType.CLASS_METHOD, ASTClassMethod(declaration, False, False))
        function = ir.Function(
            self.module,
            ir.FunctionType(self._effect_outcome_type(ClassType(class_name)), (class_type.as_pointer(),)),
            name=f"{class_name}.__construct",
        )
        previous_class = getattr(self, "_current_class", None)
        self._current_class = symbol.name
        try:
            if not self._emit_cps_constructor_entry(source, function, signature, symbol.name, class_name):
                raise self._error("Continuation lowering requires supported class field initializers")
        finally:
            self._current_class = previous_class
        self._emit_constructor_factory(class_name, class_type, function, ())

    def _cps_specialize_constructor(self, constructor, bindings):
        """Copy the constructor of a generic base with its type arguments, to lower it as a part of a subclass."""
        return replace(
            constructor,
            type=replace(
                self._substitute_type(constructor.type, bindings),
                defaults=tuple(
                    default and self._cps_specialize_method_default(default, bindings)
                    for default in constructor.type.defaults
                ),
            ),
            declaration=self._cps_specialize_method_default(constructor.declaration, bindings),
        )
