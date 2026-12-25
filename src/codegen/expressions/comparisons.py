"""Lower membership, identity, aggregate equality, and widened equality comparisons."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, cast

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.expressions.comparisons import (
    MEMBERSHIP_OPERATORS,
    membership_targets,
    protocol_membership_element,
)
from src.analyzer.iterables import CONTAINER, NEEDLE
from src.analyzer.types import BOOL, BYTE, COMPLEX, NONE, STRING, OptionType, SemanticType, UnionType
from src.codegen.expressions.lowering.values import emit_range_fields
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.codegen.codegen import CodeGenerator


def emit_membership_or_identity(codegen: CodeGenerator, node: ASTNode, operator: str) -> ir.Value:
    needle = None
    call = node.metadata.get("container_call")
    if operator in MEMBERSHIP_OPERATORS and node.children[1].type == ASTType.RANGE_EXPRESSION:
        # The numbers are compared without a range value.
        item, container = node.children
        value = codegen._emit_expression(item)
        fields = emit_range_fields(codegen, container, _operand_type(codegen, container))
        found = _emit_range_membership(codegen._builder, value, fields, _operand_type(codegen, item))
        return codegen._builder.not_(found, name="negated_comparison") if operator == "not in" else found
    if operator in MEMBERSHIP_OPERATORS and call is None:
        item_type, container_type = (_operand_type(codegen, child) for child in node.children)
        needle = protocol_membership_element(item_type, container_type, codegen._protocol_ancestors(item_type))
    values, types, temporaries = emit_owned_operands(codegen, node, needle)
    left, right = values
    left_type, right_type = types
    if call is not None:
        result = _emit_container_call(codegen, call, values, types)
    elif operator in MEMBERSHIP_OPERATORS:
        result = _emit_membership(codegen, left, right, left_type, right_type)
    else:
        result = _emit_identity(codegen, left, right, left_type, right_type)
    codegen._release_expression_temporaries(temporaries)
    if operator in {"not in", "is not"}:
        result = codegen._builder.not_(result, name="negated_comparison")
    return result


def emit_owned_equality(codegen: CodeGenerator, node: ASTNode, operator: str) -> ir.Value:
    """Compare tuples (element by element), records, classes, or options through TypeOps equality."""
    values, types, temporaries = emit_owned_operands(codegen, node)
    result = codegen._emit_typeops_equality(values[0], values[1], types[0])
    codegen._release_expression_temporaries(temporaries)
    return codegen._builder.not_(result, name="not_equal") if operator == "!=" else result


def emit_widened_equality(
    codegen: CodeGenerator, node: ASTNode, operator: str, wide: OptionType | UnionType
) -> ir.Value:
    """Compare an Option or a union with a value that converts to it."""
    values, types, temporaries = emit_owned_operands(codegen, node)
    side = 0 if types[0] == wide else 1
    result = _emit_held_equality(codegen, values[side], wide, values[1 - side], types[1 - side])
    codegen._release_expression_temporaries(temporaries)
    return codegen._builder.not_(result, name="not_equal") if operator == "!=" else result


def _emit_held_equality(
    codegen: CodeGenerator, held: ir.Value, wide: SemanticType, value: ir.Value, kind: SemanticType
) -> ir.Value:
    """Compare ``value`` with what an Option or a union holds, in place: only a value of another type is converted."""
    builder = codegen._builder
    if isinstance(wide, OptionType) and kind == NONE:
        return builder.not_(builder.extract_value(held, 0), name="is_absent")
    member = None
    if kind != wide and not isinstance(kind, (OptionType, UnionType)):
        member = wide.inner if isinstance(wide, OptionType) else None
        if isinstance(wide, UnionType):
            member = codegen._union_member_for(kind, wide)
    if member is None:
        converted = value if kind == wide else codegen._prepare_destructuring_assignment_value(value, kind, wide)
        result = codegen._emit_typeops_equality(held, converted, wide)
        if kind != wide:
            codegen._release_expression_temporary(converted, wide)  # The conversion returns a reference of its own.
        return result
    present = builder.extract_value(held, 0, name="held_tag")
    if isinstance(wide, UnionType):
        present = builder.icmp_unsigned("==", present, ir.Constant(present.type, wide.members.index(member)))
    start = builder.block
    compare = builder.function.append_basic_block("compare_held")
    done = builder.function.append_basic_block("compare_done")
    builder.cbranch(present, compare, done)
    builder.position_at_end(compare)
    if isinstance(wide, UnionType):
        payload = codegen._union_member_value(builder, held, wide, member)
    else:
        payload = builder.extract_value(held, 1)
    equal = _emit_held_equality(codegen, payload, member, value, kind)
    end = builder.block
    builder.branch(done)
    builder.position_at_end(done)
    result = builder.phi(ir.IntType(1), name="held_equal")
    result.add_incoming(ir.Constant(ir.IntType(1), 0), start)
    result.add_incoming(equal, end)
    return result


def emit_owned_order(codegen: CodeGenerator, node: ASTNode, operator: str) -> ir.Value:
    """Order two strings, tuples or objects as `list.sort` does."""
    values, types, temporaries = emit_owned_operands(codegen, node)
    result = compare_order(codegen, values[0], values[1], types[0], operator)
    codegen._release_expression_temporaries(temporaries)
    return result


def compare_order(
    codegen: CodeGenerator, left: ir.Value, right: ir.Value, kind: SemanticType, operator: str
) -> ir.Value:
    """Compare two values that the caller holds, of a type that `orders_by_call`. A string compares by its characters."""
    order_type = ir.IntType(32)
    pointer = ir.IntType(8).as_pointer()
    if kind != STRING:
        order = codegen._emit_order(left, right, kind)
        return codegen._builder.icmp_signed(operator, order, ir.Constant(order_type, 0), name="comparison")
    runtime = codegen.module.globals.get("sigil_string_compare") or ir.Function(
        codegen.module, ir.FunctionType(order_type, (pointer, pointer)), name="sigil_string_compare"
    )
    order = codegen._builder.call(
        runtime, (codegen._void_pointer(left), codegen._void_pointer(right)), name="string_order"
    )
    return codegen._builder.icmp_signed(operator, order, ir.Constant(order_type, 0), name="comparison")


def _operand_type(codegen: CodeGenerator, child: ASTNode) -> SemanticType:
    return cast(SemanticType, codegen._substitute_type(codegen._node_semantic_type(child), codegen._type_substitutions))


def emit_owned_operands(
    codegen: CodeGenerator, node: ASTNode, needle: SemanticType | None = None
) -> tuple[list[ir.Value], list[SemanticType], list[tuple[ir.Value, SemanticType]]]:
    """Emit both operands, each holding a reference of its own that the caller releases.

    A ``needle`` type boxes the first operand into that protocol value, as `contains` boxes its argument.
    """
    temporaries = []
    types = []
    values = []
    for index, child in enumerate(node.children):
        if index == 0 and needle is not None:
            kind = needle
            value = codegen._emit_expression(child, needle)
        else:
            kind = _operand_type(codegen, child)
            value = codegen._emit_expression(child)
        if kind.name == NONE.name and isinstance(value.type, ir.VoidType):
            # A call that returns None yields no value; compare its i8 placeholder instead.
            value = ir.Constant(ir.IntType(8), 0)
        if codegen._is_counted(kind):
            value = codegen._own_expression_result(child, value, kind)
            codegen._track_expression_temporary(value, kind)
            temporaries.append((value, kind))
        values.append(value)
        types.append(kind)
    return values, types, temporaries


def _emit_container_call(
    codegen: CodeGenerator, call: ASTNode, values: list[ir.Value], types: list[SemanticType]
) -> ir.Value:
    """Call `contains` of an object on the operands, which the caller holds, as on two variables."""
    slots, kinds = codegen._locals, codegen._local_semantic_types
    for name, value, kind in zip((NEEDLE, CONTAINER), values, types, strict=True):
        slots[name] = codegen._entry_alloca(value.type, "membership_operand")
        codegen._builder.store(value, slots[name])
        kinds[name] = kind
    try:
        return codegen._emit_expression(call)
    finally:
        for name in (NEEDLE, CONTAINER):
            del slots[name], kinds[name]


def _emit_membership(
    codegen: CodeGenerator, item: ir.Value, container: ir.Value, item_type: SemanticType, container_type: SemanticType
) -> ir.Value:
    targets = membership_targets(item_type, container_type)
    if not targets:
        raise codegen._error(f"Cannot check membership of {item_type} in {container_type}")
    ((kind, element_type),) = targets
    return _emit_membership_test(codegen, kind, element_type, item, container, item_type)


def _emit_membership_test(
    codegen: CodeGenerator,
    kind: str,
    element_type: SemanticType,
    item: ir.Value,
    container: ir.Value,
    item_type: SemanticType,
) -> ir.Value:
    if kind == "range":
        builder, first = codegen._builder, ir.Constant(ir.IntType(32), 0)
        fields = (
            builder.load(builder.gep(container, (first, ir.Constant(ir.IntType(32), field)))) for field in range(4)
        )
        return _emit_range_membership(builder, item, fields, item_type)
    if kind == "string":
        return _call_comparison_helper(codegen, "sigil_string_contains", container, item)
    held = element_type.inner if isinstance(element_type, OptionType) else element_type
    if isinstance(held, UnionType) and item_type not in {element_type, NONE}:
        # The widened needle owns its own reference.
        widened = codegen._prepare_destructuring_assignment_value(item, item_type, element_type)
        found = _emit_membership_test(codegen, kind, element_type, widened, container, element_type)
        codegen._release_expression_temporary(widened, element_type)
        return found
    value = codegen._coerce_option_payload(item, element_type, source_type=item_type)
    storage_type = codegen._collection_element_llvm_type(element_type)
    if element_type == BOOL:
        value = codegen._builder.zext(value, storage_type)
    slot = codegen._entry_alloca(storage_type, "membership_needle")
    codegen._builder.store(value, slot)
    return _call_comparison_helper(codegen, f"sigil_{kind}_contains", container, slot)


def _call_comparison_helper(codegen: CodeGenerator, name: str, left: ir.Value, right: ir.Value) -> ir.Value:
    byte = ir.IntType(8)
    runtime = codegen.module.globals.get(name) or ir.Function(
        codegen.module, ir.FunctionType(byte, (byte.as_pointer(), byte.as_pointer())), name=name
    )
    result = codegen._builder.call(
        runtime, (codegen._void_pointer(left), codegen._void_pointer(right)), name="comparison"
    )
    return codegen._builder.icmp_unsigned("!=", result, ir.Constant(byte, 0))


def _emit_range_membership(
    builder: ir.IRBuilder, item: ir.Value, fields: Iterable[ir.Value], item_type: SemanticType
) -> ir.Value:
    start, stop, step, inclusive = fields
    if item.type.width > start.type.width:
        start, stop, step = (builder.sext(bound, item.type) for bound in (start, stop, step))
    if item.type.width < start.type.width:
        if item_type == BYTE:
            item = builder.zext(item, start.type)
        else:
            item = builder.sext(item, start.type)
    zero = ir.Constant(start.type, 0)
    positive = builder.icmp_signed(">", step, zero)
    inclusive = builder.icmp_unsigned("!=", inclusive, ir.Constant(inclusive.type, 0))
    lower = builder.select(positive, builder.icmp_signed(">=", item, start), builder.icmp_signed("<=", item, start))
    before_end = builder.select(positive, builder.icmp_signed("<", item, stop), builder.icmp_signed(">", item, stop))
    at_end = builder.and_(inclusive, builder.icmp_signed("==", item, stop))
    in_bounds = builder.and_(lower, builder.or_(before_end, at_end))

    # Signed bounds first, then unsigned subtraction so distances spanning the
    # entire signed domain fit without signed overflow.
    distance = builder.select(positive, builder.sub(item, start), builder.sub(start, item))
    stride = builder.select(positive, step, builder.sub(zero, step))
    nonzero = builder.icmp_unsigned("!=", stride, zero)
    safe_stride = builder.select(nonzero, stride, ir.Constant(stride.type, 1))
    aligned = builder.icmp_unsigned("==", builder.urem(distance, safe_stride), zero)
    return builder.and_(nonzero, builder.and_(in_bounds, aligned), name="range_contains")


def _emit_identity(
    codegen: CodeGenerator, left: ir.Value, right: ir.Value, left_type: SemanticType, right_type: SemanticType
) -> ir.Value:
    builder = codegen._builder
    if left_type == NONE or right_type == NONE:
        other, other_type = (right, right_type) if left_type == NONE else (left, left_type)
        if isinstance(other_type, OptionType):
            return builder.not_(builder.extract_value(other, 0), name="is_none")
        return ir.Constant(ir.IntType(1), other_type == NONE)
    if left_type == STRING:
        return _call_comparison_helper(codegen, "sigil_string_equals", left, right)
    if left_type == COMPLEX:
        return codegen._emit_complex_compare("==", left, right)
    if isinstance(left.type, (ir.FloatType, ir.DoubleType)):
        return builder.fcmp_ordered("==", left, right, name="scalar_identity")
    if isinstance(left.type, ir.PointerType):
        left, right = codegen._void_pointer(left), codegen._void_pointer(right)
    return builder.icmp_unsigned("==", left, right, name="identity")
