"""AST node types and schema dataclasses for the Sigil parser."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ParserError(Exception):
    """Raised when the parser encounters an unexpected token or structure.

    Attributes:
        message: Human-readable description of the error.
        type: Token type that caused the error, if available.
        value: Token value that caused the error, if available.
        line: 1-based line number, if available.
        column: 1-based column number, if available.
        end_line, end_column: exclusive end of the offending token, if known.
        code, help: diagnostic code and advice; text output shows the source line of an error with a code.
    """

    message: str
    type: str | None
    value: Any | None
    line: int | None
    column: int | None
    end_line: int | None = None
    end_column: int | None = None

    def __init__(
        self,
        message: str,
        type: str | None = None,
        value: Any | None = None,
        line: int | None = None,
        column: int | None = None,
        *,
        code: str | None = None,
        help: str | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.type = type
        self.value = value
        self.line = line
        self.column = column
        self.code = code
        self.help = help

    def __str__(self) -> str:
        location = f" at line {self.line}, column {self.column}" if self.line and self.column else ""
        type_info = f" [Type: {self.type}]" if self.type else ""
        value_info = f" [Value: {self.value}]" if self.value is not None and str(self.value).strip() else ""
        return f"ParserError: {self.message}{type_info}{value_info}{location}"


class ASTType(StrEnum):
    """All node types produced by the parser.

    Each member maps to a ``_visit_<name>`` method in the semantic analyzer
    (e.g. ``BINARY_EXPRESSION`` -> ``_visit_BinaryExpression``).
    """

    PROGRAM = "Program"
    BINARY_EXPRESSION = "BinaryExpression"
    LOGICAL_EXPRESSION = "LogicalExpression"
    CHAINED_COMPARISON_EXPRESSION = "ChainedComparisonExpression"
    CUSTOM_NUMERIC_LITERAL = "CustomNumericLiteral"
    NUMERIC_VALUE_PLACEHOLDER = "NumericValuePlaceholder"
    LITERAL_DECLARATION = "LiteralDeclaration"
    JUNCTION_LITERAL = "JunctionLiteral"
    INDEX_EXPRESSION = "IndexExpression"
    UNARY_EXPRESSION = "UnaryExpression"
    IDENTIFIER = "Identifier"
    VARIABLE_DECLARATION = "VariableDeclaration"
    DESTRUCTURING_DECLARATION = "DestructuringDeclaration"
    DESTRUCTURING_ASSIGNMENT = "DestructuringAssignment"
    LIST_PATTERN = "ListPattern"
    CONSTANT_DECLARATION = "ConstantDeclaration"
    BOOLEAN_LITERAL = "BooleanLiteral"
    BYTE_LITERAL = "ByteLiteral"
    CHAR_LITERAL = "CharLiteral"
    NUMBER_LITERAL = "NumberLiteral"
    INTEGER_LITERAL = "IntegerLiteral"
    FLOAT_LITERAL = "FloatLiteral"
    COMPLEX_LITERAL = "ComplexLiteral"
    STRING_LITERAL = "StringLiteral"
    ELLIPSIS_LITERAL = "EllipsisLiteral"
    NONE_LITERAL = "NoneLiteral"
    CALLABLE_LITERAL = "CallableLiteral"
    OBJECT_LITERAL = "ObjectLiteral"
    STRING_TEMPLATE = "StringTemplate"
    CONDITIONAL_STATEMENT = "ConditionalStatement"
    IF_STATEMENT = "IfStatement"
    ELSE_IF_STATEMENT = "ElseIfStatement"
    ELSE_STATEMENT = "ElseStatement"
    TERNARY_EXPRESSION = "TernaryExpression"
    TRY_EXPRESSION = "TryExpression"
    AWAIT_EXPRESSION = "AwaitExpression"
    COMPTIME_EXPRESSION = "ComptimeExpression"
    COALESCE_EXPRESSION = "CoalesceExpression"
    SAFE_MEMBER_EXPRESSION = "SafeMemberExpression"
    PIPE_EXPRESSION = "PipeExpression"
    ASSIGNMENT_EXPRESSION = "AssignmentExpression"
    CAST_EXPRESSION = "CastExpression"
    RANGE_EXPRESSION = "RangeExpression"
    GENERIC_TYPE = "GenericType"
    JUNCTION_TYPE = "JunctionType"
    ROW_TYPE = "RowType"
    BOUND_LIST = "BoundList"
    ROW_FIELD = "RowField"
    ARRAY_LITERAL = "ArrayLiteral"
    MATRIX_LITERAL = "MatrixLiteral"
    LIST_LITERAL = "ListLiteral"
    SPREAD_EXPRESSION = "SpreadExpression"
    TUPLE_LITERAL = "TupleLiteral"
    SET_LITERAL = "SetLiteral"
    MAP_LITERAL = "MapLiteral"
    MAP_ENTRY = "MapEntry"
    MATCH_ARM = "MatchArm"
    MATCH_EXPRESSION = "MatchExpression"
    OR_PATTERN = "OrPattern"
    RANGE_PATTERN = "RangePattern"
    BINDING_PATTERN = "BindingPattern"
    TUPLE_PATTERN = "TuplePattern"
    REST_PATTERN = "RestPattern"
    STRUCT_PATTERN = "StructPattern"
    WILDCARD_PATTERN = "WildcardPattern"
    IDENTIFIER_PATTERN = "IdentifierPattern"
    DECORATOR = "Decorator"
    MATCH_STATEMENT = "MatchStatement"
    RESULT_PATTERN = "ResultPattern"
    TYPE_PATTERN = "TypePattern"
    TYPE_TEST = "TypeTest"
    TRY_STATEMENT = "TryStatement"
    EFFECT_DECLARATION = "EffectDeclaration"
    EFFECT_OPERATION = "EffectOperation"
    PERFORM_EXPRESSION = "PerformExpression"
    HANDLE_EXPRESSION = "HandleExpression"
    HANDLER_CLAUSE = "HandlerClause"
    RESUME_EXPRESSION = "ResumeExpression"
    ABORT_EXPRESSION = "AbortExpression"
    CATCH_CLAUSE = "CatchClause"
    FINALLY_CLAUSE = "FinallyClause"
    LOOP_STATEMENT = "LoopStatement"
    FOR_STATEMENT = "ForStatement"
    CALL_EXPRESSION = "CallExpression"
    NAMED_ARGUMENT = "NamedArgument"
    MAIN_DECLARATION = "MainDeclaration"
    FUNCTION_DECLARATION = "FunctionDeclaration"
    EXTERN_DECLARATION = "ExternDeclaration"
    # Only while parsing: a block splices its statements, each marked ``unsafe``, into the enclosing block.
    UNSAFE_BLOCK = "UnsafeBlock"
    CLASS_DECLARATION = "ClassDeclaration"
    CLASS_ATTRIBUTE = "ClassAttribute"
    CLASS_METHOD = "ClassMethod"
    RECORD_DECLARATION = "RecordDeclaration"
    RECORD_FIELD = "RecordField"
    REFINEMENT_DECLARATION = "RefinementDeclaration"
    TYPE_ALIAS_DECLARATION = "TypeAliasDeclaration"
    ENUM_DECLARATION = "EnumDeclaration"
    RECORD_LITERAL = "RecordLiteral"
    PROTOCOL_DECLARATION = "ProtocolDeclaration"
    PROTOCOL_METHOD = "ProtocolMethod"
    PROTOCOL_ASSOCIATED_TYPE = "ProtocolAssociatedType"
    PROTOCOL_FIELD = "ProtocolField"
    CLASS_MEMBER_ACCESS = "ClassMemberAccess"
    LAMBDA_EXPRESSION = "LambdaExpression"
    RETURN_STATEMENT = "ReturnStatement"
    YIELD_STATEMENT = "YieldStatement"
    YIELD_FROM_STATEMENT = "YieldFromStatement"
    BREAK_STATEMENT = "BreakStatement"
    ASSERT_STATEMENT = "AssertStatement"
    CONTRACT_CLAUSE = "ContractClause"
    TEST_DECLARATION = "TestDeclaration"
    CONTINUE_STATEMENT = "ContinueStatement"
    IMPORT_STATEMENT = "ImportStatement"
    MODULE_DECLARATION = "ModuleDeclaration"
    EXPORT_DECLARATION = "ExportDeclaration"
    NEWLINE = "NewLine"
    EOF = "EOF"
    INDENT = "Indent"
    DEDENT = "Dedent"


@dataclass(frozen=True, slots=True)
class ASTTypeValue:
    """A named typed value, used for function/lambda parameters.

    Attributes:
        name: Parameter name.
        value: ``TokenAnnotationTypes`` member, or ``NONE`` when untyped.
        type_name: Declared custom type name (e.g. ``"Person"``) when
            ``value`` is ``OBJECT``, else ``None``.
    """

    name: str
    value: Any
    type_name: str | None = None
    declared_type: ASTNode | None = None
    default: ASTNode | None = None
    has_annotation: bool = field(default=False, compare=False)
    type_token: Any | None = field(default=None, compare=False)


@dataclass(slots=True)
class ASTFunctionDeclaration:
    """Signature and body metadata for a function or lambda.

    Attributes:
        name: Function name (``"<lambda>"`` for lambdas, ``"main"`` for main).
        params: Typed parameters as ``ASTTypeValue`` list.
        return_type: ``TokenAnnotationTypes`` member, or ``NONE``. ``None`` for a lambda without one.
        return_type_name: Declared custom return type name when
            ``return_type`` is ``OBJECT``, else ``None``.
        return_type_node: ``GENERIC_TYPE`` AST node for parameterized
            return annotations like ``list[int32]``, else ``None``.
        is_async: ``async fn``; a call yields ``Task[return type]``.
        is_pure: ``pure fn``, or an empty effect clause ``& {}``.
        is_lemma: ``lemma fn``, a proof that no program runs. It is pure too.
    """

    name: str
    params: list[ASTTypeValue]
    return_type: str | None
    return_type_name: str | None = None
    return_type_node: ASTNode | None = None
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | ASTNode | None, ...] = ()
    effects: tuple[str, ...] = ()
    is_async: bool = False
    is_pure: bool = False
    is_lemma: bool = False
    return_type_token: Any | None = field(default=None, compare=False)


@dataclass(slots=True)
class ASTDeclaration:
    """Variable or constant declaration (the ``value`` of a declaration node).

    Attributes:
        name: Declared identifier.
        var_type: Declared type, inferred type, or ``NONE``.
        type_name: Declared custom type name (e.g. ``"Person"``) when
            ``var_type`` is ``OBJECT``, else ``None``.
        declared_type: ``GENERIC_TYPE`` AST node for parameterized
            declarations like ``list[int32]``, else ``None``.
    """

    name: str
    var_type: str | None
    type_name: str | None = None
    declared_type: ASTNode | None = None
    type_token: Any | None = field(default=None, compare=False)


@dataclass(slots=True)
class ASTClassAttribute:
    """Class attribute metadata (the ``value`` of a ``CLASS_ATTRIBUTE`` node).

    Attributes:
        name: Attribute name.
        attr_type: Declared type or ``NONE``.
        is_static: Whether declared with ``static``.
        is_pub: Whether declared with ``pub``.
        is_const: Whether declared with ``const``.
        type_name: Declared custom type name when ``attr_type`` is
            ``OBJECT``, else ``None``.
        declared_type: ``GENERIC_TYPE`` AST node for parameterized
            attribute annotations like ``list[int32]``, else ``None``.
    """

    name: str
    attr_type: str | None
    is_static: bool
    is_pub: bool
    is_const: bool
    type_name: str | None = None
    declared_type: ASTNode | None = None
    type_token: Any | None = field(default=None, compare=False)


@dataclass(slots=True)
class ASTClassMethod:
    """Class method metadata (the ``value`` of a ``CLASS_METHOD`` node).

    Attributes:
        fn: Underlying ``ASTFunctionDeclaration``.
        is_static: Whether declared with ``static``.
        is_pub: Whether declared with ``pub``.
    """

    fn: ASTFunctionDeclaration
    is_static: bool
    is_pub: bool
    is_override: bool = False
    is_abstract: bool = False
    is_abstract_stub: bool = False


@dataclass(slots=True)
class ASTRecordField:
    """Record field metadata, including an optional default expression."""

    name: str
    attr_type: str | None
    type_name: str | None = None
    declared_type: ASTNode | None = None
    default: ASTNode | None = None
    type_token: Any | None = field(default=None, compare=False)


@dataclass(slots=True)
class ASTProtocolDeclaration:
    """Protocol declaration metadata."""

    name: str
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | ASTNode | None, ...] = ()
    parents: tuple[ASTNode, ...] = ()


@dataclass(slots=True)
class ASTProtocolAssociatedType:
    """Associated type requirement metadata."""

    name: str


@dataclass(slots=True)
class ASTProtocolField:
    """Typed protocol field requirement metadata."""

    name: str
    attr_type: str | None
    type_name: str | None = None
    declared_type: ASTNode | None = None
    type_token: Any | None = field(default=None, compare=False)


@dataclass(slots=True)
class ASTProtocolMethod:
    """Bodyless protocol method signature metadata."""

    fn: ASTFunctionDeclaration
    is_static: bool = False


@dataclass(slots=True)
class ASTNode:
    """Generic AST node.

    Attributes:
        type: ``ASTType`` member identifying the node kind.
        value: Node payload (literal text, declaration, operator, etc.).
        children: Child nodes.
        token: Source token for error reporting, may be ``None``.
    """

    type: str
    value: Any = None
    children: list[Any] = field(default_factory=list)
    token: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)
