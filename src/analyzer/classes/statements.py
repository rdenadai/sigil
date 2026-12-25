"""Semantic visitors for class declarations and members."""

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import replace

from src.analyzer.base import BEFORE_OBJECT_HELP, STATIC_HELP, AnalyzerBase
from src.analyzer.core_methods import ARITHMETIC, RETURNS, core_signature, is_clone_override, is_core_method
from src.analyzer.ownership import finished_parameter
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.type_system.bounds import bound_text
from src.analyzer.place_help import place_help
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    NONE,
    OptionType,
    SemanticType,
    TypeParameterType,
)
from src.lexer.token import TokenAnnotationTypes
from src.parser.generics import type_place
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType


class ClassStatementAnalyzerMixin(AnalyzerBase):
    def _visit_ClassDeclaration(self, node: ASTNode) -> None:
        class_symbol = self.current_scope.lookup(node.value)
        if not isinstance(class_symbol, ClassSymbol):
            class_type = ClassType(node.value)
            class_symbol = ClassSymbol(node.value, class_type)
            self.current_scope.define(node.value, class_symbol)
        class_symbol.bases = tuple(node.metadata.get("bases", ()))
        class_symbol.is_abstract = bool(node.metadata.get("is_abstract", False))
        with self._class_scope(class_symbol):
            self._declare_static_fields(node, class_symbol)  # type: ignore[attr-defined]
            self._check_static_names(node, class_symbol)  # type: ignore[attr-defined]
            methods = [member for member in node.children if member.type == ASTType.CLASS_METHOD]
            self._check_member_names(node, class_symbol)
            self._visit_attributes(node, class_symbol)
            # A method body may call any method of the class, so every signature comes before the first body.
            for member in methods:
                if id(member) not in self._declared_methods:
                    self._declare_method(member, class_symbol)
            for member in methods:
                if member.value.fn.name == "new":
                    self._check_constructor(member, class_symbol)
            self._check_hash_method(class_symbol)  # type: ignore[attr-defined]
            self._check_clone_method(class_symbol, node)  # type: ignore[attr-defined]
            self._check_derived_fields(node, class_symbol)  # type: ignore[attr-defined]
            for member in methods:
                if "derived" in member.metadata and id(class_symbol) in self._failed_derives:
                    continue  # It reads a field that has an error.
                self._visit_ClassMethod(member, class_symbol)
        self._record_type(node, class_symbol.type)

    def _check_member_names(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """A field and a method share the names of a class and of its bases, as `item.name` finds only one of them."""
        members: dict[str, ASTNode] = {}
        for member in node.children:
            if member.type not in {ASTType.CLASS_ATTRIBUTE, ASTType.CLASS_METHOD}:
                continue
            is_method = member.type == ASTType.CLASS_METHOD
            name = member.value.fn.name if is_method else member.value.name
            if name in members:
                noun = "Member" if members[name].type != member.type else "Method" if is_method else "Field"
                self._raise_error(f"{noun} '{name}' already declared", member, code="E0360")
            members[name] = member
        owners = [owner for name in class_symbol.mro[1:] if (owner := class_symbol.owner(name)) is not None]
        for name, member in members.items():
            for base in owners:
                if name in (base.attributes if member.type == ASTType.CLASS_METHOD else base.methods):
                    self._raise_error(f"Member '{name}' hides a member of '{base.name}'", member, code="E0377")
        for first in owners:
            for second in owners:
                for name in sorted(first.attributes.keys() & second.methods.keys() if first is not second else ()):
                    self._raise_error(
                        f"'{name}' is a field of '{first.name}' and a method of '{second.name}'", node, code="E0377"
                    )

    def _visit_attributes(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Analyze the fields in order. An initializer runs before the fields below it hold a value."""
        declared = class_symbol.methods
        class_symbol.attributes = {}
        class_symbol.methods = {name: method for name, method in declared.items() if name == "new"}
        above: dict[str, ASTNode] = {}
        own = {
            member.value.fn.name if member.type == ASTType.CLASS_METHOD else member.value.name
            for member in node.children
            if member.type in {ASTType.CLASS_ATTRIBUTE, ASTType.CLASS_METHOD}
        }
        try:
            for member in node.children:
                if member.type == ASTType.CLASS_ATTRIBUTE:
                    self._visit_ClassAttribute(member, class_symbol)
                    self._check_initializer_methods(member, above, own)
                    above[member.value.name] = member
                elif member.type == ASTType.CLASS_METHOD:
                    name = member.value.fn.name
                    above[name] = member
                    if name in declared:
                        class_symbol.methods[name] = declared[name]
        finally:
            class_symbol.methods = declared

    def _check_initializer_methods(self, field: ASTNode, above: dict[str, ASTNode], own: set[str]) -> None:
        """Reject an initializer whose method uses, directly or through others, a member that follows the field."""
        pending = self._self_members(field)
        checked = set()
        while pending:
            name = pending.pop()
            if name in checked or name not in above or above[name].type != ASTType.CLASS_METHOD:
                continue
            checked.add(name)
            used = self._self_members(above[name])
            for later in used:
                if later in own and later not in above:
                    self._raise_error(
                        f"Field '{field.value.name}' calls '{name}', which uses '{later}', declared after the field",
                        field,
                        code="E0367",
                        help=f"Declare '{later}' above the field, or set the field in the constructor",
                    )
            pending.extend(used)

    def _self_members(self, member: ASTNode) -> list[str]:
        return [
            str(item.children[0].value)
            for item in self._run_nodes(member.children, lambdas=True)  # type: ignore[attr-defined]
            if item.type == ASTType.CLASS_MEMBER_ACCESS and item.value == "self" and item.children
        ]

    @contextmanager
    def _class_scope(self, class_symbol: ClassSymbol) -> Iterator[None]:
        """Analyze the members of a class. An error leaves its scope, or later declarations would run inside it."""
        previous_scope = self.current_scope
        saved_type_parameters = self._type_parameters.copy()
        self._class_stack.append(class_symbol)
        self._enter_scope()
        self._push_type_parameters(class_symbol.type_parameters)
        try:
            for name in class_symbol.type_parameters:
                self.current_scope.define(name, VariableSymbol(name, self._lookup_type_parameter(name)))
            self_type = (
                GenericType(
                    class_symbol.type,
                    tuple(TypeParameterType(name) for name in class_symbol.type_parameters),
                )
                if class_symbol.type_parameters
                else class_symbol.type
            )
            self.current_scope.define("self", VariableSymbol("self", self_type, is_mutable=True, is_initialized=True))
            yield
        finally:
            self._leave_scope(previous_scope)
            self._type_parameters = saved_type_parameters
            self._class_stack.pop()

    def _declare_classes(self, body: list[ASTNode]) -> None:
        """Declare the members of every class, so that code can use a class that follows it.

        A class with an error stays incomplete here: its own visit declares it again and reports the error.
        """
        classes = []
        for node in map(self._decorated_declaration, body):  # type: ignore[attr-defined]
            symbol = self.current_scope.lookup(node.value) if node.type == ASTType.CLASS_DECLARATION else None
            if isinstance(symbol, ClassSymbol):
                classes.append((symbol, node))
        self._signature_constants = self._top_level_compile_time_values
        # A method is checked against the methods it overrides: a base has a shorter resolution order.
        for symbol, node in sorted(classes, key=lambda item: len(item[0].mro)):
            try:
                with self._class_scope(symbol):
                    self._declare_static_fields(node, symbol)  # type: ignore[attr-defined]
                    for member in node.children:
                        if member.type == ASTType.CLASS_ATTRIBUTE:
                            self._declare_attribute(member, symbol)
                    for member in node.children:
                        if member.type == ASTType.CLASS_METHOD:
                            self._declare_method(member, symbol)
            except SemanticError:
                continue
        self._signature_constants = None

    @contextmanager
    def _protocol_scope(self, node: ASTNode) -> Iterator[None]:
        """Resolve types as the members of a protocol see them: `Self`, its parameters and its associated types."""
        previous = self._protocol_self_type, self._protocol_associated_types
        self._protocol_self_type = TypeParameterType("Self")
        self._protocol_associated_types = tuple(
            member.value.name for member in node.children if member.type == ASTType.PROTOCOL_ASSOCIATED_TYPE
        )
        self._push_type_parameters(node.value.type_parameters, node.value.type_parameter_bounds)
        try:
            yield
        finally:
            self._pop_type_parameters()
            self._protocol_self_type, self._protocol_associated_types = previous

    def _declare_protocols(self, body: list[ASTNode]) -> None:
        """Declare the members of every protocol, so that code can use a protocol that follows it.

        A protocol with an error stays incomplete here: its own visit declares it again and reports the error.
        """
        self._signature_constants = self._top_level_compile_time_values
        for node in body:
            protocol = self.current_scope.lookup(node.value.name) if node.type == ASTType.PROTOCOL_DECLARATION else None
            if isinstance(protocol, ProtocolSymbol):
                try:
                    self._declare_protocol(node, protocol)
                except SemanticError:
                    continue
        self._signature_constants = None

    def _declare_protocol(self, node: ASTNode, protocol: ProtocolSymbol) -> None:
        """Register the fields and the method signatures of a protocol, without analyzing the default arguments."""
        with self._protocol_scope(node):
            duplicate_names = set(self._protocol_associated_types) & set(node.value.type_parameters)
            if duplicate_names:
                self._raise_error(
                    f"Protocol '{protocol.name}' associated type conflicts with type parameter "
                    f"'{next(iter(duplicate_names))}'",
                    node,
                    code="E0360",
                )
            protocol.attributes, protocol.methods = {}, {}
            self._inherit_protocol_members(protocol, node)  # type: ignore[attr-defined]
            self._protocol_associated_types = protocol.associated_types
            for member in node.children:
                if member.type == ASTType.PROTOCOL_FIELD:
                    declaration = member.value
                    field_type = (
                        self._type_from_ast(declaration.declared_type)
                        if declaration.declared_type is not None
                        else self._annotation_type(
                            declaration.attr_type, declaration.type_name, type_place(declaration, member)
                        )
                    )
                    self._validate_protocol_self_type(
                        protocol.name, "field", declaration.name, field_type, allow_direct_self=False, node=member
                    )
                    self._reject_static_protocol_types((field_type,), type_place(declaration, member))  # type: ignore[attr-defined]
                    field = VariableSymbol(declaration.name, field_type, is_mutable=True)
                    self._check_same_requirement(protocol, declaration.name, field, member, "its own body")  # type: ignore[attr-defined]
                    protocol.attributes[declaration.name] = field
                elif member.type == ASTType.PROTOCOL_METHOD:
                    self._declare_protocol_method(member, protocol)
        self._declared_protocols.add(id(node))

    def _declare_protocol_method(self, member: ASTNode, protocol: ProtocolSymbol) -> None:
        function = member.value.fn
        self._validate_effect_names(member, function.effects)
        self._validate_async_declaration(function, member)  # type: ignore[attr-defined]
        parameters = tuple(
            TypeParameterType("Self")
            if parameter.name == "self"
            else (
                self._type_from_ast(parameter.declared_type)
                if parameter.declared_type is not None
                else self._annotation_type(parameter.value, parameter.type_name, type_place(parameter, member))
            )
            for parameter in function.params
        )
        returns = self._task_returns(  # type: ignore[attr-defined]
            function,
            self._type_from_ast(function.return_type_node)
            if function.return_type_node is not None
            else self._annotation_type(function.return_type, function.return_type_name, type_place(function, member)),
        )
        signature = FunctionType(
            function.name,
            parameters,
            returns,
            tuple(parameter.name for parameter in function.params),
            tuple(parameter.default for parameter in function.params),
            self._canonical_effects(function.effects),
            self._method_effects.get(id(function), (frozenset(), ()))[1],
            function.is_pure,
        )
        for declared, kind in zip((*function.params, function), (*parameters, returns), strict=True):
            self._reject_static_protocol_types((kind,), type_place(declared, member))  # type: ignore[attr-defined]
        if member.value.is_static and function.effects:
            self._raise_error(
                f"Static requirement '{function.name}' cannot perform effects",
                member,
                code="E0386",
                help="Require an instance method, or pass the value in",
            )
        if not member.value.is_static:
            self._validate_protocol_method_self_types(protocol.name, function.name, signature, node=member)
        inherited = protocol.methods.get(function.name)
        if inherited is not None and getattr(inherited.type, "pure", False):
            # The parent asks for a pure method, whatever its child writes.
            signature = replace(signature, pure=True)
        method = FunctionSymbol(function.name, signature, declaration=member, is_static=member.value.is_static)
        self._reject_finishing_operation(method, core_signature(method), member)  # type: ignore[attr-defined]
        self._check_same_requirement(protocol, function.name, method, member, "its own body")  # type: ignore[attr-defined]
        protocol.methods[function.name] = method

    def _visit_ProtocolDeclaration(self, node: ASTNode) -> None:
        protocol = self.current_scope.lookup(node.value.name)
        if not isinstance(protocol, ProtocolSymbol):
            self._raise_error(f"Protocol '{node.value.name}' already declared", node, code="E0360")
        if id(node) not in self._declared_protocols:
            self._declare_protocol(node, protocol)
        with self._protocol_scope(node):
            for member in node.children:
                if member.type == ASTType.PROTOCOL_METHOD:
                    self._visit_protocol_defaults(member.value.fn, protocol.methods[member.value.fn.name])

    def _visit_protocol_defaults(self, function: ASTFunctionDeclaration, method: FunctionSymbol) -> None:
        """Analyze the default arguments of a protocol method."""
        assert isinstance(method.type, FunctionType)
        previous_scope = self.current_scope
        previous_collecting = self._collecting_default_effects
        previous_handlers = self._effect_handlers
        self._enter_scope()
        self._effect_handlers = []
        default_effects = []
        try:
            for parameter, parameter_type in zip(function.params, method.type.parameters, strict=True):
                if parameter.default is not None:
                    self._inferred_effects.append(set())
                    self._collecting_default_effects = True
                    try:
                        default = self._visit_declared(parameter.default, parameter_type)
                    finally:
                        default_effects.append(frozenset(self._inferred_effects.pop()))
                    self._contextualize_literal(default, parameter_type)  # type: ignore[attr-defined]
                    default_type = self._placed_type(default, parameter_type)  # type: ignore[attr-defined]
                    if not self._is_assignable(parameter_type, default_type, parameter.default):
                        self._raise_error(
                            f"Default for parameter '{parameter.name}' expects {parameter_type}, "
                            f"got {self._node_type(default)}",
                            parameter.default,
                            TypeMismatchError,
                            code="E0300",
                            help=place_help(default, default_type, parameter_type, None),
                        )
                    self._convert_storage(default, parameter_type)
                else:
                    default_effects.append(frozenset())
                self.current_scope.define(
                    parameter.name, VariableSymbol(parameter.name, parameter_type, is_initialized=True)
                )
        finally:
            self._collecting_default_effects = previous_collecting
            self._effect_handlers = previous_handlers
            self._leave_scope(previous_scope)
        method.type = replace(method.type, default_effects=tuple(default_effects))

    def _record_implicit_protocol_implementations(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        scope = self.current_scope.enclosing_scope or self.current_scope
        # A check may name a core protocol for the first time, which adds it to the scope.
        for protocol in list(scope.symbols.values()):
            if not isinstance(protocol, ProtocolSymbol) or protocol.type_parameters or protocol.is_bound_only:
                continue
            if "to_string" in protocol.methods and self._uses_default_text(protocol, "to_string", class_symbol):  # type: ignore[attr-defined]
                continue  # A conversion to the protocol asks for the witness.
            bindings: dict[str, SemanticType] = {}
            if protocol.associated_types:
                try:
                    self._infer_implemented_associated_types(protocol, class_symbol, node, bindings)
                except SemanticError:
                    continue
                if any(name not in bindings for name in protocol.associated_types):
                    continue
            try:
                self._validate_protocol_conformance(protocol.type, class_symbol.type, node, (), bindings)
            except SemanticError:
                continue
            implementation = (
                GenericType(protocol.type, (), tuple((name, bindings[name]) for name in protocol.associated_types))
                if protocol.associated_types
                else protocol.type
            )
            class_symbol.protocol_implementations.setdefault(protocol.type.name, implementation)

    def _infer_implemented_associated_types(
        self,
        protocol: ProtocolSymbol,
        class_symbol: ClassSymbol,
        node: ASTNode,
        bindings: dict[str, SemanticType],
        *,
        error_code: str = "E0373",
    ) -> None:
        receiver_type = (
            GenericType(
                class_symbol.type,
                tuple(TypeParameterType(name) for name in class_symbol.type_parameters),
            )
            if class_symbol.type_parameters
            else class_symbol.type
        )
        for name, requirement in protocol.attributes.items():
            actual = self._class_member(class_symbol, name, "attributes")
            if actual is not None:
                owner = self._member_owner(class_symbol, name, "attributes")
                actual_type = self._substitute_type(
                    actual.type, self._base_type_bindings(class_symbol, owner, receiver_type)
                )
                self._infer_type_arguments(requirement.type, actual_type, bindings, node, error_code=error_code)
        for name, requirement in protocol.methods.items():
            actual = self._class_member(class_symbol, name, "methods")
            if actual is not None:
                owner = self._member_owner(class_symbol, name, "methods")
                actual_type = self._substitute_type(
                    actual.type, self._base_type_bindings(class_symbol, owner, receiver_type)
                )
                if actual.declaration is not None and actual.declaration.value.fn.params:
                    parameters = list(actual_type.parameters)
                    if actual.declaration.value.fn.params[0].name == "self":
                        parameters[0] = class_symbol.type
                    actual_type = FunctionType(
                        actual_type.name,
                        tuple(parameters),
                        actual_type.returns,
                        actual_type.parameter_names,
                        actual_type.defaults,
                        actual_type.effects,
                    )
                self._infer_type_arguments(requirement.type, actual_type, bindings, node, error_code=error_code)

    def _class_member(self, class_symbol: ClassSymbol, name: str, kind: str):
        for owner_name in (class_symbol.name,) + class_symbol.mro[1:]:
            owner = class_symbol if owner_name == class_symbol.name else class_symbol.owner(owner_name)
            if isinstance(owner, ClassSymbol) and name in getattr(owner, kind):
                return getattr(owner, kind)[name]
        return None

    def _member_owner(self, class_symbol: ClassSymbol, name: str, kind: str) -> str:
        for owner_name in (class_symbol.name,) + class_symbol.mro[1:]:
            owner = class_symbol if owner_name == class_symbol.name else class_symbol.owner(owner_name)
            if isinstance(owner, ClassSymbol) and name in getattr(owner, kind):
                return owner_name
        return class_symbol.name

    def _attribute_type(self, node: ASTNode) -> SemanticType:
        declaration = node.value
        if declaration.declared_type is not None:
            return self._type_from_ast(declaration.declared_type)
        if declaration.type_name:
            return self._validate_named_type(declaration.type_name, type_place(declaration, node))
        return self._annotation_type(declaration.attr_type, declaration.type_name, type_place(declaration, node))

    def _declare_attribute(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Register a class attribute without analyzing its initializer."""
        declaration = node.value
        value = node.children[0] if node.children else None
        class_symbol.attributes[declaration.name] = VariableSymbol(
            declaration.name,
            self._attribute_type(node),
            is_mutable=not declaration.is_const,
            is_const=declaration.is_const,
            is_initialized=value is not None and not (value.type == ASTType.NONE_LITERAL and value.token is None),
            is_pub=declaration.is_pub,
            initializer_effects=(
                self._pending_initializer_effects(value) if value is not None else frozenset()  # type: ignore[attr-defined]
            ),
        )

    def _visit_ClassAttribute(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Analyze and register a class attribute."""
        declaration = node.value
        attr_type = self._attribute_type(node)
        if attr_type == NONE and declaration.declared_type is None and node.children[0].token is None:
            self._raise_error(
                f"Class field '{declaration.name}' requires a type",
                node,
                TypeMismatchError,
                code="E0373",
                help=f"Declare its type, as in `{declaration.name}: int32`",
            )
        value, initializer_effects = (
            self._capture_initializer_effects(node.children[0], attr_type) if node.children else (None, frozenset())
        )
        synthetic_none = value is not None and value.type == ASTType.NONE_LITERAL and value.token is None
        value_type = self._node_type(value) if value is not None else NONE
        expected_type = attr_type
        if isinstance(attr_type, OptionType) and not synthetic_none and not isinstance(value_type, OptionType):
            expected_type = attr_type.inner
        if value is not None and value.type == ASTType.NONE_LITERAL and isinstance(attr_type, OptionType):
            self._record_type(value, attr_type)
            value_type = expected_type = attr_type
        elif value is not None and not synthetic_none:
            self._contextualize_literal(value, expected_type)  # type: ignore[attr-defined]
            value_type = self._placed_type(value, expected_type)  # type: ignore[attr-defined]
        if value is not None and not synthetic_none and not self._is_assignable(expected_type, value_type, node):
            self._raise_error(
                f"Cannot assign {self._node_type(value)} to {attr_type}",
                node,
                TypeMismatchError,
                code="E0300",
                help=place_help(value, value_type, attr_type, f"Provide a value of type {attr_type}"),
            )
        if value is not None and not synthetic_none:
            if (
                value.type in {ASTType.SET_LITERAL, ASTType.LIST_LITERAL, ASTType.MAP_LITERAL, ASTType.ARRAY_LITERAL}
                and not value.children
                and isinstance(attr_type, (ArrayType, CollectionType, MapType))
            ):
                self._record_type(value, attr_type)
            self._convert_storage(value, attr_type)
        bases = class_symbol.base_symbols.values()
        inherited = next(
            (base.attributes[declaration.name] for base in bases if declaration.name in base.attributes), None
        )
        if inherited is not None and inherited.type != attr_type:
            self._raise_error(f"Class field '{declaration.name}' changes inherited field type", node, code="E0377")
        class_symbol.attributes[declaration.name] = VariableSymbol(
            declaration.name,
            attr_type,
            value=value.value if value is not None else None,
            is_mutable=not declaration.is_const,
            is_const=declaration.is_const,
            is_initialized=value is not None and not synthetic_none,
            is_pub=declaration.is_pub,
            initializer_effects=initializer_effects,
        )
        self._record_type(node, attr_type)

    def _check_constructor(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Check the parameters of `new` against the fields, once other code can see every method of the class."""
        signature = class_symbol.methods["new"].type
        assert isinstance(signature, FunctionType)
        parameters = signature.parameters
        parameters_by_name = {
            param.name: parameter_type for param, parameter_type in zip(node.value.fn.params, parameters, strict=True)
        }
        for field_name, field in class_symbol.attributes.items():
            if isinstance(field.type, OptionType) or field.is_initialized:
                continue
            parameter_type = parameters_by_name.get(field_name)
            if parameter_type is None:
                self._raise_error(f"Constructor 'new' requires parameter '{field_name}'", node, code="E0378")
            if parameter_type != field.type:
                self._raise_error(
                    f"Constructor parameter '{field_name}' expects {field.type}, got {parameter_type}",
                    node,
                    TypeMismatchError,
                    code="E0300",
                )
        if any(self._contains_unknown(parameter_type) for parameter_type in parameters):
            self._raise_error("Constructor 'new' has an unknown parameter type", node, code="E0361")

    def _declare_method(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Check a method signature and register it in its class."""
        function = node.value.fn
        self._validate_effect_names(node, function.effects)
        if function.name == "new" and node.value.is_static:
            self._raise_error("Constructor 'new' cannot be static", node, code="E0378")
        method_parameters = self._distinct_type_parameters(
            self._type_parameter_names(function.type_parameters, node), class_symbol.type_parameters
        )
        function.type_parameters = method_parameters
        self._push_type_parameters(
            tuple(class_symbol.type_parameters) + method_parameters,
            (*class_symbol.type_parameter_bounds, *function.type_parameter_bounds),
        )
        class_self_type = (
            GenericType(
                class_symbol.type,
                tuple(TypeParameterType(name) for name in class_symbol.type_parameters),
            )
            if class_symbol.type_parameters
            else class_symbol.type
        )
        parameters = tuple(
            class_self_type
            if param.name == "self" or param.type_name == "Self"
            else self._type_from_ast(param.declared_type)
            if param.declared_type is not None
            else self._annotation_type(param.value, param.type_name, type_place(param, node))
            for param in function.params
        )
        self._validate_async_declaration(function, node)  # type: ignore[attr-defined]
        returns = self._task_returns(  # type: ignore[attr-defined]
            function,
            self._type_from_ast(function.return_type_node)
            if function.return_type_node is not None
            else self._annotation_type(function.return_type, function.return_type_name, type_place(function, node)),
        )
        if function.name == "new":
            if (
                function.return_type_node is None
                and function.return_type_name is None
                and function.return_type == TokenAnnotationTypes.NONE
                or function.return_type_name == "Self"
            ):
                returns = class_self_type
            elif returns != class_self_type:
                self._raise_error("Constructor 'new' must return its class type", node, code="E0378")
        inferred, default_effects = self._method_effects.get(id(function), (frozenset(), ()))
        symbol = FunctionSymbol(
            function.name,
            FunctionType(
                function.name,
                parameters,
                returns,
                tuple(param.name for param in function.params),
                tuple(param.default for param in function.params),
                self._canonical_effects(function.effects) | inferred,
                default_effects,
                function.is_pure,
            ),
            declaration=node,
            is_static=node.value.is_static,
            is_abstract=node.value.is_abstract,
            type_parameters=method_parameters,
            type_parameter_bounds=function.type_parameter_bounds,
            is_pub=node.value.is_pub,
        )
        self._validate_type_parameter_bound_names(symbol, node)
        if node.value.is_abstract_stub and not class_symbol.is_abstract:
            self._raise_error("Bodyless methods are only valid in abstract classes", node, code="E0377")
        if symbol.is_abstract:
            if symbol.is_static:
                self._raise_error("Abstract methods cannot be static", node, code="E0377")
            if function.name == "new":
                self._raise_error("Constructor 'new' cannot be abstract", node, code="E0378")
        inherited_methods = self._inherited_methods(class_symbol, function.name)
        for base_name, inherited in inherited_methods:
            if inherited.is_static != symbol.is_static:
                self._raise_error(f"Override '{function.name}' changes static dispatch", node, code="E0377")
            inherited_signature = self._inherited_signature(class_symbol, base_name, inherited, symbol)
            if function.name != "new" and not symbol.type.effects <= inherited_signature.effects:
                self._raise_error(f"Override '{function.name}' adds effects to base method", node, code="E0375")
            inherited_parameters = (
                inherited_signature.parameters if inherited.is_static else inherited_signature.parameters[1:]
            )
            overriding_parameters = symbol.type.parameters if symbol.is_static else symbol.type.parameters[1:]
            if function.name != "new" and (
                len(inherited.type_parameters) != len(symbol.type_parameters)
                or tuple(map(bound_text, inherited.type_parameter_bounds))
                != tuple(map(bound_text, symbol.type_parameter_bounds))
                or inherited_parameters != overriding_parameters
                or inherited_signature.returns != symbol.type.returns
                and not is_clone_override(class_symbol, symbol, inherited)
                or inherited_signature.parameter_names[1 if not inherited.is_static else 0 :]
                != symbol.type.parameter_names[1 if not symbol.is_static else 0 :]
            ):
                self._raise_error(
                    f"Override '{function.name}' has incompatible signature",
                    node,
                    code="E0377",
                    note=f"The method of '{base_name}' takes ({', '.join(map(str, inherited_parameters))}) "
                    f"and returns {inherited_signature.returns}",
                )
        if function.name != "new" and node.value.is_override != bool(inherited_methods):
            message = (
                f"Method '{function.name}' overrides an inherited method and requires 'override'"
                if inherited_methods
                else f"'override' is only valid on a method that overrides an inherited method; '{function.name}' does not"
            )
            self._raise_error(message, node, code="E0377")
        if finished_parameter(symbol) and inherited_methods:
            if not any(finished_parameter(inherited) for _, inherited in inherited_methods):
                self._raise_error(
                    f"Override '{function.name}' has @finishes, and the method that it replaces does not",
                    node,
                    code="E0377",
                    help=f"Mark '{function.name}' in the base class; every override then ends the object",
                )
        self._reject_finishing_operation(  # type: ignore[attr-defined]
            symbol, function.name in RETURNS and is_core_method(class_symbol, symbol), node
        )
        class_symbol.methods[function.name] = symbol
        # An abstract method has no body whose visit would check its types again.
        if not symbol.is_abstract:
            self._declared_methods.add(id(node))
        self._pop_type_parameters()

    def _inherited_signature(
        self, class_symbol: ClassSymbol, base_name: str, inherited: FunctionSymbol, method: FunctionSymbol
    ) -> FunctionType:
        """Return the type of an inherited method as the class sees it, with the type parameters of its own method."""
        names = zip(inherited.type_parameters, map(TypeParameterType, method.type_parameters), strict=False)
        return self._substitute_type(
            inherited.type, {**self._base_type_bindings(class_symbol, base_name), **dict(names)}
        )

    def _inherited_methods(self, class_symbol: ClassSymbol, name: str) -> list[tuple[str, FunctionSymbol]]:
        """Return each base class, nearest first, that declares the method ``name``."""
        bases = (
            (base_name, class_symbol.owner(base_name))
            for base_name in (class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases)
        )
        return [
            (base_name, base.methods[name])
            for base_name, base in bases
            if isinstance(base, ClassSymbol) and name in base.methods
        ]

    def _visit_ClassMethod(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Analyze the body of a method that `_declare_method` registered."""
        function = node.value.fn
        symbol = class_symbol.methods[function.name]
        if symbol.is_abstract:
            return
        self._push_type_parameters(tuple(class_symbol.type_parameters) + symbol.type_parameters)
        method_node = ASTNode(
            type=ASTType.FUNCTION_DECLARATION, value=function, children=node.children, token=node.token
        )
        self._writing_derived = "derived" in node.metadata
        if function.name in ARITHMETIC and self._writing_derived and class_symbol.type_parameters:
            self._derived_bound = self._core_symbol(node.metadata["derived"])  # type: ignore[attr-defined]
        try:
            help = BEFORE_OBJECT_HELP if "before_object" in node.metadata else STATIC_HELP
            with self._without_object(help) if node.value.is_static else nullcontext():
                self._visit_function_body(method_node)
        finally:
            self._writing_derived = False
            self._derived_bound = None
        if "generator_element" in method_node.metadata:
            node.metadata["generator_element"] = method_node.metadata["generator_element"]
        inherited = self._inherited_methods(class_symbol, function.name)
        if function.name != "new" and inherited and not symbol.type.effects <= inherited[-1][1].type.effects:
            self._raise_error(f"Override '{function.name}' adds effects to base method", node, code="E0375")
        self._pop_type_parameters()
