"""Parser package: AST schema and the Sigil parser."""

from src.parser.parser import Parser as Parser
from src.parser.schema import (
    ASTClassAttribute as ASTClassAttribute,
    ASTClassMethod as ASTClassMethod,
    ASTDeclaration as ASTDeclaration,
    ASTFunctionDeclaration as ASTFunctionDeclaration,
    ASTNode as ASTNode,
    ASTType as ASTType,
    ASTTypeValue as ASTTypeValue,
    ParserError as ParserError,
)
