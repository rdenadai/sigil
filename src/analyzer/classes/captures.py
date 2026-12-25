"""Reject the lambdas of a method that would keep the receiver alive through a reference cycle."""

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import WEAK, ClassSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    IteratorType,
    ProtocolType,
    SemanticType,
    TaskType,
    TypeParameterType,
)
from src.parser.schema import ASTNode, ASTType

# Types that do not say which objects their values hold.
OPAQUE_TYPES = (FunctionType, IteratorType, ProtocolType, TaskType, TypeParameterType)


class ReceiverCaptureAnalyzerMixin(AnalyzerBase):
    def _reject_receiver_capture(self, node: ASTNode) -> None:
        """Reject a lambda that names `self`, or a local taken from `self` whose value can own it."""
        if not self._class_stack or self.current_scope.lookup("self") is None:
            return
        parameters = {parameter.name for parameter in node.value.params}
        descendants = list(node.children)
        for child in descendants:
            descendants.extend(child.children)
            if child.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS} or child.value in parameters:
                continue
            name = "self" if child.value == "super" else str(child.value)
            if not self._comes_from_receiver(name):
                continue
            symbol = self.current_scope.lookup(name)
            if name == "self" or isinstance(symbol, VariableSymbol) and symbol.type == self._class_stack[-1].type:
                self._raise_error(
                    "Lambdas cannot capture self because this creates an uncollectable cycle",
                    node,
                    code="E0381",
                    help="Capture `Weak(self)` of std.language.weak, and call `get` in the lambda",
                )
            if isinstance(symbol, VariableSymbol) and self._can_own_receiver(symbol.type):
                self._raise_error(
                    f"Lambdas cannot capture '{name}', a '{symbol.type}' taken from self: it can hold self, "
                    "which creates an uncollectable cycle",
                    node,
                    code="E0381",
                )

    def _comes_from_receiver(self, name: str) -> bool:
        """Tell whether a local was initialized from `self`, a member of it, or another such local."""
        seen: set[str] = set()
        while name not in seen:
            if name == "self":
                return True
            seen.add(name)
            symbol = self.current_scope.lookup(name)
            if not isinstance(symbol, VariableSymbol) or not isinstance(symbol.value, str):
                return False
            name = symbol.value
        return False

    def _can_own_receiver(self, kind: SemanticType) -> bool:
        """Tell whether a value of this type can hold, directly or through its members, the current receiver."""
        receiver: ClassSymbol = self._class_stack[-1]
        classes = self._loaded_classes()
        pending = [kind]
        seen: set[SemanticType] = set()
        while pending:
            item = pending.pop()
            if item in seen:
                continue
            seen.add(item)
            if isinstance(item, GenericType) and isinstance(item.base, ClassType) and item.base.name == WEAK:
                continue
            if isinstance(item, OPAQUE_TYPES) or isinstance(getattr(item, "base", None), ProtocolType):
                return True
            for name in ("inner", "success", "error", "element", "key", "value"):
                if isinstance(nested := getattr(item, name, None), SemanticType):
                    pending.append(nested)
            for name in ("members", "elements", "arguments"):
                pending.extend(getattr(item, name, ()))
            base = item.base if isinstance(item, GenericType) else item
            symbol = self._type_symbol(base)
            if isinstance(symbol, RecordSymbol):
                bindings = dict(zip(symbol.type_parameters, getattr(item, "arguments", ()), strict=False))
                pending.extend(self._substitute_type(field.type, bindings) for field in symbol.fields.values())  # type: ignore[attr-defined]
            elif isinstance(symbol, ClassSymbol):
                # A field can hold an object of a derived class.
                for held in (symbol, *(derived for derived in classes if _extends(derived, symbol))):
                    if held is receiver or _extends(receiver, held) or _extends(held, receiver):
                        return True
                    owners = [held.owner(name) for name in held.mro or (held.name,)]
                    fields = {name for owner in owners if isinstance(owner, ClassSymbol) for name in owner.attributes}
                    held_type = item if held is symbol else held.type
                    pending.extend(self._member_type(held, held_type, name) for name in sorted(fields))  # type: ignore[attr-defined]
        return False

    def _loaded_classes(self) -> list[ClassSymbol]:
        """Return the classes of this module and of those analyzed before it, whether or not it imports them."""
        scope = self.current_scope
        while scope.enclosing_scope is not None:
            scope = scope.enclosing_scope
        symbols = [*scope.symbols.values()]
        for module in self.modules.values():
            symbols.extend(module.codegen_symbols.values())
        return [symbol for symbol in symbols if isinstance(symbol, ClassSymbol)]


def _extends(derived: ClassSymbol, base: ClassSymbol) -> bool:
    return any(symbol is base or _extends(symbol, base) for symbol in derived.base_symbols.values())
