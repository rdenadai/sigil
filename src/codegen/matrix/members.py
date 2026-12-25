"""Lowering of the methods of a matrix. Reads and writes of one element are emitted in place."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.matrix.elements import split_nested
from src.analyzer.matrix.methods import (
    MATRIX_FUNCTIONS,
    MATRIX_QUANTILES,
    MATRIX_REDUCTIONS,
    MATRIX_SPREADS,
    matrix_reduction_element,
)
from src.analyzer.symbols import module_codegen_prefix
from src.analyzer.types import BOOL, FLOAT32, FLOAT64, INT64, ArrayType, CollectionType, MatrixType, SemanticType
from src.codegen.matrix.layout import DATA, FLAG, FROZEN, INDEX, KIND, POINTER, RANK, SIZE
from src.codegen.matrix.layout import call_runtime, dtype_code, load_dimension, load_field, mark_position
from src.parser.schema import ASTNode, ASTType

_INDICES = CollectionType("list", INT64)
_FUNCTIONS = module_codegen_prefix("std.numbers.matrix") + "__"
_OPERAND_METHODS = {"matmul", "both", "either", "reshape", "permute_axes", "searchsorted"}


def _written_indices(argument: ASTNode) -> bool:
    """Tell whether the index list is written in place, so it never has to exist."""
    return argument.type == ASTType.LIST_LITERAL and all(
        child.type != ASTType.SPREAD_EXPRESSION for child in argument.children
    )


class MatrixMemberCodegenMixin:
    def _mark_matrix_call(self: Any, function: str) -> None:
        """Hand the position of a call of a `std.numbers.matrix` function to the native that it runs."""
        if function.startswith(_FUNCTIONS) and self._module_name != "std.numbers.matrix":
            mark_position(self, "sigil_matrix_call_at")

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
        if name in MATRIX_SPREADS:
            return self._emit_matrix_spread(node, member, matrix, element, arguments)
        if name in MATRIX_QUANTILES:
            return self._emit_matrix_quantile(node, member, matrix, element, arguments)
        if name in _OPERAND_METHODS:
            return self._emit_matrix_operand_method(node, name, matrix, kind, arguments[0])
        if name == "convert":
            target = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
            slot = self._entry_alloca(self._llvm_type(target), "matrix_result")
            destination = (dtype_code(target.success.element), self._builder.bitcast(slot, POINTER))
            call_runtime(self.module, self._builder, "sigil_matrix_convert", ir.VoidType(), (matrix, *destination))
            return self._mark_owned_typeops_result(node, self._builder.load(slot, name="converted"))
        if name.startswith("to_"):
            return self._emit_matrix_conversion(node, name, matrix)
        operands = [matrix]
        if name in MATRIX_FUNCTIONS:
            operands.insert(0, KIND(MATRIX_FUNCTIONS.index(name)))
            name = "map"
        elif name == "shape":
            operands.append(self._void_pointer(self._type_ops_descriptor(INT64)))
        elif name == "clip":
            for argument in arguments:
                bound = self._store_member_operand(self._emit_expression(argument, element), element, "matrix_bound")
                operands.append(self._void_pointer(bound))
        elif name == "pow":
            exponent = self._emit_expression(arguments[0], element)
            operands.append(self._builder.fpext(exponent, ir.DoubleType()) if element == FLOAT32 else exponent)
        else:  # an axis, or a count
            operands.extend(self._emit_member_index(argument) for argument in arguments)
        if name != "shape":  # Reading the shape cannot fail.
            mark_position(self)
        result = call_runtime(self.module, self._builder, f"sigil_matrix_{name}", POINTER, operands)
        return self._mark_owned_typeops_result(node, result)

    def _emit_matrix_reduction(
        self: Any, node: ASTNode, name: str, matrix: ir.Value, element: SemanticType, arguments: list[ASTNode]
    ) -> ir.Value:
        """Reduce one axis to a matrix, or everything to one element."""
        reduction = KIND(MATRIX_REDUCTIONS.index(name))
        if arguments:
            operands = (reduction, matrix, self._emit_member_index(arguments[0]))
            mark_position(self)
            result = call_runtime(self.module, self._builder, "sigil_matrix_reduce_axis", POINTER, operands)
            return self._mark_owned_typeops_result(node, result)
        element = matrix_reduction_element(name, element)
        slot = self._entry_alloca(self._collection_element_llvm_type(element), "matrix_reduced")
        operands = (reduction, matrix, self._builder.bitcast(slot, POINTER))
        mark_position(self)
        call_runtime(self.module, self._builder, "sigil_matrix_reduce", ir.VoidType(), operands)
        return self._load_member_element(slot, element)

    def _emit_matrix_operand_method(
        self: Any, node: ASTNode, name: str, matrix: ir.Value, kind: MatrixType, argument: ASTNode
    ) -> ir.Value:
        """Call a method whose argument is another matrix, or a list of axes or lengths."""
        expected = _INDICES if name in {"reshape", "permute_axes"} else kind
        other = self._emit_expression(argument, expected)
        mark_position(self)
        result = call_runtime(self.module, self._builder, f"sigil_matrix_{name}", POINTER, (matrix, other))
        self._release_collection_operand(argument, other, expected)
        return self._mark_owned_typeops_result(node, result)

    def _emit_matrix_spread(
        self: Any, node: ASTNode, member: ASTNode, matrix: ir.Value, element: SemanticType, arguments: list[ASTNode]
    ) -> ir.Value:
        """Compute `var` or `std` of one axis as a matrix, or of everything as one element."""
        values = [self._emit_member_index(argument) for argument in arguments]
        given = dict(zip(member.metadata.get("matrix_parts", ()), values, strict=True))
        element = matrix_reduction_element("mean", element)
        slot = self._entry_alloca(self._collection_element_llvm_type(element), "matrix_spread")
        operands = (
            matrix,
            FLAG(int("axis" not in given)),
            given.get("axis", INDEX(0)),
            given.get("ddof", INDEX(0)),
            FLAG(int(member.value == "std")),
            self._builder.bitcast(slot, POINTER),
        )
        mark_position(self)
        result = call_runtime(self.module, self._builder, "sigil_matrix_spread", POINTER, operands)
        if "axis" in given:
            return self._mark_owned_typeops_result(node, result)
        return self._load_member_element(slot, element)

    def _emit_matrix_quantile(
        self: Any, node: ASTNode, member: ASTNode, matrix: ir.Value, element: SemanticType, arguments: list[ASTNode]
    ) -> ir.Value:
        """Compute `median` or `quantile` of one axis as a matrix, or of everything as one element."""
        given = {
            part: self._emit_expression(argument, FLOAT64) if part == "part" else self._emit_member_index(argument)
            for part, argument in zip(member.metadata.get("matrix_parts", ("part",)), arguments)
        }
        element = matrix_reduction_element("mean", element)
        slot = self._entry_alloca(self._collection_element_llvm_type(element), "matrix_quantile")
        operands = (
            matrix,
            FLAG(int("axis" not in given)),
            given.get("axis", INDEX(0)),
            FLAG(int(member.value == "median")),
            given.get("part", ir.Constant(ir.DoubleType(), 0.5)),
            self._builder.bitcast(slot, POINTER),
        )
        mark_position(self)
        result = call_runtime(self.module, self._builder, "sigil_matrix_quantile", POINTER, operands)
        if "axis" in given:
            return self._mark_owned_typeops_result(node, result)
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
            mark_position(self)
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
        mark_position(self)
        call_runtime(self.module, builder, "sigil_matrix_access_error", ir.VoidType(), arguments)
        builder.unreachable()
        builder.position_at_end(found)
        return load_field(builder, matrix, DATA, "data"), offset
