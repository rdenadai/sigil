"""Codegen for union type patterns, ``is`` type tests, and narrowed locals."""

from src.codegen.union_patterns.narrowing import UnionNarrowingCodegenMixin as UnionPatternCodegenMixin

__all__ = ["UnionPatternCodegenMixin"]
