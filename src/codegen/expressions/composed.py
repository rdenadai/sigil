"""Composed expression lowering mixin."""

from src.codegen.expressions.builtins import BuiltinsCodegenMixin
from src.codegen.expressions.calls import CallsCodegenMixin
from src.codegen.expressions.core import CoreCodegenMixin
from src.codegen.expressions.lambdas import LambdasCodegenMixin
from src.codegen.expressions.operators import OperatorsCodegenMixin


class ExpressionCodegenMixin(
    CoreCodegenMixin,
    CallsCodegenMixin,
    OperatorsCodegenMixin,
    LambdasCodegenMixin,
    BuiltinsCodegenMixin,
):
    """Compose focused expression lowering mixins."""
