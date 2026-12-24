"""Composed expression lowering mixin."""

from src.codegen.expressions.builtin_members import BuiltinMemberCodegenMixin
from src.codegen.expressions.builtins import BuiltinsCodegenMixin
from src.codegen.expressions.calls import CallsCodegenMixin
from src.codegen.expressions.core import CoreCodegenMixin
from src.codegen.expressions.effects.steps import EffectStepCodegenMixin
from src.codegen.expressions.lambdas import LambdasCodegenMixin
from src.codegen.match import MatchCodegenMixin
from src.codegen.matrix import MatrixCodegenMixin
from src.codegen.expressions.operators import OperatorsCodegenMixin
from src.codegen.expressions.result import ResultCodegenMixin
from src.codegen.expressions.templates import StringTemplateCodegenMixin
from src.codegen.traps import TrapsCodegenMixin


class ExpressionCodegenMixin(
    CoreCodegenMixin,
    EffectStepCodegenMixin,
    StringTemplateCodegenMixin,
    MatchCodegenMixin,
    ResultCodegenMixin,
    CallsCodegenMixin,
    BuiltinMemberCodegenMixin,
    MatrixCodegenMixin,
    OperatorsCodegenMixin,
    TrapsCodegenMixin,
    LambdasCodegenMixin,
    BuiltinsCodegenMixin,
):
    """Compose focused expression lowering mixins."""
