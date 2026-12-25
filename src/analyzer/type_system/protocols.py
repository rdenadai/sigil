"""Validate protocol Self types and protocol conformance of classes and records."""

from __future__ import annotations

from typing import Any

from src.analyzer.core_methods import ARITHMETIC, DERIVED, SIGNATURES, core_signature
from src.analyzer.static_values import STATIC_METHODS
from src.analyzer.type_system.bounds import protocol_base
from src.analyzer.type_system.rows import is_row_type
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, RecordSymbol, persistent_arguments
from src.analyzer.types import (
    ClassType,
    EnumType,
    FunctionType,
    GenericType,
    OptionType,
    ProtocolType,
    RecordType,
    SemanticType,
    TypeParameterType,
    can_assign,
    UnknownType,
    is_json,
)
from src.parser.schema import ASTNode


class ProtocolConformanceMixin:
    """Check protocol members and whether a type conforms to a protocol."""

    def _protocol_self_type_in(self: Any, semantic_type: SemanticType) -> SemanticType | None:
        if isinstance(semantic_type, TypeParameterType) and semantic_type.name == "Self":
            return semantic_type
        if is_json(semantic_type):
            return None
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

    def _takes_self(self: Any, protocol: ProtocolSymbol | None) -> bool:
        """Report whether a method takes another `Self`: two values of a protocol can have different types."""
        methods = protocol.methods.values() if protocol is not None else ()
        return any(
            self._protocol_self_type_in(kind)
            for method in methods
            if isinstance(method.type, FunctionType)
            for kind in method.type.parameters[1:]
        )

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
        with_parents: bool = True,
    ) -> None:
        if isinstance(value_type, UnknownType):
            # The value already has an error of its own.
            return
        if is_row_type(protocol_type):
            self._validate_row_conformance(protocol_type, value_type, node)
            return
        actual_type = value_type.base if isinstance(value_type, GenericType) else value_type
        if with_parents and isinstance(actual_type, (ClassType, RecordType)):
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
            bound = GenericType(protocol_type, protocol_arguments) if protocol_arguments else protocol_type
            protocol = self._protocol_symbol(protocol_type.name)
            note = None
            if error_code == "E0304" and self._bound_covers(value_type, bound):
                if not self._takes_self(protocol):
                    return  # A protocol value has the members of its own protocol and of the parents.
                note = f"A method takes another 'Self', and two values of '{value_type}' can have different types"
            if protocol is not None and self._provides_protocol(protocol, value_type, protocol_arguments):
                if error_code == "E0304":
                    return  # A bound: the specialized code calls the operation of the type.
                self._reject_unboxed_value(bound, value_type, node)
            json_note, advice = self._json_conformance_problem(protocol, value_type)
            self._raise_error(
                f"Type '{value_type}' does not conform to protocol '{protocol_type.name}'",
                node,
                code=error_code,
                note=note or json_note,
                help=advice
                or (
                    f"Keep the {value_type} in a field of a record that has the fields of the protocol"
                    if isinstance(actual_type, EnumType) and getattr(protocol, "attributes", None)
                    else f"Provide a type that satisfies protocol '{protocol_type.name}'"
                ),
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
        for name in protocol_symbol.methods.keys() & DERIVED:
            self._require_derived(value_type, name, node, error_code)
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
        if (
            existing is not None
            and not isinstance(value_type, GenericType)
            and existing != implementation
            and protocol_symbol.type.name not in class_symbol.partial_protocols
        ):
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
        if protocol_symbol.is_bound_only or any(
            self._uses_identity(protocol_symbol, name, class_symbol) for name in protocol_symbol.methods
        ):
            return  # No value of the class has this type, so nothing needs a witness.
        self._record_implementation(class_symbol, protocol_symbol.type.name, value_type, implementation)
        if isinstance(value_type, GenericType):
            class_symbol.protocol_specializations.setdefault(protocol_symbol.type.name, {})[value_type.arguments] = (
                GenericType(
                    protocol_symbol.type,
                    protocol_arguments,
                    tuple((name, concrete_bindings[name]) for name in protocol_symbol.associated_types),
                )
            )

    def _record_implementation(
        self: Any, symbol: ClassSymbol | RecordSymbol, name: str, value_type: SemanticType, implementation: SemanticType
    ) -> None:
        """Keep the form of a protocol for the whole type, or note that only the checked specialization has it."""
        arguments = value_type.arguments if isinstance(value_type, GenericType) else ()
        whole = all(isinstance(kind, TypeParameterType) for kind in arguments) and len(set(arguments)) == len(arguments)
        if isinstance(value_type, GenericType) and whole:
            # A generic function names its own parameters: `Box[U]` as `Source[U]` is `Box[T]` as `Source[T]`.
            own = (TypeParameterType(parameter) for parameter in symbol.type_parameters)
            names = dict(zip((kind.name for kind in value_type.arguments), own, strict=True))
            implementation = self._substitute_type(implementation, names)
        known = symbol.protocol_implementations
        if isinstance(value_type, GenericType) and name in known and name not in symbol.partial_protocols:
            return  # The whole type has it already.
        if not whole:
            symbol.partial_protocols.add(name)
        else:
            symbol.partial_protocols.discard(name)
        known[name] = implementation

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
        symbol = None if isinstance(value_type, GenericType) else self._type_symbol(value_type)
        for parent in self._protocol_closure(applied)[1:]:
            name = protocol_base(parent).name  # type: ignore[union-attr]
            if symbol is not None and name not in symbol.partial_protocols:
                if symbol.protocol_implementations.get(name) == parent:
                    continue  # Checked already, for another child of this protocol.
            generic = isinstance(parent, GenericType)
            self._validate_protocol_conformance(
                protocol_base(parent),
                value_type,
                node,
                parent.arguments if generic else (),
                dict(parent.associated_bindings) if generic else {},
                error_code=error_code,
                with_parents=False,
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
        protocol = self._protocol_symbol(protocol_type.name)
        core = kind == "method" and name in SIGNATURES and core_signature(protocol.methods.get(name))
        return self._raise_error(
            f"Protocol '{protocol_type.name}' requires {kind} '{name}'",
            node,
            code=error_code,
            help=f"Declare `{SIGNATURES[name]}` in '{class_symbol.name}'"
            if core
            else f"Declare `{STATIC_METHODS[name][1]}` in '{class_symbol.name}'"
            if kind == "method" and name in STATIC_METHODS and protocol.methods[name].is_static
            else self._json_conformance_problem(protocol, class_symbol.type)[1],
        )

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
            if error_code == "E0304" and self._uses_identity(protocol_symbol, name, class_symbol):
                continue
            if name == "hash" and persistent_arguments(value_type) is not None:
                self._validate_hashable_key(value_type, node, use="Hashed value")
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
                for index, required in enumerate(method.type.parameters[1 : len(params)], start=1):  # type: ignore[attr-defined]
                    # An inherited method takes the base class where the protocol says `Self`, so it takes `Self` too.
                    if required == TypeParameterType("Self") and self._accepts_receiver(params[index], receiver):
                        params[index] = expected.parameters[index]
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
                    note=self._json_conformance_problem(protocol_symbol, class_symbol.type)[0],
                )

    def _accepts_receiver(self: Any, parameter: SemanticType, receiver: SemanticType) -> bool:
        base, own = (kind.base if isinstance(kind, GenericType) else kind for kind in (parameter, receiver))
        return isinstance(base, ClassType) and base.name != own.name and self._is_assignable(parameter, receiver)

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
            note, advice = (
                "default" in protocol_symbol.methods and self._static_problem(value_type, "default")
            ) or self._json_conformance_problem(protocol_symbol, value_type)
            self._raise_error(
                f"Record '{record_type.name}' cannot conform to protocol '{protocol_type.name}' with methods",
                node,
                code=error_code,
                note=note,
                help=advice,
            )
        # The code of a type parameter calls the function of the record. A witness has only the methods of a class.
        bound_only = protocol_symbol.methods.keys() & {*ARITHMETIC, "to_json"}
        if bound_only and error_code != "E0304":
            self._raise_error(
                f"A value of type {value_type} cannot become a value of protocol '{protocol_type.name}'",
                node,
                code=error_code,
                note="A protocol value has the 'to_json' of an object, and a record is none"
                if "to_json" in bound_only
                else "Two protocol values can have different types, so their protocol gives no arithmetic",
                help=f"Take the value with a type parameter: [T: {protocol_type.name}]",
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
        if (
            not bound_only and not protocol_symbol.is_bound_only
        ):  # No value of the record has such a type, so nothing needs a witness.
            self._record_implementation(record_symbol, protocol_symbol.type.name, value_type, implementation)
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
                (not compare_effects or (expected.effects, expected.pure) == (actual.effects, actual.pure))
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
