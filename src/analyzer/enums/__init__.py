"""Enums: closed sets of variants, each stored as a hidden record named ``Enum.Variant``."""

from src.analyzer.enums.declarations import EnumAnalyzerMixin, hoist_variants
from src.analyzer.enums.equalities import EqualityAnalyzerMixin
from src.analyzer.enums.patterns import EnumPatternAnalyzerMixin

__all__ = ["EnumAnalyzerMixin", "EnumPatternAnalyzerMixin", "EqualityAnalyzerMixin", "hoist_variants"]
