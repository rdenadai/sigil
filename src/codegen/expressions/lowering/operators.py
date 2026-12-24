"""Lower short-circuit, comparison, and binary expressions."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.expressions.comparisons import SPECIAL_COMPARISONS, comparison_union
from src.codegen.expressions.comparisons import (
    emit_membership_or_identity,
    emit_owned_equality,
    emit_string_order,
    emit_union_equality,
)
from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    INT32,
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    ProtocolType,
    ResultType,
    STRING,
    RecordType,
    TupleType,
)
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.codegen.codegen import CodeGenerator
    from src.codegen.expressions.core import CoreCodegenMixin


def _owned_equality_type(kind: object) -> bool:
    """Report values whose equality operands are owned and released by the comparison itself."""
    # Collections compare by content; ``is`` keeps reference identity.
    return isinstance(
        kind,
        (
            TupleType,
            RecordType,
            ClassType,
            OptionType,
            ResultType,
            ArrayType,
            CollectionType,
            EnumType,
            MapType,
            ProtocolType,
        ),
    ) or (isinstance(kind, GenericType) and isinstance(kind.base, (RecordType, ClassType, ProtocolType)))


def emit_logical(codegen: CoreCodegenMixin, node: ASTNode) -> ir.Value:
    operator = (node.value.value if hasattr(node.value, "value") else str(node.value)).lower()
    if operator in SPECIAL_COMPARISONS:
        return emit_membership_or_identity(cast("CodeGenerator", codegen), node, operator)
    if operator in {"==", "!="}:
        left_type, right_type = (
            codegen._substitute_type(codegen._node_semantic_type(child), codegen._type_substitutions)  # type: ignore[attr-defined]
            for child in node.children
        )
        union = comparison_union(left_type, right_type)
        if union is not None:
            return emit_union_equality(cast("CodeGenerator", codegen), node, operator, union)
        if _owned_equality_type(left_type) and _owned_equality_type(right_type):
            return emit_owned_equality(cast("CodeGenerator", codegen), node, operator)
    if operator in {"<", "<=", ">", ">="} and codegen._node_semantic_type(node.children[0]) == STRING:
        return emit_string_order(cast("CodeGenerator", codegen), node, operator)
    left = codegen._emit_expression(node.children[0])
    if node.children[0].type == ASTType.STRING_LITERAL or (
        operator in {"==", "!="}
        and codegen._node_semantic_type(node.children[0]) == STRING
        and not node.children[0].metadata.get("owned_typeops_result")
        and not codegen._effect_value_is_borrowed(node.children[0])  # type: ignore[attr-defined]
    ):
        codegen._track_expression_temporary(left, STRING)  # type: ignore[attr-defined]
    for _, owner, owner_type in getattr(codegen, "_pending_tuple_owners", {}).pop(id(node.children[0]), []):
        codegen._track_expression_temporary(owner, owner_type)  # type: ignore[attr-defined]
    if operator in {"and", "or"} and all(codegen._node_semantic_type(child) == BOOL for child in node.children):
        function = codegen._builder.function  # type: ignore[attr-defined]
        left_block = codegen._builder.block  # type: ignore[attr-defined]
        right_block = function.append_basic_block("logical_right")
        merge_block = function.append_basic_block("logical_merge")
        if operator == "and":
            codegen._builder.cbranch(left, right_block, merge_block)  # type: ignore[attr-defined]
        else:
            codegen._builder.cbranch(left, merge_block, right_block)  # type: ignore[attr-defined]
        codegen._builder.position_at_end(right_block)  # type: ignore[attr-defined]
        temporary_start = len(codegen._expression_temporaries)  # type: ignore[has-type]
        right = codegen._emit_expression(node.children[1])
        codegen._release_expression_temporaries(codegen._expression_temporaries[temporary_start:])  # type: ignore[attr-defined,has-type]
        right_end = codegen._builder.block  # type: ignore[attr-defined]
        codegen._builder.branch(merge_block)  # type: ignore[attr-defined]
        codegen._builder.position_at_end(merge_block)  # type: ignore[attr-defined]
        result = codegen._builder.phi(ir.IntType(1), name="logical_result")  # type: ignore[attr-defined]
        result.add_incoming(ir.Constant(ir.IntType(1), operator == "or"), left_block)
        result.add_incoming(right, right_end)
        return result
    right = codegen._emit_expression(node.children[1])
    if node.children[1].type == ASTType.STRING_LITERAL:
        codegen._track_expression_temporary(right, STRING)  # type: ignore[attr-defined]
    for _, owner, owner_type in getattr(codegen, "_pending_tuple_owners", {}).pop(id(node.children[1]), []):
        codegen._track_expression_temporary(owner, owner_type)  # type: ignore[attr-defined]
    if operator == "and":
        return codegen._builder.and_(left, right, name="logical_and")
    if operator == "or":
        return codegen._builder.or_(left, right, name="logical_or")
    return codegen._emit_comparison(node, left, right, operator)


def emit_binary(codegen: CoreCodegenMixin, node: ASTNode, llvm_type: ir.Type) -> ir.Value:
    operator = (
        str(node.value[1])
        if isinstance(node.value, list) and len(node.value) == 3
        else (node.value.value if hasattr(node.value, "value") else str(node.value))
    )
    left = codegen._emit_expression(node.children[0])
    if (
        operator == "+"
        and left.type == codegen._effect_outcome_type(INT32)
        and node.children[1].type == ASTType.CALL_EXPRESSION
    ):
        suffix = node.children[1]
        source = codegen._effect_source(suffix)
        signature = suffix.metadata.get("specialized_signature") or getattr(
            suffix.metadata.get("resolved_symbol"), "type", None
        )
        if (
            source is not None
            and isinstance(signature, FunctionType)
            and not signature.effects
            and not signature.parameters
            and not suffix.children
            and signature.returns == INT32
            and id(source) not in codegen._decorator_chains
        ):
            symbol = codegen._analysis["symbols"][source.value.name]
            function = codegen.module.globals.get(symbol.codegen_name or source.value.name)
            if isinstance(function, ir.Function):
                return codegen._emit_cps_mapped_step(left, function, node.children[0], deferred=True)
        raise codegen._error("Continuation lowering requires a deferred pure suffix")
    right = codegen._emit_expression(node.children[1])
    if (
        operator == "+"
        and codegen._node_semantic_type(node) == INT32
        and left.type == codegen._effect_outcome_type(INT32)
        and right.type == ir.IntType(32)
    ):
        return codegen._emit_cps_mapped_step(left, right, node.children[0])
    complex_operands = {
        codegen._analysis["node_types"].get(id(node.children[0])),
        codegen._analysis["node_types"].get(id(node.children[1])),
    }
    if codegen._analysis["node_types"].get(id(node)) == COMPLEX or COMPLEX in complex_operands:
        if not codegen._is_complex_value(left):
            left = codegen._promote_to_complex(left, node.children[0])
        if not codegen._is_complex_value(right):
            right = codegen._promote_to_complex(right, node.children[1])
    left_type = codegen._analysis["node_types"].get(id(node.children[0]))
    if operator in {"==", "!="} and (
        isinstance(left_type, (OptionType, ResultType, ClassType))
        or (isinstance(left_type, GenericType) and isinstance(left_type.base, ClassType))
    ):
        result = codegen._emit_typeops_equality(left, right, left_type)
        return (
            codegen._builder.xor(result, ir.Constant(ir.IntType(1), 1), name="tagged_not_equal")
            if operator == "!="
            else result
        )
    if operator in {"==", "!="} and codegen._is_complex_value(left) and codegen._is_complex_value(right):
        return codegen._emit_complex_compare(operator, left, right)
    if isinstance(llvm_type, ir.IntType):
        left = codegen._promote_integer_operand(left, node.children[0], llvm_type)
        right = codegen._promote_integer_operand(right, node.children[1], llvm_type)
    elif isinstance(llvm_type, (ir.FloatType, ir.DoubleType)):
        left = codegen._promote_float_operand(left, node.children[0], llvm_type)
        right = codegen._promote_float_operand(right, node.children[1], llvm_type)
        return codegen._emit_float_operation(operator, left, right)  # type: ignore[attr-defined]
    operations = {
        "+": codegen._builder.add,
        "-": codegen._builder.sub,
        "*": codegen._builder.mul,
        "&": codegen._builder.and_,
        "|": codegen._builder.or_,
        "^": codegen._builder.xor,
    }
    if isinstance(llvm_type, ir.IntType) and operator in {"//", "%"}:
        return codegen._emit_integer_division(operator, left, right)  # type: ignore[attr-defined]
    if isinstance(llvm_type, ir.IntType) and operator in {"<<", ">>"}:
        has_byte = BYTE in {codegen._node_semantic_type(child) for child in node.children}
        return codegen._emit_integer_shift(  # type: ignore[attr-defined]
            operator, left, right, width=32 if has_byte else llvm_type.width
        )
    if isinstance(llvm_type, ir.IntType) and operator == "**":
        return codegen._emit_integer_power(left, right)
    if isinstance(llvm_type, ir.IntType) and operator in {"+", "-", "*"}:
        return codegen._checked_integer_operation(operator, left, right)
    if isinstance(llvm_type, ir.IntType) and operator in {"&", "|", "^"}:
        return operations[operator](left, right, name="value")
    if codegen._is_complex_value(left) and codegen._is_complex_value(right):
        return codegen._emit_complex_binary(operator, left, right)
    operation = operations.get(operator)
    if operation is None:
        raise codegen._error(f"Unsupported integer operator '{operator}'")
    return operation(left, right, name="value")
