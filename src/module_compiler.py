"""Semantic analysis and LLVM assembly for local module graphs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from llvmlite import binding  # type: ignore[import-untyped]

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol, RecordSymbol
from src.analyzer.types import ClassType, FunctionType, GenericType, RecordType, TypeParameterType
from src.codegen import CodeGenerator
from src.module_graph import ModuleGraph, attach_filename
from src.parser import ASTNode, ASTType


def analyze_module_graph(graph: ModuleGraph, source_dir: Path) -> dict[str, Any]:
    modules: dict[str, ModuleSymbol] = {}
    analyses: dict[str, Any] = {}
    for name in graph.initialization_order:
        unit = graph.modules[name]
        namespace = name if len(graph.modules) > 1 else None
        analyzer = SemanticAnalyzer(unit.ast, modules=modules, module_name=namespace)
        try:
            analysis = analyzer.analyze()
        except* (SemanticError, TypeMismatchError) as errors:
            filename = unit.path.relative_to(source_dir).as_posix()
            attach_filename(errors, filename)
            raise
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
    record_symbols = {
        symbol.codegen_name: symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, RecordSymbol) and symbol.codegen_name is not None
    }
    for analysis in analyses.values():
        analysis["module_record_symbols"] = record_symbols
    _propagate_module_specializations(graph, analyses)
    return analyses


def compile_module_graph(graph: ModuleGraph, analyses: dict[str, Any]) -> str:
    llvm_modules = []
    for name in graph.initialization_order:
        generator = CodeGenerator(
            analyses[name],
            module_name=name,
            module_initializers=graph.initialization_order if name == graph.root_name else (),
        )
        llvm_modules.append(binding.parse_assembly(generator.generate()))
    linked_module = llvm_modules[0]
    for dependency_module in llvm_modules[1:]:
        binding.link_modules(linked_module, dependency_module)
    return str(linked_module)


def _walk_ast_nodes(ast: dict[str, Any]):
    pending = list(ast.get("body", []))
    while pending:
        node = pending.pop()
        if not isinstance(node, ASTNode):
            continue
        yield node
        if isinstance(node.value, ASTNode):
            pending.append(node.value)
        pending.extend(child for child in node.children if isinstance(child, ASTNode))
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            expanded = node.metadata.get("expanded_expression")
            if isinstance(expanded, ASTNode):
                pending.append(expanded)


def _contains_type_parameter(semantic_type: object) -> bool:
    if isinstance(semantic_type, TypeParameterType):
        return True
    for attribute in (
        "instance",
        "parameters",
        "returns",
        "inner",
        "success",
        "error",
        "element",
        "key",
        "value",
        "arguments",
        "elements",
        "members",
    ):
        nested = getattr(semantic_type, attribute, None)
        values = nested if isinstance(nested, tuple) else (nested,)
        if any(_contains_type_parameter(value) for value in values if value is not None):
            return True
    return False


def _propagate_module_specializations(graph: ModuleGraph, analyses: dict[str, Any]) -> None:
    owners: dict[str, tuple[str, str, FunctionSymbol | ClassSymbol]] = {}
    record_owners: dict[str, tuple[str, RecordSymbol]] = {}
    for module_name, unit in graph.modules.items():
        analysis = analyses[module_name]
        for node in unit.ast.get("body", []):
            declaration = node
            while declaration.type == ASTType.DECORATOR:
                declaration = declaration.children[0]
            if declaration.type == ASTType.FUNCTION_DECLARATION:
                symbol = analysis["symbols"].get(declaration.value.name)
                if getattr(symbol, "codegen_name", None):
                    owners[symbol.codegen_name] = (module_name, declaration.value.name, symbol)
            elif declaration.type == ASTType.CLASS_DECLARATION:
                symbol = analysis["symbols"].get(declaration.value)
                if getattr(symbol, "codegen_name", None):
                    owners[symbol.codegen_name] = (module_name, str(declaration.value), symbol)
            elif declaration.type == ASTType.RECORD_DECLARATION:
                symbol = analysis["symbols"].get(declaration.value)
                if isinstance(symbol, RecordSymbol) and symbol.codegen_name is not None:
                    record_owners[symbol.codegen_name] = (module_name, symbol)
    method_slot_specializations: dict[str, dict[str, dict[tuple[Any, ...], str]]] = {}

    def record_class_specialization(
        caller_name: str,
        target,
        arguments: tuple[Any, ...],
        seen: set[tuple[str, tuple[Any, ...]]] | None = None,
    ) -> None:
        owner_name, source_name, symbol = target
        if owner_name == caller_name or not isinstance(symbol, ClassSymbol):
            return
        seen = set() if seen is None else seen
        key = (symbol.codegen_name or symbol.name, arguments)
        if key in seen:
            return
        seen.add(key)
        provider_specializations = analyses[owner_name].setdefault("module_class_specializations", {})
        provider_specializations.setdefault(source_name, set()).add(arguments)
        caller_analysis = analyses[caller_name]
        caller_aliases: list[str] = []
        pending_symbols = list(caller_analysis["symbols"].items())
        seen_symbols: set[int] = set()
        while pending_symbols:
            local_name, local_symbol = pending_symbols.pop()
            if id(local_symbol) in seen_symbols:
                continue
            seen_symbols.add(id(local_symbol))
            if getattr(local_symbol, "codegen_name", None) == symbol.codegen_name:
                caller_aliases.append(local_name)
            if isinstance(local_symbol, ModuleSymbol):
                pending_symbols.extend(local_symbol.members.items())
            elif isinstance(local_symbol, ClassSymbol):
                pending_symbols.extend(local_symbol.base_symbols.items())
        if not caller_aliases:
            caller_aliases.append(source_name)
        caller_specializations = caller_analysis.setdefault("module_class_specializations", {})
        for alias in caller_aliases:
            caller_specializations.setdefault(alias, set()).add(arguments)
        bindings = dict(zip(symbol.type_parameters, arguments, strict=True))
        for base_name, base_type in zip(symbol.bases, symbol.base_types, strict=True):
            specialized_base = CodeGenerator._substitute_type(base_type, bindings)
            base_symbol = symbol.base_symbols.get(base_name)
            if base_symbol is None:
                continue
            base_target = owners.get(base_symbol.codegen_name or base_symbol.name)
            if base_target is None or not isinstance(specialized_base, GenericType):
                continue
            record_class_specialization(caller_name, base_target, tuple(specialized_base.arguments), seen)

    def propagate_decorator_specializations(
        caller_name: str, decorator_node: ASTNode, substitutions: dict[str, Any]
    ) -> None:
        while decorator_node.type == ASTType.DECORATOR:
            expression = decorator_node.value
            arguments = tuple(expression.metadata.get("resolved_type_arguments", ()))
            signature = expression.metadata.get("specialized_signature")
            target = owners.get(expression.metadata.get("codegen_name"))
            if arguments and signature is not None and target is not None:
                owner_name, source_name, symbol = target
                if owner_name != caller_name and isinstance(symbol, FunctionSymbol) and symbol.type_parameters:
                    concrete_arguments = tuple(
                        CodeGenerator._substitute_type(argument, substitutions) for argument in arguments
                    )
                    if not any(_contains_type_parameter(argument) for argument in concrete_arguments):
                        concrete_signature = CodeGenerator._substitute_type(signature, substitutions)
                        specializations = analyses[owner_name].setdefault("module_generic_specializations", {})
                        specializations.setdefault(source_name, {})[concrete_arguments] = concrete_signature
            decorator_node = decorator_node.children[0]

    for caller_name, unit in graph.modules.items():
        caller_analysis = analyses[caller_name]
        for node in _walk_ast_nodes(unit.ast):
            if node.type == ASTType.CALL_EXPRESSION:
                arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
                signature = node.metadata.get("specialized_signature")
                receiver_owner = owners.get(node.metadata.get("receiver_class"))
                method_owner_name = node.metadata.get("resolved_method_owner")
                if arguments and signature is not None and receiver_owner is not None:
                    _, _, receiver_symbol = receiver_owner
                    if isinstance(receiver_symbol, ClassSymbol):
                        method_owner_symbol = (
                            receiver_symbol
                            if method_owner_name == receiver_symbol.name
                            else receiver_symbol.base_symbols.get(method_owner_name)
                        )
                        if method_owner_symbol is not None:
                            method = method_owner_symbol.methods.get(str(node.value))
                            method_target = owners.get(method_owner_symbol.codegen_name or method_owner_symbol.name)
                            if method is not None and method.type_parameters and method_target is not None:
                                method_module, method_class_name, _ = method_target
                                specializations = analyses[method_module].setdefault(
                                    "module_class_method_specializations", {}
                                )
                                class_specializations = specializations.setdefault(method_class_name, {})
                                class_specializations.setdefault(method.name, set()).add(arguments)
                                slot_roots = analyses[method_module].setdefault("module_class_method_slot_roots", {})
                                slot_roots.setdefault(method_class_name, {}).setdefault(method.name, {})[arguments] = (
                                    node.metadata.get("virtual_slot_root") or method_owner_symbol.name
                                )
                                slot_root = node.metadata.get("virtual_slot_root") or method_owner_symbol.name
                                for codegen_name, (
                                    candidate_module,
                                    candidate_name,
                                    candidate_symbol,
                                ) in owners.items():
                                    if not isinstance(candidate_symbol, ClassSymbol) or (
                                        candidate_symbol.codegen_name != method_owner_symbol.codegen_name
                                        and method_owner_symbol.name not in candidate_symbol.mro
                                        and not any(
                                            base.codegen_name == method_owner_symbol.codegen_name
                                            for base in candidate_symbol.base_symbols.values()
                                        )
                                    ):
                                        continue
                                    method_slot_specializations.setdefault(codegen_name, {}).setdefault(
                                        method.name, {}
                                    )[arguments] = slot_root
                                    candidate_specializations = analyses[candidate_module].setdefault(
                                        "module_class_method_specializations", {}
                                    )
                                    candidate_methods = candidate_specializations.setdefault(candidate_name, {})
                                    candidate_methods.setdefault(method.name, set()).add(arguments)
                                    candidate_roots = analyses[candidate_module].setdefault(
                                        "module_class_method_slot_roots", {}
                                    )
                                    candidate_roots.setdefault(candidate_name, {}).setdefault(method.name, {})[
                                        arguments
                                    ] = node.metadata.get("virtual_slot_root") or method_owner_symbol.name
                                    if candidate_module != caller_name:
                                        caller_methods = analyses[caller_name].setdefault(
                                            "module_class_method_specializations", {}
                                        )
                                        caller_methods.setdefault(candidate_name, {}).setdefault(
                                            method.name, set()
                                        ).add(arguments)
                                        caller_roots = analyses[caller_name].setdefault(
                                            "module_class_method_slot_roots", {}
                                        )
                                        caller_roots.setdefault(candidate_name, {}).setdefault(method.name, {})[
                                            arguments
                                        ] = slot_root
            codegen_name = node.metadata.get("codegen_name")
            if codegen_name is None or codegen_name not in owners:
                continue
            owner_name, source_name, symbol = owners[codegen_name]
            if owner_name == caller_name:
                continue
            if node.type in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}:
                arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
                signature = node.metadata.get("specialized_signature")
                if (
                    isinstance(symbol, FunctionSymbol)
                    and symbol.type_parameters
                    and arguments
                    and not any(_contains_type_parameter(argument) for argument in arguments)
                    and signature is not None
                ):
                    specializations = analyses[owner_name].setdefault("module_generic_specializations", {})
                    specializations.setdefault(source_name, {})[arguments] = signature
                elif (
                    isinstance(symbol, ClassSymbol)
                    and symbol.type_parameters
                    and arguments
                    and not any(_contains_type_parameter(argument) for argument in arguments)
                ):
                    specializations = analyses[owner_name].setdefault("module_class_specializations", {})
                    specializations.setdefault(source_name, set()).add(arguments)
        for semantic_type in caller_analysis["node_types"].values():
            if not isinstance(semantic_type, GenericType) or not isinstance(semantic_type.base, ClassType):
                continue
            target = owners.get(semantic_type.base.name)
            if target is None:
                continue
            record_class_specialization(caller_name, target, tuple(semantic_type.arguments))
        for symbol in caller_analysis["symbols"].values():
            if isinstance(symbol, ClassSymbol):
                class_arguments = caller_analysis.get("module_class_specializations", {}).get(symbol.name, set())
                if not symbol.type_parameters:
                    class_arguments = {()}
                for base_type in symbol.base_types:
                    if not isinstance(base_type, GenericType) or not isinstance(base_type.base, ClassType):
                        continue
                    target = owners.get(base_type.base.name)
                    if target is None:
                        continue
                    for class_type_arguments in class_arguments:
                        bindings = dict(zip(symbol.type_parameters, class_type_arguments, strict=True))
                        specialized_base = CodeGenerator._substitute_type(base_type, bindings)
                        if isinstance(specialized_base, GenericType) and not any(
                            isinstance(argument, TypeParameterType) for argument in specialized_base.arguments
                        ):
                            record_class_specialization(caller_name, target, tuple(specialized_base.arguments))
            signature = getattr(symbol, "type", None)
            if not isinstance(signature, FunctionType):
                continue
            for semantic_type in (*signature.parameters, signature.returns):
                if not isinstance(semantic_type, GenericType) or not isinstance(semantic_type.base, ClassType):
                    continue
                target = owners.get(semantic_type.base.name)
                if target is not None:
                    record_class_specialization(caller_name, target, tuple(semantic_type.arguments))
        pending = list(caller_analysis["symbols"].values())
        seen: set[int] = set()
        while pending:
            symbol = pending.pop()
            if id(symbol) in seen:
                continue
            seen.add(id(symbol))
            if isinstance(symbol, RecordSymbol):
                record_target = record_owners.get(symbol.codegen_name or "")
                if record_target is not None and record_target[0] != caller_name:
                    provider_analysis = analyses[record_target[0]]
                    for node in _walk_ast_nodes({"body": [symbol.declaration]}):
                        semantic_type = provider_analysis["node_types"].get(id(node))
                        if semantic_type is not None:
                            caller_analysis["node_types"][id(node)] = semantic_type
            elif isinstance(symbol, ModuleSymbol):
                pending.extend(symbol.members.values())

    for module_name, unit in graph.modules.items():
        analysis = analyses[module_name]
        class_specializations = analysis.get("module_class_specializations", {})
        for node in unit.ast.get("body", []):
            decorator_node = node
            while decorator_node.type == ASTType.DECORATOR:
                decorator_node = decorator_node.children[0]
            if decorator_node.type != ASTType.CLASS_DECLARATION:
                continue
            symbol = analysis["symbols"].get(str(decorator_node.value))
            if not isinstance(symbol, ClassSymbol) or not symbol.type_parameters:
                continue
            for arguments in class_specializations.get(symbol.name, set()):
                substitutions = dict(zip(symbol.type_parameters, arguments, strict=True))
                propagate_decorator_specializations(module_name, node, substitutions)

    for analysis in analyses.values():
        pending = list(analysis["symbols"].values())
        seen_slots: set[int] = set()
        while pending:
            symbol = pending.pop()
            if id(symbol) in seen_slots:
                continue
            seen_slots.add(id(symbol))
            if isinstance(symbol, ClassSymbol):
                methods = method_slot_specializations.get(symbol.codegen_name or "", {})
                for method_name, specializations in methods.items():
                    analysis.setdefault("module_class_method_specializations", {}).setdefault(
                        symbol.name, {}
                    ).setdefault(method_name, set()).update(specializations)
                    analysis.setdefault("module_class_method_slot_roots", {}).setdefault(symbol.name, {}).setdefault(
                        method_name, {}
                    ).update(specializations)
                pending.extend(symbol.base_symbols.values())
            elif isinstance(symbol, ModuleSymbol):
                pending.extend(symbol.members.values())

    record_type_metadata = [
        (analysis["node_types"], symbol.declaration)
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, RecordSymbol) and symbol.declaration is not None
    ]
    for analysis in analyses.values():
        for provider_types, declaration in record_type_metadata:
            for node in _walk_ast_nodes({"body": [declaration]}):
                semantic_type = provider_types.get(id(node))
                if semantic_type is not None:
                    analysis["node_types"][id(node)] = semantic_type

    processed: set[tuple[str, str, tuple[Any, ...]]] = set()
    processed_methods: set[tuple[str, str, str, tuple[Any, ...], tuple[Any, ...]]] = set()
    while True:
        pending_specializations = [
            (module_name, function_name, arguments, signature)
            for module_name, analysis in analyses.items()
            for function_name, specializations in analysis.get("module_generic_specializations", {}).items()
            for arguments, signature in specializations.items()
        ]
        propagated = False
        for module_name, function_name, arguments, _ in pending_specializations:
            key = (module_name, function_name, arguments)
            if key in processed:
                continue
            processed.add(key)
            wrapped_declaration: ASTNode | None = None
            target_declaration: ASTNode | None = None
            for node in graph.modules[module_name].ast.get("body", []):
                target_declaration = node
                while target_declaration.type == ASTType.DECORATOR:
                    target_declaration = target_declaration.children[0]
                if (
                    target_declaration.type == ASTType.FUNCTION_DECLARATION
                    and target_declaration.value.name == function_name
                ):
                    wrapped_declaration = node
                    break
            symbol = analyses[module_name]["symbols"].get(function_name)
            if wrapped_declaration is None or target_declaration is None or not isinstance(symbol, FunctionSymbol):
                continue
            substitutions = dict(zip(symbol.type_parameters, arguments, strict=True))
            declaration_nodes = list(_walk_ast_nodes({"body": [wrapped_declaration]}))
            for call in declaration_nodes:
                semantic_type = analyses[module_name]["node_types"].get(id(call))
                if not isinstance(semantic_type, GenericType) or not isinstance(semantic_type.base, RecordType):
                    continue
                concrete_record_type = CodeGenerator._substitute_type(semantic_type, substitutions)
                if not isinstance(concrete_record_type, GenericType) or any(
                    isinstance(argument, TypeParameterType) for argument in concrete_record_type.arguments
                ):
                    continue
                record_target = record_owners.get(concrete_record_type.base.name)
                if record_target is not None:
                    record_module, record_symbol = record_target
                    record_specializations = analyses[record_module].setdefault("module_record_specializations", {})
                    record_specializations.setdefault(record_symbol.name, set()).add(
                        tuple(concrete_record_type.arguments)
                    )
            for call in declaration_nodes:
                if call.type not in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}:
                    continue
                nested_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                nested_signature = call.metadata.get("specialized_signature")
                target = owners.get(call.metadata.get("codegen_name"))
                if not nested_arguments or nested_signature is None or target is None:
                    continue
                owner_name, source_name, callee = target
                if owner_name == module_name or not isinstance(callee, FunctionSymbol) or not callee.type_parameters:
                    continue
                concrete_arguments = tuple(
                    CodeGenerator._substitute_type(argument, substitutions) for argument in nested_arguments
                )
                if any(isinstance(argument, TypeParameterType) for argument in concrete_arguments):
                    continue
                concrete_signature = CodeGenerator._substitute_type(nested_signature, substitutions)
                specializations = analyses[owner_name].setdefault("module_generic_specializations", {})
                function_specializations = specializations.setdefault(source_name, {})
                if concrete_arguments not in function_specializations:
                    function_specializations[concrete_arguments] = concrete_signature
                    propagated = True
        for module_name, analysis in analyses.items():
            class_methods = analysis.get("module_class_method_specializations", {})
            class_specializations = analysis.get("module_class_specializations", {})
            for class_name, methods in class_methods.items():
                class_symbol = analysis["symbols"].get(class_name)
                if not isinstance(class_symbol, ClassSymbol) or class_symbol.declaration is None:
                    continue
                method_nodes = {
                    member.value.fn.name: member
                    for member in class_symbol.declaration.children
                    if member.type == ASTType.CLASS_METHOD
                }
                class_arguments = class_specializations.get(class_name, {()})
                if not class_symbol.type_parameters:
                    class_arguments = {()}
                for method_name, method_arguments_set in methods.items():
                    method_symbol = class_symbol.methods.get(method_name)
                    method_node = method_nodes.get(method_name)
                    if method_symbol is None or method_node is None:
                        continue
                    for class_arguments_for_method in class_arguments:
                        class_bindings = dict(zip(class_symbol.type_parameters, class_arguments_for_method))
                        for method_arguments in method_arguments_set:
                            processed_key = (
                                module_name,
                                class_name,
                                method_name,
                                tuple(class_arguments_for_method),
                                tuple(method_arguments),
                            )
                            if processed_key in processed_methods:
                                continue
                            processed_methods.add(processed_key)
                            substitutions = {
                                **class_bindings,
                                **dict(zip(method_symbol.type_parameters, method_arguments)),
                            }
                            for call in _walk_ast_nodes({"body": method_node.children}):
                                if call.type != ASTType.CALL_EXPRESSION:
                                    continue
                                nested_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                                nested_signature = call.metadata.get("specialized_signature")
                                target = owners.get(call.metadata.get("codegen_name"))
                                if not nested_arguments or nested_signature is None or target is None:
                                    continue
                                callee_module, callee_name, callee = target
                                if (
                                    callee_module == module_name
                                    or not isinstance(callee, FunctionSymbol)
                                    or not callee.type_parameters
                                ):
                                    continue
                                concrete_arguments = tuple(
                                    CodeGenerator._substitute_type(argument, substitutions)
                                    for argument in nested_arguments
                                )
                                if any(isinstance(argument, TypeParameterType) for argument in concrete_arguments):
                                    continue
                                concrete_signature = CodeGenerator._substitute_type(nested_signature, substitutions)
                                specializations = analyses[callee_module].setdefault(
                                    "module_generic_specializations", {}
                                )
                                function_specializations = specializations.setdefault(callee_name, {})
                                if concrete_arguments not in function_specializations:
                                    function_specializations[concrete_arguments] = concrete_signature
                                    propagated = True
        if not propagated:
            break


__all__ = ["analyze_module_graph", "compile_module_graph"]
