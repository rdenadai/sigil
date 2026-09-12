"""Analyzer package: symbol schema and the Sigil semantic analyzer."""

from src.analyzer.analyzer import SemanticAnalyzer
from src.analyzer.result import AnalysisResult
from src.analyzer.schema import SemanticError, SemanticExceptionGroup, Symbol, SymbolVar, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, SymbolTable, VariableSymbol

__all__ = [
    "AnalysisResult",
    "ClassSymbol",
    "FunctionSymbol",
    "SemanticAnalyzer",
    "SemanticError",
    "SemanticExceptionGroup",
    "Symbol",
    "SymbolTable",
    "SymbolVar",
    "TypeMismatchError",
    "VariableSymbol",
]
