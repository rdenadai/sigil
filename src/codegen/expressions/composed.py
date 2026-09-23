"""Composed expression lowering mixin."""

from src.codegen.expressions.builtins import BuiltinsCodegenMixin
from src.codegen.expressions.calls import CallsCodegenMixin
from src.codegen.expressions.core import CoreCodegenMixin
from src.codegen.expressions.lambdas import LambdasCodegenMixin
from src.codegen.expressions.operators import OperatorsCodegenMixin
from src.codegen.expressions.result import ResultCodegenMixin
from src.codegen.expressions.templates import StringTemplateCodegenMixin


class ExpressionCodegenMixin(
    CoreCodegenMixin,
    StringTemplateCodegenMixin,
    ResultCodegenMixin,
    CallsCodegenMixin,
    OperatorsCodegenMixin,
    LambdasCodegenMixin,
    BuiltinsCodegenMixin,
):
    """Compose focused expression lowering mixins."""
