"""Public LLVM IR code-generator facade."""

from src.codegen.base import CodegenBase, CodegenError
from src.codegen.classes import ClassCodegenMixin
from src.codegen.collections import CollectionCodegenMixin
from src.codegen.expressions import ExpressionCodegenMixin
from src.codegen.statements import StatementCodegenMixin


class CodeGenerator(
    ClassCodegenMixin,
    StatementCodegenMixin,
    ExpressionCodegenMixin,
    CollectionCodegenMixin,
    CodegenBase,
):
    """Generate LLVM IR from analyzed Sigil AST data."""


__all__ = ["CodeGenerator", "CodegenError"]
