"""The stages of a whole module that run before its bodies are analyzed."""

from src.analyzer.program.cycles import TypeCycleMixin
from src.analyzer.program.hierarchy import ClassHierarchyMixin
from src.analyzer.program.predeclare import PredeclarationMixin

__all__ = ["ClassHierarchyMixin", "PredeclarationMixin", "TypeCycleMixin"]
