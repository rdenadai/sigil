"""Semantic analysis for member access and class member resolution."""

from __future__ import annotations

from typing import Any

from src.analyzer.renamed_names import old_code_help, renamed_member_help
from src.analyzer.expressions.builtin_members import BuiltinMemberAnalyzerMixin, add_absent_fallback, is_only_key
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import (
    AliasSymbol,
    ClassSymbol,
    FunctionSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    EnumSymbol,
    RecordSymbol,
    RefinementSymbol,
    VariableSymbol,
    module_codegen_prefix,
    qualified_codegen_name,
)
from src.analyzer.standard import FLOAT_MODULES
from src.analyzer.types import (
    EntryType,
    EnumType,
    FunctionType,
    GenericType,
    JunctionType,
    OptionType,
    ProtocolType,
    RecordType,
    SemanticType,
    STRING,
    TypeParameterType,
    UnknownType,
)
from src.lexer import TokenIdentifier
from src.parser.schema import ASTNode, ASTType
from src.analyzer.type_system.bounds import protocol_bindings
from src.analyzer.type_system.rows import is_row_type


def _field_call_advice(name: str, attribute: VariableSymbol | None) -> str | None:
    """Explain a call of a field as if it were a method."""
    if attribute is None:
        return None
    advice = f"'{name}' is a field, not a method"
    if isinstance(attribute.type, FunctionType):
        advice += f". To call its function, name it first: `let {name} = ...`"
    return advice


