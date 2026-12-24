"""Discover concrete function and class specializations in an analyzed module."""

from __future__ import annotations

from typing import Any

from src.analyzer.result import AnalysisResult
from src.analyzer.symbols import ClassSymbol, ModuleSymbol
from src.analyzer.types import (
    ClassType,
    ClassValueType,
    FunctionType,
    GenericType,
    SemanticType,
    TypeParameterType,
    UnknownType,
    substitute_type,
    is_json,
)
from src.parser.schema import ASTNode, ASTType
from src.specialization.nodes import walk_protected_nodes
from src.specialization.types import type_arguments_key


def iter_class_symbols(analysis: AnalysisResult):
    seen: set[int] = set()

    def visit(name: str, symbol: object):
        if id(symbol) in seen:
            return
        seen.add(id(symbol))
        if isinstance(symbol, ClassSymbol):
            yield name, symbol
            for base_name, base_symbol in symbol.base_symbols.items():
                yield from visit(base_symbol.codegen_name or base_name, base_symbol)
        elif isinstance(symbol, ModuleSymbol):
            for member_name, member in symbol.members.items():
                yield from visit(getattr(member, "codegen_name", None) or member_name, member)
            for codegen_name, member in symbol.codegen_symbols.items():
                yield from visit(codegen_name, member)

    for name, symbol in analysis["symbols"].items():
        yield from visit(name, symbol)
    for name, symbol in analysis.get("module_class_symbols", {}).items():
        yield from visit(name, symbol)


def class_symbol_by_name(analysis: AnalysisResult, name: str):
    direct = analysis["symbols"].get(name)
    if isinstance(direct, ClassSymbol):
        return direct
    for _, symbol in iter_class_symbols(analysis):
        if symbol.name == name or symbol.codegen_name == name:
            return symbol
    return None


