"""Semantic analysis and LLVM assembly for local module graphs."""

from __future__ import annotations

from collections.abc import Set
from typing import TYPE_CHECKING, Any

from src.analyzer import SemanticAnalyzer
from src.analyzer.classes.unset_fields import unset_field_errors
from src.analyzer.ffi import c_struct_conflicts, c_symbol_conflicts
from src.analyzer.contracts.folding import is_decided
from src.analyzer.contracts.lemmas import erase_lemmas
from src.analyzer.core_methods import core_methods
from src.analyzer.purity.check import purity_errors
from src.analyzer.purity.program import ModulePurity, PurityAnalysis
from src.analyzer.refinements.erasure import erase_refinements
from src.analyzer.schema import SemanticError, SemanticExceptionGroup, TypeMismatchError
from src.analyzer.standard import standard_functions, standard_types
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    HandleSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    RecordSymbol,
)
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    JunctionType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    is_json,
)
from src.module_graph import ModuleGraph, ModuleUnit, attach_filename
from src.parser import ASTType
from src.specialization.base_fields import displaced_fields
from src.specialization.discovery import iter_class_symbols
from src.specialization.graph import propagate_module_specializations, share_inherited_types
from src.unused_std import without_unused_std

if TYPE_CHECKING:
    from src.comptime.runner import Runner


def analyze_module_graph(
    graph: ModuleGraph, comptime: Runner | None = None, *, check: bool = False, optimize: bool = False
) -> dict[str, Any]:
    """Analyze every module of a program.

    `comptime` runs the `comptime` expressions. Without it, or when a `check` cannot run one, they have no value: the
    program is still analyzed, but it cannot be compiled. `optimize` also evaluates the calls that could be `comptime`,
    and lists them in "evaluated_calls" of the root module.
    """
    graph = without_unused_std(graph)
    evaluator = None
    if any(unit.ast.get("uses_comptime") for unit in graph.modules.values()):
        from src.comptime.evaluate import Evaluator, reject_changed, report_doubts

        evaluator = Evaluator(graph, comptime, check=check)
        evaluator.evaluate()
    conditions = None
    if comptime is not None and _has_open_condition(graph) and (not check or comptime.runtime() is not None):
        from src.comptime.conditions import Conditions

        conditions = Conditions(graph, comptime, check=check)
    known_calls = None
    if optimize and comptime is not None:
        from src.comptime.calls import KnownCalls

        known_calls = KnownCalls(graph)
    modules: dict[str, ModuleSymbol] = {}
    analyses: dict[str, Any] = {}
    analyzers: list[tuple[str, SemanticAnalyzer, ModuleUnit]] = []
    for name in graph.initialization_order:
        unit = graph.modules[name]
        namespace = name if len(graph.modules) > 1 or graph.is_part else None
        # Only the graph resolver can assign a bundled module key, independent of source declarations.
        native_functions = standard_functions(name)
        native_symbols: tuple[FunctionSymbol | HandleSymbol, ...] = (*native_functions, *standard_types(name))
        analyzer = SemanticAnalyzer(unit.ast, modules=modules, module_name=namespace, native_symbols=native_symbols)
        try:
            analysis = analyzer.analyze()
        except* (SemanticError, TypeMismatchError) as errors:
            attach_filename(errors, unit.filename)
            raise
        _validate_open_options(analyzer, unit)
        if native_functions:
            analysis["native_functions"] = native_functions
        analyzers.append((name, analyzer, unit))
        analyses[name] = analysis
        modules[name] = ModuleSymbol(
            name,
            ClassType(f"module.{name}"),
            members=analyzer.exported_symbols,
            codegen_symbols={
                symbol.codegen_name: symbol
                for symbol in analysis["symbols"].values()
                if isinstance(getattr(symbol, "codegen_name", None), str)
            },
            numeric_literals=analyzer.exported_numeric_literals,
        )
    if evaluator is not None:
        report_doubts(evaluator)
    if conditions is not None:
        conditions.check(analyzers)
    _validate_module_callable_defaults(analyzers)
    purity = PurityAnalysis([analyzer for _, analyzer, _ in analyzers])
    _validate_purity(purity, analyzers)
    if evaluator is not None:
        reject_changed(evaluator, purity, analyses)
    for name, analyzer, _ in analyzers:
        analyses[name]["purity"] = ModulePurity(purity, analyzer)
    _validate_c_symbols(analyzers)
    _validate_unset_fields(analyzers)
    erase_refinements(analyses)
    record_symbols = {
        symbol.codegen_name: symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, RecordSymbol) and symbol.codegen_name is not None
    }
    # Every module declares the layout of every record, so it needs the classes in their fields.
    record_class_names = {
        name
        for symbol in record_symbols.values()
        for field in symbol.fields.values()
        for name in _class_type_names(field.type)
    }
    protocol_symbols = {
        symbol.type.name: symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, ProtocolSymbol)
    }
    shown_protocols = {name for analysis in analyses.values() for name in analysis["shown_protocols"]}
    if any(analysis["shows_type_parameters"] for analysis in analyses.values()):
        shown_protocols = set(protocol_symbols)
    class_symbols = {
        symbol.codegen_name or symbol.name: symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, ClassSymbol)
    }
    displaced = displaced_fields(class_symbols.values())
    methods = core_methods(class_symbols.values())
    local_classes = {}
    for module_name, analysis in analyses.items():
        local_class_names = local_classes[module_name] = {
            getattr(analysis["symbols"].get(node.value), "codegen_name", None) or str(node.value)
            for node in analysis["body"]
            if node.type == ASTType.CLASS_DECLARATION
        }
        referenced_class_names = record_class_names | {
            class_name
            for semantic_type in analysis["node_types"].values()
            for class_name in _class_type_names(semantic_type)
        }
        # Each module makes the witnesses of the classes that it can see, also of those that it does not use.
        referenced_class_names |= {
            symbol.codegen_name or symbol.name
            for _, symbol in iter_class_symbols(analysis)
            if symbol.protocol_implementations
        }
        referenced_class_names = _with_related_classes(referenced_class_names, class_symbols)
        analysis["displaced_fields"] = displaced
        analysis["core_methods"] = methods
        analysis["module_record_symbols"] = record_symbols
        analysis["module_protocol_symbols"] = protocol_symbols
        analysis["shown_protocols"] = shown_protocols
        analysis["module_class_symbols"] = {
            name: symbol
            for name, symbol in class_symbols.items()
            if name in referenced_class_names and name not in local_class_names
        }
    if evaluator is not None or any(unit.ast.get("comptime_values") for unit in graph.modules.values()):
        from src.comptime.values import use_literals

        use_literals(analyses)
    if known_calls is not None and comptime is not None:
        analyses[graph.root_name]["evaluated_calls"] = known_calls.evaluate(analyses, comptime)
    shown = {name: set(analysis["module_class_symbols"]) for name, analysis in analyses.items()}
    propagate_module_specializations(graph, analyses)
    for name, analysis in analyses.items():
        visible = analysis["module_class_symbols"]
        if added := visible.keys() - shown[name]:
            # A type argument brings the subclasses that its objects can have, whose methods the operations call.
            # The order of the symbols decides that of the generated code, and a set would change it between runs.
            related = _with_related_classes(added, class_symbols) - local_classes[name]
            for class_name, symbol in class_symbols.items():
                if class_name in related:
                    visible.setdefault(class_name, symbol)
    class_specializations = {
        symbol.codegen_name: analysis.get("module_class_specializations", {}).get(symbol.name, set())
        for analysis in analyses.values()
        for node in analysis["body"]
        if node.type == ASTType.CLASS_DECLARATION
        if isinstance((symbol := analysis["symbols"].get(node.value)), ClassSymbol)
        if symbol.codegen_name is not None and symbol.type_parameters
    }
    for analysis in analyses.values():
        known = analysis.setdefault("module_class_specializations", {})
        for codegen_name, specializations in class_specializations.items():
            known.setdefault(codegen_name, set()).update(specializations)
    return analyses


