"""Composed expression lowering mixin."""

from src.codegen.expressions.builtins import BuiltinsCodegenMixin
from src.codegen.expressions.calls import CallsCodegenMixin
from src.codegen.expressions.core import CoreCodegenMixin
from src.codegen.expressions.lambdas import LambdasCodegenMixin
from src.codegen.match import MatchCodegenMixin
from src.codegen.expressions.operators import OperatorsCodegenMixin
from src.codegen.expressions.result import ResultCodegenMixin


class ExpressionCodegenMixin(
    CoreCodegenMixin,
    MatchCodegenMixin,
    ResultCodegenMixin,
    CallsCodegenMixin,
    OperatorsCodegenMixin,
    LambdasCodegenMixin,
    BuiltinsCodegenMixin,
):
    """Compose focused expression lowering mixins."""