class SpecializationDiscovery:
    def __init__(
        self,
        analysis: AnalysisResult,
        ast: dict[str, Any],
        decorator_chains: dict[int, tuple[ASTNode, ...]],
        extra_functions: dict[str, dict[tuple[object, ...], FunctionType]],
        extra_classes: dict[str, set[tuple[SemanticType, ...]]],
    ) -> None:
        self._analysis = analysis
        self._ast = ast
        self._decorator_chains = decorator_chains
        self._extra_generic_specializations = extra_functions
        self._extra_class_specializations = extra_classes
        self.generic_body_classes: set[str] = set()

    def class_specializations(self, class_name: str) -> list[tuple[SemanticType, ...]]:
        """Collect generic class arguments from calls, annotations, and bases."""
        symbol = self._analysis["symbols"].get(class_name) or class_symbol_by_name(self._analysis, class_name)
        # Two modules may have a class of one name, so only the unique name tells which one a type or a call means.
        unique_name = symbol.unique_name if isinstance(symbol, ClassSymbol) else class_name
        specializations = self._requested_classes(symbol, class_name)
        for call in walk_protected_nodes(self._ast):
            if "static_receiver" in call.metadata:  # a membership test, not a call: this runs for every node
                receiver = call.metadata["static_receiver"]
                if receiver.base.name == unique_name:
                    if any(self._contains_unresolved_type(argument) for argument in receiver.arguments):
                        self.generic_body_classes.add(class_name)
                    else:
                        specializations.add(tuple(receiver.arguments))
            if call.type == ASTType.CALL_EXPRESSION and call.metadata.get("codegen_name", call.value) == unique_name:
                arguments = call.metadata.get("resolved_type_arguments")
                if not arguments:
                    continue
                if any(self._contains_unresolved_type(argument) for argument in arguments):
                    # A call in a generic body names its own type parameters; each body specialization adds a layout.
                    self.generic_body_classes.add(class_name)
                else:
                    specializations.add(tuple(arguments))
        nodes = list(walk_protected_nodes(self._ast))
        for decorators in self._decorator_chains.values():
            for expression in decorators:
                nodes.extend(walk_protected_nodes(expression))
        for node in nodes:
            semantic_type = self._analysis["node_types"].get(id(node))
            if isinstance(semantic_type, ClassValueType):
                semantic_type = semantic_type.instance
            if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType):
                if semantic_type.base.name == unique_name:
                    arguments = tuple(semantic_type.arguments)
                    if not any(self._contains_unresolved_type(argument) for argument in arguments):
                        specializations.add(arguments)
        for owner_name, owner in self._analysis["symbols"].items():
            owner_arguments = self._requested_classes(owner, owner_name)
            if not getattr(owner, "type_parameters", ()):
                owner_arguments.add(())
            for base_type in getattr(owner, "base_types", ()):
                if not isinstance(base_type, GenericType) or base_type.base.name != unique_name:
                    continue
                for concrete_owner_arguments in owner_arguments:
                    bindings = dict(zip(getattr(owner, "type_parameters", ()), concrete_owner_arguments))
                    arguments = tuple(substitute_type(argument, bindings) for argument in base_type.arguments)
                    if not any(self._contains_unresolved_type(argument) for argument in arguments):
                        specializations.add(arguments)
        return sorted(specializations, key=type_arguments_key)

    def _requested_classes(self, symbol: object, name: str) -> set[tuple[SemanticType, ...]]:
        """Return the arguments requested before: by unique name, or by the name of a class of this module."""
        found = set(self._extra_class_specializations.get(name, ()))
        if isinstance(symbol, ClassSymbol):
            found.update(self._extra_class_specializations.get(symbol.unique_name, ()))
        return found

    def collect_generic_function_specializations(self) -> dict[str, dict[tuple[object, ...], FunctionType]]:
        """Collect concrete specializations, including nested generic calls."""
        declarations = {
            node.value.name: node for node in self._ast.get("body", []) if node.type == ASTType.FUNCTION_DECLARATION
        }
        all_specializations: dict[str, dict[tuple[object, ...], FunctionType]] = {
            name: dict(specializations) for name, specializations in self._extra_generic_specializations.items()
        }
        pending: list[tuple[str, tuple[object, ...], FunctionType]] = []
        for name, specializations in all_specializations.items():
            pending.extend((name, arguments, signature) for arguments, signature in specializations.items())
        nodes = list(walk_protected_nodes(self._ast))
        for decorators in self._decorator_chains.values():
            for expression in decorators:
                nodes.extend(walk_protected_nodes(expression))
        local_decorators = {}
        for candidate in nodes:
            if candidate.type != ASTType.DECORATOR:
                continue
            chain = []
            target = candidate
            while target.type == ASTType.DECORATOR:
                chain.append(target.value)
                target = target.children[0]
            if (
                target.type == ASTType.FUNCTION_DECLARATION
                and target.metadata.get("local_function")
                and target.value.type_parameters
            ):
                local_decorators[id(target)] = (target, tuple(chain))

        for call in nodes:
            substitutions = call.metadata.get("default_type_substitutions", {})
            for default, omitted in zip(
                call.metadata.get("bound_arguments", ()),
                call.metadata.get("bound_argument_defaults", ()),
                strict=False,
            ):
                if not omitted:
                    continue
                for nested in walk_protected_nodes(default):
                    arguments = nested.metadata.get("resolved_type_arguments")
                    signature = nested.metadata.get("specialized_signature")
                    if (
                        nested.type not in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}
                        or not arguments
                        or signature is None
                    ):
                        continue
                    arguments = tuple(substitute_type(argument, substitutions) for argument in arguments)
                    if any(self._contains_unresolved_type(argument) for argument in arguments):
                        continue
                    signature = substitute_type(signature, substitutions)
                    name = str(nested.value)
                    local_symbol = self._analysis["symbols"].get(name)
                    if nested.metadata.get("codegen_name") != getattr(local_symbol, "codegen_name", None):
                        continue
                    all_specializations.setdefault(name, {})[arguments] = signature
                    pending.append((name, arguments, signature))
            arguments = call.metadata.get("resolved_type_arguments")
            signature = call.metadata.get("specialized_signature")
            if call.type not in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER} or not arguments or signature is None:
                continue
            arguments = tuple(arguments)
            if any(self._contains_unresolved_type(argument) for argument in arguments):
                continue
            name = str(call.value)
            local_symbol = self._analysis["symbols"].get(name)
            if call.metadata.get("codegen_name") != getattr(local_symbol, "codegen_name", None):
                continue
            all_specializations.setdefault(name, {})[arguments] = signature
            pending.append((name, arguments, signature))
            local_target = local_decorators.get(call.metadata.get("function_declaration_id"))
            if local_target is not None:
                declaration, decorators = local_target
                substitutions = dict(zip(declaration.value.type_parameters, arguments, strict=True))
                self._add_decorator_expressions_specializations(decorators, substitutions, all_specializations, pending)
        while pending:
            owner_name, type_arguments, _ = pending.pop()
            declaration = declarations.get(owner_name)
            if declaration is None:
                continue
            substitutions = dict(
                zip(getattr(self._analysis["symbols"][owner_name], "type_parameters", ()), type_arguments, strict=True)
            )
            for call in walk_protected_nodes(declaration):
                default_substitutions = {
                    name: substitute_type(kind, substitutions)
                    for name, kind in call.metadata.get("default_type_substitutions", {}).items()
                }
                for default, omitted in zip(
                    call.metadata.get("bound_arguments", ()),
                    call.metadata.get("bound_argument_defaults", ()),
                    strict=False,
                ):
                    if not omitted:
                        continue
                    for nested in walk_protected_nodes(default):
                        arguments = nested.metadata.get("resolved_type_arguments")
                        signature = nested.metadata.get("specialized_signature")
                        if (
                            nested.type not in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}
                            or not arguments
                            or signature is None
                        ):
                            continue
                        arguments = tuple(substitute_type(arg, default_substitutions) for arg in arguments)
                        if any(self._contains_unresolved_type(arg) for arg in arguments):
                            continue
                        signature = substitute_type(signature, default_substitutions)
                        local_symbol = self._analysis["symbols"].get(str(nested.value))
                        if nested.metadata.get("codegen_name") != getattr(local_symbol, "codegen_name", None):
                            continue
                        specializations = all_specializations.setdefault(str(nested.value), {})
                        if arguments not in specializations:
                            specializations[arguments] = signature
                            pending.append((str(nested.value), arguments, signature))
                if "static_receiver" in call.metadata:
                    receiver = substitute_type(call.metadata["static_receiver"], substitutions)
                    self._extra_class_specializations.setdefault(receiver.base.name, set()).add(receiver.arguments)
                nested_arguments = call.metadata.get("resolved_type_arguments")
                nested_signature = call.metadata.get("specialized_signature")
                if (
                    call.type not in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}
                    or not nested_arguments
                    or nested_signature is None
                ):
                    continue
                concrete_arguments = tuple(substitute_type(argument, substitutions) for argument in nested_arguments)
                if any(self._contains_unresolved_type(argument) for argument in concrete_arguments):
                    continue
                concrete_signature = substitute_type(nested_signature, substitutions)
                nested_name = str(call.value)
                local_symbol = self._analysis["symbols"].get(nested_name)
                if call.metadata.get("codegen_name") != getattr(local_symbol, "codegen_name", None):
                    continue
                if isinstance(local_symbol, ClassSymbol):
                    # `Counter[T]()` in a generic body constructs one class layout per specialization.
                    self._extra_class_specializations.setdefault(nested_name, set()).add(concrete_arguments)
                    continue
                nested_specializations = all_specializations.setdefault(nested_name, {})
                if concrete_arguments not in nested_specializations:
                    nested_specializations[concrete_arguments] = concrete_signature
                    pending.append((nested_name, concrete_arguments, concrete_signature))
            self._add_decorator_specializations(declaration, substitutions, all_specializations, pending)
        for declaration in self._ast.get("body", []):
            if declaration.type != ASTType.CLASS_DECLARATION or id(declaration) not in self._decorator_chains:
                continue
            symbol = self._analysis["symbols"][str(declaration.value)]
            for type_arguments in self.class_specializations(str(declaration.value)):
                substitutions = dict(zip(symbol.type_parameters, type_arguments, strict=True))
                self._add_decorator_specializations(declaration, substitutions, all_specializations, pending)
        while pending:
            owner_name, type_arguments, _ = pending.pop()
            declaration = declarations.get(owner_name)
            if declaration is None:
                continue
            substitutions = dict(
                zip(getattr(self._analysis["symbols"][owner_name], "type_parameters", ()), type_arguments, strict=True)
            )
            for call in walk_protected_nodes(declaration):
                nested_arguments = call.metadata.get("resolved_type_arguments")
                nested_signature = call.metadata.get("specialized_signature")
                if (
                    call.type not in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}
                    or not nested_arguments
                    or nested_signature is None
                ):
                    continue
                concrete_arguments = tuple(substitute_type(argument, substitutions) for argument in nested_arguments)
                if any(self._contains_unresolved_type(argument) for argument in concrete_arguments):
                    continue
                concrete_signature = substitute_type(nested_signature, substitutions)
                nested_name = str(call.value)
                nested_specializations = all_specializations.setdefault(nested_name, {})
                if concrete_arguments not in nested_specializations:
                    nested_specializations[concrete_arguments] = concrete_signature
                    pending.append((nested_name, concrete_arguments, concrete_signature))
        return all_specializations

    def _add_decorator_specializations(self, declaration, substitutions, specializations, pending) -> None:
        decorators = self._decorator_chains.get(id(declaration), ())
        self._add_decorator_expressions_specializations(decorators, substitutions, specializations, pending)

    def _add_decorator_expressions_specializations(self, decorators, substitutions, specializations, pending) -> None:
        for expression in decorators:
            arguments = expression.metadata.get("resolved_type_arguments")
            signature = expression.metadata.get("specialized_signature")
            if not arguments or signature is None:
                continue
            concrete_arguments = tuple(substitute_type(argument, substitutions) for argument in arguments)
            if any(self._contains_unresolved_type(argument) for argument in concrete_arguments):
                continue
            concrete_signature = substitute_type(signature, substitutions)
            name = str(expression.value)
            entries = specializations.setdefault(name, {})
            if concrete_arguments not in entries:
                entries[concrete_arguments] = concrete_signature
                pending.append((name, concrete_arguments, concrete_signature))

    def _contains_unresolved_type(self, semantic_type: object) -> bool:
        if isinstance(semantic_type, (TypeParameterType, UnknownType)):
            return True
        if is_json(semantic_type):
            return False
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
            if any(self._contains_unresolved_type(value) for value in values if value is not None):
                return True
        return False
