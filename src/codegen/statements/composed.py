"""Composed statement lowering mixin."""

from src.codegen.statements.assignments import AssignmentsCodegenMixin
from src.codegen.statements.control_flow import ControlFlowCodegenMixin
from src.codegen.statements.functions import FunctionsCodegenMixin
from src.codegen.statements.ownership import OwnershipCodegenMixin


class StatementCodegenMixin(
    FunctionsCodegenMixin,
    ControlFlowCodegenMixin,
    OwnershipCodegenMixin,
    AssignmentsCodegenMixin,
):
    """Compose focused statement lowering mixins."""
