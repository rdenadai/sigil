"""Semantic visitors for declarations, functions, and control flow."""

from src.analyzer.classes import ClassStatementAnalyzerMixin
from src.analyzer.statements.declarations import INTEGER_LIMITS, DeclarationAnalyzerMixin
from src.analyzer.statements.functions import FunctionAnalyzerMixin
from src.analyzer.statements.flow import FlowAnalyzerMixin
from src.analyzer.statements.errors import TryStatementAnalyzerMixin
from src.analyzer.statements.modules import ModuleStatementAnalyzerMixin


class StatementAnalyzerMixin(
    DeclarationAnalyzerMixin,
    FunctionAnalyzerMixin,
    FlowAnalyzerMixin,
    TryStatementAnalyzerMixin,
    ModuleStatementAnalyzerMixin,
    ClassStatementAnalyzerMixin,
):
    """Statement visitors mixed into ``SemanticAnalyzer``."""


__all__ = ["INTEGER_LIMITS", "StatementAnalyzerMixin"]
