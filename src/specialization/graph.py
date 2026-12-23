"""Propagate specialization requests and supporting metadata across a module graph."""

from typing import Any

from src.analyzer.symbols import ClassSymbol, ModuleSymbol, RecordSymbol
from src.analyzer.types import FunctionType, SemanticType
from src.module_graph import ModuleGraph
from src.parser import ASTNode, ASTType
from src.specialization.base_fields import calls_super, has_several_bases
from src.specialization.closure import SpecializationClosure, requests_specialization
from src.specialization.discovery import SpecializationDiscovery
from src.specialization.nodes import _walk_ast_nodes, _walk_default_nodes


def _share_inherited_bodies(closure: SpecializationClosure) -> None:
    """Give each module the types in the parts of imported bases that its classes emit again.

    These are the field defaults, the constructors, and with several bases the methods that call `super`.
    """
    shared: dict[int, dict[int, SemanticType]] = {}
    for module_name, analysis in closure.analyses.items():
        for symbol in list(analysis["symbols"].values()):
            if not isinstance(symbol, ClassSymbol):
                continue
            several_bases = has_several_bases(symbol)
            for base in symbol.base_symbols.values():
                provider = closure.owners.get(base.unique_name)
                if provider is None or provider[0] == module_name:
                    continue
                methods = [
                    method.declaration
                    for method in base.methods.values()
                    if method.name == "new" or several_bases and calls_super(method)
                ]
                fields = [node for node in base.declaration.children if node.type == ASTType.CLASS_ATTRIBUTE]
                for body in (*fields, *methods):
                    if id(body) not in shared:
                        provider_types = closure.analyses[provider[0]]["node_types"]
                        shared[id(body)] = {
                            id(item): provider_types[id(item)]
                            for node in _walk_ast_nodes({"body": [body]})
                            for item in (node, *node.metadata.get("bound_arguments", ()))  # may be a copy of the child
                            if id(item) in provider_types
                        }
                    analysis["node_types"].update(shared[id(body)])
                    closure.show_classes(module_name, tuple(dict.fromkeys(shared[id(body)].values())))


def propagate_module_specializations(graph: ModuleGraph, analyses: dict[str, Any]) -> None:
    closure = SpecializationClosure(graph, analyses)
    record_metadata = {}
    for codegen_name, (module_name, record_symbol) in closure.record_owners.items():
        provider_types = analyses[module_name]["node_types"]
        record_metadata[codegen_name] = {
            id(node): provider_types[id(node)]
            for node in _walk_ast_nodes({"body": [record_symbol.declaration]})
            if id(node) in provider_types
        }

    for caller_name, unit in graph.modules.items():
        caller_analysis = analyses[caller_name]
        for node in _walk_ast_nodes(unit.ast):
            if not requests_specialization(node):
                continue
            substitutions = node.metadata.get("default_type_substitutions", {})
            for default, omitted in zip(
                node.metadata.get("bound_arguments", ()),
                node.metadata.get("bound_argument_defaults", ()),
                strict=False,
            ):
                if not omitted:
                    continue
                for nested, _ in _walk_default_nodes(default, substitutions):
                    for provider in analyses.values():
                        kind = provider["node_types"].get(id(nested))
                        if kind is not None:
                            caller_analysis["node_types"].setdefault(id(nested), kind)
                            break
            closure.request_call(caller_name, node, {})
        for semantic_type in dict.fromkeys(caller_analysis["node_types"].values()):
            closure.request_type(caller_name, semantic_type)
        for symbol in caller_analysis["symbols"].values():
            if isinstance(symbol, ClassSymbol):
                for base_type in symbol.base_types:
                    closure.request_type(caller_name, base_type)
            elif isinstance(signature := getattr(symbol, "type", None), FunctionType):
                closure.request_type(caller_name, signature)
        pending = list(caller_analysis["symbols"].values())
        seen: set[int] = set()
        while pending:
            symbol = pending.pop()
            if id(symbol) in seen:
                continue
            seen.add(id(symbol))
            if isinstance(symbol, RecordSymbol):
                codegen_name = symbol.codegen_name or ""
                record_target = closure.record_owners.get(codegen_name)
                if record_target is not None and record_target[0] != caller_name:
                    caller_analysis["node_types"].update(record_metadata[codegen_name])
            elif isinstance(symbol, ModuleSymbol):
                pending.extend(symbol.members.values())

    all_record_metadata = {}
    for metadata in record_metadata.values():
        all_record_metadata.update(metadata)
    for analysis in analyses.values():
        analysis["node_types"].update(all_record_metadata)
    _share_inherited_bodies(closure)

    for module_name, unit in graph.modules.items():
        analysis = analyses[module_name]
        if not any(
            declaration.type == ASTType.FUNCTION_DECLARATION and declaration.value.type_parameters
            for declaration in map(_decorated_declaration, unit.ast.get("body", []))
        ):
            continue
        discovery = SpecializationDiscovery(
            analysis,
            analysis,
            {},
            {
                name: dict(specializations)
                for name, specializations in analysis.get("module_generic_specializations", {}).items()
            },
            {name: set(arguments) for name, arguments in analysis.get("module_class_specializations", {}).items()},
        )
        for name, specializations in discovery.collect_generic_function_specializations().items():
            symbol = analysis["symbols"].get(name)
            codegen_name = getattr(symbol, "codegen_name", None) or name
            for arguments, signature in specializations.items():
                closure.request_function(module_name, codegen_name, arguments, signature)  # type: ignore[arg-type]

    closure.run()
    closure.record_visible_method_slots()


def _decorated_declaration(node: ASTNode) -> ASTNode:
    while node.type == ASTType.DECORATOR:
        node = node.children[0]
    return node
