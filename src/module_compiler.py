"""Semantic analysis and LLVM assembly for local module graphs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from llvmlite import binding  # type: ignore[import-untyped]

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol, RecordSymbol
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    JunctionType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.codegen import CodeGenerator
from src.module_graph import ModuleGraph, ModuleUnit, attach_filename
from src.parser import ASTNode, ASTType


def analyze_module_graph(graph: ModuleGraph, source_dir: Path) -> dict[str, Any]:
    modules: dict[str, ModuleSymbol] = {}
    analyses: dict[str, Any] = {}
    analyzers: list[tuple[str, SemanticAnalyzer, ModuleUnit]] = []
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
    _validate_module_callable_defaults(analyzers, source_dir)
    record_symbols = {
        symbol.codegen_name: symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, RecordSymbol) and symbol.codegen_name is not None
    }
    class_symbols = {
        symbol.codegen_name or symbol.name: symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, ClassSymbol)
    }
    for analysis in analyses.values():
        local_class_names = {
            getattr(analysis["symbols"].get(node.value), "codegen_name", None) or str(node.value)
            for node in analysis["body"]
            if node.type == ASTType.CLASS_DECLARATION
        }
        referenced_class_names = {
            class_name
            for semantic_type in analysis["node_types"].values()
            for class_name in _class_type_names(semantic_type)
        }
        while True:
            descendants = {
                name
                for name, symbol in class_symbols.items()
                if any(
                    (base.codegen_name or base.name) in referenced_class_names for base in symbol.base_symbols.values()
                )
            }
            if descendants <= referenced_class_names:
                break
            referenced_class_names.update(descendants)
        analysis["module_record_symbols"] = record_symbols
        analysis["module_class_symbols"] = {
            name: symbol
            for name, symbol in class_symbols.items()
            if name in referenced_class_names and name not in local_class_names
        }
    _propagate_module_specializations(graph, analyses, source_dir)
    class_specializations = {
        symbol.codegen_name: analysis.get("module_class_specializations", {}).get(symbol.name, set())
        for analysis in analyses.values()
        for node in analysis["body"]
        if node.type == ASTType.CLASS_DECLARATION
        if isinstance((symbol := analysis["symbols"].get(node.value)), ClassSymbol)
        if symbol.codegen_name is not None and symbol.type_parameters
    }
    for analysis in analyses.values():
        for codegen_name in analysis["module_class_symbols"]:
            if specializations := class_specializations.get(codegen_name):
                analysis.setdefault("module_class_specializations", {}).setdefault(codegen_name, set()).update(
                    specializations
                )
    return analyses


def _class_type_names(semantic_type: SemanticType) -> set[str]:
    if isinstance(semantic_type, ClassType):
        return {semantic_type.name}
    if isinstance(semantic_type, GenericType):
        return _class_type_names(semantic_type.base) | set().union(
            *(_class_type_names(argument) for argument in semantic_type.arguments)
        )
    if isinstance(semantic_type, JunctionType):
        members = semantic_type.members
    elif isinstance(semantic_type, OptionType):
        members = (semantic_type.inner,)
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


def _generic_class_types(semantic_type: SemanticType):
    if isinstance(semantic_type, JunctionType):
        members = semantic_type.members
    elif isinstance(semantic_type, OptionType):
        members = (semantic_type.inner,)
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
    elif isinstance(semantic_type, GenericType):
        if isinstance(semantic_type.base, ClassType):
            yield semantic_type
        members = semantic_type.arguments
    else:
        members = ()
    for member in members:
        yield from _generic_class_types(member)


def _validate_module_callable_defaults(
    analyzers: list[tuple[str, SemanticAnalyzer, ModuleUnit]], source_dir: Path
) -> None:
    """Reject omitted defaults invalidated by a write in another module.

    A module can write to a callable binding it imports, so the check runs
    again once every module of the graph is analyzed.
    """
    for name, analyzer, unit in analyzers:
        analyzer.validate_callable_defaults()
        if not analyzer.diagnostics:
            continue
        filename = unit.path.relative_to(source_dir).as_posix()
        errors = SemanticExceptionGroup("Semantic analysis errors occurred", list(analyzer.diagnostics))
        attach_filename(errors, filename)
        raise errors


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
        for key in ("junction_receiver_expression", "junction_callable_receiver_expression"):
            receiver = node.metadata.get(key)
            if isinstance(receiver, ASTNode):
                pending.append(receiver)
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            expanded = node.metadata.get("expanded_expression")
            if isinstance(expanded, ASTNode):
                pending.append(expanded)


def _walk_default_nodes(default: ASTNode, substitutions: dict[str, Any]):
    pending = [(default, substitutions)]
    seen = set()
    while pending:
        node, bindings = pending.pop()
        key = (id(node), tuple(sorted(bindings.items())))
        if key in seen:
            continue
        seen.add(key)
        yield node, bindings
        if isinstance(node.value, ASTNode):
            pending.append((node.value, bindings))
        pending.extend((child, bindings) for child in node.children if isinstance(child, ASTNode))
        expanded = node.metadata.get("expanded_expression")
        if isinstance(expanded, ASTNode):
            pending.append((expanded, bindings))
        nested_bindings = {
            **bindings,
            **{
                name: CodeGenerator._substitute_type(kind, bindings)
                for name, kind in node.metadata.get("default_type_substitutions", {}).items()
            },
        }
        pending.extend(
            (argument, nested_bindings)
            for argument, omitted in zip(
                node.metadata.get("bound_arguments", ()),
                node.metadata.get("bound_argument_defaults", ()),
                strict=False,
            )
            if omitted and isinstance(argument, ASTNode)
        )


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


def _generic_specialization_too_deep(semantic_type: SemanticType) -> bool:
    pending = [(semantic_type, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 32:
            return True
        for attribute in (
            "inner",
            "success",
            "error",
            "element",
            "key",
            "value",
            "instance",
            "arguments",
            "elements",
            "members",
            "parameters",
            "returns",
        ):
            nested = getattr(value, attribute, None)
            if isinstance(nested, SemanticType):
                pending.append((nested, depth + 1))
            elif isinstance(nested, tuple):
                pending.extend((item, depth + 1) for item in nested if isinstance(item, SemanticType))
    return False


def _propagate_module_specializations(graph: ModuleGraph, analyses: dict[str, Any], source_dir: Path) -> None:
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
        if not isinstance(symbol, ClassSymbol) or any(_contains_type_parameter(argument) for argument in arguments):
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

    def record_junction_method_specialization(
        caller_name: str,
        receiver_name: str,
        method_name: str,
        arguments: tuple[Any, ...],
        method_owner_name: str | None,
        slot_root: str | None,
        origin: ASTNode,
    ) -> None:
        if any(_generic_specialization_too_deep(argument) for argument in arguments):
            token = origin.token
            error = TypeMismatchError(
                f"Generic specialization of '{method_name}' recursively expands type arguments",
                token.line if token is not None else None,
                token.column if token is not None else None,
            )
            attach_filename(error, graph.modules[caller_name].path.relative_to(source_dir).as_posix())
            raise error
        if any(_contains_type_parameter(argument) for argument in arguments):
            return

        def find_class_target(name: str):
            target = owners.get(name)
            if target is not None:
                return target
            return next(
                (candidate for candidate in owners.values() if candidate[1] == name or candidate[2].name == name),
                None,
            )

        receiver_target = find_class_target(receiver_name)
        if receiver_target is None or not isinstance(receiver_target[2], ClassSymbol):
            return
        receiver_module, receiver_source, receiver_symbol = receiver_target
        method_owner = method_owner_name or receiver_symbol.name
        method_symbol = None
        pending = [receiver_symbol]
        visited: set[int] = set()
        while pending:
            candidate = pending.pop()
            if id(candidate) in visited:
                continue
            visited.add(id(candidate))
            if candidate.name == method_owner or candidate.codegen_name == method_owner:
                method_symbol = candidate
                break
            pending.extend(candidate.base_symbols.values())
        if method_symbol is None or method_name not in method_symbol.methods:
            return
        method_target = find_class_target(method_symbol.codegen_name or method_symbol.name)
        if method_target is None:
            return
        method_module, method_source, _ = method_target
        root = slot_root or method_symbol.name
        for module_name, class_name in ((receiver_module, receiver_source), (method_module, method_source)):
            specializations = analyses[module_name].setdefault("module_class_method_specializations", {})
            specializations.setdefault(class_name, {}).setdefault(method_name, set()).add(arguments)
            slot_roots = analyses[module_name].setdefault("module_class_method_slot_roots", {})
            slot_roots.setdefault(class_name, {}).setdefault(method_name, {})[arguments] = root
        caller_specializations = analyses[caller_name].setdefault("module_class_method_specializations", {})
        caller_class_name = (
            receiver_source
            if analyses[caller_name]["symbols"].get(receiver_source) is receiver_symbol
            else receiver_symbol.codegen_name or receiver_source
        )
        caller_specializations.setdefault(caller_class_name, {}).setdefault(method_name, set()).add(arguments)
        caller_slot_roots = analyses[caller_name].setdefault("module_class_method_slot_roots", {})
        caller_slot_roots.setdefault(caller_class_name, {}).setdefault(method_name, {})[arguments] = root
        for codegen_name, (candidate_module, candidate_name, candidate_symbol) in owners.items():
            if not isinstance(candidate_symbol, ClassSymbol):
                continue
            pending_bases = list(candidate_symbol.base_symbols.values())
            inherits_method = candidate_symbol.codegen_name == method_symbol.codegen_name
            while pending_bases and not inherits_method:
                base = pending_bases.pop()
                inherits_method = base.codegen_name == method_symbol.codegen_name
                pending_bases.extend(base.base_symbols.values())
            if not inherits_method:
                continue
            method_slot_specializations.setdefault(codegen_name, {}).setdefault(method_name, {})[arguments] = root
            candidate_specializations = analyses[candidate_module].setdefault("module_class_method_specializations", {})
            candidate_specializations.setdefault(candidate_name, {}).setdefault(method_name, set()).add(arguments)
            candidate_roots = analyses[candidate_module].setdefault("module_class_method_slot_roots", {})
            candidate_roots.setdefault(candidate_name, {}).setdefault(method_name, {})[arguments] = root
            if candidate_module != caller_name:
                caller_specializations.setdefault(codegen_name, {}).setdefault(method_name, set()).add(arguments)
                caller_slot_roots.setdefault(codegen_name, {}).setdefault(method_name, {})[arguments] = root

    def record_specialized_method_calls(caller_name: str, call: ASTNode, substitutions: dict[str, Any]) -> None:
        for receiver_name, method_name, method_arguments, method_owner, slot_root in call.metadata.get(
            "junction_member_method_specializations", ()
        ):
            concrete_arguments = tuple(
                CodeGenerator._substitute_type(argument, substitutions) for argument in method_arguments
            )
            record_junction_method_specialization(
                caller_name, receiver_name, method_name, concrete_arguments, method_owner, slot_root, call
            )
        if call.type == ASTType.CALL_EXPRESSION and call.metadata.get("resolved_method_owner"):
            method_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
            receiver_name = call.metadata.get("receiver_class")
            if method_arguments and isinstance(receiver_name, str):
                concrete_arguments = tuple(
                    CodeGenerator._substitute_type(argument, substitutions) for argument in method_arguments
                )
                record_junction_method_specialization(
                    caller_name,
                    receiver_name,
                    str(call.value),
                    concrete_arguments,
                    call.metadata["resolved_method_owner"],
                    call.metadata.get("virtual_slot_root"),
                    call,
                )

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
            substitutions = node.metadata.get("default_type_substitutions", {})
            for default, omitted in zip(
                node.metadata.get("bound_arguments", ()),
                node.metadata.get("bound_argument_defaults", ()),
                strict=False,
            ):
                if not omitted:
                    continue
                for nested, nested_bindings in _walk_default_nodes(default, substitutions):
                    for provider in analyses.values():
                        kind = provider["node_types"].get(id(nested))
                        if kind is not None:
                            caller_analysis["node_types"].setdefault(id(nested), kind)
                            break
                    target = owners.get(nested.metadata.get("codegen_name"))
                    if target is None and nested.metadata.get("codegen_name") is None:
                        local = caller_analysis["symbols"].get(str(nested.value))
                        if local is nested.metadata.get("resolved_symbol") and isinstance(local, FunctionSymbol):
                            target = (caller_name, str(nested.value), local)
                    arguments = nested.metadata.get("resolved_type_arguments")
                    signature = nested.metadata.get("specialized_signature")
                    if target is None or not arguments or signature is None:
                        continue
                    owner_name, source_name, symbol = target
                    if not isinstance(symbol, FunctionSymbol):
                        continue
                    arguments = tuple(CodeGenerator._substitute_type(arg, nested_bindings) for arg in arguments)
                    if any(_contains_type_parameter(arg) for arg in arguments):
                        continue
                    signature = CodeGenerator._substitute_type(signature, nested_bindings)
                    specializations = analyses[owner_name].setdefault("module_generic_specializations", {})
                    specializations.setdefault(source_name, {})[arguments] = signature
            if node.type == ASTType.CALL_EXPRESSION:
                for receiver_name, method_name, arguments, method_owner, slot_root in node.metadata.get(
                    "junction_member_method_specializations", ()
                ):
                    record_junction_method_specialization(
                        caller_name,
                        receiver_name,
                        method_name,
                        tuple(arguments),
                        method_owner,
                        slot_root,
                        node,
                    )
                arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
                signature = node.metadata.get("specialized_signature")
                receiver_owner = owners.get(node.metadata.get("receiver_class"))
                method_owner_name = node.metadata.get("resolved_method_owner")
                if (
                    arguments
                    and signature is not None
                    and receiver_owner is not None
                    and not any(_contains_type_parameter(argument) for argument in arguments)
                ):
                    _, _, receiver_symbol = receiver_owner
                    if isinstance(receiver_symbol, ClassSymbol):
                        method_owner_symbol = (
                            receiver_symbol
                            if method_owner_name in {None, receiver_symbol.name, receiver_symbol.codegen_name}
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
                                    if not isinstance(candidate_symbol, ClassSymbol):
                                        continue
                                    pending_bases = list(candidate_symbol.base_symbols.values())
                                    inherits_method = candidate_symbol.codegen_name == method_owner_symbol.codegen_name
                                    while pending_bases and not inherits_method:
                                        base = pending_bases.pop()
                                        inherits_method = base.codegen_name == method_owner_symbol.codegen_name
                                        pending_bases.extend(base.base_symbols.values())
                                    if not inherits_method:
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
                                        caller_methods.setdefault(codegen_name, {}).setdefault(method.name, set()).add(
                                            arguments
                                        )
                                        caller_roots = analyses[caller_name].setdefault(
                                            "module_class_method_slot_roots", {}
                                        )
                                        caller_roots.setdefault(codegen_name, {}).setdefault(method.name, {})[
                                            arguments
                                        ] = slot_root
            codegen_name = node.metadata.get("codegen_name")
            if codegen_name is None or codegen_name not in owners:
                continue
            owner_name, source_name, symbol = owners[codegen_name]
            if owner_name == caller_name and not isinstance(symbol, FunctionSymbol):
                continue
            if node.type in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER} or (
                node.type == ASTType.CLASS_MEMBER_ACCESS and isinstance(symbol, FunctionSymbol)
            ):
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
            for generic_class in _generic_class_types(semantic_type):
                target = owners.get(generic_class.base.name)
                if target is not None:
                    record_class_specialization(caller_name, target, tuple(generic_class.arguments))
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
                class_name = (
                    symbol.name
                    if analysis["symbols"].get(symbol.name) is symbol
                    else symbol.codegen_name or symbol.name
                )
                for method_name, specializations in methods.items():
                    analysis.setdefault("module_class_method_specializations", {}).setdefault(
                        class_name, {}
                    ).setdefault(method_name, set()).update(specializations)
                    analysis.setdefault("module_class_method_slot_roots", {}).setdefault(class_name, {}).setdefault(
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

    for module_name, unit in graph.modules.items():
        generator = CodeGenerator(analyses[module_name], module_name=module_name)
        for node in unit.ast.get("body", []):
            declaration = node
            while declaration.type == ASTType.DECORATOR:
                declaration = declaration.children[0]
            if declaration.type == ASTType.CLASS_DECLARATION:
                symbol = analyses[module_name]["symbols"].get(str(declaration.value))
                if isinstance(symbol, ClassSymbol) and symbol.type_parameters:
                    arguments = generator._class_specializations(symbol.name)
                    analyses[module_name].setdefault("module_class_specializations", {}).setdefault(
                        symbol.name, set()
                    ).update(arguments)
            if declaration.type != ASTType.FUNCTION_DECLARATION or not declaration.value.type_parameters:
                continue
            name = declaration.value.name
            found = generator._generic_function_specializations(name)
            if found:
                analyses[module_name].setdefault("module_generic_specializations", {}).setdefault(name, {}).update(
                    found
                )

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
                record_specialized_method_calls(module_name, call, substitutions)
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
                if call.type not in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                    continue
                default_substitutions = {
                    name: CodeGenerator._substitute_type(kind, substitutions)
                    for name, kind in call.metadata.get("default_type_substitutions", {}).items()
                }
                for default, omitted in zip(
                    call.metadata.get("bound_arguments", ()),
                    call.metadata.get("bound_argument_defaults", ()),
                    strict=False,
                ):
                    if not omitted:
                        continue
                    for nested, nested_bindings in _walk_default_nodes(default, default_substitutions):
                        target = owners.get(nested.metadata.get("codegen_name"))
                        nested_arguments = nested.metadata.get("resolved_type_arguments")
                        nested_signature = nested.metadata.get("specialized_signature")
                        if target is None or not nested_arguments or nested_signature is None:
                            continue
                        owner_name, source_name, callee = target
                        if not isinstance(callee, FunctionSymbol):
                            continue
                        concrete = tuple(
                            CodeGenerator._substitute_type(arg, nested_bindings) for arg in nested_arguments
                        )
                        if any(_contains_type_parameter(arg) for arg in concrete):
                            continue
                        specializations = analyses[owner_name].setdefault("module_generic_specializations", {})
                        function_specializations = specializations.setdefault(source_name, {})
                        if concrete not in function_specializations:
                            function_specializations[concrete] = CodeGenerator._substitute_type(
                                nested_signature, nested_bindings
                            )
                            propagated = True
                nested_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                nested_signature = call.metadata.get("specialized_signature")
                target = owners.get(call.metadata.get("codegen_name"))
                if not nested_arguments or nested_signature is None or target is None:
                    continue
                owner_name, source_name, callee = target
                if not isinstance(callee, FunctionSymbol) or not callee.type_parameters:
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
            for class_name in class_methods.keys() | class_specializations.keys():
                class_symbol = analysis["symbols"].get(class_name)
                if not isinstance(class_symbol, ClassSymbol) or class_symbol.declaration is None:
                    continue
                method_specializations: dict[str, set[tuple[Any, ...]]] = {
                    name: set(arguments) for name, arguments in class_methods.get(class_name, {}).items()
                }
                if class_symbol.type_parameters:
                    method_specializations.update(
                        (name, {()}) for name, method in class_symbol.methods.items() if not method.type_parameters
                    )
                method_nodes = {
                    member.value.fn.name: member
                    for member in class_symbol.declaration.children
                    if member.type == ASTType.CLASS_METHOD
                }
                class_arguments = class_specializations.get(class_name, {()})
                if not class_symbol.type_parameters:
                    class_arguments = {()}
                for method_name, method_arguments_set in list(method_specializations.items()):
                    method_symbol = class_symbol.methods.get(method_name)
                    method_node = method_nodes.get(method_name)
                    if method_symbol is None or method_node is None:
                        continue
                    for class_arguments_for_method in class_arguments:
                        class_bindings = dict(zip(class_symbol.type_parameters, class_arguments_for_method))
                        for method_arguments in tuple(method_arguments_set):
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
                                if call.metadata.get("junction_member_method_specializations") or (
                                    call.type == ASTType.CALL_EXPRESSION
                                    and call.metadata.get("resolved_method_owner")
                                    and call.metadata.get("resolved_type_arguments")
                                ):
                                    propagated = True
                                record_specialized_method_calls(module_name, call, substitutions)
                                if call.type not in {
                                    ASTType.CALL_EXPRESSION,
                                    ASTType.IDENTIFIER,
                                    ASTType.CLASS_MEMBER_ACCESS,
                                }:
                                    continue
                                default_substitutions = {
                                    name: CodeGenerator._substitute_type(kind, substitutions)
                                    for name, kind in call.metadata.get("default_type_substitutions", {}).items()
                                }
                                for default, omitted in zip(
                                    call.metadata.get("bound_arguments", ()),
                                    call.metadata.get("bound_argument_defaults", ()),
                                    strict=False,
                                ):
                                    if not omitted:
                                        continue
                                    for nested, nested_bindings in _walk_default_nodes(default, default_substitutions):
                                        target = owners.get(nested.metadata.get("codegen_name"))
                                        nested_arguments = nested.metadata.get("resolved_type_arguments")
                                        nested_signature = nested.metadata.get("specialized_signature")
                                        if target is None or not nested_arguments or nested_signature is None:
                                            continue
                                        callee_module, callee_name, callee = target
                                        if not isinstance(callee, FunctionSymbol):
                                            continue
                                        concrete = tuple(
                                            CodeGenerator._substitute_type(arg, nested_bindings)
                                            for arg in nested_arguments
                                        )
                                        if any(_contains_type_parameter(arg) for arg in concrete):
                                            continue
                                        specializations = (
                                            analyses[callee_module]
                                            .setdefault("module_generic_specializations", {})
                                            .setdefault(callee_name, {})
                                        )
                                        if concrete not in specializations:
                                            specializations[concrete] = CodeGenerator._substitute_type(
                                                nested_signature, nested_bindings
                                            )
                                            propagated = True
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
