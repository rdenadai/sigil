"""Lower membership, identity, aggregate equality, and widened union equality comparisons."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.expressions.comparisons import (
    MEMBERSHIP_OPERATORS,
    membership_targets,
    protocol_membership_element,
)
from src.analyzer.types import BOOL, BYTE, COMPLEX, NONE, STRING, OptionType, SemanticType, UnionType
from src.parser.schema import ASTNode

if TYPE_CHECKING:
    from src.codegen.codegen import CodeGenerator


def emit_membership_or_identity(codegen: CodeGenerator, node: ASTNode, operator: str) -> ir.Value:
    needle = None
    if operator in MEMBERSHIP_OPERATORS:
        item_type, container_type = (_operand_type(codegen, child) for child in node.children)
        needle = protocol_membership_element(item_type, container_type)
    values, types, temporaries = _emit_owned_operands(codegen, node, needle)
    left, right = values
    left_type, right_type = types
    if operator in MEMBERSHIP_OPERATORS:
        result = _emit_membership(codegen, left, right, left_type, right_type)
    else:
        result = _emit_identity(codegen, left, right, left_type, right_type)
    codegen._release_expression_temporaries(temporaries)
    if operator in {"not in", "is not"}:
        result = codegen._builder.not_(result, name="negated_comparison")
    return result


def emit_owned_equality(codegen: CodeGenerator, node: ASTNode, operator: str) -> ir.Value:
    """Compare tuples (element by element), records, classes, or options through TypeOps equality."""
    values, types, temporaries = _emit_owned_operands(codegen, node)
    result = codegen._emit_typeops_equality(values[0], values[1], types[0])
    codegen._release_expression_temporaries(temporaries)
    return codegen._builder.not_(result, name="not_equal") if operator == "!=" else result


def emit_string_order(codegen: CodeGenerator, node: ASTNode, operator: str) -> ir.Value:
    """Order two strings by their Unicode scalar values, as `list.sort` does."""
    values, _, temporaries = _emit_owned_operands(codegen, node)
    result = compare_strings(codegen, values[0], values[1], operator)
    codegen._release_expression_temporaries(temporaries)
    return result


def compare_strings(codegen: CodeGenerator, left: ir.Value, right: ir.Value, operator: str) -> ir.Value:
    order_type = ir.IntType(32)
    pointer = ir.IntType(8).as_pointer()
    runtime = codegen.module.globals.get("sigil_string_compare") or ir.Function(
        codegen.module, ir.FunctionType(order_type, (pointer, pointer)), name="sigil_string_compare"
    )
    order = codegen._builder.call(
        runtime, (codegen._void_pointer(left), codegen._void_pointer(right)), name="string_order"
    )
    return codegen._builder.icmp_signed(operator, order, ir.Constant(order_type, 0), name="comparison")


def _operand_type(codegen: CodeGenerator, child: ASTNode) -> SemanticType:
    return cast(SemanticType, codegen._substitute_type(codegen._node_semantic_type(child), codegen._type_substitutions))


def _emit_owned_operands(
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
        if (
            codegen._managed_runtime(kind, "release") is not None
            or codegen._managed_value_needs_traversal(kind)
            or codegen._type_ops_contains_complex(kind)
        ):
            value = codegen._own_expression_result(child, value, kind)
            codegen._track_expression_temporary(value, kind)
            temporaries.append((value, kind))
        values.append(value)
        types.append(kind)
    return values, types, temporaries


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
        return _emit_range_membership(codegen._builder, item, container, item_type)
    if kind == "string":
        return _call_comparison_helper(codegen, "sigil_string_contains", container, item)
    if isinstance(element_type, UnionType) and item_type != element_type:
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
    builder: ir.IRBuilder, item: ir.Value, container: ir.Value, item_type: SemanticType
) -> ir.Value:
    start, stop, step, inclusive = (
        builder.load(builder.gep(container, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field))))
        for field in range(4)
    )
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


def emit_union_equality(
    codegen: CodeGenerator, node: ASTNode, left: ir.Value, right: ir.Value, union: UnionType
) -> ir.Value:
    """Compare a union with a member value or a narrower union by widening it to ``union``."""
    operands = []
    for child, value in zip(node.children, (left, right), strict=True):
        kind = cast(
            SemanticType, codegen._substitute_type(codegen._node_semantic_type(child), codegen._type_substitutions)
        )
        # The conversion returns a reference of its own.
        widened = value if kind == union else codegen._prepare_destructuring_assignment_value(value, kind, union)
        operands.append((child, value, kind, widened))
    result = codegen._emit_typeops_equality(operands[0][3], operands[1][3], union)
    for child, value, kind, widened in operands:
        # Like plain equality, release only strings and unions here; other values release as temporaries.
        owned = child.metadata.get("owned_typeops_result") or not codegen._effect_value_is_borrowed(child)
        if owned and (kind == STRING or isinstance(kind, UnionType)):
            codegen._release_expression_temporary(value, kind)
        if widened is not value:
            codegen._release_expression_temporary(widened, union)
    return result
