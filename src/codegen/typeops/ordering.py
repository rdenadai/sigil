"""The order of two values: one function for each type, which operators, `min`, `max`, `sort` and `compare` call."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.expressions.text import base_type
from src.analyzer.types import BYTE, STRING, ClassType, SemanticType, TupleType

_POINTER = ir.IntType(8).as_pointer()
_ORDER = ir.IntType(32)


def orders_by_call(kind: SemanticType | None) -> bool:
    """Report whether a function orders two values of a type, and not one instruction."""
    return kind == STRING or isinstance(kind, TupleType) or kind is not None and isinstance(base_type(kind), ClassType)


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
            self._emit_tuple_order(builder, kind, function.args)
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
            objects = [builder.bitcast(value, _POINTER) for value in values]
            builder.ret(self._call_core_method(builder, layout, "compare", objects))
        else:
            builder.ret(self._emit_scalar_order(builder, kind, *values))
        return function

    def _emit_tuple_order(self: Any, builder: ir.IRBuilder, kind: TupleType, addresses: Any) -> None:
        """The first parts that differ decide. The caller holds the tuples, so a method cannot release them."""
        layout = self._llvm_type(kind).as_pointer()
        tuples = [builder.bitcast(address, layout) for address in addresses]
        zero = ir.Constant(_ORDER, 0)
        for index, element in enumerate(kind.elements):
            parts = [builder.bitcast(self._part(builder, item, index), _POINTER) for item in tuples]
            order = builder.call(self._order_function(element), parts, name="part_order")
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
