"""What a call on a type does: a default runs those of its parts, and the declared defaults of a record."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from src.analyzer.json_methods import JSON_STATIC
from src.analyzer.purity.calls import Arguments
from src.analyzer.purity.cells import Cell, join
from src.analyzer.purity.facts import BOUND_CALL, EFFECT, NOT_EFFECTS, UNKNOWN, Fact
from src.analyzer.static_values import default_parts, has_declared_default
from src.analyzer.symbols import RecordSymbol
from src.analyzer.types import JSON, GenericType, SemanticType
from src.parser.schema import ASTNode


class StaticValueScannerMixin:
    program: Any
    home: Any

    def static_value(self: Any, node: ASTNode) -> Cell:
        kind, call = node.metadata["static_type"], node.children[0]
        arguments = self.arguments(call, call.children)
        if call.value == "default":
            text = self.calls(f"{kind}.default")
            if (parts := self.composed_default(kind)) is None:
                self.bound_call((BOUND_CALL, "", "default"), kind, node, text, None)
            else:
                self.run_defaults((BOUND_CALL, "", "default"), parts, kind, node, text)
        elif call.value in JSON_STATIC:
            return self.call_json(call, kind, arguments, node)
        return Cell()

    def call_json(self: Any, call: ASTNode, kind: SemanticType, arguments: Arguments, node: ASTNode) -> Cell | None:
        """Call the function behind `from_json`, `from_row` or `to_json` of a type that is no class."""
        name = f"{kind}.{call.value}"
        if (found := self.program.json_function(kind, str(call.value))) is None:
            self.add((UNKNOWN,), node, self.calls(name))
            return self.unfollowed(arguments.values(), node, JSON)
        given = dict(zip(found[0].type.parameter_names, arguments.values(), strict=True))
        return self.apply_unit(self.program.unit(found[0]), name, given, node, found[1])

    def composed_default(self: Any, kind: SemanticType) -> list[Any] | None:
        """Return the types and the field initializers that make a default, or None when a method gives it."""
        symbol = self.program.type_symbol(kind, self.home)
        if not isinstance(symbol, RecordSymbol):
            parts = default_parts(kind.wide or kind)
            return None if parts is None else list(dict.fromkeys(parts))
        bindings = (
            dict(zip(symbol.type_parameters, kind.arguments, strict=True)) if isinstance(kind, GenericType) else {}
        )
        undeclared = [field.value.name for field in symbol.declaration.children if not has_declared_default(field)]
        fields = [self.home._substitute_type(symbol.fields[name].type, bindings) for name in undeclared]
        return [*fields, *(unit for _, unit in self.program.record_units(symbol))]

    def run_defaults(self: Any, fact: Fact, parts: list[Any], kind: SemanticType, node: ASTNode, text: str) -> None:
        for part in parts:
            if isinstance(part, SemanticType):
                self.bound_call(fact, part, node, text, None)
                continue
            for effect in self.unit_effects(part):
                self.break_promise(fact[0] != BOUND_CALL, kind, node, part, effect)
                self.add(effect, node, text, part, effect)

    def default_object(self: Any, node: ASTNode, children: Sequence[ASTNode]) -> Cell:
        """The object of a derived `default`: the initializers of its fields run, and the defaults of the others."""
        made, kind = self.new(), self.type_of(node)
        symbol = self.program.type_symbol(kind, self.home)
        for owner in self.program.order(symbol):
            if (fields := self.program.class_unit(owner)) is not None:
                bindings = self.class_bindings(symbol, owner, kind)
                self.apply_unit(fields, symbol.name, {"self": made}, node, bindings, created=True)
        for name, child in zip(node.metadata["default_fields"], children, strict=True):
            join(made.field(name), self.expression(child))
        return made

    def unit_effects(self: Any, unit: Any) -> Iterator[Fact]:
        return (fact for fact in self.program.facts(unit).found if fact[0] not in NOT_EFFECTS or fact[0] == EFFECT)


__all__ = ["StaticValueScannerMixin"]
