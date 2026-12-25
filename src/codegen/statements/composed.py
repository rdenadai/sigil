"""Composed statement lowering mixin."""

from src.codegen.statements.assignments import AssignmentsCodegenMixin
from src.codegen.statements.control_flow import ControlFlowCodegenMixin
from src.codegen.statements.entry import EntryPointCodegenMixin
from src.codegen.statements.errors import TryStatementCodegenMixin
from src.codegen.statements.functions import FunctionsCodegenMixin
from src.codegen.statements.generators import GeneratorCodegenMixin
from src.codegen.statements.ownership import OwnershipCodegenMixin
from src.codegen.destructuring import DestructuringCodegenMixin


class StatementCodegenMixin(
    DestructuringCodegenMixin,
    FunctionsCodegenMixin,
    TryStatementCodegenMixin,
    GeneratorCodegenMixin,
    ControlFlowCodegenMixin,
    EntryPointCodegenMixin,
    OwnershipCodegenMixin,
    AssignmentsCodegenMixin,
):
    """Compose focused statement lowering mixins."""
