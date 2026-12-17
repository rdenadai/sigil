"""Union type patterns, type tests, and narrowing."""

from src.analyzer.unions.narrowing import NarrowedSymbol, NarrowingAnalyzerMixin
from src.analyzer.unions.patterns import UnionPatternAnalyzerMixin


class UnionAnalyzerMixin(NarrowingAnalyzerMixin, UnionPatternAnalyzerMixin):
    """Analyzer support for ``match`` on unions, ``is`` type tests, and narrowing."""


__all__ = ["NarrowedSymbol", "UnionAnalyzerMixin"]
