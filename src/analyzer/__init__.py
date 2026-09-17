"""Analyzer package: symbol schema and the Sigil semantic analyzer."""

from src.analyzer.analyzer import SemanticAnalyzer
from src.analyzer.result import AnalysisResult
from src.analyzer.schema import SemanticError, SemanticExceptionGroup, Symbol, SymbolVar, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, SymbolTable, VariableSymbol
from src.analyzer.types import ArrayType, GenericType, TypeParameterType

__all__ = [
    "AnalysisResult",
    "ArrayType",
    "ClassSymbol",
    "FunctionSymbol",
    "GenericType",
    "SemanticAnalyzer",
    "ProtocolSymbol",
    "SemanticError",
    "SemanticExceptionGroup",
    "Symbol",
    "SymbolTable",
    "SymbolVar",
    "TypeMismatchError",
    "TypeParameterType",
    "VariableSymbol",
]
