"""What the text of a value runs: the `to_string` of each object in it, which its real class decides."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from src.analyzer.expressions.text import base_type, stringable_signature, text_parts
from src.analyzer.purity.cells import ELEMENT, Cell
from src.analyzer.purity.facts import BOUND_CALL, UNKNOWN, signature_of
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol
from src.analyzer.types import (
    AssociatedType,
    ClassType,
    JunctionType,
    OptionType,
    ProtocolType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
)
from src.parser.schema import ASTNode

TO_STRING = "to_string"
# Types that a call gives: a type parameter, or the type that a class declares for a protocol.
OPEN_TYPES = (TypeParameterType, AssociatedType)


class TextScannerMixin:
    program: Any
    home: Any
    verb: str

    def text(self: Any, value: Cell | None, kind: SemanticType | None, node: ASTNode) -> None:
        """Add what `string(value)` does."""
        for part, cell in self.text_objects(kind, value):
            if isinstance(part, AssociatedType) and not self.own_types():
                # No call of this function tells the type.
                self.add((UNKNOWN,), node, f"shows a value of type '{part}', which cannot be checked")
                continue
            if isinstance(part, OPEN_TYPES):
                condition = part.name, TO_STRING
                text = self.calls(f"{part}.{TO_STRING}")
                self.add((BOUND_CALL, *condition), node, text)
                self.leak([cell], node, f"{text}, which can change it", condition)
                continue
            for method, types in self.text_methods(part):
                if method is None:
                    self.add((UNKNOWN,), node, f"shows a value of type '{part}', which cannot be checked")
                    continue
                holder = self.program.owner_of(method)
                name = holder.name if holder is not None else str(part)
                self.call_function(method, {"self": cell}, node, types, name, promised=signature_of(method).pure)

    def text_objects(
        self: Any, kind: SemanticType | None, value: Cell | None = None
    ) -> Iterator[tuple[SemanticType, Cell | None]]:
        """The parts of a value whose text can run code. A record has none, since it cannot hold an object."""
        base = base_type(kind) if kind is not None else None
        if kind is None or isinstance(base, (ClassType, ProtocolType, *OPEN_TYPES, UnknownType)):
            yield kind or UnknownType(), value
            return
        members = kind.members if isinstance(kind, JunctionType) else text_parts(kind) or ()
        for position, member in enumerate(members):
            part = value
            if value is not None and not isinstance(kind, (OptionType, ResultType, UnionType)):
                by_position = isinstance(kind, TupleType) and not kind.variadic
                # Reading a part of a value that cannot change needs no cell.
                part = value.field(str(position) if by_position else ELEMENT)
            yield from self.text_objects(member, part)

    def text_methods(self: Any, kind: SemanticType) -> Iterator[tuple[FunctionSymbol | None, dict[str, SemanticType]]]:
        """The methods that can give the text of an object, with the types of their type parameters.

        The real class can be any subclass or, for a protocol, any class that has the other members. None stands for
        code that is not known. An object whose class has no `to_string` shows the name of the class.
        """
        owner = self.program.type_symbol(kind, self.home)
        if isinstance(owner, ProtocolSymbol):
            required = owner.methods.get(TO_STRING)
            if required is not None and signature_of(required).pure:
                return
            candidates = self.program.conforming_classes(owner, self.home)
        elif isinstance(owner, ClassSymbol):
            candidates = self.program.with_subclasses(owner)
        else:
            yield None, {}
            return
        seen: set[int] = set()
        for candidate in candidates:
            method = self.home._find_method(candidate, TO_STRING)
            if method is None or id(method) in seen or stringable_signature(method) is None:
                continue
            seen.add(id(method))
            holder = self.program.owner_of(method)
            known = self.class_bindings(candidate, holder, kind) if candidate is owner else {}
            yield method, {**self.unknown_types(owner, holder), **known}

    def unknown_types(self: Any, owner: Any, holder: Any) -> dict[str, SemanticType]:
        """The type parameters of a class that a value of type `owner` does not tell: it can be a generic subclass."""
        if not isinstance(holder, ClassSymbol) or isinstance(owner, ClassSymbol) and owner.name_of_base(holder):
            return {}
        return {name: UnknownType() for name in holder.type_parameters}


__all__ = ["OPEN_TYPES", "TO_STRING", "TextScannerMixin"]
