from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.symbols import ModuleSymbol, NumericLiteralSymbol, SymbolTable, VariableSymbol
from src.analyzer.types import FLOAT64, ClassType
from src.lexer import Lexer
from src.parser import ASTType, Parser
from conftest import find_first


def analyze(source: str):
    tokens = Lexer("custom-literals.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_numeric_literal_expands_using_integer_and_float_payload_types() -> None:
    result = analyze(
        """
        literal m: float64 = $value
        let integer: float64 = 10m
        let decimal: float64 = 1.5m
        """
    )
    integer = result["body"][1].children[0]
    decimal = result["body"][2].children[0]

    assert result["node_types"][id(integer)] == result["node_types"][id(decimal)]
    assert str(result["node_types"][id(integer)]) == "float64"
    assert integer.metadata["expanded_expression"].value == "10"
    assert decimal.metadata["expanded_expression"].value == "1.5"


def test_template_validation_restores_existing_node_types(monkeypatch) -> None:
    tokens = Lexer("custom-literals.sl", ["literal m: float64 = $value", "let value = 1m"]).tokenize()
    analyzer = SemanticAnalyzer(Parser(tokens).parse())
    analyzer.analyze()
    node_id, original_type = next(iter(analyzer.node_types.items()))
    visit = analyzer._safe_visit

    def visit_with_reused_id(node):
        result = visit(node)
        analyzer.node_types[node_id] = ClassType("Temporary")
        return result

    monkeypatch.setattr(analyzer, "_safe_visit", visit_with_reused_id)
    analyzer._validate_numeric_literal_templates()

    assert analyzer.node_types[node_id] == original_type


def test_match_subject_placeholder_is_expanded() -> None:
    result = analyze(
        "literal classify: int32 = match $value:\n"
        "    0 => 7\n"
        "    _ => 9\n"
        "let value = 3classify"
    )
    literal = result["body"][1].children[0]
    expanded = literal.metadata["expanded_expression"]

    assert expanded.type == ASTType.MATCH_EXPRESSION
    assert expanded.value.type == ASTType.INTEGER_LITERAL
    assert expanded.value.value == "3"


def test_integer_payload_must_fit_int32_before_custom_conversion() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("literal m: float64 = $value\nlet value = 2147483648m")

    assert any("out of range for int32" in str(item) for item in error.value.exceptions)


def test_negative_minimum_integer_payload_fits_int32() -> None:
    result = analyze("literal m: float64 = $value\nlet value = -2147483648m")

    assert str(result["node_types"][id(result["body"][1].children[0])]) == "float64"


def test_prefixed_complex_payload_overflow_is_rejected_during_analysis() -> None:
    huge_hex = "0x" + "f" * 300 + "i"
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"let value = {huge_hex}")

    assert any("Complex literal component is out of range for float64" in str(item) for item in error.value.exceptions)


