"""The frozen copies of persistent collections, which share nodes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import is_persistent_class, is_value_class, qualified_codegen_name
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    MapType,
    MatrixType,
    OptionType,
    PrimitiveType,
    ProtocolType,
    ResultType,
    SemanticType,
    UnionType,
)
from src.codegen.expressions.lifetimes import REPLACED_RECEIVER
from src.parser.schema import ASTNode, ASTType

_POINTER = ir.IntType(8).as_pointer()
# Metadata of a call whose result replaces its receiver: the target of the assignment, and the access with the call.
RECEIVER_ENDS = "receiver_ends"


class PersistentTypeOpsCodegenMixin:
    if TYPE_CHECKING:
        _class_type_substitutions: dict[str, dict[str, SemanticType]]
        _class_types: dict[str, ir.IdentifiedStructType]
        _vtable_globals: dict[str, ir.GlobalVariable]
        module: ir.Module

    @staticmethod
    def _mark_receiver_ends(assignment: ASTNode) -> None:
        """Mark the call in `x := x.append(v)` or `a.x := a.x.append(v)`: the assignment releases its receiver."""
        path, access = assignment.children
        while path.value == access.value and access.type == ASTType.CLASS_MEMBER_ACCESS and access.children:
            if not path.children:
                if access.children[0].type == ASTType.CALL_EXPRESSION:
                    access.children[0].metadata[RECEIVER_ENDS] = (assignment.children[0], access)
                return
            path, access = path.children[0], access.children[0]

    def _method_in_place(self, layout: str, call: ASTNode, method: ir.Value, receiver: ir.Value) -> ir.Value:
        """Choose the update that changes the receiver, for a persistent collection that nothing else can reach.

        With one reference, the assignment destroys the receiver as soon as the method returns, whatever holds it: a
        local, a frame of an effect that can resume again, a field or a module variable.
        """
        update = self.module.globals.get(f"{layout}.{call.value}_in_place")
        if RECEIVER_ENDS not in call.metadata or not is_persistent_class(layout) or not isinstance(update, ir.Function):
            return method
        target, access = call.metadata.pop(RECEIVER_ENDS)
        if not self._only_the_update_runs(layout, target):
            return method
        builder: ir.IRBuilder = self._builder  # type: ignore[attr-defined]
        kept = REPLACED_RECEIVER in access.metadata
        # A frozen object has the top bit of its count set.
        header = builder.load(builder.bitcast(receiver, ir.IntType(64).as_pointer()), name="object_header")
        chosen = builder.icmp_unsigned("==", header, ir.Constant(header.type, 2 if kept else 1), name="held_once")
        if kept:
            # This expression has the second reference, and an argument can have replaced what the target holds.
            held = self._read_assignable(target)  # type: ignore[attr-defined]
            chosen = builder.and_(chosen, builder.icmp_unsigned("==", held, builder.bitcast(receiver, held.type)))
        # A subclass can have its own version of the method.
        chosen = builder.and_(chosen, self._has_layout(builder, receiver, layout))
        return builder.select(chosen, update, method, name="update_method")

    def _only_the_update_runs(self, layout: str, target: ASTNode) -> bool:
        """Tell whether no code of the program can read the target while an update changes its collection.

        The hash and the equality of a key can be methods of the program, which can take a reference to what a field
        or a module variable holds. They cannot reach a local, nor a field of a collection.
        """
        if target.type == ASTType.IDENTIFIER and str(target.value) in self._locals:  # type: ignore[attr-defined]
            return True
        owner = self._local_semantic_types.get(str(target.value))  # type: ignore[attr-defined]
        if owner is not None and self._persistent_layout(owner) is not None:
            return True
        # The first type argument is the type of the keys, and a vector has none.
        key = next(iter(self._class_type_substitutions[layout].values()))
        return isinstance(key, PrimitiveType) or layout.startswith(
            qualified_codegen_name("std.data.collections", "PersistentVector")
        )

    def _persistent_layout(self, semantic_type: SemanticType) -> str | None:
        """Return the layout of a class of std.data.collections, or None for every other type."""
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
            return is_value_class(layout) or all(
                map(self._never_changes, self._class_type_substitutions[layout].values())
            )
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
