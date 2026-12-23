"""Repeat the analysis of a module until the effects its bodies infer match the signatures they were checked against.

The prepass gives every signature its inferred effects before the first body is analyzed, but it resolves calls
without types and can miss one. The visit of that body then finds more effects than its callers, its overrides or a
function value have seen. The module is analyzed again with the effects found so far, so no check has to know
which earlier ones it invalidates. Effects only grow, so this ends; a complete prepass needs one analysis.
"""

from collections.abc import Callable
from dataclasses import fields, is_dataclass
from typing import Any

from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol
from src.analyzer.types import FunctionType
from src.parser.schema import ASTNode, ASTType, ASTTypeValue

EffectFacts = dict[tuple, frozenset[str]]


def ast_restorer(ast: dict[str, Any]) -> Callable[[], None]:
    """Remember a parsed tree, which the analysis rewrites in place; the result puts it back.

    The nodes keep their identity, and the walk does not recurse: a chain of operators can be thousands deep.
    """
    nodes: list[tuple[ASTNode, tuple, tuple, dict, dict]] = []
    others: list[tuple[Any, tuple]] = []
    seen: set[int] = set()
    pending: list[Any] = [ast.get("body", [])]
    while pending:
        item = pending.pop()
        kind = type(item)
        if kind is ASTNode:
            if id(item) in seen:
                continue
            seen.add(id(item))
            value = item.value
            state = (item.type, value, item.children, item.token)
            nodes.append((item, state, tuple(item.children), item.metadata, dict(item.metadata)))
            pending.extend(item.children)
            if value is not None and type(value) is not str:
                pending.append(value)
            if item.metadata:
                pending.extend(item.metadata.values())
        elif kind is list or kind is tuple:
            if kind is list:
                others.append((item, tuple(item)))
            pending.extend(item)
        elif kind.__module__ == ASTNode.__module__ and is_dataclass(kind):
            values = tuple(getattr(item, field.name) for field in fields(kind))
            # Only the parameters are frozen.
            if kind is not ASTTypeValue:
                others.append((item, values))
            pending.extend(values)

    def restore() -> None:
        for node, state, children, metadata, entries in nodes:
            node.type, node.value, node.children, node.token = state
            node.children[:] = children
            # The analysis can make two nodes share one dictionary, so each gets its own back.
            node.metadata = metadata
            metadata.clear()
            metadata.update(entries)
        for item, values in others:
            if isinstance(item, list):
                item[:] = values
            else:
                for field, value in zip(fields(item), values, strict=True):
                    setattr(item, field.name, value)
        ast.pop("module_exports", None)

    return restore


class EffectFixpointMixin:
    def analyze(self: Any) -> Any:
        restore = ast_restorer(self._ast)
        while True:
            failure = None
            result = None
            try:
                result = self._analyze_module()
            except (SemanticError, SemanticExceptionGroup) as error:
                failure = error
            known = self._known_effects
            found = self._grown_effects()
            if found == known:
                if failure is not None:
                    raise failure
                return result
            called = self._called_methods
            restore()
            ast = self._ast
            options = {
                "modules": self.modules,
                "module_name": self._module_namespace,
                "native_symbols": self._native_symbols,
            }
            # Some state is created on first use, such as the errors reported once per type.
            self.__dict__.clear()
            self.__init__(ast, **options)  # type: ignore[misc]
            self._known_effects = found
            self._called_methods = called

    def _effect_facts(self: Any) -> EffectFacts:
        """The effects of every function, method, protocol method, default argument and class initializer, by prepass fact."""
        facts: EffectFacts = {}

        def add(name: str, symbol: object) -> None:
            if isinstance(symbol, FunctionSymbol) and isinstance(symbol.type, FunctionType):
                facts["body", name] = symbol.type.effects
                for index, effects in enumerate(symbol.type.default_effects):
                    facts["default", name, index] = effects

        for declaration in self._ast.get("body", []):
            node = self._decorated_declaration(declaration)
            if node.type == ASTType.FUNCTION_DECLARATION:
                add(node.value.name, self.current_scope.lookup(node.value.name))
            elif node.type == ASTType.CLASS_DECLARATION:
                symbol = self.current_scope.lookup(node.value)
                if isinstance(symbol, ClassSymbol):
                    facts["class", symbol.name] = self._class_initializer_effects(symbol)
                    for name, method in symbol.methods.items():
                        add(f"{symbol.name}.<method:{name}>", method)
            elif node.type == ASTType.PROTOCOL_DECLARATION:
                symbol = self.current_scope.lookup(node.value.name)
                if isinstance(symbol, ProtocolSymbol):
                    for name, method in symbol.methods.items():
                        add(f"{symbol.name}.<protocol:{name}>", method)
        return facts

    def _grown_effects(self: Any) -> EffectFacts:
        """Add to the known effects those that a body has beyond the signature that was in use before its visit."""
        assumed = self._assumed_effects
        known = self._known_effects
        if assumed is None:
            return known
        grown = {
            fact: effects
            for fact, effects in self._effect_facts().items()
            if not effects <= assumed.get(fact, frozenset())
        }
        return {**known, **{fact: effects | known.get(fact, frozenset()) for fact, effects in grown.items()}}