class MemberExpressionAnalyzerMixin(BuiltinMemberAnalyzerMixin):
    """Resolve module, protocol, record, class, collection, and map members."""

    _called_methods: dict[int, Any]
    # What MethodValueAnalyzerMixin reads when a member is no field
    _names_generic_method: Any
    _read_builtin_method: Any
    _read_class_method: Any
    _read_protocol_method: Any

    def _visit_ClassMemberAccess(self, node: ASTNode) -> ASTNode:
        """Analyze member access, calls, and super dispatch."""
        if node.value == "super" and self._class_stack:
            if self.current_scope.lookup("self") is None:
                self._raise_undefined(node)  # type: ignore[attr-defined]
            current = self._class_stack[-1]
            member = node.children[0] if node.children else None
            if not current.bases or member is None:
                self._raise_error("super is only valid inside a derived class", node, code="E0371")
            assert member is not None
            inherited = self._inherited_methods(current, str(member.value))  # type: ignore[attr-defined]
            if not inherited or member.type != ASTType.CALL_EXPRESSION:
                self._raise_error(f"Unknown super member '{member.value}'", member, code="E0362")
            owner, method = inherited[0]
            if method.name == "new":
                self._raise_error("Constructor 'new' must be called on its class", member, code="E0368")  # type: ignore[attr-defined]
            if method.is_static:
                self._raise_error(f"Static method '{member.value}' must be called on its class", member, code="E0368")
            if method.is_abstract:
                self._raise_error(
                    f"super method '{member.value}' is abstract in '{owner}'",
                    member,
                    code="E0377",
                    help="Call a method that has a body",
                )
            bindings = self._base_type_bindings(current, owner)  # type: ignore[attr-defined]
            signature, own = self._call_instance(method.type, method)  # type: ignore[attr-defined]
            signature = self._substitute_type(signature, bindings)
            if bindings and any(signature.defaults):
                member.metadata["default_type_substitutions"] = bindings
            self._validate_class_member_visibility(current, str(member.value), method, member, "method")  # type: ignore[arg-type]
            member.metadata["resolved_method_owner"] = owner
            member.metadata["super_class"] = current.unique_name  # the class whose order has this owner
            self._called_methods[id(member)] = method
            if method.type_parameters:
                self._visit_call_arguments(member, self._explicit_signature(member, signature, own), method, own)  # type: ignore[attr-defined]
                signature = self._specialize_call(member, signature, method, own, receiver_bindings=bindings)  # type: ignore[attr-defined]
            elif bindings:
                member.metadata["specialized_signature"] = signature
            self._check_call(member, signature, bound=True)  # type: ignore[attr-defined]
            self._check_contract_call(member, method)  # type: ignore[attr-defined]
            self._check_effects(signature.effects, member)  # type: ignore[attr-defined]
            self._record_type(member, signature.returns)  # type: ignore[attr-defined]
            self._record_type(node, signature.returns)  # type: ignore[attr-defined]
            return node
        receiver = None if "receiver_type" in node.metadata else self.current_scope.lookup(str(node.value))
        if (receiver is None or isinstance(receiver.type, TypeParameterType)) and self._names_type_parameter(
            node, receiver
        ):
            return self._visit_static_requirement(node)
        if receiver is None and "receiver_type" not in node.metadata and (kind := self._named_type(node)) is not None:  # type: ignore[attr-defined]
            return self._visit_static_value(node, node.children[0], kind)  # type: ignore[attr-defined]
        if receiver is None and "receiver_type" not in node.metadata:
            if node.value == "ptr" and "type_arguments" in node.metadata:
                self._raise_error(
                    "ptr[T] has no static members",
                    node,
                    code="E0362",
                    help="Write `ptr[T]()` for a null pointer and `pointer.is_null()` to test one",
                )
            self._raise_undefined(node)  # type: ignore[attr-defined]
        if isinstance(receiver, VariableSymbol):
            key = "resolved_receiver_symbol" if receiver.codegen_name else "resolved_local_receiver"
            node.metadata[key] = receiver
        if isinstance(receiver, ModuleSymbol):
            return self._visit_module_member_access(node, receiver)
        if isinstance(receiver, RefinementSymbol) and node.children:
            return self._visit_refinement_member(node, node.children[0], receiver)  # type: ignore[attr-defined]
        if isinstance(receiver, RecordSymbol) and node.children and "receiver_type" not in node.metadata:
            return self._visit_static_value(node, node.children[0], self._named_record(node, receiver))  # type: ignore[attr-defined]
        if isinstance(receiver, EnumSymbol) and node.children:
            return self._visit_variant_access(node, receiver, node.children[0], str(node.value))  # type: ignore[attr-defined]
        if isinstance(receiver, ClassSymbol) and self._becomes_constructor_call(node, receiver):  # type: ignore[attr-defined]
            return self._visit_CallExpression(node)  # type: ignore[attr-defined]
        if isinstance(receiver, ClassSymbol) and node.value != "self" and node.children:
            namespace = self._static_field_namespace(receiver, node.children[0])  # type: ignore[attr-defined]
            if namespace is not None:
                self._static_receiver_type(node, receiver)  # type: ignore[attr-defined]
                return self._visit_module_member_access(node, namespace)
        if node.children and node.children[0].type != ASTType.CALL_EXPRESSION:
            if node.children[0].metadata.get("type_arguments") and not self._names_generic_method(node, receiver):
                self._raise_error("Type arguments require a function", node.children[0], code="E0372")  # type: ignore[attr-defined]
        receiver_type: Any = node.metadata.get("receiver_type")
        if receiver_type is None:
            if isinstance(receiver, ClassSymbol) and node.value != "self":
                receiver_type = self._static_receiver_type(node, receiver)  # type: ignore[attr-defined]
            elif "type_arguments" in node.metadata:
                self._raise_error(f"Type arguments require a class, but '{node.value}' is not one", node, code="E0372")
            else:
                receiver_type = receiver.type  # type: ignore[union-attr]
        receiver_type = receiver_type.wide or receiver_type
        if isinstance(receiver_type, EntryType) and node.children:
            member = node.children[0]
            member_name = str(member.value)
            if member_name not in {"key", "value"}:
                self._raise_error(f"Unknown Entry member '{member_name}'", member, code="E0362")
            field_type = receiver_type.elements[0 if member_name == "key" else 1]
            if member.children:
                member.metadata["receiver_type"] = field_type
                self._safe_visit(member)
                field_type = self._value_type(member)  # type: ignore[attr-defined]
            self._record_type(member, field_type)
            self._record_type(node, field_type)
            return node
        visited = self._visit_provided_method(node, receiver, receiver_type)  # type: ignore[attr-defined]
        if visited is not None:
            return visited
        visited = self._visit_builtin_member(node, receiver, receiver_type)
        if visited is not None:
            return visited
        return self._visit_protocol_record_or_class_member(node, receiver, receiver_type)

    def _names_type_parameter(self: Any, node: ASTNode, receiver: Any) -> bool:
        """Report whether `T.member` names the type parameter, and not a variable that hides it."""
        if "receiver_type" in node.metadata or not node.children:
            return False
        parameter = self._lookup_type_parameter(str(node.value))
        return parameter is not None and (receiver is None or receiver.name == parameter.name == receiver.type.name)

    def _visit_static_requirement(self: Any, node: ASTNode) -> ASTNode:
        """Analyze `T.default()`, a static method that the bound of `T` requires."""
        parameter = self._lookup_type_parameter(str(node.value))
        protocol = self._type_parameter_bound(parameter.name)
        member = node.children[0]
        name = str(member.value)
        method = protocol.methods.get(name) if protocol is not None else None
        if method is not None and method.is_static and member.type != ASTType.CALL_EXPRESSION:
            bindings = {**protocol_bindings(self._type_parameter_bound_type(parameter.name)), "Self": parameter}
            self._read_method(member, self._substitute_type(method.type, bindings), on_type=True)
        if method is None or member.type != ASTType.CALL_EXPRESSION:
            self._raise_error(
                f"Type parameter '{node.value}' has no static method '{name}'",
                member,
                code="E0362",
                help=f"Give '{node.value}' a bound that requires `static fn {name}(...)`",
            )
        if not method.is_static:  # type: ignore[union-attr]
            self._raise_error(f"Method '{name}' must be called on a value of type '{node.value}'", member, code="E0368")
        bindings = {**protocol_bindings(self._type_parameter_bound_type(parameter.name)), "Self": parameter}
        signature = self._substitute_type(method.type, bindings)
        node.metadata["static_type"] = parameter
        node.metadata["static_requirement"] = method
        member.metadata["receiver_type"] = parameter
        member.metadata["specialized_signature"] = signature
        member.metadata["default_type_substitutions"] = bindings
        self._check_call(member, signature, bound=False)
        self._check_effects(signature.effects, member)
        self._record_type(member, signature.returns)
        self._record_type(node, signature.returns)
        return node

    def _visit_module_member_access(self, node: ASTNode, module: ModuleSymbol) -> ASTNode:
        if not node.children:
            self._record_type(node, module.type)
            return node
        member = node.children[0]
        member_name = str(member.value)
        symbol = module.members.get(member_name)
        if symbol is None:
            self._raise_error(
                f"Unknown member '{member_name}' on module '{module.name}'",
                member,
                code="E0362",
                help=renamed_member_help(module.name, member_name),
            )
        self._reject_handle_type_value(symbol, member)  # type: ignore[attr-defined]
        if isinstance(symbol, AliasSymbol) and (member.children or member.type == ASTType.CALL_EXPRESSION):
            return self._visit_module_alias(node, member, symbol)  # type: ignore[attr-defined]
        if isinstance(symbol, RefinementSymbol) and member.type == ASTType.CALL_EXPRESSION:
            return self._visit_refinement_call(node, member, symbol)  # type: ignore[attr-defined]
        if isinstance(symbol, RefinementSymbol) and member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            return self._visit_refinement_member(node, member.children[0], symbol)  # type: ignore[attr-defined]
        if isinstance(symbol, EnumSymbol) and member.children:
            if "type_arguments" in member.metadata:
                node.metadata["type_arguments"] = member.metadata["type_arguments"]
            return self._visit_variant_access(node, symbol, member.children[0], f"{node.value}.{member_name}")  # type: ignore[attr-defined]
        if isinstance(symbol, ClassSymbol):
            self._becomes_constructor_call(member, symbol)  # type: ignore[attr-defined]
            self._becomes_queue_call(member, symbol)  # type: ignore[attr-defined]
        if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            if isinstance(symbol, ClassSymbol):
                namespace = self._static_field_namespace(symbol, member.children[0])  # type: ignore[attr-defined]
                if namespace is not None:
                    self._static_receiver_type(member, symbol)  # type: ignore[attr-defined]
                    symbol = namespace
            if isinstance(symbol, ClassSymbol):
                receiver_type = self._static_receiver_type(member, symbol)  # type: ignore[attr-defined]
                self._record_type(member, receiver_type)
                self._visit_protocol_record_or_class_member(member, symbol, receiver_type)
                if member.children[0].type == ASTType.CALL_EXPRESSION:
                    node.metadata["module_class_static_call"] = True
                    node.metadata["module_class_static_owner"] = (
                        member.children[0].metadata.get("resolved_method_owner") or symbol.name
                    )
                    node.metadata["module_class_static_symbol"] = symbol
                self._record_type(node, self._value_type(member))  # type: ignore[attr-defined]
                return node
            if isinstance(symbol, RecordSymbol):
                return self._visit_static_value(node, member.children[0], self._named_record(member, symbol))  # type: ignore[attr-defined]
            if not isinstance(symbol, ModuleSymbol):
                member.metadata["receiver_type"] = symbol.type
                member.metadata["receiver_symbol"] = symbol
                self._visit_ClassMemberAccess(member)
                node.metadata["module_value_access"] = member
                node.metadata["module_value_symbol"] = symbol
                for key in ("module_value_access", "module_value_symbol"):
                    if key in member.metadata:
                        node.metadata[key] = member.metadata[key]
                self._record_type(node, self._value_type(member))  # type: ignore[attr-defined]
                return node
            if not isinstance(symbol, ModuleSymbol):
                self._raise_error(f"'{member_name}' is not a module", member, code="E0362")
            self._record_type(member, symbol.type)
            self._visit_module_member_access(member, symbol)
            if member.metadata.get("module_member_call"):
                node.metadata["module_member_call"] = True
                node.metadata["codegen_name"] = member.metadata.get("codegen_name")
                self._record_type(node, self._value_type(member))  # type: ignore[attr-defined]
            else:
                for key in ("module_class_static_call", "module_class_static_owner", "module_class_static_symbol"):
                    if key in member.metadata:
                        node.metadata[key] = member.metadata[key]
                for key in (
                    "module_member",
                    "module_value_access",
                    "module_value_symbol",
                    "codegen_name",
                    "resolved_symbol",
                    "resolved_type_arguments",
                    "specialized_signature",
                ):
                    if key in member.metadata:
                        node.metadata[key] = member.metadata[key]
                self._record_type(node, self._value_type(member))  # type: ignore[attr-defined]
            return node
        if member.type == ASTType.CALL_EXPRESSION:
            if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, JunctionType):
                if len(member.metadata.get("type_arguments", ())) == 1:
                    return self._call_indexed_junction_field(node, member)
            member.metadata["resolved_symbol"] = symbol
            if isinstance(symbol, FunctionSymbol) and symbol.codegen_name is not None:
                member.metadata["codegen_name"] = symbol.codegen_name
            self._visit_CallExpression(member)
            node.metadata["module_member_call"] = True
            node.metadata["codegen_name"] = getattr(symbol, "codegen_name", None)
            self._record_type(node, self._value_type(member))  # type: ignore[attr-defined]
            return node
        if isinstance(symbol, VariableSymbol) and member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            node.metadata["module_value_access"] = member
            node.metadata["module_value_symbol"] = symbol
        self._reject_call_only_value(symbol, member)  # type: ignore[attr-defined]
        type_arguments = member.metadata.get("type_arguments", ())
        if type_arguments and not isinstance(symbol, FunctionSymbol):
            self._raise_error("Type arguments require a function", member, code="E0372")  # type: ignore[attr-defined]
        if type_arguments and isinstance(symbol, FunctionSymbol):
            if len(type_arguments) != len(symbol.type_parameters):
                self._raise_error(
                    f"Function '{symbol.name}' expects {len(symbol.type_parameters)} type argument(s)",
                    member,
                    code="E0372",
                )
            bindings = dict(
                zip(
                    symbol.type_parameters,
                    (self._type_from_ast(argument) for argument in type_arguments),
                    strict=True,
                )
            )
            if any(isinstance(value, UnknownType) for value in bindings.values()):
                self._raise_error(
                    "Unknown type argument in generic function value", member, TypeMismatchError, code="E0361"
                )
            self._validate_type_parameter_bounds(symbol, bindings, member)
            result_type = self._substitute_type(symbol.type, bindings)
            for parameter in result_type.parameters:
                self._validate_complex_collection_types(parameter, member)
            self._validate_complex_collection_types(result_type.returns, member)
            if isinstance(symbol.declaration, ASTNode):
                self._deferred_generic_collection_checks.append((symbol.declaration, dict(bindings), member))
            for target in (node, member):
                target.metadata["resolved_type_arguments"] = tuple(bindings[name] for name in symbol.type_parameters)
                target.metadata["specialized_signature"] = result_type
            self._record_type(member, result_type)
        else:
            if isinstance(symbol, (AliasSymbol, ClassSymbol, EnumSymbol, RecordSymbol, RefinementSymbol)):
                self._reject_type_value(symbol, f"{node.value}.{member_name}", member)  # type: ignore[attr-defined]
            result_type = symbol.type
        self._record_type(node, result_type)
        if not isinstance(symbol, ModuleSymbol):
            node.metadata["module_member"] = True
            node.metadata["codegen_name"] = getattr(symbol, "codegen_name", None)
            node.metadata["resolved_symbol"] = symbol
        return node

    def _call_indexed_junction_field(self: Any, node: ASTNode, member: ASTNode) -> ASTNode:
        # The parser read `box.calls[i](1)` and `box.calls[item.at](1)` as calls with a type argument.
        argument = member.metadata["type_arguments"][0]
        if argument.type != ASTType.IDENTIFIER or argument.token.type != TokenIdentifier.IDENTIFIER:
            self._raise_error(
                "Callable junctions do not accept type arguments", argument, TypeMismatchError, code="E0382"
            )
        first, *rest = str(argument.value).split(".")
        selected: list[ASTNode] = []
        for name in reversed(rest):
            selected = [ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=name, children=selected, token=argument.token)]
        if selected:
            argument = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=first, children=selected, token=argument.token)
        field = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=member.value, token=member.token)
        field_access = ASTNode(
            type=ASTType.CLASS_MEMBER_ACCESS,
            value=node.value,
            children=[field],
            token=node.token,
            metadata=dict(node.metadata),
        )
        index = ASTNode(
            type=ASTType.INDEX_EXPRESSION,
            children=[field_access, argument],
            token=member.token,
        )
        node.type = ASTType.CALL_EXPRESSION
        node.value = "__junction_index_call"
        node.children = member.children
        node.metadata = {"junction_callable_receiver_expression": index}
        return self.visit(node)

    def _visit_protocol_record_or_class_member(
        self, node: ASTNode, receiver: object, receiver_type: SemanticType
    ) -> ASTNode:
        if (
            isinstance(receiver_type, (ProtocolType, GenericType))
            and (isinstance(receiver_type, ProtocolType) or isinstance(receiver_type.base, ProtocolType))
            and node.children
        ):
            protocol_type = receiver_type if isinstance(receiver_type, ProtocolType) else receiver_type.base
            protocol = self._type_symbol(protocol_type)  # type: ignore[attr-defined]
            if not isinstance(protocol, ProtocolSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node, code="E0362")
            member = node.children[0]
            member_name = str(member.value)
            bindings = {"Self": receiver_type}
            if isinstance(receiver_type, GenericType):
                bindings.update(zip(protocol_type.type_parameters, receiver_type.arguments, strict=True))
                bindings.update(dict(receiver_type.associated_bindings))
            bound_type = self._type_parameter_bound_type(receiver_type.name)
            if isinstance(bound_type, GenericType) and isinstance(bound_type.base, ProtocolType):
                bindings.update(zip(bound_type.base.type_parameters, bound_type.arguments, strict=True))
                bindings.update(dict(bound_type.associated_bindings))
            if member.type == ASTType.CALL_EXPRESSION:
                method = protocol.methods.get(member_name)
                if method is None:
                    attribute = protocol.attributes.get(member_name)
                    if attribute is not None and len(member.metadata.get("type_arguments", ())) == 1:
                        if isinstance(self._substitute_type(attribute.type, bindings), JunctionType):
                            return self._call_indexed_junction_field(node, member)
                    self._raise_error(
                        f"Unknown member '{member_name}' on '{protocol.name}'",
                        member,
                        code="E0362",
                        help=_field_call_advice(member_name, attribute),
                    )
                signature = self._substitute_type(method.type, bindings)
                member.metadata["resolved_method_owner"] = protocol.name
                member.metadata["specialized_signature"] = signature
                member.metadata["default_type_substitutions"] = bindings
                unbound = self._unbound_associated_type(signature.returns)
                if unbound is not None:
                    self._raise_error(
                        f"Protocol '{protocol.name}' requires an associated type binding for '{unbound.name}'",
                        member,
                        code="E0372",
                    )
                self._check_call(member, signature, bound=True)
                self._check_effects(signature.effects, member)
                self._record_type(member, signature.returns)
                self._record_type(node, signature.returns)
                return node
            attribute = protocol.attributes.get(member_name)
            if attribute is None:
                self._read_protocol_method(member, protocol, bindings)
                self._read_builtin_method(member, receiver_type)
                self._raise_error(
                    f"Unknown member '{member_name}' on '{protocol.name}'",
                    member,
                    code="E0308" if is_row_type(protocol.type) else None,
                )
            attribute_type = self._substitute_type(attribute.type, bindings)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                member.metadata["receiver_symbol"] = attribute
                self._safe_visit(member)
                attribute_type = self._value_type(member)  # type: ignore[attr-defined]
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        if isinstance(receiver_type, TypeParameterType):
            protocol = self._type_parameter_bound(receiver_type.name)
            if protocol is None:
                self._raise_error(f"Type '{receiver_type}' has no members", node, code="E0362")
            if not node.children:
                self._record_type(node, receiver_type)
                return node
            member = node.children[0]
            member_name = str(member.value)
            bindings = {"Self": receiver_type}
            bound_type = self._type_parameter_bound_type(receiver_type.name)
            if isinstance(bound_type, GenericType) and isinstance(bound_type.base, ProtocolType):
                bindings.update(zip(bound_type.base.type_parameters, bound_type.arguments, strict=True))
                bindings.update(dict(bound_type.associated_bindings))
            if member.type == ASTType.CALL_EXPRESSION:
                method = protocol.methods.get(member_name)
                if method is None:
                    attribute = protocol.attributes.get(member_name)
                    if attribute is not None and len(member.metadata.get("type_arguments", ())) == 1:
                        if isinstance(self._substitute_type(attribute.type, bindings), JunctionType):
                            return self._call_indexed_junction_field(node, member)
                    self._raise_error(
                        f"Unknown member '{member_name}' on '{protocol.name}'",
                        member,
                        code="E0362",
                        help=_field_call_advice(member_name, attribute),
                    )
                if method.is_static:
                    self._raise_error(  # type: ignore[attr-defined]
                        f"Static method '{member_name}' must be called on its type",
                        member,
                        code="E0368",
                        help=f"Write `{receiver_type}.{member_name}(...)`",
                    )
                signature = self._substitute_type(method.type, bindings)
                member.metadata["resolved_method_owner"] = protocol.name
                member.metadata["specialized_signature"] = signature
                member.metadata["default_type_substitutions"] = bindings
                self._check_call(member, signature, bound=True)
                self._check_effects(signature.effects, member)
                self._record_type(member, signature.returns)
                self._record_type(node, signature.returns)
                return node
            attribute = protocol.attributes.get(member_name)
            if attribute is None:
                self._read_protocol_method(member, protocol, bindings)
                self._read_builtin_method(member, receiver_type)
                self._raise_error(
                    f"Unknown member '{member_name}' on '{protocol.name}'",
                    member,
                    code="E0308" if is_row_type(protocol.type) else None,
                )
            attribute_type = self._substitute_type(attribute.type, bindings)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                member.metadata["receiver_symbol"] = attribute
                self._safe_visit(member)
                attribute_type = self._value_type(member)  # type: ignore[attr-defined]
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        record_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
        if isinstance(record_type, RecordType):
            record = self._type_symbol(record_type)  # type: ignore[attr-defined]
            if not isinstance(record, RecordSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node, code="E0362")
            member = node.children[0]
            attribute = self._record_field(record, str(member.value))  # type: ignore[attr-defined]
            if attribute is None:
                self._read_builtin_method(member, receiver_type)
                self._raise_error(
                    f"Unknown member '{member.value}' on '{record.name}'",
                    member,
                    code="E0308",
                    note=f"Record '{record.name}' does not declare a field named '{member.value}'",
                    help=old_code_help(record, member) or "Use one of the record's declared fields",
                )
            bindings = (
                dict(zip(record.type_parameters, receiver_type.arguments, strict=True))
                if isinstance(receiver_type, GenericType)
                else {}
            )
            attribute_type = self._substitute_type(attribute.type, bindings)
            if (
                member.type == ASTType.CALL_EXPRESSION
                and len(member.metadata.get("type_arguments", ())) == 1
                and isinstance(attribute_type, JunctionType)
            ):
                return self._call_indexed_junction_field(node, member)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                member.metadata["receiver_symbol"] = attribute
                self._safe_visit(member)
                attribute_type = self._value_type(member)  # type: ignore[attr-defined]
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
        class_symbol = self._type_named(class_name) if hasattr(receiver_type, "name") else None  # type: ignore[attr-defined]
        if not isinstance(class_symbol, ClassSymbol):
            self._require_known(receiver_type)  # type: ignore[attr-defined]
            if node.children and node.children[0].type != ASTType.CALL_EXPRESSION:
                self._read_builtin_method(node.children[0], receiver_type)
            self._raise_error(
                f"Type '{receiver_type}' has no members",
                node,
                code="E0362",
                help="Use `match` to read the fields of a variant" if isinstance(receiver_type, EnumType) else None,
            )
        assert isinstance(class_symbol, ClassSymbol)
        if not node.children:
            self._record_type(node, receiver_type)
            return node
        member = node.children[0]
        member_name = str(member.value)
        on_class = isinstance(receiver, ClassSymbol) and node.value != "self"
        if member.type == ASTType.CALL_EXPRESSION:
            if member_name == "new" and not isinstance(receiver, ClassSymbol):
                self._raise_error("Constructor 'new' must be called on its class", member, code="E0368")
            if member_name == "get" and self._takes_fallback(class_symbol, receiver_type, member):
                member_name = member.value = "get_or"
                member.metadata["with_fallback"] = True
            method = self._find_method(class_symbol, member_name)
            if method is None:
                type_arguments = member.metadata.get("type_arguments", ())
                attribute = self._find_attribute(class_symbol, member_name)
                if (
                    attribute is not None
                    and len(type_arguments) == 1
                    and isinstance(self._member_type(class_symbol, receiver_type, member_name), JunctionType)
                ):
                    return self._call_indexed_junction_field(node, member)
                self._raise_error(
                    f"Unknown member '{member_name}' on '{class_symbol.name}'",
                    member,
                    code="E0362",
                    help=_field_call_advice(member_name, attribute),
                )
            if member_name == "starting_with":
                self._require_text_keys(class_symbol, receiver_type, member)
            if "with_fallback" not in member.metadata:
                self._validate_class_member_visibility(class_symbol, member_name, method, member, "method")
            if method.is_static and not isinstance(receiver, ClassSymbol):
                self._raise_error(f"Static method '{member_name}' must be called on its class", member, code="E0368")
            if on_class and not method.is_static and member_name != "new":  # type: ignore[union-attr]
                self._raise_error(
                    f"Method '{member_name}' must be called on an instance of '{class_symbol.name}'",
                    member,
                    code="E0368",
                )
            if method.is_static:  # type: ignore[union-attr]
                # A constructor runs in the modules of its subclasses too, where the name can mean another class.
                node.metadata["static_class_symbol"] = class_symbol
            if method.is_static and member_name == "default":
                self._require_derived(receiver_type, member_name, member, "E0362")  # type: ignore[attr-defined]
            bindings = self._class_type_bindings(receiver_type, class_symbol)
            # Before the types of the receiver, which may have parameters of the caller with these names.
            signature, own = self._call_instance(method.type, method)  # type: ignore[attr-defined]
            signature = self._method_signature(class_symbol, receiver_type, member_name, signature, bindings)
            method_owner = self._method_owner(class_symbol, member_name)
            member.metadata["resolved_method_owner"] = method_owner
            member.metadata["receiver_class"] = class_name
            self._called_methods[id(member)] = method
            member.metadata["receiver_type"] = receiver_type
            if isinstance(receiver, ClassSymbol) and isinstance(receiver_type, GenericType):
                member.metadata["static_receiver"] = receiver_type
            if method_owner is not None and method_owner != class_symbol.name:
                bindings = self._base_type_bindings(class_symbol, method_owner, receiver_type)  # type: ignore[attr-defined]
            if bindings and any(signature.defaults):
                member.metadata["default_type_substitutions"] = bindings
            if method.type_parameters:
                self._visit_call_arguments(member, self._explicit_signature(member, signature, own), method, own)  # type: ignore[attr-defined]
                signature = self._specialize_call(member, signature, method, own, receiver_bindings=bindings)
                member.metadata["virtual_slot_root"] = class_symbol.method_roots(member_name)[0].unique_name
            if str(class_name).startswith(FLOAT_MODULES):
                self._visit_call_arguments(member, signature, method, own)  # type: ignore[attr-defined]
                self._check_float_values(member, signature)  # type: ignore[attr-defined]
            self._check_call(member, signature, bound=not method.is_static)
            self._check_contract_call(member, method)  # type: ignore[attr-defined]
            self._check_effects(signature.effects, member)
            self._record_type(member, signature.returns)
            self._record_type(node, signature.returns)
            return node
        attribute = self._find_attribute(class_symbol, member_name)
        if attribute is None:
            if self._static_field(class_symbol, member_name) is not None:  # type: ignore[attr-defined]
                self._raise_error(
                    f"Static field '{member_name}' must be used on its class",
                    member,
                    code="E0368",
                    help=f"Write `{class_symbol.name}.{member_name}`",
                )
            self._read_class_method(member, class_symbol, receiver_type, on_type=on_class)
            if not on_class:
                self._read_builtin_method(member, receiver_type)
            self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member, code="E0362")
        self._validate_class_member_visibility(class_symbol, member_name, attribute, member, "attribute")
        if on_class:
            self._raise_error(
                f"Field '{member_name}' must be used on an instance of '{class_symbol.name}'", member, code="E0368"
            )
        if not self._checking_assignment_target and node.value == "self":
            self._check_constructor_field_read(member)
        attribute_type = self._member_type(class_symbol, receiver_type, member_name)
        if member.children:
            member.metadata["receiver_type"] = attribute_type
            member.metadata["receiver_symbol"] = attribute
            self._safe_visit(member)
            attribute_type = self._value_type(member)  # type: ignore[attr-defined]
        self._record_type(member, attribute_type)
        self._record_type(node, attribute_type)
        return node

    def _takes_fallback(self, class_symbol: ClassSymbol, kind: SemanticType, call: ASTNode) -> bool:
        """Report `get(key, fallback)` of a collection written in Sigil, which its class declares as `get_or`.

        `get(key)` gives an Option and `get(key, fallback)` a plain value, so one method cannot be both. Like a map,
        a collection whose values are an Option gives one `None` for a missing key: the fallback is `None` there.
        """
        owner = class_symbol.owner(self._method_owner(class_symbol, "get_or") or "")
        prefixes = tuple(module_codegen_prefix(module) for module in ("std.data.collections", "std.network.http.wire"))
        if owner is None or not owner.unique_name.startswith(prefixes):
            return False
        values = kind.arguments[1] if isinstance(kind, GenericType) and len(kind.arguments) == 2 else None
        if isinstance(values, OptionType) and is_only_key(call):
            add_absent_fallback(call)
        return len(call.children) == 2

    def _require_text_keys(self: Any, class_symbol: ClassSymbol, kind: SemanticType, call: ASTNode) -> None:
        """`starting_with` of a sorted collection reads its keys as text, so they have to be strings.

        The class cannot say that: its other methods take every type with an order.
        """
        name = self._method_owner(class_symbol, "starting_with") or ""
        owner, module = class_symbol.owner(name), "std.data.collections.sorted"
        if owner is None or not owner.unique_name.startswith(module_codegen_prefix(module)):
            return
        if self._module_namespace == module:
            return  # A SortedSet calls the method of its SortedMap.
        key = self._base_type_bindings(class_symbol, name, kind)[owner.type_parameters[0]]
        if (key.wide or key) != STRING:
            self._raise_error(f"'starting_with' needs keys that are a string, got {key}", call, code="E0300")

    def _validate_class_member_visibility(
        self,
        class_symbol: ClassSymbol,
        member_name: str,
        member_symbol: FunctionSymbol | VariableSymbol,
        node: ASTNode,
        member_kind: str,
    ) -> None:
        if member_symbol.is_pub or self._writing_derived:  # type: ignore[attr-defined]
            return
        owner = class_symbol
        member_table = "methods" if isinstance(member_symbol, FunctionSymbol) else "attributes"
        if member_name in class_symbol.static_fields:
            member_table = "static_fields"
        if getattr(class_symbol, member_table).get(member_name) is not member_symbol:
            for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
                base = class_symbol.owner(base_name)
                if isinstance(base, ClassSymbol) and getattr(base, member_table).get(member_name) is member_symbol:
                    owner = base
                    break
        if owner.codegen_name != qualified_codegen_name(self._module_namespace, owner.name):
            self._raise_error(f"Cannot access private {member_kind} '{member_name}'", node, code="E0368")

    def _class_type_bindings(self, receiver_type: SemanticType, class_symbol: ClassSymbol) -> dict[str, SemanticType]:
        if not isinstance(receiver_type, GenericType):
            return {}
        return dict(zip(class_symbol.type_parameters, receiver_type.arguments, strict=True))

    def _method_owner(self, class_symbol: ClassSymbol, name: str) -> str | None:
        for owner in class_symbol.mro or (class_symbol.name,):
            symbol = class_symbol.owner(owner)
            if isinstance(symbol, ClassSymbol) and name in symbol.methods:
                return owner
        return None

    def _member_type(self, class_symbol: ClassSymbol, receiver_type: SemanticType, name: str) -> SemanticType:
        bindings = self._class_type_bindings(receiver_type, class_symbol)
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return self._substitute_type(attribute.type, bindings)
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.owner(base_name)
            if isinstance(base, ClassSymbol) and name in base.attributes:
                base_bindings = self._base_type_bindings(class_symbol, base_name, receiver_type)  # type: ignore[attr-defined]
                return self._substitute_type(base.attributes[name].type, base_bindings)
        return UnknownType(f"unknown member: {name}")

    def _find_method(self, class_symbol: ClassSymbol, name: str) -> FunctionSymbol | None:
        method = class_symbol.methods.get(name)
        if method is not None:
            return method
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.owner(base_name)
            if isinstance(base, ClassSymbol) and name in base.methods:
                return base.methods[name]
        return None

    def _find_attribute(self, class_symbol: ClassSymbol, name: str) -> VariableSymbol | None:
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return attribute
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.owner(base_name)
            if isinstance(base, ClassSymbol) and name in base.attributes:
                return base.attributes[name]
        return None
