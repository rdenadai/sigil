"""Lower compound literals, spread values, and tagged conversions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    ClassType,
    GenericType,
    OptionType,
    RangeType,
    RecordType,
    TupleType,
    UnionType,
)
from src.codegen.literal_rows import ROW_LEAVES
from src.parser.schema import ASTNode, ASTType
from src.codegen.union_typeops import union_member_inline

if TYPE_CHECKING:
    from src.codegen.expressions.core import CoreCodegenMixin


def emit_custom_numeric_literal(codegen: CoreCodegenMixin, node: ASTNode, expected_type: object | None) -> ir.Value:
    expanded = node.metadata.get("expanded_expression")
    if not isinstance(expanded, ASTNode):
        raise codegen._error("Custom numeric literal is missing its analyzed expansion")
    value = codegen._emit_expression(expanded)
    pending = getattr(codegen, "_pending_tuple_owners", {})
    owners = pending.pop(id(expanded), [])
    if owners:
        pending[id(node)] = owners
    target_type = expected_type or codegen._node_semantic_type(node)
    target_llvm = codegen._llvm_type(target_type)
    if isinstance(target_llvm, (ir.FloatType, ir.DoubleType)):
        return codegen._promote_float_operand(value, expanded, target_llvm)
    if isinstance(target_llvm, ir.IntType):
        return codegen._promote_integer_operand(value, expanded, target_llvm)
    if target_type == COMPLEX and not codegen._is_complex_value(value):
        return codegen._promote_to_complex(value, expanded)
    if expanded.metadata.get("owned_typeops_result"):
        node.metadata["owned_typeops_result"] = True
    else:
        node.metadata.pop("owned_typeops_result", None)
    return value


def emit_option(
    codegen: CoreCodegenMixin, node: ASTNode, semantic_type: OptionType, actual_type: object, llvm_type: ir.Type
) -> ir.Value:
    source_type = actual_type
    if isinstance(source_type, OptionType):
        source = codegen._emit_expression(node)
        if _boxes_record_payload(codegen, source_type, semantic_type):
            # Boxing makes a new value, so the result is owned and only an owned source is released.
            result = codegen._prepare_destructuring_assignment_value(source, source_type, semantic_type)  # type: ignore[attr-defined]
            if node.metadata.get("owned_typeops_result"):
                codegen._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
            elif not codegen._junction_expression_is_borrowed(node):  # type: ignore[attr-defined]
                codegen._release_managed(source, source_type)  # type: ignore[attr-defined]
            node.metadata["owned_typeops_result"] = True
            codegen._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
            return result
        if node.type in {ASTType.SAFE_MEMBER_EXPRESSION, ASTType.COALESCE_EXPRESSION}:
            result = codegen._prepare_destructuring_assignment_value(source, source_type, semantic_type)  # type: ignore[attr-defined]
            if node.metadata.get("owned_typeops_result"):
                codegen._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
            else:
                codegen._release_managed(source, source_type)  # type: ignore[attr-defined]
            node.metadata["owned_typeops_result"] = True
            codegen._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
            return result
        result = codegen._coerce_option_value(source, source_type, semantic_type)
        if node.metadata.get("owned_typeops_result"):
            result = codegen._acquire_value(result, semantic_type)  # type: ignore[attr-defined]
            codegen._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
            codegen._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
        return result
    if source_type == NONE and semantic_type.inner != NONE:
        codegen._emit_expression(node)
        return ir.Constant(llvm_type, None)
    payload = codegen._emit_expression(node, semantic_type.inner)
    if source_type == NONE and node.type == ASTType.HANDLE_EXPRESSION:
        return ir.Constant(llvm_type, None)  # A computation that ends in `None` gives an absent value.
    tracked_payload = payload
    if source_type == NONE and isinstance(payload.type, ir.VoidType):
        payload = ir.Constant(ir.IntType(8), 0)
    payload = codegen._coerce_option_payload(payload, semantic_type.inner, node=node, source_type=source_type)
    value = codegen._builder.insert_value(
        ir.Constant(llvm_type, None), ir.Constant(ir.IntType(1), 1), 0, name="option_present"
    )
    wrapped = codegen._builder.insert_value(value, payload, 1, name="option_payload")
    if node.metadata.get("owned_typeops_result"):
        codegen._forget_expression_temporary(tracked_payload)  # type: ignore[attr-defined]
        codegen._track_expression_temporary(wrapped, semantic_type)  # type: ignore[attr-defined]
    return wrapped


def _boxes_record_payload(codegen: CoreCodegenMixin, source_type: OptionType, target_type: OptionType) -> bool:
    """Report whether an option conversion must box a record payload into a protocol value."""
    while isinstance(source_type.inner, OptionType) and isinstance(target_type.inner, OptionType):
        source_type, target_type = source_type.inner, target_type.inner
    payload = source_type.inner.base if isinstance(source_type.inner, GenericType) else source_type.inner
    return isinstance(payload, RecordType) and bool(codegen._protocol_value_type(target_type.inner))  # type: ignore[attr-defined]


def emit_union(codegen: CoreCodegenMixin, node: ASTNode, semantic_type: UnionType, llvm_type: ir.Type) -> ir.Value:
    source_type = codegen._node_semantic_type(node)
    actual_type = None if isinstance(source_type, UnionType) else codegen._union_member_for(source_type, semantic_type)  # type: ignore[attr-defined]
    if isinstance(source_type, UnionType) or codegen._value_conversion_allocates(source_type, actual_type):  # type: ignore[attr-defined]
        # The conversion returns its own reference, so release an owned source.
        source = codegen._emit_expression(node)
        result = codegen._prepare_destructuring_assignment_value(source, source_type, semantic_type)  # type: ignore[attr-defined]
        if node.metadata.get("owned_typeops_result"):
            codegen._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
        elif not codegen._junction_expression_is_borrowed(node):  # type: ignore[attr-defined]
            codegen._release_managed(source, source_type)  # type: ignore[attr-defined]
        node.metadata["owned_typeops_result"] = True
        codegen._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
        return result
    if actual_type is None:
        raise codegen._error("Union literal does not match any member")
    tag = semantic_type.members.index(actual_type)
    owned_handle = None
    if (
        node.type in {ASTType.INTEGER_LITERAL, ASTType.BYTE_LITERAL}
        and actual_type in {BYTE, INT8, INT32, INT64}
        and ROW_LEAVES not in node.metadata
    ):
        payload = ir.Constant(ir.IntType(64), codegen._integer_literal_value(node))
    elif actual_type == BOOL:
        boolean = codegen._emit_expression(node)
        payload = codegen._builder.zext(boolean, ir.IntType(64), name="union_boolean_payload")
    elif codegen._union_member_managed_handle(actual_type):
        handle = codegen._emit_expression(node)
        if node.metadata.get("owned_typeops_result"):
            owned_handle = handle
        elif codegen._type_ops_contains_complex(semantic_type) and not codegen._junction_expression_is_borrowed(node):  # type: ignore[attr-defined]
            # The code that receives a union with a complex part copies it, so the source needs its own release.
            node.metadata["owned_typeops_result"] = True
            owned_handle = handle
        if source_type != actual_type:
            handle = codegen._coerce_option_payload(handle, actual_type, source_type=source_type)
        payload = codegen._builder.ptrtoint(handle, ir.IntType(64), name="union_handle_payload")
    elif actual_type in {BYTE, CHAR, INT8, INT32, INT64}:
        payload = codegen._emit_expression(node)
        if source_type != actual_type:
            payload = codegen._coerce_option_payload(payload, actual_type, source_type=source_type)
        if payload.type.width < 64:
            extend = codegen._builder.sext if actual_type in {INT8, INT32} else codegen._builder.zext
            payload = extend(payload, ir.IntType(64), name="union_integer_payload")
    elif union_member_inline(actual_type):
        member_value = codegen._emit_expression(node, actual_type)
        boxed = codegen._box_union_value(member_value, actual_type, semantic_type)  # type: ignore[attr-defined]
        # The union copies a complex value's parts, so the source keeps its own cleanup.
        if node.metadata.get("owned_typeops_result") and actual_type != COMPLEX:
            codegen._forget_expression_temporary(member_value)  # type: ignore[attr-defined]
            codegen._track_expression_temporary(boxed, semantic_type)  # type: ignore[attr-defined]
        return boxed
    elif actual_type in {FLOAT32, FLOAT64}:
        value = codegen._emit_expression(node)
        if source_type != actual_type:
            value = codegen._coerce_option_payload(value, actual_type, source_type=source_type)
        bits = ir.IntType(32 if actual_type == FLOAT32 else 64)
        payload = codegen._builder.bitcast(value, bits, name="union_float_bits")
        if actual_type == FLOAT32:
            payload = codegen._builder.zext(payload, ir.IntType(64), name="union_float_payload")
    else:
        raise codegen._error("Unsupported Union payload type")
    if isinstance(payload, ir.Constant):
        inline = [ir.Constant(field, None) for field in llvm_type.elements[2:]]
        return ir.Constant(llvm_type, [ir.Constant(ir.IntType(8), tag), payload, *inline])
    result = codegen._builder.insert_value(ir.Constant(llvm_type, None), ir.Constant(ir.IntType(8), tag), 0)
    boxed = codegen._builder.insert_value(result, payload, 1, name="union_payload")
    if owned_handle is not None:
        codegen._forget_expression_temporary(owned_handle)  # type: ignore[attr-defined]
        codegen._track_expression_temporary(boxed, semantic_type)  # type: ignore[attr-defined]
    return boxed


def emit_complex_literal(codegen: CoreCodegenMixin, node: ASTNode) -> ir.Value:
    slot = codegen._entry_alloca(codegen._complex_type, "complex_literal")
    value = ir.Constant(codegen._complex_type, None)
    value = codegen._builder.insert_value(value, ir.Constant(ir.DoubleType(), 0.0), 0, name="complex_real")
    imaginary_literal = str(node.value)[:-1].replace("_", "")
    try:
        imaginary = (
            float(int(imaginary_literal, 0))
            if imaginary_literal.lower().startswith(("0x", "0o", "0b"))
            else float(imaginary_literal)
        )
    except OverflowError:
        raise codegen._error("Complex literal component is out of range for float64") from None
    value = codegen._builder.insert_value(value, ir.Constant(ir.DoubleType(), imaginary), 1, name="complex_imag")
    codegen._builder.store(value, slot)
    return slot


def emit_builtin_spread(codegen: CoreCodegenMixin, node: ASTNode) -> ir.Value:
    source = node.children[0]
    source_type = codegen._substitute_type(node.metadata["builtin_spread_type"], codegen._type_substitutions)  # type: ignore[attr-defined,has-type]
    value = codegen._emit_expression(source)
    element_type = source_type.elements[0]
    element = codegen._acquire_value(codegen._builder.extract_value(value, 0), element_type)  # type: ignore[attr-defined]
    if source.metadata.get("owned_typeops_result"):
        codegen._release_expression_temporary(value, source_type)  # type: ignore[attr-defined]
    elif codegen._is_raw_typeops_literal(source):  # type: ignore[attr-defined]
        codegen._release_raw_typeops_argument(source, value, source_type)  # type: ignore[attr-defined]
    elif codegen._member_access_returns_call(source) or source.type not in {  # type: ignore[attr-defined]
        ASTType.IDENTIFIER,
        ASTType.CLASS_MEMBER_ACCESS,
        ASTType.ASSIGNMENT_EXPRESSION,
    }:
        codegen._release_managed(value, source_type)  # type: ignore[attr-defined]
        getattr(codegen, "_pending_tuple_owners", {}).pop(id(source), None)
    codegen._track_expression_temporary(element, element_type)  # type: ignore[attr-defined]
    if node.metadata.get("result_spread_payload"):
        node.metadata["owned_typeops_result"] = True
    return element


def emit_range(codegen: CoreCodegenMixin, node: ASTNode, semantic_type: object) -> ir.Value:
    return codegen._emit_range_value(*emit_range_fields(codegen, node, semantic_type))


def emit_range_fields(
    codegen: CoreCodegenMixin, node: ASTNode, semantic_type: object
) -> tuple[ir.Value, ir.Value, ir.Value, ir.Value]:
    """Emit the start, the stop, the step and whether the stop is included, for a range that is written out."""
    if not isinstance(semantic_type, RangeType) or semantic_type.element not in {BYTE, INT8, INT32, INT64}:
        raise codegen._error("First-class ranges require integer bounds")
    start = codegen._emit_expression(node.children[0], semantic_type.element)
    stop = codegen._emit_expression(node.children[1], semantic_type.element)
    if semantic_type.element in {BYTE, INT8}:
        extension = codegen._builder.zext if semantic_type.element == BYTE else codegen._builder.sext
        start = extension(start, ir.IntType(32))
        stop = extension(stop, ir.IntType(32))
    ascending = codegen._builder.icmp_signed("<=", start, stop)
    step = codegen._builder.select(ascending, ir.Constant(start.type, 1), ir.Constant(start.type, -1))
    return start, stop, step, ir.Constant(ir.IntType(8), int(semantic_type.inclusive))


def emit_tuple_literal(codegen: CoreCodegenMixin, node: ASTNode, semantic_type: object, llvm_type: ir.Type) -> ir.Value:
    if not isinstance(semantic_type, TupleType):
        raise codegen._error("Tuple literal has no tuple semantic type")
    if semantic_type.variadic:
        return codegen._emit_tuple(node, semantic_type.elements[0])
    value = ir.Constant(llvm_type, None)
    temporary_start = len(getattr(codegen, "_expression_temporaries", ()))
    owned_elements = []
    direct = node.metadata.get("direct_elements", 0)
    pending_tuples: dict[int, list[tuple[ASTNode, ir.Value, object]]] = getattr(codegen, "_pending_tuple_owners", {})
    setattr(codegen, "_pending_tuple_owners", pending_tuples)
    for index, (child, child_type) in enumerate(zip(node.children, semantic_type.elements, strict=True)):
        child.metadata.pop("tuple_transferred", None)
        element = codegen._emit_expression(child, child_type)
        if child_type == NONE and isinstance(element.type, ir.VoidType):
            element = ir.Constant(ir.IntType(8), 0)
        elif element.type != codegen._llvm_type(child_type):
            element = codegen._coerce_option_payload(
                element, child_type, source_type=codegen._node_semantic_type(child)
            )
        copied = codegen._record_field_requires_copy(child_type) or isinstance(child_type, ClassType)
        nested_owners = pending_tuples.pop(id(child), [])
        if not copied:
            for owner_node, owner_value, owner_type in nested_owners:
                codegen._track_expression_temporary(owner_value, owner_type)  # type: ignore[attr-defined]
                owned_elements.append((owner_node, owner_value, owner_type))
        if child.metadata.get("owned_typeops_result") and not copied:
            owned_elements.append((child, element, child_type))
        elif (
            not copied
            and not nested_owners
            and child.type != ASTType.TUPLE_LITERAL
            and (
                not codegen._junction_expression_is_borrowed(child)  # type: ignore[attr-defined]
                or codegen._member_access_returns_call(child)  # type: ignore[attr-defined]
            )
            and not codegen._type_ops_contains_complex(child_type)  # type: ignore[attr-defined]
            and (
                codegen._managed_runtime(child_type, "release") is not None  # type: ignore[attr-defined]
                or codegen._managed_value_needs_traversal(child_type)  # type: ignore[attr-defined]
            )
        ):
            codegen._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
            owned_elements.append((child, element, child_type))
        if copied:
            source = element
            if index < direct:
                element = codegen._acquire_value(element, child_type)  # type: ignore[attr-defined]
            else:
                element = codegen._copy_frozen_record_field(
                    element,
                    child_type,
                    retain_borrowed=True,
                )
            if index >= direct and codegen._type_ops_contains_complex(child_type):  # type: ignore[attr-defined]
                snapshot = element
                element = codegen._acquire_value(snapshot, child_type)  # type: ignore[attr-defined]
                codegen._release_managed(snapshot, child_type)  # type: ignore[attr-defined]
            if child.metadata.get("owned_typeops_result"):
                codegen._release_expression_temporary(source, child_type)  # type: ignore[attr-defined]
            elif codegen._is_raw_typeops_literal(child):  # type: ignore[attr-defined]
                codegen._release_raw_typeops_argument(child, source, child_type)  # type: ignore[attr-defined]
            elif not codegen._junction_expression_is_borrowed(child):
                codegen._release_managed(source, child_type)
            codegen._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
            owned_elements.append((child, element, child_type))
        if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION} and (
            not codegen._member_access_returns_call(child)  # type: ignore[attr-defined]
        ):
            if not copied and not child.metadata.get("owned_typeops_result"):
                if codegen._type_ops_contains_complex(child_type):  # type: ignore[attr-defined]
                    element = codegen._acquire_value(element, child_type)  # type: ignore[attr-defined]
                    codegen._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
                    owned_elements.append((child, element, child_type))
                else:
                    codegen._retain_managed(element, child_type)
                if not codegen._type_ops_contains_complex(child_type) and (  # type: ignore[attr-defined]
                    codegen._managed_runtime(child_type, "release") is not None  # type: ignore[attr-defined]
                    or codegen._managed_value_needs_traversal(child_type)  # type: ignore[attr-defined]
                ):
                    codegen._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
                    owned_elements.append((child, element, child_type))
        value = codegen._builder.insert_value(value, element, index, name=f"tuple_element_{index}")
    codegen._handoff_aggregate_owners(node, owned_elements, start=temporary_start)  # type: ignore[attr-defined]
    return value