def _with_related_classes(names: Set[str], class_symbols: dict[str, ClassSymbol]) -> set[str]:
    """Add the subclasses of some classes, and the classes of the fields that a copy or a comparison reads."""
    found = set(names)
    while True:
        descendants = {
            name
            for name, symbol in class_symbols.items()
            if any((base.codegen_name or base.name) in found for base in symbol.base_symbols.values())
        }
        # Copying or comparing an object reads its fields, so their classes are needed even when they are private.
        field_classes = {
            name
            for referenced in found & class_symbols.keys()
            for field in class_symbols[referenced].attributes.values()
            for name in _class_type_names(field.type)
        }
        if descendants | field_classes <= found:
            return found
        found |= descendants | field_classes


def _class_type_names(semantic_type: SemanticType) -> set[str]:
    if isinstance(semantic_type, ClassType):
        return {semantic_type.name}
    if isinstance(semantic_type, GenericType):
        return _class_type_names(semantic_type.base) | set().union(
            *(_class_type_names(argument) for argument in semantic_type.arguments)
        )
    if isinstance(semantic_type, EnumType):
        members = semantic_type.arguments
    elif isinstance(semantic_type, JunctionType):
        members = semantic_type.members
    elif isinstance(semantic_type, OptionType):
        members = () if is_json(semantic_type) else (semantic_type.inner,)
    elif isinstance(semantic_type, ResultType):
        members = (semantic_type.success, semantic_type.error)
    elif isinstance(semantic_type, (ArrayType, CollectionType)):
        members = (semantic_type.element,)
    elif isinstance(semantic_type, TupleType):
        members = semantic_type.elements
    elif isinstance(semantic_type, UnionType):
        members = semantic_type.members
    elif isinstance(semantic_type, MapType):
        members = (semantic_type.key, semantic_type.value)
    elif isinstance(semantic_type, FunctionType):
        members = (*semantic_type.parameters, semantic_type.returns)
    else:
        members = ()
    return set().union(*(_class_type_names(member) for member in members))


