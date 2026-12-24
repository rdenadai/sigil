"""Lowering of matrix literals."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.float_range import float_value
from src.analyzer.types import BOOL, FLOAT32, FLOAT64, SemanticType
from src.analyzer.unary_ternary import signed_integer_literal
from src.codegen.matrix.layout import INDEX, KIND, POINTER, call_runtime, dtype_code
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


def _constant_element(node: ASTNode, element: SemanticType, storage: ir.Type) -> ir.Constant | None:
    """Return an element that is written as a number, or None for one that the program computes."""
    if element == BOOL:
        return None
    if element not in {FLOAT32, FLOAT64}:
        number = signed_integer_literal(node)
        return None if number is None else ir.Constant(storage, number)
    sign = 1.0
    while node.type == ASTType.UNARY_EXPRESSION and node.value in {TokenOperator.MINUS, TokenOperator.PLUS}:
        sign = -sign if node.value == TokenOperator.MINUS else sign
        node = node.children[0]
    if node.type not in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
        return None
    return ir.Constant(storage, sign * float_value(str(node.value)))


class MatrixLiteralCodegenMixin:
    def _emit_matrix(self: Any, node: ASTNode) -> ir.Value:
        """Build a matrix from elements that lie in row-major order, as the parser leaves them."""
        element = self._substitute_type(self._node_semantic_type(node), self._type_substitutions).element
        storage = self._collection_element_llvm_type(element)
        constants = [_constant_element(child, element, storage) for child in node.children]
        layout = ir.ArrayType(storage, len(node.children))
        if all(constant is not None for constant in constants):
            values = self._matrix_constant(ir.Constant(layout, constants), "elements")
        else:
            values = self._entry_alloca(layout, "matrix_elements")
            for index, (child, constant) in enumerate(zip(node.children, constants, strict=True)):
                value = constant
                if value is None:
                    value = self._emit_expression(child, element)
                    if element == BOOL:
                        value = self._builder.zext(value, storage, name="bool_value")
                self._builder.store(value, self._builder.gep(values, (KIND(0), KIND(index)), inbounds=True))
        shape = ir.ArrayType(INDEX, len(node.value))
        arguments = (
            dtype_code(element),
            INDEX(len(node.value)),
            self._builder.bitcast(self._matrix_constant(ir.Constant(shape, node.value), "shape"), POINTER),
            self._builder.bitcast(values, POINTER),
        )
        return call_runtime(self.module, self._builder, "sigil_matrix_literal", POINTER, arguments)

    def _matrix_constant(self: Any, value: ir.Constant, name: str) -> ir.GlobalVariable:
        constant = ir.GlobalVariable(
            self.module, value.type, name=self.module.scope.deduplicate(f".sigil.matrix.{name}")
        )
        constant.linkage = "private"
        constant.global_constant = True
        constant.unnamed_addr = True
        constant.initializer = value
        return constant
