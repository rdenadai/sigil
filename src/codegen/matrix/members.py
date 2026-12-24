"""Lowering of the methods of a matrix. Reads and writes of one element are emitted in place."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.matrix.elements import split_nested
from src.analyzer.matrix.methods import MATRIX_REDUCTIONS, matrix_reduction_element
from src.analyzer.types import BOOL, INT64, ArrayType, CollectionType, MatrixType, SemanticType
from src.codegen.matrix.layout import DATA, FLAG, FROZEN, INDEX, KIND, POINTER, RANK, SIZE
from src.codegen.matrix.layout import call_runtime, load_dimension, load_field
from src.parser.schema import ASTNode, ASTType

_INDICES = CollectionType("list", INT64)


def _written_indices(argument: ASTNode) -> bool:
    """Tell whether the index list is written in place, so it never has to exist."""
    return argument.type == ASTType.LIST_LITERAL and all(
        child.type != ASTType.SPREAD_EXPRESSION for child in argument.children
    )


class MatrixMemberCodegenMixin:
    def _emit_matrix_member(
        self: Any, node: ASTNode, member: ASTNode, matrix: ir.Value, kind: MatrixType, arguments: list[ASTNode]
    ) -> ir.Value:
        name = str(member.value)
        element = kind.element
        if name in {"rank", "size"}:
            return load_field(self._builder, matrix, RANK if name == "rank" else SIZE, name)
        if name == "dtype":
            return self._emit_string_value(str(element))
        if name in {"get", "set"}:
            return self._emit_matrix_access(matrix, kind, arguments)
        if name in MATRIX_REDUCTIONS:
            return self._emit_matrix_reduction(node, name, matrix, element, arguments)
        if name == "matmul":
            other = self._emit_expression(arguments[0], kind)
            result = call_runtime(self.module, self._builder, "sigil_matrix_matmul", POINTER, (matrix, other))
            self._release_collection_operand(arguments[0], other, kind)
            return self._mark_owned_typeops_result(node, result)
        if name not in {"shape", "copy", "negate", "abs", "transpose"}:
            return self._emit_matrix_conversion(node, name, matrix)
        descriptors = (self._void_pointer(self._type_ops_descriptor(INT64)),) if name == "shape" else ()
        operands = (matrix, *descriptors)
        result = call_runtime(self.module, self._builder, f"sigil_matrix_{name}", POINTER, operands)
        return self._mark_owned_typeops_result(node, result)

    def _emit_matrix_reduction(
        self: Any, node: ASTNode, name: str, matrix: ir.Value, element: SemanticType, arguments: list[ASTNode]
    ) -> ir.Value:
        """Reduce one axis to a matrix, or everything to one element."""
        reduction = KIND(MATRIX_REDUCTIONS.index(name))
        if arguments:
            operands = (reduction, matrix, self._emit_member_index(arguments[0]))
            result = call_runtime(self.module, self._builder, "sigil_matrix_reduce_axis", POINTER, operands)
            return self._mark_owned_typeops_result(node, result)
        element = matrix_reduction_element(name, element)
        slot = self._entry_alloca(self._collection_element_llvm_type(element), "matrix_reduced")
        operands = (reduction, matrix, self._builder.bitcast(slot, POINTER))
        call_runtime(self.module, self._builder, "sigil_matrix_reduce", ir.VoidType(), operands)
        return self._load_member_element(slot, element)

    def _emit_matrix_conversion(self: Any, node: ASTNode, name: str, matrix: ir.Value) -> ir.Value:
        """Copy the elements into the lists and arrays of the result type."""
        kind = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        targets, _ = split_nested(kind.success)
        level_type = ir.LiteralStructType([INDEX, POINTER])
        levels = self._entry_alloca(ir.ArrayType(level_type, len(targets)), "matrix_levels")
        for index, target in enumerate(targets):
            length = INDEX(target.length if isinstance(target, ArrayType) else -1)
            descriptor = self._void_pointer(self._type_ops_descriptor(target.element))
            for field, value in enumerate((length, descriptor)):
                place = self._builder.gep(levels, (KIND(0), KIND(index), KIND(field)), inbounds=True)
                self._builder.store(value, place)
        slot = self._entry_alloca(self._llvm_type(kind), "matrix_result")
        operands = (
            self._emit_string(f"matrix.{name}"),
            matrix,
            INDEX(0 if name == "to_flat_list" else len(targets)),
            self._builder.bitcast(levels, POINTER),
            self._builder.bitcast(slot, POINTER),
        )
        call_runtime(self.module, self._builder, "sigil_matrix_collect", ir.VoidType(), operands)
        return self._mark_owned_typeops_result(node, self._builder.load(slot, name="converted"))

    def _emit_matrix_access(self: Any, matrix: ir.Value, kind: MatrixType, arguments: list[ASTNode]) -> ir.Value:
        """Read one element, or write the second argument to it."""
        indices, *values = arguments
        element = kind.element
        written = _written_indices(indices)
        if written:
            positions = [self._emit_member_index(child) for child in indices.children]
        else:
            positions = self._emit_expression(indices, _INDICES)
        value = self._emit_expression(values[0], element) if values else None
        if written:
            data, offset = self._emit_matrix_offset(matrix, positions, write=bool(values))
        else:
            operands = (matrix, positions, FLAG(len(values)))
            data = call_runtime(self.module, self._builder, "sigil_matrix_element", POINTER, operands)
            offset = INDEX(0)
        place = self._builder.bitcast(data, self._collection_element_llvm_type(element).as_pointer())
        place = self._builder.gep(place, (offset,), inbounds=True)
        if value is None:
            result = self._load_member_element(place, element)
        else:
            self._builder.store(self._builder.zext(value, FLAG, name="bool_value") if element == BOOL else value, place)
            result = ir.Constant(ir.IntType(1), 0)
        if not written:
            self._release_collection_operand(indices, positions, _INDICES)
        return result

    def _emit_matrix_offset(
        self: Any, matrix: ir.Value, positions: list[ir.Value], *, write: bool
    ) -> tuple[ir.Value, ir.Value]:
        """Check the indices and return the elements and the offset of the chosen one. Only a wrong index costs a call."""
        builder = self._builder
        count = INDEX(len(positions))
        invalid = builder.append_basic_block("matrix_invalid")
        ranked = builder.append_basic_block("matrix_ranked")
        # The shape has as many entries as the rank says, so the rank comes first.
        builder.cbranch(builder.icmp_unsigned("==", load_field(builder, matrix, RANK, "rank"), count), ranked, invalid)
        builder.position_at_end(ranked)
        valid = ir.Constant(ir.IntType(1), 1)
        if write:
            valid = builder.icmp_unsigned("==", load_field(builder, matrix, FROZEN, "frozen"), FLAG(0))
        offset = INDEX(0)
        for axis, position in enumerate(positions):
            dimension = load_dimension(builder, matrix, axis)
            # An index below zero is above every length when it is read as unsigned.
            valid = builder.and_(valid, builder.icmp_unsigned("<", position, dimension))
            offset = builder.add(builder.mul(offset, dimension), position) if axis else position
        found = builder.append_basic_block("matrix_element")
        builder.cbranch(valid, found, invalid)
        builder.position_at_end(invalid)
        slot = self._entry_alloca(ir.ArrayType(INDEX, len(positions)), "matrix_indices")
        for axis, position in enumerate(positions):
            builder.store(position, builder.gep(slot, (KIND(0), KIND(axis)), inbounds=True))
        arguments = (matrix, builder.bitcast(slot, POINTER), count, FLAG(int(write)))
        call_runtime(self.module, builder, "sigil_matrix_access_error", ir.VoidType(), arguments)
        builder.unreachable()
        builder.position_at_end(found)
        return load_field(builder, matrix, DATA, "data"), offset
