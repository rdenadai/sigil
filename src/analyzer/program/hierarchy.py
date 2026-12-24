"""The bases of each class, their order, and the abstract methods that a class must define."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.analyzer.types import GenericType, SemanticType
from src.parser.schema import ASTNode, ASTType


class ClassHierarchyMixin(AnalyzerBase):
    """Checks the classes of a module against their bases and protocols."""

    def _resolve_class_bases(self) -> None:
        classes = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, ClassSymbol)
        }
        nodes = {
            node.value: node
            for node in map(self._decorated_declaration, self._ast.get("body", []))
            if node.type == ASTType.CLASS_DECLARATION
        }
        for name, symbol in classes.items():
            node = nodes.get(name)
            if node is None:
                continue
            self._push_type_parameters(symbol.type_parameters, symbol.type_parameter_bounds)
            try:
                base_types: list[SemanticType] = []
                substitutions: list[dict[str, SemanticType]] = []
                for base_node in node.metadata.get("base_type_arguments", ()):
                    base_name = str(base_node.value)
                    base_symbol = classes.get(base_name)
                    if base_symbol is None:
                        self._raise_error(f"Unknown base class '{base_name}'", node, code="E0361")
                    assert base_symbol is not None
                    arguments = (
                        tuple(self._type_from_ast(argument) for argument in base_node.children)
                        if base_node.type == ASTType.GENERIC_TYPE
                        else ()
                    )
                    expected = len(base_symbol.type_parameters)
                    if arguments and not expected:
                        self._raise_error(f"'{base_name}' is not a generic base", base_node, code="E0372")
                    if len(arguments) != expected:
                        self._raise_error(
                            f"Generic base '{base_name}' expects {expected} argument(s), got {len(arguments)}",
                            base_node,
                            code="E0372",
                        )
                    for argument, argument_node in zip(arguments, base_node.children, strict=True):
                        if argument.name == "Unknown" and argument_node.type == ASTType.IDENTIFIER:
                            self._raise_error(f"Unknown type '{argument_node.value}'", argument_node, code="E0361")
                    bindings = dict(zip(base_symbol.type_parameters, arguments, strict=True))
                    self._validate_type_parameter_bounds(base_symbol, bindings, base_node)
                    if arguments and not any(map(self._contains_type_parameter, arguments)):
                        self._deferred_generic_class_checks.append((base_symbol, bindings, base_node))
                    base_types.append(GenericType(base_symbol.type, arguments) if arguments else base_symbol.type)
                    substitutions.append(bindings)
                symbol.base_types = tuple(base_types)
                symbol.base_substitutions = tuple(substitutions)
                symbol.base_symbols = {}
                for base_name in symbol.bases:
                    resolved_base_symbol = self.current_scope.lookup(base_name)
                    if isinstance(resolved_base_symbol, ClassSymbol):
                        symbol.base_symbols[base_name] = resolved_base_symbol
            finally:
                self._pop_type_parameters()

    def _validate_class_mro(self) -> None:
        nodes: dict[str, ASTNode] = {}
        symbols: list[ClassSymbol] = []
        for node in map(self._decorated_declaration, self._ast.get("body", [])):
            symbol = self.current_scope.lookup(node.value) if node.type == ASTType.CLASS_DECLARATION else None
            if isinstance(symbol, ClassSymbol):
                symbols.append(symbol)
                nodes[symbol.unique_name] = node
        orders: dict[str, list[ClassSymbol]] = {}
        resolving: set[str] = set()

        def linearize(symbol: ClassSymbol) -> list[ClassSymbol]:
            name = symbol.unique_name
            if name not in nodes:
                return [symbol, *(symbol.base_symbols[base] for base in symbol.mro[1:])]
            if name in orders:
                return orders[name]
            if name in resolving:
                self._raise_error(f"Inheritance cycle involving '{symbol.name}'", nodes[name], code="E0377")
            resolving.add(name)
            bases = [symbol.base_symbols[base] for base in symbol.bases]
            pending = [linearize(base) for base in bases] + [bases]
            order = [symbol]
            while pending := [sequence for sequence in pending if sequence]:
                tails = {item.unique_name for sequence in pending for item in sequence[1:]}
                candidate = next((sequence[0] for sequence in pending if sequence[0].unique_name not in tails), None)
                if candidate is None:
                    self._raise_error(
                        f"Inconsistent method resolution order for '{symbol.name}'", nodes[name], code="E0377"
                    )
                assert candidate is not None
                order.append(candidate)
                pending = [
                    sequence[1:] if sequence[0].unique_name == candidate.unique_name else sequence
                    for sequence in pending
                ]
            resolving.remove(name)
            orders[name] = order
            return order

        for symbol in symbols:
            linearize(symbol)
        for symbol in symbols:
            self._name_class_bases(symbol, orders)

    @staticmethod
    def _name_class_bases(symbol: ClassSymbol, orders: dict[str, list[ClassSymbol]]) -> None:
        """Give every base one name in the resolution order of a class.

        A module may import a base under another name, or not see it at all, so two bases can share a name.
        """
        names = {symbol.unique_name: symbol.name}
        for name in symbol.bases:
            names.setdefault(symbol.base_symbols[name].unique_name, name)
        taken = set(names.values())
        bases = {}
        for base in orders[symbol.unique_name][1:]:
            name = names.get(base.unique_name, "")
            if not name:
                name = base.unique_name if base.name in taken else base.name
                taken.add(name)
            bases[name] = base
        symbol.base_symbols = bases
        # The type is shared by everything declared so far; it lists the names of the types that it converts to.
        object.__setattr__(symbol.type, "bases", tuple(base.type.name for base in bases.values()))
        symbol.mro = (symbol.name, *bases)

    def _validate_abstract_classes(self) -> None:
        """Reject concrete classes that retain abstract methods."""
        nodes = {
            node.value: node
            for node in map(self._decorated_declaration, self._ast.get("body", []))
            if node.type == ASTType.CLASS_DECLARATION
        }
        for name, symbol in self.current_scope.symbols.items():
            if not isinstance(symbol, ClassSymbol) or symbol.is_abstract:
                continue
            abstract_methods: dict[str, FunctionSymbol] = {}
            for owner_name in reversed(symbol.mro or (name,)):
                owner = symbol if owner_name == symbol.name else symbol.base_symbols.get(owner_name)
                if not isinstance(owner, ClassSymbol):
                    scoped_owner = self.current_scope.lookup(owner_name)
                    owner = scoped_owner if isinstance(scoped_owner, ClassSymbol) else None
                if not isinstance(owner, ClassSymbol):
                    continue
                for method_name, method in owner.methods.items():
                    if method.is_abstract:
                        abstract_methods[method_name] = method
                    else:
                        abstract_methods.pop(method_name, None)
            if abstract_methods:
                missing = next(iter(abstract_methods))
                self._raise_error(
                    f"Concrete class '{name}' does not implement abstract method '{missing}'",
                    nodes.get(name),
                    code="E0377",
                )


__all__ = ["ClassHierarchyMixin"]
