from src.analyzer.result import AnalysisResult
from src.analyzer.types import (
    FLOAT32,
    INT32,
    NONE,
    STRING,
    OptionType,
    ResultType,
    UnknownType,
    UnionType,
    can_assign,
    common_type,
    promote_numeric,
)
from src.parser.schema import ASTType


def test_numeric_promotion_is_order_independent() -> None:
    assert promote_numeric(INT32, FLOAT32) == FLOAT32
    assert promote_numeric(FLOAT32, INT32) == FLOAT32


def test_safe_assignment_accepts_numeric_widening_only() -> None:
    assert can_assign(FLOAT32, INT32)
    assert not can_assign(INT32, FLOAT32)


def test_none_is_assignable_only_to_option() -> None:
    assert can_assign(OptionType(STRING), NONE)
    assert not can_assign(STRING, NONE)


def test_unknown_suppresses_secondary_type_errors() -> None:
    unknown = UnknownType("unsupported expression")
    assert can_assign(INT32, unknown)
    assert common_type(STRING, unknown) == unknown


def test_union_and_result_types_are_structural() -> None:
    assert UnionType((INT32, STRING)) == UnionType((STRING, INT32))
    assert ResultType(INT32, STRING) == ResultType(INT32, STRING)


def test_analysis_result_keeps_ast_mapping_shape_and_metadata() -> None:
    result = AnalysisResult(
        {"type": ASTType.PROGRAM, "body": []},
        node_types={},
        symbols={},
        scopes=[],
        diagnostics=[],
    )

    assert result["type"] == ASTType.PROGRAM
    assert result["body"] == []
    assert result["node_types"] == {}
    assert result["diagnostics"] == []
