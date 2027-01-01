"""What the text of a value, a comparison, an order and a hash run: a method of each object, which its real class decides."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from src.analyzer.core_methods import core_method_root, core_signature
from src.analyzer.expressions.text import base_type, stringable_signature, text_parts
from src.analyzer.purity.cells import ELEMENT, Cell, join
from src.analyzer.purity.facts import BOUND_CALL, UNKNOWN, signature_of
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol
from src.analyzer.types import (
    AssociatedType,
    ClassType,
    CollectionType,
    JunctionType,
    MapType,
    OptionType,
    ProtocolType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType

TO_STRING = "to_string"
EQUALS = "equals"
HASH = "hash"
COMPARE = "compare"
CLONE = "clone"
# A copy of a value indexes the keys of each set and map in it again. A program cannot write this name.
COPY = "copy()"
# What the compiler does with a value to run each of these methods, for an error.
OPERATIONS = {
    TO_STRING: "shows",
    EQUALS: "compares",
    HASH: "hashes",
    COMPARE: "orders",
    CLONE: "clones",
    COPY: "copies",
}
# Types that a call gives: a type parameter, or the type that a class declares for a protocol.
OPEN_TYPES = (TypeParameterType, AssociatedType)


def _key_type(kind: SemanticType | None) -> SemanticType | None:
    """The type of the keys that a set or a map indexes, or None for another type."""
    if isinstance(kind, MapType):
        return kind.key
    return kind.element if isinstance(kind, CollectionType) and kind.name.startswith("set[") else None


def _associated_receiver(node: ASTNode) -> TypeParameterType | None:
    """A direct method result retains the parameter that selected its associated type."""
    if node.type == ASTType.CAST_EXPRESSION and len(node.children) == 1:
        node = node.children[0]
    if node.type != ASTType.CLASS_MEMBER_ACCESS or len(node.children) != 1:
        return None
    member = node.children[0]
    if member.type != ASTType.CALL_EXPRESSION:
        return None
    receiver = member.metadata.get("default_type_substitutions", {}).get("Self")
    return receiver if isinstance(receiver, TypeParameterType) else None


class TextScannerMixin:
    program: Any
    home: Any
    verb: str

    def text(self: Any, value: Cell | None, kind: SemanticType | None, node: ASTNode) -> None:
        """Add what `string(value)` does."""
        self.operate(TO_STRING, (value,), kind, node)

    def compare(self: Any, left: Cell | None, right: Cell | None, kind: SemanticType | None, node: ASTNode) -> None:
        """Add what `left == right` does. A set or a map can compare two values in either order."""
        self.operate(EQUALS, (left, right), kind, node)
        self.operate(EQUALS, (right, left), kind, node)
        self.copy_keys(left, kind, node)
        self.copy_keys(right, kind, node)

    def order(self: Any, left: Cell | None, right: Cell | None, kind: SemanticType | None, node: ASTNode) -> None:
        """Add what `left < right` does."""
        self.operate(COMPARE, (left, right), kind, node)

    def look_up(self: Any, element: Cell | None, value: Cell | None, kind: SemanticType | None, node: ASTNode) -> None:
        """Add what a set or a map does to find a value: it hashes and compares keys."""
        self.operate(HASH, (element,), kind, node)
        self.operate(HASH, (value,), kind, node)
        self.compare(element, value, kind, node)

    def copy_keys(self: Any, value: Cell | None, kind: SemanticType | None, node: ASTNode) -> None:
        """Add what a copy of a value does: each set and map in it indexes its keys again."""
        if isinstance(kind, OPEN_TYPES):
            self.operate(COPY, (value,), kind, node)
        if (key := _key_type(kind)) is not None:
            keys = value.field(ELEMENT) if value is not None else None
            self.look_up(keys, keys, key, node)
        parts = text_parts(kind) or () if kind is not None else ()
        for part in parts if any(True for _ in self.text_objects(kind)) else ():
            # The name of the part is not known, so it is any of them.
            self.copy_keys(value.collapse() if value is not None else None, part, node)

    def operate(
        self: Any, operation: str, values: Sequence[Cell | None], kind: SemanticType | None, node: ASTNode
    ) -> Cell:
        """Add what the core method of each object in a value does, and return what the methods give.

        The values have the type `kind`.
        """
        shows = OPERATIONS[operation]
        given_back = Cell()
        for objects in zip(*(self.text_objects(kind, value) for value in values), strict=True):
            part, cells = objects[0][0], [cell for _, cell in objects]
            if isinstance(part, AssociatedType) and not self.own_types():
                # No call of this function tells the type.
                self.add((UNKNOWN,), node, f"{shows} a value of type '{part}', which cannot be checked")
                continue
            if isinstance(part, OPEN_TYPES):
                name = self.fact_name(part)
                if operation == TO_STRING and isinstance(part, AssociatedType) and part == kind:
                    if (receiver := _associated_receiver(node)) is not None:
                        name = f"@{receiver.name}:{name}"
                condition = name, operation
                text = self.calls(f"{part}.{operation}")
                self.add((BOUND_CALL, *condition), node, text)
                self.leak(cells, node, f"{text}, which can change it", condition)
                continue
            for method, types in self.core_methods(part, operation):
                if method is None:
                    self.add((UNKNOWN,), node, f"{shows} a value of type '{part}', which cannot be checked")
                    continue
                holder = self.program.owner_of(method)
                name = holder.name if holder is not None else str(part)
                names = ("self", *(name for name in signature_of(method).parameter_names if name != "self"))
                given = dict(zip(names, cells, strict=False))
                result = self.call_function(method, given, node, types, name, promised=signature_of(method).pure)
                if operation == CLONE and result is not None:
                    join(given_back if part == kind else given_back.field(ELEMENT), result)
        return given_back

    def text_objects(
        self: Any, kind: SemanticType | None, value: Cell | None = None
    ) -> Iterator[tuple[SemanticType, Cell | None]]:
        """The objects in a value, whose methods can run. A record has none, since it cannot hold an object."""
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

    def core_methods(
        self: Any, kind: SemanticType, name: str
    ) -> Iterator[tuple[FunctionSymbol | None, dict[str, SemanticType]]]:
        """The methods that can give the text or the hash of an object, or compare or order it, with their type arguments.

        The real class can be any subclass or, for a protocol, any class that has the other members. None stands for
        code that is not known. An object without the method shows the name of its class, or has an identity.
        """
        owner = self.program.type_symbol(kind, self.home)
        if isinstance(owner, ProtocolSymbol):
            required = owner.methods.get(name)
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
            method = self.home._find_method(candidate, name)
            if method is None or id(method) in seen or not self.is_core_method(method, candidate):
                continue
            seen.add(id(method))
            holder = self.program.owner_of(method)
            known = self.class_bindings(candidate, holder, kind) if candidate is owner else {}
            yield method, {**self.unknown_types(owner, holder), **known}

    def operations(self: Any, kind: SemanticType, name: str) -> Iterator[tuple[SemanticType, str]]:
        """The objects and type parameters in a type argument, with what an operation on the argument does to each."""
        if name != COPY:
            yield from ((part, name) for part, _ in self.text_objects(kind))
        if name in {COPY, EQUALS}:
            pending = [kind]
            while pending:
                part = pending.pop()
                if (key := _key_type(part)) is not None:
                    yield from ((item, operation) for item, _ in self.text_objects(key) for operation in (HASH, EQUALS))
                elif isinstance(part, OPEN_TYPES):
                    yield part, COPY
                elif any(True for _ in self.text_objects(part)):
                    pending.extend(text_parts(part) or ())
                if isinstance(part, MapType):
                    pending.append(part.value)

    @staticmethod
    def is_core_method(method: FunctionSymbol | None, owner: Any) -> bool:
        """Whether a method of a class or a protocol is the one that the compiler calls."""
        if method is None:
            return False
        if method.name == TO_STRING:
            return stringable_signature(method) is not None
        if isinstance(owner, ClassSymbol):
            return core_method_root(owner, method.name) is not None
        return core_signature(method)

    def unknown_types(self: Any, owner: Any, holder: Any) -> dict[str, SemanticType]:
        """The type parameters of a class that a value of type `owner` does not tell: it can be a generic subclass."""
        if not isinstance(holder, ClassSymbol) or isinstance(owner, ClassSymbol) and owner.name_of_base(holder):
            return {}
        return {name: UnknownType() for name in holder.type_parameters}


__all__ = ["CLONE", "COMPARE", "EQUALS", "HASH", "OPEN_TYPES", "OPERATIONS", "TO_STRING", "TextScannerMixin"]