def _has_open_condition(graph: ModuleGraph) -> bool:
    """Whether the program declares a refinement type whose condition the analyzer cannot decide for each literal."""
    nodes = [node for unit in graph.modules.values() for node in unit.ast.get("body", [])]
    declarations = (node.children[0] if node.type == ASTType.EXPORT_DECLARATION else node for node in nodes)
    return any(
        node.type == ASTType.REFINEMENT_DECLARATION and not is_decided(node.metadata["where"].children[0])
        for node in declarations
    )


def _validate_module_callable_defaults(analyzers: list[tuple[str, SemanticAnalyzer, ModuleUnit]]) -> None:
    """Reject omitted defaults invalidated by a write in another module.

    A module can write to a callable binding it imports, so the check runs
    again once every module of the graph is analyzed.
    """
    for name, analyzer, unit in analyzers:
        analyzer.validate_callable_defaults()
        if not analyzer.diagnostics:
            continue
        errors = SemanticExceptionGroup("Semantic analysis errors occurred", list(analyzer.diagnostics))
        attach_filename(errors, unit.filename)
        raise errors


def _validate_purity(purity: PurityAnalysis, analyzers: list[tuple[str, SemanticAnalyzer, ModuleUnit]]) -> None:
    """Check what `pure` and `& {}` promise; the answer can depend on code of any module."""
    for filename, found in purity_errors(purity, [unit.filename for _, _, unit in analyzers]):
        errors = SemanticExceptionGroup("Semantic analysis errors occurred", found)
        attach_filename(errors, filename)
        raise errors


def _validate_open_options(analyzer: SemanticAnalyzer, unit: ModuleUnit) -> None:
    """Reject a binding that only ever holds an untyped None, or another value without a type to compile."""
    found: list[SemanticError] = [
        TypeMismatchError(
            f"Cannot infer the type of '{node.value.name}' from None",
            line=node.token.line,
            column=node.token.column,
            code="E0300",
            help=f"Declare it, as in `{node.value.name}: Option[int32] = None`, or assign it a value later",
        )
        for node in analyzer.open_option_declarations.values()
    ]
    if not found and (unknown := analyzer.unknown_type_error()) is not None:
        found.append(unknown)
    if found:
        errors = SemanticExceptionGroup("Semantic analysis errors occurred", found)
        attach_filename(errors, unit.filename)
        raise errors


def _validate_unset_fields(analyzers: list[tuple[str, SemanticAnalyzer, ModuleUnit]]) -> None:
    """Reject a constructor that lets a method read a field without a value; the method can be of any module."""
    classes = {name: [symbol for symbol, _ in analyzer.declared_classes()] for name, analyzer, _ in analyzers}
    for name, found in unset_field_errors(classes):
        errors = SemanticExceptionGroup("Semantic analysis errors occurred", found)
        attach_filename(errors, next(unit.filename for known, _, unit in analyzers if known == name))
        raise errors


def _validate_c_symbols(analyzers: list[tuple[str, SemanticAnalyzer, ModuleUnit]]) -> None:
    """Reject one C symbol declared differently by two modules; a module sees only its own declarations."""
    owners: dict[int, ModuleUnit] = {}
    symbols: list[FunctionSymbol] = []
    for _, analyzer, unit in analyzers:
        for symbol in analyzer.current_scope.symbols.values():
            if isinstance(symbol, FunctionSymbol) and symbol.c_function is not None and id(symbol) not in owners:
                owners[id(symbol)] = unit
                symbols.append(symbol)
    exports = [symbol for symbol in symbols if symbol.c_function is not None and symbol.c_function.export]
    conflicts = [(*conflict, "E0335") for conflict in c_symbol_conflicts(symbols)]
    conflicts += [(*conflict, "E0352") for conflict in c_struct_conflicts(exports)]
    for symbol, message, code in conflicts:
        token = symbol.declaration.token
        errors = SemanticExceptionGroup(
            "Semantic analysis errors occurred",
            [SemanticError(message, line=token.line, column=token.column, code=code)],
        )
        attach_filename(errors, owners[id(symbol)].filename)
        raise errors


