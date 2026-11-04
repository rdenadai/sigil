"""Analyzer package: symbol schema and the Sigil semantic analyzer."""

from src.analyzer.analyzer import SemanticAnalyzer
from src.analyzer.result import AnalysisResult
from src.analyzer.schema import SemanticError, SemanticExceptionGroup, Symbol, SymbolVar, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol, SymbolTable, VariableSymbol
from src.analyzer.types import ArrayType, ClassValueType, GenericType, JunctionType, TypeParameterType

__all__ = [
    "AnalysisResult",
    "ArrayType",
    "ClassSymbol",
    "ClassValueType",
    "FunctionSymbol",
    "GenericType",
    "JunctionType",
    "SemanticAnalyzer",
    "ProtocolSymbol",
    "RecordSymbol",
    "SemanticError",
    "SemanticExceptionGroup",
    "Symbol",
    "SymbolTable",
    "SymbolVar",
    "TypeMismatchError",
    "TypeParameterType",
    "VariableSymbol",
]
