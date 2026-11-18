"""Composed statement lowering mixin."""

from src.codegen.statements.assignments import AssignmentsCodegenMixin
from src.codegen.statements.control_flow import ControlFlowCodegenMixin
from src.codegen.statements.functions import FunctionsCodegenMixin
from src.codegen.statements.ownership import OwnershipCodegenMixin
from src.codegen.destructuring import DestructuringCodegenMixin


class StatementCodegenMixin(
    DestructuringCodegenMixin,
    FunctionsCodegenMixin,
    ControlFlowCodegenMixin,
    OwnershipCodegenMixin,
    AssignmentsCodegenMixin,
):
    """Compose focused statement lowering mixins."""
