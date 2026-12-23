"""Propagate specialization requests and supporting metadata across a module graph."""

from typing import Any

from src.analyzer.symbols import ClassSymbol, ModuleSymbol, RecordSymbol
from src.analyzer.types import FunctionType, SemanticType
from src.module_graph import ModuleGraph
from src.parser import ASTNode, ASTType
from src.specialization.base_fields import calls_super, has_several_bases
from src.specialization.closure import SpecializationClosure, constructor_defaults, requests_specialization
from src.specialization.nodes import _walk_ast_nodes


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
                for body in (*fields, *methods, *constructor_defaults(base)):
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


def _share_default_types(call: ASTNode, caller: dict[str, Any], analyses: dict[str, Any]) -> None:
    """Give a caller the types in the defaults of the arguments it omits: it evaluates them itself."""
    pending = [call]
    seen: set[int] = set()
    while pending:
        metadata = pending.pop().metadata
        for default, omitted in zip(
            metadata.get("bound_arguments", ()), metadata.get("bound_argument_defaults", ()), strict=False
        ):
            if not omitted or id(default) in seen:
                continue
            seen.add(id(default))
            for nested in _walk_ast_nodes({"body": [default]}):
                kinds = (provider["node_types"].get(id(nested)) for provider in analyses.values())
                if (kind := next((kind for kind in kinds if kind is not None), None)) is not None:
                    caller["node_types"].setdefault(id(nested), kind)
                pending.append(nested)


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
            _share_default_types(node, caller_analysis, analyses)
            closure.request_call(caller_name, node, {})
        for semantic_type in dict.fromkeys(caller_analysis["node_types"].values()):
            closure.request_type(caller_name, semantic_type)
        for symbol in caller_analysis["symbols"].values():
            if isinstance(symbol, ClassSymbol):
                members = (*symbol.attributes.values(), *symbol.methods.values())
                for kind in (*symbol.base_types, *(member.type for member in members)):
                    closure.request_type(caller_name, kind)
                if not symbol.type_parameters:
                    closure.request_constructor(caller_name, symbol)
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

    closure.run()
