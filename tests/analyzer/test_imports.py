from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.symbols import FunctionSymbol, ModuleSymbol, VariableSymbol, qualified_codegen_name
from src.analyzer.types import ClassType, FunctionType, INT32, OptionType
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("imports.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_unknown_module_import_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            import missing.pkg
            """
        )

    assert any("Unknown module" in str(item) for item in error.value.exceptions)


def test_from_import_resolves_only_exported_module_members() -> None:
    double = FunctionSymbol("double", FunctionType("double", (INT32,), INT32))
    math = ModuleSymbol("math", ClassType("module.math"), members={"double": double})
    ast = Parser(
        Lexer(
            "imports.sl",
            ["from math import double as twice", "fn main() -> None:", "    let value: int32 = twice(3)"],
        ).tokenize()
    ).parse()

    SemanticAnalyzer(ast, modules={"math": math}).analyze()


def test_exported_declaration_is_recorded_in_module_exports() -> None:
    ast = Parser(
        Lexer("math.sl", ["export fn double(value: int32) -> int32:", "    return value * 2"]).tokenize()
    ).parse()
    analyzer = SemanticAnalyzer(ast, module_name="math")

    analyzer.analyze()

    assert set(analyzer.exported_symbols) == {"double"}


def test_export_name_list_can_reexport_an_imported_member() -> None:
    double = FunctionSymbol("double", FunctionType("double", (INT32,), INT32))
    math = ModuleSymbol("math", ClassType("module.math"), members={"double": double})
    ast = Parser(Lexer("facade.sl", ["from math import double as twice", "export twice"]).tokenize()).parse()
    analyzer = SemanticAnalyzer(ast, modules={"math": math}, module_name="facade")

    analyzer.analyze()

    assert analyzer.exported_symbols["twice"] is double


def test_export_name_list_rejects_builtins() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("export print")

    assert any("Cannot export unknown name 'print'" in str(item) for item in error.value.exceptions)


def test_missing_imported_base_keeps_unknown_export_diagnostic() -> None:
    ast = Parser(
        Lexer(
            "main.sl",
            ["from library import Missing as Parent", "class Child(Parent):", "    value: int32 = 1"],
        ).tokenize()
    ).parse()
    library = ModuleSymbol("library", ClassType("module.library"), members={})

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast, modules={"library": library}).analyze()

    assert any("Unknown symbol 'Missing'" in str(item) for item in error.value.exceptions)


def test_module_codegen_names_do_not_collide_across_dotted_paths() -> None:
    assert qualified_codegen_name("a.b", "run") != qualified_codegen_name("a__b", "run")


@pytest.mark.parametrize("value", ["2", "'bad'"])
@pytest.mark.parametrize("target", ["counter", "pkg.state.counter", "state.counter"])
def test_option_compound_assignment_validates_payload(parse, target: str, value: str) -> None:
    prefix, argument = {
        "counter": ("let counter: Option[int32] = 1\n", ""),
        "pkg.state.counter": ("import pkg.state\n", ""),
        "state.counter": ("protocol State:\n    counter: Option[int32]\n", "state: State"),
    }[target]
    state = ModuleSymbol(
        "pkg.state",
        ClassType("module.pkg.state"),
        members={"counter": VariableSymbol("counter", OptionType(INT32), is_mutable=True, is_initialized=True)},
    )
    ast = parse(f"{prefix}fn update({argument}) -> None:\n    {target} += {value}\n")
    analyzer = SemanticAnalyzer(ast, modules={"pkg.state": state})

    if value == "2":
        analyzer.analyze()
    else:
        with pytest.raises(ExceptionGroup) as error:
            analyzer.analyze()
        assert any("between int32 and string" in str(item) for item in error.value.exceptions)
