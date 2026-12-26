"""Which values reach a method that a class declares when the runtime shows, compares or hashes them."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_methods import RETURNS, core_method_root, core_methods, equality_root
from src.analyzer.expressions.text import base_type, text_parts
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    JunctionType,
    MapType,
    ProtocolType,
    SemanticType,
    TupleType,
    UnionType,
)

from src.parser.schema import ASTNode

_POINTER = ir.IntType(8).as_pointer()
_BOOL = ir.IntType(1)
_HASH = ir.IntType(64)
_INDEX = ir.IntType(32)


class MethodTypeOpsCodegenMixin:
    """Find the user methods behind an operation of the runtime."""

    def _program_calls(self: Any, method: str) -> bool:
        """Report whether a class of the program declares a core method, in any module."""
        known = self._analysis.get("core_methods")
        if known is None:
            known = self._analysis["core_methods"] = core_methods(self._analysis["symbols"].values())
        return method in known

    def _calls_method(self: Any, kind: SemanticType, method: str, seen: set[SemanticType] | None = None) -> bool:
        """Report whether an operation on a value runs a core method of a class.

        Such a method can drop the value from the variable that holds it, so the operation keeps a reference.
        """
        if not self._program_calls(method):
            return False
        base = base_type(kind)
        if isinstance(base, ProtocolType):
            return True
        if isinstance(base, ClassType):
            layout, candidates = self._class_layout_candidates(kind)
            return any(
                symbol is not None and method in core_methods((symbol,))
                for symbol in map(self._layout_symbol, (layout, *candidates))
            )
        seen = set() if seen is None else seen
        if kind in seen:
            return False
        seen.add(kind)
        # A record and an enum cannot hold an object.
        parts = kind.members if isinstance(kind, JunctionType) else text_parts(kind) or ()
        return any(self._calls_method(part, method, seen) for part in parts)

    def _layout_symbol(self: Any, layout: str) -> Any:
        return self._class_symbol_by_name(layout.split(".", 1)[0])

    def _hold_value(self: Any, builder: ir.IRBuilder, kind: SemanticType, address: ir.Value, *, release: bool) -> None:
        callback = self._emit_type_ops_callbacks(kind)[2 if release else 1]
        builder.call(callback, (builder.bitcast(address, ir.IntType(8).as_pointer()),))

    # The references that keep the operands of an operation alive while a method runs.

    def _is_counted(self: Any, kind: SemanticType) -> bool:
        return (
            self._managed_runtime(kind, "release") is not None
            or self._managed_value_needs_traversal(kind)
            or self._type_ops_contains_complex(kind)
        )

    def _hold_borrowed(
        self: Any, operands: list[tuple[ASTNode, ir.Value, SemanticType]], compared: SemanticType
    ) -> list[tuple[ir.Value, SemanticType]]:
        """Retain the operands that belong to variables, and return them for the caller to release."""
        if not self._calls_method(compared, "equals"):
            return []
        held = [
            (value, kind)
            for node, value, kind in operands
            if self._is_counted(kind) and self._junction_expression_is_borrowed(node)
        ]
        for value, kind in held:
            self._retain_managed(value, kind)
        return held

    def _emit_held_operation(self: Any, kind: SemanticType, operation: int | ir.Function, *slots: ir.Value) -> ir.Value:
        """Run an operation on the values in some slots, holding them while a method can replace their variables.

        It is a function, or the number of a callback of the type.
        """
        if self._type_ops_contains_complex(kind):
            # A complex value has no count: to hold it puts a copy in the slot, and the caller has its own copy there.
            layout = self._collection_element_llvm_type(kind).as_pointer()
            values = [self._builder.load(self._builder.bitcast(slot, layout)) for slot in slots]
            slots = tuple(self._store_member_operand(value, kind, "held_value") for value in values)
        for slot in slots:
            self._hold_value(self._builder, kind, slot, release=False)
        function = self._emit_type_ops_callbacks(kind)[operation] if isinstance(operation, int) else operation
        result = self._builder.call(function, [self._void_pointer(slot) for slot in slots], name="method_result")
        for slot in slots:
            self._hold_value(self._builder, kind, slot, release=True)
        return result

    # A frozen copy hashes the keys of every set and map in the value again.

    def _copy_runs_methods(self: Any, kind: SemanticType) -> bool:
        """Report whether a method can drop a value of several parts from its variable while it is copied.

        A collection holds itself while the runtime copies it.
        """
        if not self._program_calls("equals"):
            return False
        if isinstance(base_type(kind), ClassType):
            return True
        if isinstance(kind, JunctionType) or isinstance(kind, TupleType) and not kind.variadic:
            parts = list(kind.members if isinstance(kind, JunctionType) else kind.elements)
            while parts:
                part = parts.pop()
                if isinstance(base_type(part), (ClassType, ProtocolType)):
                    return True
                parts.extend(part.members if isinstance(part, JunctionType) else text_parts(part) or ())
        return False

    def _emit_held_copy(self: Any, function: ir.Function, kind: SemanticType, callbacks: Any) -> None:
        """Wrap the copy of a value, so that it reads a value that nothing else can release."""
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        layout = self._type_ops_llvm_type(kind)
        slot = builder.alloca(layout)
        builder.store(builder.load(builder.bitcast(function.args[1], layout.as_pointer())), slot)
        source = builder.bitcast(slot, _POINTER)
        builder.call(callbacks[1], (source,))
        builder.call(callbacks[0], (function.args[0], source))
        builder.call(callbacks[2], (source,))
        builder.ret_void()

    def _emit_provided_equality(
        self: Any, node: ASTNode, value: ir.Value, kind: SemanticType, *, provided: bool
    ) -> ir.Value | None:
        """Lower `x.equals(y)`, `x.compare(y)`, `x.hash()` and `hash(x)` to the operation of the type."""
        base = base_type(kind)
        if not provided:
            # A generic body calls the method of its bound, which this type may declare itself.
            if isinstance(base, ProtocolType):
                return None
            symbol = self._layout_symbol(base.name) if isinstance(base, ClassType) else None
            if isinstance(symbol, ClassSymbol) and symbol.method_roots(node.value):
                return None
        if node.value == "hash":
            return self._emit_held_operation(kind, 5, self._store_member_operand(value, kind, "compared_value"))
        # The receiver belongs to its variable, which the argument can replace. An early exit from it releases this too.
        if counted := self._is_counted(kind):
            value = self._acquire_value(value, kind, track=True)
        slot = self._store_member_operand(value, kind, "compared_value")
        with self._provided_arguments(node) as (argument,):
            operand, operand_slot = self._emit_member_operand(argument, kind, "compared_argument")
            operation = self._order_function(kind) if node.value == "compare" else 4
            result = self._emit_held_operation(kind, operation, slot, operand_slot)
            self._release_collection_operand(argument, operand, kind)
        if counted:
            self._release_expression_temporary(value, kind)
        return result

    # Objects that compare with their own `equals`.

    def _equality_layout(self: Any, layout: str) -> str | None:
        """Return the layout whose `equals` compares the objects of a class, or None when identity does."""
        symbol = self._layout_symbol(layout)
        root = equality_root(symbol) if isinstance(symbol, ClassSymbol) else None
        if root is None:
            return None
        return self._owner_layout_name(layout, symbol.name_of_base(root), root)

    def _emit_method_equality(self: Any, kind: SemanticType, equal: ir.Function, hash_function: ir.Function) -> None:
        """Fill the callbacks of a class whose objects, or those of a subclass, compare with a method.

        `equal` has its entry block already. Two objects compare with `equals` when their classes got it from one
        class, so the answer does not depend on the type that the program sees them through, nor on their order.
        """
        layout, candidates = self._class_layout_candidates(kind)
        builders = [ir.IRBuilder(equal.blocks[0]), ir.IRBuilder(hash_function.append_basic_block("entry"))]
        if self._equality_layout(layout) is not None:
            for builder, function, method in zip(builders, (equal, hash_function), ("equals", "hash"), strict=True):
                objects = [self._load_object(builder, address) for address in function.args]
                builder.ret(self._call_core_method(builder, layout, method, objects))
            return
        roots: dict[str, list[str]] = {}
        for candidate in candidates:
            if (root := self._equality_layout(candidate)) is not None:
                roots.setdefault(root, []).append(candidate)
        identity = self._emit_protocol_identity(layout)
        for builder, function, callback in zip(builders, (equal, hash_function), (4, 5), strict=True):
            objects = [self._load_object(builder, address) for address in function.args]
            indices = [self._root_index(builder, layout, value, roots.values()) for value in objects]
            if len(indices) == 2:
                with builder.if_then(builder.icmp_unsigned("!=", *indices)):
                    builder.ret(ir.Constant(_BOOL, 0))
            by_identity = function.append_basic_block("identity")
            switch = builder.switch(indices[0], by_identity)
            for index, root in enumerate(roots, start=1):
                block = function.append_basic_block("root")
                switch.add_case(index, block)
                builder.position_at_end(block)
                builder.ret(builder.call(self._emit_type_ops_callbacks(ClassType(root))[callback], function.args))
            builder.position_at_end(by_identity)
            identities = [builder.call(identity, (value,)) for value in objects]
            builder.ret(builder.icmp_unsigned("==", *identities) if len(identities) == 2 else identities[0])

    def _root_index(self: Any, builder: ir.IRBuilder, layout: str, value: ir.Value, roots: Any) -> ir.Value:
        """Number the class that gave an object its `equals`, from 1, or 0 for an object that compares identity."""
        item = builder.bitcast(value, self._class_types[layout].as_pointer())
        vtable = builder.bitcast(builder.load(self._part(builder, item, 1)), _POINTER)
        result = ir.Constant(_INDEX, 0)
        for index, layouts in enumerate(roots, start=1):
            for candidate in layouts:
                found = builder.icmp_unsigned("==", vtable, self._vtable_globals[candidate].bitcast(_POINTER))
                result = builder.select(found, ir.Constant(_INDEX, index), result)
        return result

    @staticmethod
    def _load_object(builder: ir.IRBuilder, address: ir.Value) -> ir.Value:
        return builder.load(builder.bitcast(address, _POINTER.as_pointer()))

    def _call_core_method(self: Any, builder: ir.IRBuilder, layout: str, method: str, objects: list[ir.Value]) -> Any:
        """Call `equals`, `hash`, `compare` or `clone` of the first object, whose class can override it."""
        symbol = self._layout_symbol(layout)
        if method == "hash" and core_method_root(symbol, method) is None:
            # The class has no `hash`, so it is no key. A key of a base class can still hold one of its objects.
            return ir.Constant(_HASH, 0)
        receiver = builder.bitcast(objects[0], self._class_types[layout].as_pointer())
        returns = _POINTER if method == "clone" else self._llvm_type(RETURNS[method])
        signature = ir.FunctionType(returns, [_POINTER] * len(objects))
        slot = self._vtable_slots[layout][method]
        function = self._virtual_method(builder, receiver, method, slot, signature)
        if method != "hash":
            return builder.call(function, objects)
        # The method can keep what it computes, so it does not see the hashes with the secret of the process.
        flag = ir.IntType(8)
        before = builder.call(self._hash_function("sigil_hash_leave", flag), ())
        result = builder.call(function, objects)
        builder.call(self._hash_function("sigil_hash_return", ir.VoidType(), flag), (before,))
        return result

    def _emit_object_equality(self: Any, root: str) -> tuple[ir.Constant, ir.Function, ir.Function]:
        """Return the type tag, `equal` and `hash` of a witness, for the objects that compare with one `equals`."""
        name = f"sigil.class.tag.{root}"
        tag = self.module.globals.get(name)
        if not isinstance(tag, ir.GlobalVariable):
            # One tag in all linked modules, so that values made in different modules compare.
            tag = ir.GlobalVariable(self.module, ir.IntType(8), name=name)
            tag.initializer = ir.Constant(ir.IntType(8), 0)
            tag.global_constant = True
            tag.linkage = "linkonce_odr"
        functions = []
        callbacks = self._emit_type_ops_callbacks(ClassType(root))
        for operation, returned, count, callback in (
            ("equal", _BOOL, 2, callbacks[4]),
            ("hash", _HASH, 1, callbacks[5]),
        ):
            name = f"sigil.protocol.{operation}.root.{root}"
            function = self.module.globals.get(name)
            if not isinstance(function, ir.Function):
                function = ir.Function(self.module, ir.FunctionType(returned, [_POINTER] * count), name=name)
                function.linkage = "internal"
                builder = ir.IRBuilder(function.append_basic_block("entry"))
                slots = [builder.alloca(_POINTER) for _ in function.args]
                for argument, slot in zip(function.args, slots, strict=True):
                    builder.store(argument, slot)
                builder.ret(builder.call(callback, [builder.bitcast(slot, _POINTER) for slot in slots]))
            functions.append(function)
        return tag.bitcast(_POINTER), functions[0], functions[1]

    def _emit_record_equality_adapter(
        self: Any, protocol: ProtocolSymbol, layout: str, kind: SemanticType, method: str
    ) -> ir.Constant:
        """Return the `equals`, `compare` or `hash` of a witness for a boxed record."""
        tag, equal, hash_function = self._emit_record_protocol_equality(layout, kind)
        if method == "hash":
            return hash_function
        value_type = self._protocol_llvm_type(protocol.type)
        name = f"sigil.protocol.{self._protocol_codegen_name(protocol)}.{layout}.{method}"
        returns = _BOOL if method == "equals" else self._llvm_type(RETURNS[method])
        adapter = ir.Function(self.module, ir.FunctionType(returns, (_POINTER, value_type)), name=name)
        adapter.linkage = "internal"
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        other = adapter.args[1]
        # Like the method of a class, it takes a value of its own type only.
        with builder.if_then(builder.icmp_unsigned("!=", self._protocol_witness_slot(builder, other, 4), tag)):
            builder.branch(self._trap_target("self_mismatch", builder))
        if method == "compare":
            box = self._record_box_types[layout].as_pointer()
            boxes = [builder.bitcast(item, box) for item in (adapter.args[0], builder.extract_value(other, 0))]
            values = [builder.bitcast(self._part(builder, item, 2), _POINTER) for item in boxes]
            builder.ret(builder.call(self._order_function(kind), values))
            return adapter.bitcast(_POINTER)
        compare = builder.bitcast(equal, ir.FunctionType(_BOOL, (_POINTER, _POINTER)).as_pointer())
        builder.ret(builder.call(compare, (adapter.args[0], builder.extract_value(other, 0))))
        return adapter.bitcast(_POINTER)

    # The comparison of contents that tells whether a write changes a collection. It never runs a method.

    def _compares_content_by_method(self: Any, kind: SemanticType) -> bool:
        if isinstance(kind, MapType):
            return self._calls_method(kind.key, "equals")
        if isinstance(kind, CollectionType):
            return kind.name.startswith("set[") and self._calls_method(kind.element, "equals")
        return (isinstance(kind, JunctionType) or self._protocol_value_type(kind)) and self._calls_method(
            kind, "equals"
        )

    def _union_has_own_content(self: Any, kind: SemanticType) -> bool:
        """Whether `==` is not the test for a change: for the same collection, it reads all the elements."""
        return isinstance(kind, UnionType) and (
            any(isinstance(member, (ArrayType, CollectionType, MapType)) for member in kind.members)
            or self._calls_method(kind, "equals")
        )

    def _emit_same_handle(self: Any, kind: SemanticType) -> ir.Function:
        """Compare the object that two values point to: others count as a change."""
        function = self._new_type_ops_function(f".sigil.typeops.{kind}.content_equal", _BOOL, (_POINTER, _POINTER))
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        objects = [self._load_object(builder, address) for address in function.args]
        builder.ret(builder.icmp_unsigned("==", *objects))
        return function
