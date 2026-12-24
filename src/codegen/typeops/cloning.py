"""`clone(value)`: one function for each type that writes a copy which shares nothing that can change."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_methods import core_method_root
from src.analyzer.expressions.text import base_type
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    ResultType,
    SemanticType,
    UnionType,
)
from src.codegen.ffi import compiler_c_function
from src.parser.schema import ASTNode

_POINTER = ir.IntType(8).as_pointer()
_INDEX = ir.IntType(32)


class CloneTypeOpsCodegenMixin:
    """Emit the functions that copy the values of a type."""

    def _emit_provided_clone(self: Any, value: ir.Value, kind: SemanticType, *, provided: bool) -> ir.Value | None:
        """Lower `clone(x)` and `x.clone()`, or return None for a call of the method that the type declares."""
        base = base_type(kind)
        if not provided:
            # A generic body calls the method of its bound, which this type may declare itself.
            if isinstance(base, ProtocolType):
                return None
            symbol = self._layout_symbol(base.name) if isinstance(base, ClassType) else None
            if isinstance(symbol, ClassSymbol) and symbol.method_roots("clone"):
                return None
        if self._type_ops_contains_complex(kind) and self._never_changes(kind):
            return self._acquire_value(value, kind)
        slot = self._store_member_operand(value, kind, "cloned_value")
        if self._never_changes(kind):
            self._hold_value(self._builder, kind, slot, release=False)
            return self._load_member_element(slot, kind)
        copy = self._entry_alloca(slot.type.pointee, "clone")
        # A method retains `self`, and the runtime holds a collection, so a `clone` that drops the variable is safe.
        self._builder.call(self._clone_function(kind), (self._void_pointer(copy), self._void_pointer(slot)))
        return self._load_member_element(copy, kind)

    def _clone_function(self: Any, kind: SemanticType) -> ir.Function:
        """Return the function that writes to its first address a copy of the value at the second."""
        name = f".sigil.clone.{kind}"
        function = self.module.globals.get(name)
        if isinstance(function, ir.Function):
            return function
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (_POINTER, _POINTER)), name=name)
        function.linkage = "internal"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        layout = self._type_ops_llvm_type(kind).as_pointer()
        target, source = (builder.bitcast(address, layout) for address in function.args)
        value = builder.load(source)
        if self._never_changes(kind):
            builder.store(value, target)
            self._hold_value(builder, kind, target, release=False)
        elif isinstance(kind, (OptionType, ResultType)):
            builder.store(value, target)
            self._emit_tagged_clone(builder, kind, target, source)
        elif isinstance(kind, UnionType):
            self._emit_union_clone(builder, kind, value, target)
        elif isinstance(base_type(kind), ProtocolType):
            protocol = self._protocols[self._protocol_global_name(kind)]
            if (slot := self._protocol_slots[protocol.type.name].get("clone")) is None:
                return self._emit_missing_operation(builder, function)
            method = builder.load(self._part(builder, builder.extract_value(value, 1), slot))
            signature = ir.FunctionType(self._protocol_llvm_type(protocol.type), (_POINTER,)).as_pointer()
            builder.store(builder.call(builder.bitcast(method, signature), (builder.extract_value(value, 0),)), target)
        elif isinstance(base_type(kind), ClassType):
            class_layout, _ = self._class_layout_candidates(kind)
            if core_method_root(self._layout_symbol(class_layout), "clone") is None:
                return self._emit_missing_operation(builder, function)
            result = self._call_core_method(builder, class_layout, "clone", [builder.bitcast(value, _POINTER)])
            builder.store(builder.bitcast(result, value.type), target)
        elif isinstance(kind, (ArrayType, CollectionType, MapType, MatrixType)):
            builder.store(builder.bitcast(self._emit_container_clone(builder, kind, value), value.type), target)
        else:
            return self._emit_missing_operation(builder, function)
        builder.ret_void()
        return function

    def _emit_missing_operation(self: Any, builder: ir.IRBuilder, function: ir.Function) -> ir.Function:
        """End the program in a copy or an order that a type does not have.

        Only a method of a generic class reaches it, for type arguments with which the analyzer rejects each call.
        """
        builder.call(compiler_c_function(self.module, "abort"), ())
        builder.unreachable()
        return function

    def _emit_container_clone(self: Any, builder: ir.IRBuilder, kind: SemanticType, value: ir.Value) -> ir.Value:
        source = builder.bitcast(value, _POINTER)
        if isinstance(kind, MatrixType):
            return builder.call(self._builtin_member_runtime("sigil_matrix_copy", _POINTER, _POINTER), (source,))
        parts = (kind.key, kind.value) if isinstance(kind, MapType) else (kind.element,)  # type: ignore[attr-defined]
        name = "array" if isinstance(kind, ArrayType) else "map" if len(parts) == 2 else kind.name.partition("[")[0]
        # Null keeps an element that cannot change.
        copies = [
            ir.Constant(_POINTER, None) if self._never_changes(part) else self._clone_function(part).bitcast(_POINTER)
            for part in parts
        ]
        runtime = self._builtin_member_runtime(f"sigil_{name}_clone", *[_POINTER] * (2 + len(parts)))
        return builder.call(runtime, (source, *copies))

    def _emit_tagged_clone(
        self: Any, builder: ir.IRBuilder, kind: OptionType | ResultType, target: ir.Value, source: ir.Value
    ) -> None:
        """Copy what an Option or a Result has. The target holds the bits of the source already."""

        def part(inner: SemanticType, index: int) -> None:
            addresses = [builder.bitcast(self._part(builder, item, index), _POINTER) for item in (target, source)]
            builder.call(self._clone_function(inner), addresses)

        tag = builder.load(self._part(builder, source, 0))
        if isinstance(kind, OptionType):
            with builder.if_then(tag):
                part(kind.inner, 1)
            return
        with builder.if_else(builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 1))) as (success, failure):
            with success:
                part(kind.success, 1)
            with failure:
                part(kind.error, 2)

    def _emit_union_clone(self: Any, builder: ir.IRBuilder, kind: UnionType, value: ir.Value, target: ir.Value) -> None:
        tag = builder.extract_value(value, 0)
        done = builder.append_basic_block("done")
        switch = builder.switch(tag, done)
        for index, member in enumerate(kind.members):
            block = builder.append_basic_block(f"member_{index}")
            switch.add_case(ir.Constant(tag.type, index), block)
            builder.position_at_end(block)
            slots = [builder.alloca(self._llvm_type(member)) for _ in range(2)]
            builder.store(self._union_member_value(builder, value, kind, member), slots[1])
            builder.call(self._clone_function(member), [builder.bitcast(slot, _POINTER) for slot in slots])
            builder.store(self._union_with_member(builder, value, kind, member, builder.load(slots[0])), target)
            builder.branch(done)
        builder.position_at_end(done)

    # The body of a derived `clone`.

    def _emit_new_from_fields(self: Any, node: ASTNode) -> ir.Value:
        """Make an object of the class of the method, whose fields take the emitted values. No constructor runs."""
        if "default_fields" in node.metadata:
            return self._emit_default_object(node)
        builder = self._builder
        kind = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        layout, _ = self._class_layout_candidates(kind)
        values = []
        for child, name in zip(node.children, node.metadata["fields"], strict=True):
            field = self._class_field_types[layout][name]
            values.append(self._own_expression_result(child, self._emit_expression(child, field), field))
        instance = self._emit_new_object(layout)
        for name, value in zip(node.metadata["fields"], values, strict=True):
            builder.store(value, self._part(builder, instance, self._class_fields[layout][name] + 3))
        return instance

    # The `clone` and the `compare` of a boxed record.

    def _emit_record_clone_adapter(self: Any, protocol: ProtocolSymbol, layout: str, kind: SemanticType, witness: Any):
        """Return the `clone` of a witness: a record cannot change, so it is its own copy."""
        value_type = self._protocol_llvm_type(protocol.type)
        name = f"sigil.protocol.{self._protocol_codegen_name(protocol)}.{layout}.clone"
        adapter = ir.Function(self.module, ir.FunctionType(value_type, (_POINTER,)), name=name)
        adapter.linkage = "internal"
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        value = builder.insert_value(ir.Constant(value_type, None), adapter.args[0], 0)
        value = builder.insert_value(value, witness, 1)
        slot = builder.alloca(value_type)
        builder.store(value, slot)
        self._hold_value(builder, protocol.type, slot, release=False)
        builder.ret(value)
        return adapter.bitcast(_POINTER)