def c_exports(graph: ModuleGraph, analyses: dict[str, Any]) -> list[FunctionSymbol]:
    """The `extern 'C'` exports of a program, module by module in initialization order."""
    return [
        symbol
        for name in graph.initialization_order
        for symbol in analyses[name]["symbols"].values()
        if isinstance(symbol, FunctionSymbol) and symbol.c_function is not None and symbol.c_function.export
    ]


def compile_module_graph(
    graph: ModuleGraph,
    analyses: dict[str, Any],
    *,
    test_mode: bool = False,
    library: bool = False,
    drops_unused: bool = False,
    generator: type | None = None,
) -> str:
    """Return the linked LLVM IR; in test mode the root module's main runs one of its tests.

    A library keeps only its C exports external, so two Sigil libraries link into one C program. `drops_unused`
    leaves out the code that neither main nor a C export reaches: a program uses a small part of most std modules, and
    LLVM needs most of its time for the rest. `generator` replaces the code generator of each module.
    """
    from llvmlite import binding  # type: ignore[import-untyped]

    from src.codegen import CodeGenerator
    from src.codegen.ffi import FFI_INIT
    from src.codegen.workers import isolate_workers

    erase_lemmas(analyses)
    llvm_modules = []
    exports = bool(c_exports(graph, analyses))
    c_imports = {
        symbol.codegen_name: symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, FunctionSymbol)
        and symbol.codegen_name is not None
        and symbol.c_function is not None
        and not symbol.c_function.export
    }
    # Code that runs while another program is compiled has one thread.
    worker_program = "std.concurrent.worker" in graph.modules and generator is None
    variables: list[str] = []
    # A function of any module can replace a field, so each module must know every name.
    # Releasing the last reference to a started generator runs its `finally`.
    releases_run_code = any(analysis.get("uses_generators") for analysis in analyses.values())
    replaced_names = set().union(*(analysis.get("replaced_names", ()) for analysis in analyses.values()))
    # In the global context, LLVM numbers the type names that an evaluation at compile time used before.
    context = binding.create_context()
    for name in graph.initialization_order:
        analyses[name]["replaced_names"] = replaced_names
        analyses[name]["releases_run_code"] = releases_run_code
        share_inherited_types(analyses[name], analyses)
        module_generator = (generator or CodeGenerator)(
            analyses[name],
            module_name=name,
            module_initializers=graph.initialization_order if name == graph.root_name else (),
            test_mode=test_mode and name == graph.root_name,
            tracks_objects=test_mode,
            ffi_init=exports and name == graph.root_name,
            c_imports=c_imports,
            worker_program=worker_program,
        )
        llvm_modules.append(binding.parse_assembly(module_generator.generate(), context))
        variables += module_generator.variable_names
    linked_module = llvm_modules[0]
    for dependency_module in llvm_modules[1:]:
        binding.link_modules(linked_module, dependency_module)
    native_functions = [
        symbol
        for analysis in analyses.values()
        for symbol in analysis.get("native_functions", ())
        if not symbol.type_parameters
    ]
    if native_functions and not drops_unused:
        # Drop the callable forms of unused natives, so the program only refers to the C code it needs.
        for symbol in native_functions:
            linked_module.get_function(symbol.codegen_name).linkage = binding.Linkage.internal
        drop_unused(linked_module)
    if library or drops_unused:
        public = {symbol.c_function.symbol for symbol in c_exports(graph, analyses) if symbol.c_function is not None}
        keep_only(linked_module, public if library else public | {"main"})
    if drops_unused:
        drop_unused(linked_module)
    if worker_program:
        # Each thread of a C program that calls the library has its own variables, and initializes them.
        variables.append(f"{FFI_INIT}.done")
        return isolate_workers(str(linked_module), frozenset(variables), library=library)
    return str(linked_module)


def keep_only(module: Any, names: Set[str]) -> None:
    """Make every definition of an LLVM module internal, except these."""
    from llvmlite import binding

    for value in [*module.functions, *module.global_variables]:
        if not value.is_declaration and value.name not in names and not value.name.startswith("llvm."):
            value.linkage = binding.Linkage.internal


def drop_unused(module: Any) -> None:
    """Remove the internal functions and variables of an LLVM module that nothing reaches."""
    from llvmlite import binding

    binding.initialize_native_target()
    passes = binding.create_new_module_pass_manager()
    passes.add_global_dead_code_eliminate_pass()
    machine = binding.Target.from_default_triple().create_target_machine()
    passes.run(module, binding.create_pass_builder(machine, binding.create_pipeline_tuning_options()))


__all__ = ["analyze_module_graph", "c_exports", "compile_module_graph", "drop_unused", "keep_only"]
