from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.analyzer.result import AnalysisResult
from src.analyzer.open_types import common_type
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
    promote_numeric,
)
from src.lexer import Lexer
from src.parser import Parser
from src.parser.schema import ASTType
from src.specialization.nodes import walk_nodes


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


def test_analysis_result_keeps_every_typed_node_alive() -> None:
    """node_types is keyed by id(): a temporary node that died could hand its id and type to a new node.

    The nested junction call analyzes deep copies, and binary operators build temporaries
    (docs/examples/03-advanced/18-junctions.sl).
    """
    source = dedent(
        """
        class First:
            pub fn combine(self, left: int32, right: int32) -> int32:
                return left * 10 + right

        class Second:
            pub fn combine(self, right: int32, left: int32) -> int32:
                return left * 10 + right

        fn main() -> None:
            let nested: any[all[First, Second], First] = any(all(First(), Second()), First())
            print(nested.combine(right=2, left=1))
        """
    )
    result = SemanticAnalyzer(Parser(Lexer("typed.sl", source.splitlines()).tokenize()).parse()).analyze()

    live = {id(node) for node in walk_nodes(result)} | set(result.typed_nodes)
    assert set(result["node_types"]) <= live
    assert all(id(node) == key for key, node in result.typed_nodes.items())
