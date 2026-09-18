"""Parser package: AST schema and the Sigil parser."""

from src.parser.parser import Parser as Parser
from src.parser.schema import (
    ASTClassAttribute as ASTClassAttribute,
    ASTClassMethod as ASTClassMethod,
    ASTDeclaration as ASTDeclaration,
    ASTFunctionDeclaration as ASTFunctionDeclaration,
    ASTNode as ASTNode,
    ASTProtocolAssociatedType as ASTProtocolAssociatedType,
    ASTProtocolDeclaration as ASTProtocolDeclaration,
    ASTProtocolField as ASTProtocolField,
    ASTProtocolMethod as ASTProtocolMethod,
    ASTRecordField as ASTRecordField,
    ASTType as ASTType,
    ASTTypeValue as ASTTypeValue,
    ParserError as ParserError,
)
