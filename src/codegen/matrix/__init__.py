"""Lowering of the numeric matrix: literals, methods, element access, and the natives of `std.numbers.matrix`."""

from src.codegen.matrix.literals import MatrixLiteralCodegenMixin
from src.codegen.matrix.members import MatrixMemberCodegenMixin
from src.codegen.matrix.natives import emit_matrix_native
from src.codegen.matrix.operators import MatrixOperatorCodegenMixin


class MatrixCodegenMixin(MatrixLiteralCodegenMixin, MatrixMemberCodegenMixin, MatrixOperatorCodegenMixin):
    """Compose the matrix lowering mixins."""


__all__ = ["MatrixCodegenMixin", "emit_matrix_native"]
