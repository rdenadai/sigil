from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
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


@pytest.mark.parametrize(
    "imports",
    ["import shapes", "import shapes as s", "from shapes import Square", "from shapes import Square as Box"],
)
def test_method_of_imported_class_records_its_owner(tmp_path, imports: str) -> None:
    # docs/examples/03-advanced/12-modules-and-imports.sl: methods of imported classes.
    from src.module_compiler import analyze_module_graph
    from src.module_graph import load_module_graph
    from src.parser import ASTType

    (tmp_path / "shapes.sl").write_text(
        dedent(
            """
            module shapes
            export class Shape:
                pub fn area(self) -> int32:
                    return 1

            export class Square(Shape):
                pub fn side(self) -> int32:
                    return 2
            """
        ).lstrip()
    )
    constructor = {"import shapes": "shapes.Square()", "import shapes as s": "s.Square()"}.get(imports)
    entry = tmp_path / "main.sl"
    entry.write_text(
        f"""{imports}

fn main() -> None:
    let square = {constructor or imports.split()[-1] + "()"}
    print(square.side() + square.area())
"""
    )
    ast = Parser(Lexer("main.sl", entry.read_text().splitlines()).tokenize()).parse()
    analyze_module_graph(load_module_graph(entry, ast))
    pending, owners = [ast["body"][-1]], {}
    while pending:
        node = pending.pop()
        if node.type == ASTType.CALL_EXPRESSION and "receiver_class" in node.metadata:
            owners[node.value] = node.metadata["resolved_method_owner"]
        pending.extend(child for child in node.children if child is not None)
    assert owners == {"side": "Square", "area": "Shape"}


def test_diagnostics_name_imported_types_by_their_source_name(tmp_path) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl: types from a local module.
    from src.module_compiler import analyze_module_graph
    from src.module_graph import load_module_graph

    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "my_shapes.sl").write_text(
        "module lib.my_shapes\n\nexport protocol Named:\n    fn name(self) -> string:\n        ...\n\n"
        "export record Tag:\n    label: string\n"
    )
    entry = tmp_path / "main.sl"
    entry.write_text(
        "from lib.my_shapes import Named, Tag\n\nclass Box:\n    pub size: int32 = 1\n\n"
        "fn main() -> None:\n    let n: Option[Named] = Box()\n    let t: int32 = Tag { label: 'a' }\n"
    )
    ast = Parser(Lexer("main.sl", entry.read_text().splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as error:
        analyze_module_graph(load_module_graph(entry, ast))

    messages = [(item.message, item.note, item.help) for item in error.value.exceptions]
    assert ("Protocol 'Named' requires method 'name'", None, None) in messages
    assert ("Cannot assign Tag to int32", "The declaration requires int32", "Provide a value of type int32") in messages
    assert "sigil_module" not in str(messages)


def test_source_names_keeps_text_that_is_not_a_qualified_name() -> None:
    from src.analyzer.symbols import source_names

    name = qualified_codegen_name("a.b_c", "Item_1")

    assert source_names(f"list[{name}] and {name}") == "list[Item_1] and Item_1"
    assert source_names("sigil_module_x and sigil_module_1_a_") == "sigil_module_x and sigil_module_1_a_"


@pytest.mark.parametrize(
    "text",
    [
        "sigil_module_" + "9" * 30 + "_x",
        "sigil_module_" + "9" * 5000 + "_x",
        "sigil_module___Name",
        "sigil_module_1_ab__Name",
        "sigil_module_1_a___",
        "sigil_module_1_a___1",
    ],
)
def test_source_names_rewrites_only_complete_qualified_names(text: str) -> None:
    from src.analyzer.symbols import source_names

    assert source_names(text) == text


@pytest.mark.parametrize("base", ["shapes.Hidden", "shapes.area", "shapes.nested.Box", "missing.Box"])
def test_unknown_base_class_of_a_module_is_rejected(tmp_path, base: str) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl: a base class may name the module that exports it.
    from src.module_compiler import analyze_module_graph
    from src.module_graph import load_module_graph

    (tmp_path / "shapes.sl").write_text(
        "class Hidden:\n    pub n: int32 = 1\n\nexport fn area() -> int32:\n    return 1\n"
    )
    entry = tmp_path / "main.sl"
    entry.write_text(f"import shapes\n\nclass Sub({base}):\n    pub m: int32 = 2\n")
    ast = Parser(Lexer("main.sl", entry.read_text().splitlines()).tokenize()).parse()

    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        analyze_module_graph(load_module_graph(entry, ast))

    [error] = getattr(raised.value, "exceptions", [raised.value])
    assert (error.code, error.message) == ("E0361", f"Unknown base class '{base}'")
