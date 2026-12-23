"""Validate protocol Self types and protocol conformance of classes and records."""

from __future__ import annotations

from typing import Any

from src.analyzer.type_system.bounds import protocol_base
from src.analyzer.type_system.rows import is_row_type
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, RecordSymbol
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    OptionType,
    ProtocolType,
    RecordType,
    SemanticType,
    TypeParameterType,
    can_assign,
    UnknownType,
)
from src.parser.schema import ASTNode


class ProtocolConformanceMixin:
    """Check protocol members and whether a type conforms to a protocol."""

    def _protocol_self_type_in(self: Any, semantic_type: SemanticType) -> SemanticType | None:
        if isinstance(semantic_type, TypeParameterType) and semantic_type.name == "Self":
            return semantic_type
        for attribute in ("parameters", "returns", "inner", "success", "error", "element", "key", "value"):
            nested = getattr(semantic_type, attribute, None)
            if isinstance(nested, SemanticType):
                found = self._protocol_self_type_in(nested)
                if found is not None:
                    return found
        for attribute in ("members", "elements", "arguments"):
            nested = getattr(semantic_type, attribute, ())
            if any(isinstance(item, SemanticType) and self._protocol_self_type_in(item) for item in nested):
                return TypeParameterType("Self")
        return None

    def _protocol_self_type_text(self: Any, semantic_type: SemanticType) -> str:
        if isinstance(semantic_type, FunctionType):
            parameters = ", ".join(self._protocol_self_type_text(item) for item in semantic_type.parameters)
            return_type = self._protocol_self_type_text(semantic_type.returns)
            return f"Callable[{parameters}, {return_type}]"
        return str(semantic_type)

    def _validate_protocol_self_type(
        self: Any,
        protocol_name: str,
        member_kind: str,
        member_name: str,
        semantic_type: SemanticType,
        allow_option: bool = False,
        allow_direct_self: bool = True,
        node: ASTNode | None = None,
    ) -> None:
        if isinstance(semantic_type, TypeParameterType) and allow_direct_self:
            return
        if (
            allow_option
            and isinstance(semantic_type, OptionType)
            and isinstance(semantic_type.inner, TypeParameterType)
        ):
            return
        if self._protocol_self_type_in(semantic_type) is not None:
            self._raise_error(
                f"Protocol '{protocol_name}' {member_kind} '{member_name}' uses unsupported nested Self type "
                f"'{self._protocol_self_type_text(semantic_type)}'",
                node,
                code="E0386",
            )

    def _validate_protocol_method_self_types(
        self: Any, protocol_name: str, method_name: str, signature: FunctionType, node: ASTNode | None = None
    ) -> None:
        if not signature.parameter_names or signature.parameter_names[0] != "self":
            self._raise_error(
                f"Protocol method '{method_name}' must declare 'self' as its first parameter",
                node,
                code="E0386",
            )
        for parameter in signature.parameters[1:]:
            self._validate_protocol_self_type(protocol_name, "method", method_name, parameter, node=node)
        self._validate_protocol_self_type(
            protocol_name, "method", method_name, signature.returns, allow_option=True, node=node
        )

    def _validate_protocol_conformance(
        self: Any,
        protocol_type: ProtocolType,
        value_type: SemanticType,
        node: ASTNode | None,
        protocol_arguments: tuple[SemanticType, ...] = (),
        associated_bindings: dict[str, SemanticType] | None = None,
        *,
        error_code: str = "E0305",
    ) -> None:
        if isinstance(value_type, UnknownType):
            # The value already has an error of its own.
            return
        if is_row_type(protocol_type):
            self._validate_row_conformance(protocol_type, value_type, node)
            return
        actual_type = value_type.base if isinstance(value_type, GenericType) else value_type
        if isinstance(actual_type, (ClassType, RecordType)):
            self._validate_parent_conformance(
                protocol_type, value_type, node, protocol_arguments, associated_bindings, error_code=error_code
            )
        if isinstance(actual_type, RecordType):
            self._validate_record_protocol_conformance(
                protocol_type,
                value_type,
                node,
                protocol_arguments,
                associated_bindings or {},
                error_code=error_code,
            )
            return
        if not isinstance(actual_type, ClassType):
            protocol = self._protocol_symbol(protocol_type.name)
            if protocol is not None and self._provides_protocol(protocol, value_type):
                if error_code == "E0304":
                    return  # A bound: the specialized code calls the operation of the type.
                self._reject_unboxed_value(protocol_type, value_type, node)
            self._raise_error(
                f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'",
                node,
                code=error_code,
                help=f"Provide a type that satisfies protocol '{protocol_type.name}'",
            )
        class_symbol = self.current_scope.lookup(actual_type.name) or self._lookup_symbol_by_codegen_name(
            actual_type.name
        )
        protocol_symbol = self.current_scope.lookup(protocol_type.name) or self._lookup_symbol_by_codegen_name(
            protocol_type.name
        )
        if not isinstance(class_symbol, ClassSymbol) or not isinstance(protocol_symbol, ProtocolSymbol):
            self._raise_error(
                f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'",
                node,
                code=error_code,
                help=f"Provide a type that satisfies protocol '{protocol_type.name}'",
            )
        bindings, inferred_bindings, concrete_bindings = self._class_protocol_bindings(
            protocol_type,
            protocol_symbol,
            class_symbol,
            value_type,
            node,
            protocol_arguments,
            associated_bindings,
            error_code=error_code,
        )
        implementation_bindings = {
            name: inferred_bindings.get(name, value)
            for name in protocol_symbol.associated_types
            if (value := concrete_bindings.get(name)) is not None
        }
        implementation = (
            GenericType(protocol_symbol.type, protocol_arguments, tuple(implementation_bindings.items()))
            if protocol_arguments or implementation_bindings
            else protocol_symbol.type
        )
        existing = class_symbol.protocol_implementations.get(protocol_symbol.type.name)
        if existing is not None and not isinstance(value_type, GenericType) and existing != implementation:
            self._raise_error(
                f"Class '{class_symbol.name}' has conflicting associated type bindings for protocol "
                f"'{protocol_symbol.name}'",
                node,
                code=error_code,
            )
        self._validate_protocol_fields(
            protocol_type, protocol_symbol, class_symbol, value_type, concrete_bindings, node, error_code
        )
        self._validate_protocol_methods(
            protocol_type, protocol_symbol, class_symbol, value_type, bindings, concrete_bindings, node, error_code
        )
        if protocol_symbol.is_bound_only:
            return  # No value has this type, so nothing needs a witness.
        if not isinstance(value_type, GenericType) or existing is None:
            class_symbol.protocol_implementations[protocol_symbol.type.name] = implementation
        if isinstance(value_type, GenericType):
            class_symbol.protocol_specializations.setdefault(protocol_symbol.type.name, {})[value_type.arguments] = (
                GenericType(
                    protocol_symbol.type,
                    protocol_arguments,
                    tuple((name, concrete_bindings[name]) for name in protocol_symbol.associated_types),
                )
            )

    def _validate_parent_conformance(
        self: Any,
        protocol_type: ProtocolType,
        value_type: SemanticType,
        node: ASTNode | None,
        arguments: tuple[SemanticType, ...],
        associated_bindings: dict[str, SemanticType] | None,
        *,
        error_code: str,
    ) -> None:
        """Check the protocols that a protocol extends too, so that the type has a witness for each of them."""
        protocol = self._protocol_symbol(protocol_type.name)
        if protocol is None or not self._protocol_parents(protocol):
            return
        associated = tuple((associated_bindings or {}).items())
        applied = GenericType(protocol_type, arguments, associated) if arguments or associated else protocol_type
        for parent in self._protocol_closure(applied)[1:]:
            generic = isinstance(parent, GenericType)
            self._validate_protocol_conformance(
                protocol_base(parent),
                value_type,
                node,
                parent.arguments if generic else (),
                dict(parent.associated_bindings) if generic else {},
                error_code=error_code,
            )

    def _class_protocol_bindings(
        self: Any,
        protocol_type: ProtocolType,
        protocol_symbol: ProtocolSymbol,
        class_symbol: ClassSymbol,
        value_type: SemanticType,
        node: ASTNode | None,
        protocol_arguments: tuple[SemanticType, ...],
        associated_bindings: dict[str, SemanticType] | None,
        *,
        error_code: str,
    ) -> tuple[dict[str, SemanticType], dict[str, SemanticType], dict[str, SemanticType]]:
        """Bind protocol parameters, Self and associated types; return declared, inferred and concrete bindings."""
        bindings = dict(zip(protocol_symbol.type_parameters, protocol_arguments, strict=True))
        if associated_bindings:
            bindings.update(associated_bindings)
        bindings["Self"] = (
            value_type
            if isinstance(value_type, GenericType)
            else (
                GenericType(
                    class_symbol.type,
                    tuple(TypeParameterType(name) for name in class_symbol.type_parameters),
                )
                if class_symbol.type_parameters
                else class_symbol.type
            )
        )
        inferred_bindings: dict[str, SemanticType] = {}
        if protocol_symbol.associated_types and not associated_bindings:
            self._infer_implemented_associated_types(
                protocol_symbol, class_symbol, node, inferred_bindings, error_code=error_code
            )
            bindings.update(inferred_bindings)
        concrete_bindings = dict(bindings)
        if isinstance(value_type, GenericType):
            class_bindings = dict(zip(getattr(class_symbol, "type_parameters", ()), value_type.arguments, strict=True))
            concrete_bindings = {
                name: self._substitute_type(value, class_bindings) for name, value in concrete_bindings.items()
            }
        missing = [name for name in protocol_symbol.associated_types if name not in concrete_bindings]
        if missing:
            self._raise_error(
                f"Protocol '{protocol_type.name}' requires explicit associated type binding '{missing[0]}'",
                node,
                code=error_code,
            )
        return bindings, inferred_bindings, concrete_bindings

    def _protocol_member_owner(
        self: Any,
        protocol_type: ProtocolType,
        class_symbol: ClassSymbol,
        kind: str,
        name: str,
        node: ASTNode | None,
        error_code: str,
    ) -> tuple[str, ClassSymbol]:
        """Find the first class in the MRO that declares the protocol member, or raise if none does."""
        members = "attributes" if kind == "field" else "methods"
        for owner_name in (class_symbol.name,) + class_symbol.mro[1:]:
            owner = class_symbol if owner_name == class_symbol.name else class_symbol.owner(owner_name)
            if isinstance(owner, ClassSymbol) and name in getattr(owner, members):
                return owner_name, owner
        return self._raise_error(f"Protocol '{protocol_type.name}' requires {kind} '{name}'", node, code=error_code)

    def _validate_protocol_fields(
        self: Any,
        protocol_type: ProtocolType,
        protocol_symbol: ProtocolSymbol,
        class_symbol: ClassSymbol,
        value_type: SemanticType,
        concrete_bindings: dict[str, SemanticType],
        node: ASTNode | None,
        error_code: str,
    ) -> None:
        for name, field in protocol_symbol.attributes.items():
            owner_name, owner = self._protocol_member_owner(
                protocol_type, class_symbol, "field", name, node, error_code
            )
            actual = owner.attributes[name]
            actual_type = self._substitute_type(
                actual.type, self._base_type_bindings(class_symbol, owner_name, value_type)
            )
            if not self._protocol_types_match(field.type, actual_type, concrete_bindings):
                self._raise_error(
                    f"Protocol '{protocol_type.name}' field '{name}' has incompatible type",
                    node,
                    code=error_code,
                    note=f"The protocol declares {field.type} and '{class_symbol.name}' has {actual_type}",
                )
            if field.is_mutable and not actual.is_mutable:
                self._raise_error(
                    f"Protocol '{protocol_type.name}' field '{name}' must be mutable", node, code=error_code
                )

    def _validate_protocol_methods(
        self: Any,
        protocol_type: ProtocolType,
        protocol_symbol: ProtocolSymbol,
        class_symbol: ClassSymbol,
        value_type: SemanticType,
        bindings: dict[str, SemanticType],
        concrete_bindings: dict[str, SemanticType],
        node: ASTNode | None,
        error_code: str,
    ) -> None:
        for name, method in protocol_symbol.methods.items():
            if self._uses_default_text(protocol_symbol, name, class_symbol):
                continue
            owner_name, owner = self._protocol_member_owner(
                protocol_type, class_symbol, "method", name, node, error_code
            )
            actual = owner.methods[name]
            if actual.is_static != method.is_static:
                self._raise_error(
                    f"Protocol '{protocol_type.name}' requires a {'static' if method.is_static else 'non-static'} "
                    f"method '{name}'",
                    node,
                    code=error_code,
                    note=f"'{class_symbol.name}' has {'a static' if actual.is_static else 'an instance'} method "
                    f"with this name",
                )
            expected = self._substitute_protocol_type(method.type, concrete_bindings)
            actual_signature = self._substitute_type(
                actual.type, self._base_type_bindings(class_symbol, owner_name, value_type)
            )
            if actual.declaration is not None:
                receiver = value_type if isinstance(value_type, GenericType) else class_symbol.type
                params = list(actual_signature.parameters)
                names = actual_signature.parameter_names
                defaults = actual_signature.defaults
                declared = actual.declaration.value.fn.params
                if declared and declared[0].name == "self":
                    params[0] = receiver
                elif not actual.is_static:
                    # An instance method that leaves `self` implicit has no receiver in its signature.
                    params.insert(0, receiver)
                    names = ("self", *names)
                    defaults = (None, *defaults) if defaults else defaults
                actual_signature = FunctionType(
                    actual_signature.name,
                    tuple(params),
                    actual_signature.returns,
                    names,
                    defaults,
                    actual_signature.effects,
                )
            if not actual_signature.effects <= expected.effects:
                self._raise_error(
                    f"Protocol '{protocol_type.name}' method '{name}' adds effects",
                    node,
                    code=error_code,
                )
            if not self._protocol_types_match(expected, actual_signature, bindings, compare_effects=False):
                self._raise_error(
                    f"Protocol '{protocol_type.name}' method '{name}' has incompatible signature",
                    node,
                    code=error_code,
                )

    def _validate_record_protocol_conformance(
        self: Any,
        protocol_type: ProtocolType,
        value_type: SemanticType,
        node: ASTNode | None,
        protocol_arguments: tuple[SemanticType, ...],
        associated_bindings: dict[str, SemanticType],
        *,
        error_code: str,
    ) -> None:
        record_type = value_type.base if isinstance(value_type, GenericType) else value_type
        record_symbol = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
            record_type.name
        )
        protocol_symbol = self.current_scope.lookup(protocol_type.name) or self._lookup_symbol_by_codegen_name(
            protocol_type.name
        )
        if not isinstance(record_symbol, RecordSymbol) or not isinstance(protocol_symbol, ProtocolSymbol):
            self._raise_error(
                f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'",
                node,
                code=error_code,
                help=f"Provide a type that satisfies protocol '{protocol_type.name}'",
            )
        if not all(
            self._provides_requirement(value_type, name, method) for name, method in protocol_symbol.methods.items()
        ):
            self._raise_error(
                f"Record '{record_type.name}' cannot conform to protocol '{protocol_type.name}' with methods",
                node,
                code=error_code,
            )
        bindings = dict(zip(protocol_symbol.type_parameters, protocol_arguments, strict=True))
        bindings.update(associated_bindings)
        if isinstance(value_type, GenericType):
            bindings.update(dict(zip(record_symbol.type_parameters, value_type.arguments, strict=True)))
        inferred: dict[str, SemanticType] = {}
        for name, requirement in protocol_symbol.attributes.items():
            actual = record_symbol.fields.get(name)
            if actual is None:
                self._raise_error(f"Protocol '{protocol_type.name}' requires field '{name}'", node, code=error_code)
            self._infer_type_arguments(
                requirement.type,
                self._substitute_type(actual.type, bindings),
                inferred,
                node,
                error_code=error_code,
            )
        bindings.update(inferred)
        missing = [name for name in protocol_symbol.associated_types if name not in bindings]
        if missing:
            self._raise_error(
                f"Protocol '{protocol_type.name}' requires explicit associated type binding '{missing[0]}'",
                node,
                code=error_code,
            )
        for name, requirement in protocol_symbol.attributes.items():
            actual = record_symbol.fields[name]
            if not self._protocol_types_match(requirement.type, self._substitute_type(actual.type, bindings), bindings):
                self._raise_error(
                    f"Protocol '{protocol_type.name}' field '{name}' has incompatible type", node, code=error_code
                )
        implementation_bindings = {
            name: bindings[name] for name in protocol_symbol.associated_types if name in bindings
        }
        implementation = (
            GenericType(protocol_symbol.type, protocol_arguments, tuple(implementation_bindings.items()))
            if protocol_arguments or implementation_bindings
            else protocol_symbol.type
        )
        record_symbol.protocol_implementations[protocol_symbol.type.name] = implementation
        if isinstance(value_type, GenericType):
            record_symbol.protocol_specializations.setdefault(protocol_symbol.type.name, {})[value_type.arguments] = (
                implementation
            )

    def _substitute_protocol_type(
        self: Any, semantic_type: SemanticType, bindings: dict[str, SemanticType]
    ) -> SemanticType:
        return self._substitute_type(semantic_type, bindings)

    def _protocol_types_match(
        self: Any,
        expected: SemanticType,
        actual: SemanticType,
        bindings: dict[str, SemanticType],
        *,
        compare_effects: bool = True,
    ) -> bool:
        expected = self._substitute_protocol_type(expected, bindings)
        if isinstance(expected, FunctionType) and isinstance(actual, FunctionType):
            return (
                (not compare_effects or expected.effects == actual.effects)
                and len(expected.parameters) == len(actual.parameters)
                and all(
                    self._protocol_types_match(expected_parameter, actual_parameter, bindings)
                    for expected_parameter, actual_parameter in zip(expected.parameters, actual.parameters, strict=True)
                )
                and self._protocol_types_match(expected.returns, actual.returns, bindings)
            )
        if isinstance(expected, GenericType) and isinstance(actual, ClassType) and expected.base == actual:
            return True
        if expected == actual:
            return True
        if isinstance(expected, TypeParameterType) and expected.name == "Self":
            return isinstance(actual, (ClassType, GenericType))
        if isinstance(expected, ProtocolType) or (
            isinstance(expected, GenericType) and isinstance(expected.base, ProtocolType)
        ):
            # A witness hands the member over as it is, so a class cannot stand for the protocol value here.
            # The witness of another protocol does not fit either, even of one that extends the expected protocol.
            return False
        return can_assign(expected, actual) and can_assign(actual, expected)
