"""Semantic analysis for class declarations."""

from src.analyzer.classes.captures import ReceiverCaptureAnalyzerMixin
from src.analyzer.classes.statements import ClassStatementAnalyzerMixin

__all__ = ["ClassStatementAnalyzerMixin", "ReceiverCaptureAnalyzerMixin"]