def test_division_conversion_is_not_rejected_during_template_preflight() -> None:
    result = analyze(
        "literal inverse: float32 = 1.0 / $value\nlet value: float32 = 2.0inverse"
    )
    value = result["body"][1].children[0]

    assert str(result["node_types"][id(value)]) == "float32"


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("let value = 10m", "Unknown numeric literal suffix 'm'"),
        ("literal m: float64 = 1", "must contain '$value'"),
        ("literal i: complex = $value", "suffix 'i' is reserved"),
        ("let value = $value", "'$value' is only valid inside a literal declaration"),
        (
            "literal m: int32 = $value\nlet value = 1.5m",
            "Cannot assign float32 to int32",
        ),
    ],
)
def test_invalid_custom_numeric_literals_report_semantic_errors(source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any(message in str(item) for item in error.value.exceptions)


def test_duplicate_numeric_suffix_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("literal m: int32 = $value\nliteral m: int32 = $value")

    assert any("Numeric literal suffix 'm' already declared" in str(item) for item in error.value.exceptions)


def test_unreferenced_literal_conversion_still_resolves_identifiers() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("literal m: int32 = $value + missing")

    assert any("Undefined variable 'missing'" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("literal m: int32 = $value + true", "Cannot perform operation"),
        (
            "fn one(value: int32) -> int32:\n    return value\nliteral m: int32 = one($value, 2)",
            "Function expects 1 arguments, got 2",
        ),
    ],
)
def test_unreferenced_literal_conversion_checks_payload_independent_errors(source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any(message in str(item) for item in error.value.exceptions)


def test_literal_conversion_resolves_private_module_symbols() -> None:
    result = analyze(
        """
        fn scale(value: float32) -> float32:
            return value * 2.0

        literal m: float32 = scale($value)
        let value = 1.5m
        """
    )
    custom_literal = find_first(result, ASTType.CUSTOM_NUMERIC_LITERAL)

    assert custom_literal is not None
    assert str(result["node_types"][id(custom_literal)]) == "float32"
    assert custom_literal.metadata["expanded_expression"].type == ASTType.CALL_EXPRESSION


def test_nested_literal_declaration_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("fn main() -> None:\n    literal m: float64 = $value\n")

    assert any("must be at module scope" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    "declarations",
    [
        "literal m: float64 = 1m + $value",
        "literal m: float64 = 1s + $value\nliteral s: float64 = 1m + $value",
    ],
)
def test_recursive_literal_expansion_is_rejected(declarations: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"{declarations}\nlet value = 5m")

    assert any("Recursive numeric literal expansion" in str(item) for item in error.value.exceptions)


def test_named_import_activates_exported_suffix_and_alias() -> None:
    origin = SemanticAnalyzer(
        Parser(Lexer("units.sl", ["export literal m: float64 = $value"]).tokenize()).parse(),
        module_name="units",
    )
    origin.analyze()
    units = ModuleSymbol(
        name="units",
        type=ClassType("module.units"),
        numeric_literals=origin.exported_numeric_literals,
    )
    consumer_ast = Parser(
        Lexer("main.sl", ["from units import m as km", "let value: float64 = 5km"]).tokenize()
    ).parse()

    result = SemanticAnalyzer(consumer_ast, modules={"units": units}).analyze()

    value = result["body"][1].children[0]
    assert str(result["node_types"][id(value)]) == "float64"
    assert value.value == "km"


def test_module_import_alone_does_not_activate_numeric_suffix() -> None:
    literal = NumericLiteralSymbol(
        name="m",
        type=FLOAT64,
        conversion=None,
        origin_scope=SymbolTable(),
    )
    units = ModuleSymbol(
        name="units",
        type=ClassType("module.units"),
        numeric_literals={"m": literal},
    )
    consumer = SemanticAnalyzer(
        Parser(Lexer("main.sl", ["import units", "let value = 5m"]).tokenize()).parse(),
        modules={"units": units},
    )

    with pytest.raises(ExceptionGroup) as error:
        consumer.analyze()

    assert any("Unknown numeric literal suffix 'm'" in str(item) for item in error.value.exceptions)


def test_imported_literal_cannot_be_aliased_to_complex_suffix() -> None:
    literal = NumericLiteralSymbol(name="m", type=FLOAT64, origin_scope=SymbolTable())
    units = ModuleSymbol(
        name="units",
        type=ClassType("module.units"),
        numeric_literals={"m": literal},
    )
    consumer = SemanticAnalyzer(
        Parser(Lexer("main.sl", ["from units import m as i"]).tokenize()).parse(),
        modules={"units": units},
    )

    with pytest.raises(ExceptionGroup) as error:
        consumer.analyze()

    assert any("suffix 'i' is reserved" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("alias", ["_unit", "🙂"])
def test_imported_literal_alias_must_start_with_identifier_letter(alias: str) -> None:
    literal = NumericLiteralSymbol(name="m", type=FLOAT64, origin_scope=SymbolTable())
    units = ModuleSymbol(
        name="units",
        type=ClassType("module.units"),
        numeric_literals={"m": literal},
    )
    consumer = SemanticAnalyzer(
        Parser(Lexer("main.sl", [f"from units import m as {alias}"]).tokenize()).parse(),
        modules={"units": units},
    )

    with pytest.raises(ExceptionGroup) as error:
        consumer.analyze()

    assert any("Numeric literal suffix must use identifier characters" in str(item) for item in error.value.exceptions)


def test_imported_literal_alias_rejects_non_identifier_characters() -> None:
    literal = NumericLiteralSymbol(name="m", type=FLOAT64, origin_scope=SymbolTable())
    units = ModuleSymbol(
        name="units",
        type=ClassType("module.units"),
        numeric_literals={"m": literal},
    )
    consumer = SemanticAnalyzer(
        Parser(Lexer("main.sl", ["from units import m as m🙂"]).tokenize()).parse(),
        modules={"units": units},
    )

    with pytest.raises(ExceptionGroup) as error:
        consumer.analyze()

    assert any("must use identifier characters" in str(item) for item in error.value.exceptions)


def test_numeric_suffix_is_visible_before_its_declaration() -> None:
    result = analyze("let value: float64 = 5m\nliteral m: float64 = $value")

    assert str(result["node_types"][id(result["body"][0].children[0])]) == "float64"


def test_value_and_numeric_literal_imports_can_share_a_name() -> None:
    origin = SemanticAnalyzer(
        Parser(Lexer("units.sl", ["export literal m: float64 = $value"]).tokenize()).parse(),
        module_name="units",
    )
    origin.analyze()
    units = ModuleSymbol(
        name="units",
        type=ClassType("module.units"),
        members={"m": VariableSymbol(name="m", type=FLOAT64)},
        numeric_literals=origin.exported_numeric_literals,
    )
    consumer = SemanticAnalyzer(
        Parser(Lexer("main.sl", ["from units import m", "let result: float64 = 5m"]).tokenize()).parse(),
        modules={"units": units},
    )

    result = consumer.analyze()

    assert "m" in result["symbols"]
    assert str(result["node_types"][id(result["body"][1].children[0])]) == "float64"


def test_two_imported_suffixes_cannot_share_an_alias() -> None:
    first = NumericLiteralSymbol(name="m", type=FLOAT64, origin_scope=SymbolTable())
    second = NumericLiteralSymbol(name="s", type=FLOAT64, origin_scope=SymbolTable())
    modules = {
        "units": ModuleSymbol(name="units", type=ClassType("module.units"), numeric_literals={"m": first}),
        "times": ModuleSymbol(name="times", type=ClassType("module.times"), numeric_literals={"s": second}),
    }
    consumer = SemanticAnalyzer(
        Parser(
            Lexer("main.sl", ["from units import m as u", "from times import s as u"]).tokenize()
        ).parse(),
        modules=modules,
    )

    with pytest.raises(ExceptionGroup) as error:
        consumer.analyze()

    assert any("Numeric literal suffix 'u' already imported" in str(item) for item in error.value.exceptions)
