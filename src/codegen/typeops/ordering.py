"""The order of two values: one function for each type, which operators, `min`, `max`, `sort` and `compare` call."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_methods import core_method_root
from src.analyzer.expressions.text import base_type
from src.analyzer.types import BYTE, ORDERED_TYPES, STRING, ClassType, EnumType, RecordType, SemanticType, TupleType
from src.codegen.record_cells import RecordCellType

_POINTER = ir.IntType(8).as_pointer()
_ORDER = ir.IntType(32)


def orders_by_call(kind: SemanticType | None) -> bool:
    """Report whether a function orders two values of a type, and not one instruction."""
    return (
        kind == STRING
        or isinstance(kind, (TupleType, EnumType))
        or kind is not None
        and isinstance(base_type(kind), (ClassType, RecordType))
    )


class OrderTypeOpsCodegenMixin:
    """Emit the functions that put two values of a type in order."""

    def _emit_order(self: Any, left: ir.Value, right: ir.Value, kind: SemanticType) -> ir.Value:
        """Return a negative number, zero or a positive number. The caller holds both values."""
        slots = []
        for value in (left, right):
            slot = self._entry_alloca(value.type, "ordered_value")
            self._builder.store(value, slot)
            slots.append(self._void_pointer(slot))
        return self._builder.call(self._order_function(kind), slots, name="order")

    def _order_function(self: Any, kind: SemanticType) -> ir.Function:
        """Return the function that puts the values at two addresses in order."""
        name = f".sigil.order.{kind}"
        function = self.module.globals.get(name)
        if isinstance(function, ir.Function):
            return function
        function = ir.Function(self.module, ir.FunctionType(_ORDER, (_POINTER, _POINTER)), name=name)
        function.linkage = "internal"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        if isinstance(kind, TupleType) and not kind.variadic:
            self._emit_parts_order(builder, kind.elements, self._llvm_type(kind), function.args)
            return function
        if isinstance(base_type(kind), RecordType):
            layout = self._record_layout_name(kind)
            fields = [stored for _, _, stored in self._stored_fields(layout)]
            self._emit_parts_order(builder, fields, self._record_types[layout], function.args)
            return function
        if isinstance(kind, EnumType):
            self._emit_enum_order(builder, kind, function.args)
            return function
        values = [builder.load(builder.bitcast(item, self._llvm_type(kind).as_pointer())) for item in function.args]
        if isinstance(kind, TupleType):
            compare = self._order_function(kind.elements[0])
            runtime = self._builtin_member_runtime("sigil_tuple_order", _ORDER, _POINTER, _POINTER, compare.type)
            builder.ret(builder.call(runtime, [builder.bitcast(value, _POINTER) for value in values] + [compare]))
        elif kind == STRING:
            runtime = self._builtin_member_runtime("sigil_string_compare", _ORDER, _POINTER, _POINTER)
            builder.ret(builder.call(runtime, [builder.bitcast(value, _POINTER) for value in values]))
        elif isinstance(base_type(kind), ClassType):
            layout, _ = self._class_layout_candidates(kind)
            if core_method_root(self._layout_symbol(layout), "compare") is None:
                return self._emit_missing_operation(builder, function)
            objects = [builder.bitcast(value, _POINTER) for value in values]
            builder.ret(self._call_core_method(builder, layout, "compare", objects))
        elif kind not in ORDERED_TYPES:
            return self._emit_missing_operation(builder, function)
        else:
            builder.ret(self._emit_scalar_order(builder, kind, *values))
        return function

    def _emit_enum_order(self: Any, builder: ir.IRBuilder, kind: EnumType, addresses: Any) -> None:
        """The variant that the enum declares first is before the others. Two values of one variant compare fields."""
        values = [builder.load(builder.bitcast(address, _POINTER.as_pointer())) for address in addresses]
        tags = [self._enum_tag(builder, value) for value in values]
        after, before = (builder.icmp_unsigned(operator, *tags) for operator in (">", "<"))
        order = builder.sub(builder.zext(after, _ORDER), builder.zext(before, _ORDER))
        with builder.if_then(builder.icmp_unsigned("!=", *tags)):
            builder.ret(order)
        done = builder.append_basic_block("same")
        switch = builder.switch(tags[0], done)
        possible = kind.variants()
        for tag, (name, variant) in enumerate(kind.symbol.variants.items()):
            if not variant.fields or name not in possible:
                continue
            block = builder.append_basic_block("variant")
            switch.add_case(ir.Constant(tags[0].type, tag), block)
            builder.position_at_end(block)
            record = kind.variant(name)
            fields = [builder.bitcast(self._enum_fields(builder, value, record), _POINTER) for value in values]
            builder.ret(builder.call(self._order_function(record), fields))
        builder.position_at_end(done)
        builder.ret(ir.Constant(_ORDER, 0))

    def _emit_parts_order(self: Any, builder: ir.IRBuilder, parts: Any, layout: ir.Type, addresses: Any) -> None:
        """The first parts that differ decide. The caller holds the values, so a method cannot release them."""
        values = [builder.bitcast(address, layout.as_pointer()) for address in addresses]
        zero = ir.Constant(_ORDER, 0)
        for index, element in enumerate(parts):
            places = [self._part(builder, item, index) for item in values]
            if isinstance(element, RecordCellType):
                places = [self._cell_content_at(builder, place, element) for place in places]
                element = element.content
            slots = [builder.bitcast(place, _POINTER) for place in places]
            order = builder.call(self._order_function(element), slots, name="part_order")
            with builder.if_then(builder.icmp_signed("!=", order, zero)):
                builder.ret(order)
        builder.ret(zero)

    @staticmethod
    def _emit_scalar_order(builder: ir.IRBuilder, kind: SemanticType, left: ir.Value, right: ir.Value) -> ir.Value:
        """Order two numbers or characters. NaN follows every number, and two NaN values are equal in order."""
        if isinstance(left.type, ir.IntType):
            compare = builder.icmp_unsigned if kind == BYTE else builder.icmp_signed
            after, before = compare(">", left, right), compare("<", left, right)
        else:
            nan = [builder.fcmp_unordered("uno", value, value) for value in (left, right)]
            after = builder.or_(builder.fcmp_ordered(">", left, right), builder.and_(nan[0], builder.not_(nan[1])))
            before = builder.or_(builder.fcmp_ordered("<", left, right), builder.and_(nan[1], builder.not_(nan[0])))
        return builder.sub(builder.zext(after, _ORDER), builder.zext(before, _ORDER), name="order")
