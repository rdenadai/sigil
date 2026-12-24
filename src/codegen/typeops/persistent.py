"""TypeOps of the persistent collections, whose frozen copies share nodes and which compare by content."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import is_persistent_class
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    ResultType,
    SemanticType,
    UnionType,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_POINTER = ir.IntType(8).as_pointer()


class PersistentTypeOpsCodegenMixin:
    if TYPE_CHECKING:
        _class_type_substitutions: dict[str, dict[str, SemanticType]]
        _class_types: dict[str, ir.IdentifiedStructType]
        _virtual_method: Callable[[ir.IRBuilder, ir.Value, str, int, ir.Function], ir.Value]
        _vtable_globals: dict[str, ir.GlobalVariable]
        _vtable_slots: dict[str, dict[str, int]]
        module: ir.Module

    def _persistent_layout(self, semantic_type: SemanticType) -> str | None:
        """Return the layout of a class of std.collections, or None for every other type."""
        if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType):
            name = self._specialized_class_name(  # type: ignore[attr-defined]
                semantic_type.base.name, semantic_type.arguments
            )
        elif isinstance(semantic_type, ClassType):
            name = semantic_type.name
        else:
            return None
        return name if is_persistent_class(name) else None

    def _never_changes(self, semantic_type: SemanticType) -> bool:
        """Tell whether a copy may share the values of a type. Tuples and records hold frozen copies already."""
        if (layout := self._persistent_layout(semantic_type)) is not None:
            return all(map(self._never_changes, self._class_type_substitutions[layout].values()))
        if isinstance(semantic_type, OptionType):
            return self._never_changes(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return self._never_changes(semantic_type.success) and self._never_changes(semantic_type.error)
        if isinstance(semantic_type, UnionType):
            return all(map(self._never_changes, semantic_type.members))
        base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        return not isinstance(base, (ArrayType, CollectionType, MapType, MatrixType, ClassType, ProtocolType))

    def _has_layout(self, builder: ir.IRBuilder, value: ir.Value, layout: str) -> ir.Value:
        """Tell whether an object has exactly this class: a subclass can have fields that change."""
        item = builder.bitcast(value, self._class_types[layout].as_pointer())
        vtable = builder.load(builder.gep(item, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)]))
        return builder.icmp_unsigned(
            "==", builder.bitcast(vtable, _POINTER), self._vtable_globals[layout].bitcast(_POINTER)
        )

    def _emit_persistent_copy(
        self, builder: ir.IRBuilder, semantic_type: SemanticType, destination: ir.Value, source: ir.Value
    ) -> None:
        """Share an object that cannot change, and go on after this for one that needs a copy."""
        layout = self._persistent_layout(semantic_type)
        if layout is None:
            return
        value = builder.load(source)
        shared = self._has_layout(builder, value, layout)
        if not self._never_changes(semantic_type):
            # What a frozen object holds is frozen too.
            header = builder.load(builder.bitcast(value, ir.IntType(64).as_pointer()))
            shared = builder.and_(shared, builder.icmp_signed("<", header, ir.Constant(header.type, 0)))
        with builder.if_then(shared):
            retain = self.module.globals.get("sigil_class_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (_POINTER,)), name="sigil_class_retain"
            )
            builder.call(retain, (builder.bitcast(value, _POINTER),))
            builder.store(value, destination)
            builder.ret_void()

    def _emit_persistent_freeze(self, builder: ir.IRBuilder, semantic_type: SemanticType, slot: ir.Value) -> None:
        """Leave an object that `_emit_persistent_copy` shares alone: the program still holds it."""
        layout = self._persistent_layout(semantic_type)
        if layout is None or not self._never_changes(semantic_type):
            return
        value = builder.load(builder.bitcast(slot, _POINTER.as_pointer()))
        with builder.if_then(self._has_layout(builder, value, layout)):
            builder.ret(ir.Constant(ir.IntType(1), 1))

    def _persistent_method(self, semantic_type: SemanticType, name: str) -> ir.Function | None:
        """Return the `equals` or `hash` of a persistent collection; its private nodes have none."""
        layout = self._persistent_layout(semantic_type)
        if layout is None or name not in self._vtable_slots.get(layout, {}):
            return None
        function = self.module.globals.get(f"{layout}.{name}")
        return function if isinstance(function, ir.Function) else None

    def _call_persistent_method(
        self, builder: ir.IRBuilder, function: ir.Function, name: str, values: tuple[ir.Value, ...]
    ) -> ir.Value:
        """Call the method that the class of the first object has."""
        layout = function.name.removesuffix(f".{name}")
        arguments = [
            builder.bitcast(value, argument.type) for value, argument in zip(values, function.args, strict=True)
        ]
        method = self._virtual_method(builder, arguments[0], name, self._vtable_slots[layout][name], function)
        return builder.call(method, arguments)

    def _emit_persistent_protocol_equality(self, layout: str) -> tuple[ir.Constant, ir.Constant, ir.Constant] | None:
        """Return the type tag, equal and hash witness slots of a persistent collection behind a protocol."""
        slots = []
        for name, returns, count in (("equals", ir.IntType(1), 2), ("hash", ir.IntType(64), 1)):
            method = self._persistent_method(ClassType(layout), name)
            if method is None:
                return None
            function = ir.Function(
                self.module,
                ir.FunctionType(returns, (_POINTER,) * count),
                name=self.module.scope.deduplicate(f"sigil.protocol.{name}.{layout}"),
            )
            function.linkage = "internal"
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            builder.ret(self._call_persistent_method(builder, method, name, function.args))
            slots.append(function.bitcast(_POINTER))
        # Every module sees one vtable of a class, so its address tells the class.
        return self._vtable_globals[layout].bitcast(_POINTER), slots[0], slots[1]
