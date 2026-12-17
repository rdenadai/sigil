"""Semantic analysis for member access and class member resolution."""

from __future__ import annotations

from typing import Any

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    VariableSymbol,
    qualified_codegen_name,
)
from src.analyzer.types import (
    BOOL,
    INT64,
    NONE,
    ArrayType,
    ClassType,
    EntryType,
    FunctionType,
    GenericType,
    JunctionType,
    MapType,
    PrimitiveType,
    ProtocolType,
    RecordType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType


class MemberExpressionAnalyzerMixin:
    """Resolve module, protocol, record, class, collection, and map members."""

    def _visit_ClassMemberAccess(self, node: ASTNode) -> ASTNode:
        """Analyze member access, calls, and super dispatch."""
        if node.value == "super" and self._class_stack:
            current = self._class_stack[-1]
            base_name = current.mro[1] if len(current.mro) > 1 else (current.bases[0] if current.bases else None)
            base = current.base_symbols.get(base_name) or self.current_scope.lookup(base_name) if base_name else None
            member = node.children[0] if node.children else None
            if not isinstance(base, ClassSymbol) or member is None:
                self._raise_error("super is only valid inside a derived class", node)
            method = self._find_method(base, str(member.value))
            if method is None or member.type != ASTType.CALL_EXPRESSION:
                self._raise_error(f"Unknown super member '{member.value}'", member)
            self._validate_class_member_visibility(base, str(member.value), method, member, "method")
            member.metadata["resolved_method_owner"] = self._method_owner(base, str(member.value))
            self._check_call(member, method.type, bound=not method.is_static)
            self._check_effects(method.type.effects, member)
            self._record_type(member, method.type.returns)
            self._record_type(node, method.type.returns)
            return node
        receiver = None if "receiver_type" in node.metadata else self.current_scope.lookup(str(node.value))
        if receiver is None and "receiver_type" not in node.metadata and node.value == "self" and self._class_stack:
            receiver = self._class_stack[-1]
        if receiver is None and "receiver_type" not in node.metadata:
            self._raise_error(f"Undefined variable '{node.value}'", node)
        if isinstance(receiver, VariableSymbol):
            key = "resolved_receiver_symbol" if receiver.codegen_name else "resolved_local_receiver"
            node.metadata[key] = receiver
        if isinstance(receiver, ModuleSymbol):
            return self._visit_module_member_access(node, receiver)
        if node.children and node.children[0].type != ASTType.CALL_EXPRESSION:
            if node.children[0].metadata.get("type_arguments"):
                self._raise_error("Type arguments require a function", node.children[0])  # type: ignore[attr-defined]
        receiver_type = node.metadata.get("receiver_type")
        if receiver_type is None:
            receiver_type = receiver.type
        if isinstance(receiver_type, EntryType) and node.children:
            member = node.children[0]
            member_name = str(member.value)
            if member_name not in {"key", "value"}:
                self._raise_error(f"Unknown Entry member '{member_name}'", member)
            field_type = receiver_type.elements[0 if member_name == "key" else 1]
            if member.children:
                member.metadata["receiver_type"] = field_type
                self._safe_visit(member)
                field_type = self._node_type(member)
            self._record_type(member, field_type)
            self._record_type(node, field_type)
            return node
        from src.analyzer.types import CollectionType

        if isinstance(receiver_type, MapType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"get", "set"}:
                self._raise_error(f"Unknown map member '{member.value}'", member)
            self._visit_member_arguments(
                member, {"key": receiver_type.key, "default" if member.value == "get" else "value": receiver_type.value}
            )
            if member.value == "get":
                self._check_call(
                    member,
                    FunctionType(
                        "map.get", (receiver_type.key, receiver_type.value), parameter_names=("key", "default")
                    ),
                    bound=False,
                )
                result_type = receiver_type.value
            else:
                self._check_call(
                    member,
                    FunctionType("map.set", (receiver_type.key, receiver_type.value), parameter_names=("key", "value")),
                    bound=False,
                )
                result_type = NONE
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node

        if isinstance(receiver_type, ArrayType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"contains", "get", "set", "len"}:
                self._raise_error(f"Unknown array member '{member.value}'", member)
            arguments = member.children
            stored = {"value": receiver_type.element}
            self._visit_member_arguments(member, stored if member.value == "contains" else {"index": INT64, **stored})
            if member.value == "contains":
                if not isinstance(receiver_type.element, (PrimitiveType, ClassType)):
                    self._raise_error(
                        f"array.contains does not support element type {receiver_type.element}",
                        member,
                        TypeMismatchError,
                    )
                self._check_call(
                    member,
                    FunctionType("array.contains", (receiver_type.element,), parameter_names=("value",)),
                    bound=False,
                )
                result_type = BOOL
            elif member.value == "get":
                self._check_call(member, FunctionType("array.get", (INT64,), parameter_names=("index",)), bound=False)
                result_type = receiver_type.element
            elif member.value == "set":
                if isinstance(receiver, VariableSymbol) and not receiver.is_mutable:
                    self._raise_error(f"Cannot mutate constant array '{node.value}'", node)
                self._check_call(
                    member,
                    FunctionType("array.set", (INT64, receiver_type.element), parameter_names=("index", "value")),
                    bound=False,
                )
                result_type = NONE
            else:
                if any(argument.type == ASTType.SPREAD_EXPRESSION for argument in member.children):
                    self._check_call(member, FunctionType("array.len", ()), bound=False)
                elif arguments:
                    self._raise_error("array.len expects no arguments", member)
                result_type = INT64
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node
        if isinstance(receiver_type, CollectionType) and node.children:
            member = node.children[0]
            allowed_members = {"len", "contains"} if receiver_type.name.startswith("set[") else {"append", "get", "len"}
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in allowed_members:
                self._raise_error(f"Unknown collection member '{member.value}'", member)
            arguments = member.children
            self._visit_member_arguments(
                member, {"index": INT64} if member.value == "get" else {"value": receiver_type.element}
            )
            if member.value == "contains":
                self._check_call(
                    member,
                    FunctionType("set.contains", (receiver_type.element,), parameter_names=("value",)),
                    bound=False,
                )
                result_type = BOOL
            elif member.value == "append":
                self._check_call(
                    member,
                    FunctionType("list.append", (receiver_type.element,), parameter_names=("value",)),
                    bound=False,
                )
                result_type = NONE
            elif member.value == "get":
                self._check_call(member, FunctionType("list.get", (INT64,), parameter_names=("index",)), bound=False)
                result_type = receiver_type.element
            else:
                if any(argument.type == ASTType.SPREAD_EXPRESSION for argument in member.children):
                    self._check_call(member, FunctionType("collection.len", ()), bound=False)
                elif arguments:
                    self._raise_error("collection.len expects no arguments", member)
                result_type = INT64
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node
        return self._visit_protocol_record_or_class_member(node, receiver, receiver_type)

    def _visit_member_arguments(self, member: ASTNode, kinds: dict[str, SemanticType]) -> None:
        """Visit the arguments of a collection member with the types it stores."""
        ordered = tuple(kinds.values())
        for index, child in enumerate(member.children):
            if child.type == ASTType.NAMED_ARGUMENT:
                self._visit_declared(child, kinds.get(str(child.value)))
            else:
                self._visit_declared(child, ordered[index] if index < len(ordered) else None)

    def _visit_module_member_access(self, node: ASTNode, module: ModuleSymbol) -> ASTNode:
        if not node.children:
            self._record_type(node, module.type)
            return node
        member = node.children[0]
        member_name = str(member.value)
        symbol = module.members.get(member_name)
        if symbol is None:
            self._raise_error(f"Unknown member '{member_name}' on module '{module.name}'", member)
        if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            if isinstance(symbol, ClassSymbol):
                self._record_type(member, symbol.type)
                self._visit_protocol_record_or_class_member(member, symbol, symbol.type)
                if member.children[0].type == ASTType.CALL_EXPRESSION:
                    node.metadata["module_class_static_call"] = True
                    node.metadata["module_class_static_owner"] = (
                        member.children[0].metadata.get("resolved_method_owner") or symbol.name
                    )
                    node.metadata["module_class_static_symbol"] = symbol
                self._record_type(node, self._node_type(member))
                return node
            if not isinstance(symbol, ModuleSymbol):
                member.metadata["receiver_type"] = symbol.type
                self._visit_ClassMemberAccess(member)
                node.metadata["module_value_access"] = member
                node.metadata["module_value_symbol"] = symbol
                for key in ("module_value_access", "module_value_symbol"):
                    if key in member.metadata:
                        node.metadata[key] = member.metadata[key]
                self._record_type(node, self._node_type(member))
                return node
            if not isinstance(symbol, ModuleSymbol):
                self._raise_error(f"'{member_name}' is not a module", member)
            self._record_type(member, symbol.type)
            self._visit_module_member_access(member, symbol)
            if member.metadata.get("module_member_call"):
                node.metadata["module_member_call"] = True
                node.metadata["codegen_name"] = member.metadata.get("codegen_name")
                self._record_type(node, self._node_type(member))
            else:
                for key in ("module_class_static_call", "module_class_static_owner", "module_class_static_symbol"):
                    if key in member.metadata:
                        node.metadata[key] = member.metadata[key]
                for key in (
                    "module_member",
                    "codegen_name",
                    "resolved_symbol",
                    "resolved_type_arguments",
                    "specialized_signature",
                ):
                    if key in member.metadata:
                        node.metadata[key] = member.metadata[key]
                self._record_type(node, self._node_type(member))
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
            self._record_type(node, self._node_type(member))
            return node
        if isinstance(symbol, VariableSymbol) and member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            node.metadata["module_value_access"] = member
            node.metadata["module_value_symbol"] = symbol
        type_arguments = member.metadata.get("type_arguments", ())
        if type_arguments and not isinstance(symbol, FunctionSymbol):
            self._raise_error("Type arguments require a function", member)  # type: ignore[attr-defined]
        if type_arguments and isinstance(symbol, FunctionSymbol):
            if len(type_arguments) != len(symbol.type_parameters):
                self._raise_error(
                    f"Function '{symbol.name}' expects {len(symbol.type_parameters)} type argument(s)", member
                )
            bindings = dict(
                zip(
                    symbol.type_parameters,
                    (self._type_from_ast(argument) for argument in type_arguments),
                    strict=True,
                )
            )
            if any(isinstance(value, UnknownType) for value in bindings.values()):
                self._raise_error("Unknown type argument in generic function value", member, TypeMismatchError)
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
            result_type = symbol.type
        self._record_type(node, result_type)
        if not isinstance(symbol, ModuleSymbol):
            node.metadata["module_member"] = True
            node.metadata["codegen_name"] = getattr(symbol, "codegen_name", None)
            node.metadata["resolved_symbol"] = symbol
        return node

    def _call_indexed_junction_field(self, node: ASTNode, member: ASTNode) -> ASTNode:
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
            children=[field_access, member.metadata["type_arguments"][0]],
            token=member.token,
        )
        node.type = ASTType.CALL_EXPRESSION
        node.value = "__junction_index_call"
        node.children = member.children
        node.metadata = {"junction_callable_receiver_expression": index}
        return getattr(self, "visit")(node)

    def _visit_protocol_record_or_class_member(
        self, node: ASTNode, receiver: object, receiver_type: SemanticType
    ) -> ASTNode:
        if (
            isinstance(receiver_type, (ProtocolType, GenericType))
            and (isinstance(receiver_type, ProtocolType) or isinstance(receiver_type.base, ProtocolType))
            and node.children
        ):
            protocol_type = receiver_type if isinstance(receiver_type, ProtocolType) else receiver_type.base
            protocol = self.current_scope.lookup(protocol_type.name) or self._lookup_symbol_by_codegen_name(
                protocol_type.name
            )
            if not isinstance(protocol, ProtocolSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node)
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
                    self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
                signature = self._substitute_type(method.type, bindings)
                member.metadata["resolved_method_owner"] = protocol.name
                member.metadata["specialized_signature"] = signature
                member.metadata["default_type_substitutions"] = bindings
                unbound = self._unbound_associated_type(signature.returns)
                if unbound is not None:
                    self._raise_error(
                        f"Protocol '{protocol.name}' requires an associated type binding for '{unbound.name}'", member
                    )
                self._check_call(member, signature, bound=True)
                self._check_effects(signature.effects, member)
                self._record_type(member, signature.returns)
                self._record_type(node, signature.returns)
                return node
            attribute = protocol.attributes.get(member_name)
            if attribute is None:
                self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
            attribute_type = self._substitute_type(attribute.type, bindings)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                self._safe_visit(member)
                attribute_type = self._node_type(member)
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        if isinstance(receiver_type, TypeParameterType):
            protocol = self._type_parameter_bound(receiver_type.name)
            if protocol is None:
                self._raise_error(f"Type '{receiver_type}' has no members", node)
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
                    self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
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
                self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
            attribute_type = self._substitute_type(attribute.type, bindings)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                self._safe_visit(member)
                attribute_type = self._node_type(member)
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        record_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
        if isinstance(record_type, RecordType):
            record = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
                record_type.name
            )
            if not isinstance(record, RecordSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node)
            member = node.children[0]
            attribute = record.fields.get(str(member.value))
            if attribute is None:
                self._raise_error(
                    f"Unknown member '{member.value}' on '{record.name}'",
                    member,
                    code="E0308",
                    note=f"Record '{record.name}' does not declare a field named '{member.value}'",
                    help="Use one of the record's declared fields",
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
                self._safe_visit(member)
                attribute_type = self._node_type(member)
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
        class_symbol = (
            self.current_scope.lookup(class_name) or self._lookup_symbol_by_codegen_name(class_name)
            if hasattr(receiver_type, "name")
            else None
        )
        if not isinstance(class_symbol, ClassSymbol):
            self._raise_error(f"Type '{receiver_type}' has no members", node)
        assert isinstance(class_symbol, ClassSymbol)
        if not node.children:
            self._record_type(node, receiver_type)
            return node
        member = node.children[0]
        member_name = str(member.value)
        if member.type == ASTType.CALL_EXPRESSION:
            if member_name == "new" and not isinstance(receiver, ClassSymbol):
                self._raise_error("Constructor 'new' must be called on its class", member)
            if member_name == "new" and class_symbol.is_abstract:
                self._raise_error(f"Cannot construct abstract class '{class_symbol.name}'", member)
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
                self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
            self._validate_class_member_visibility(class_symbol, member_name, method, member, "method")
            if method.is_static and not isinstance(receiver, ClassSymbol):
                self._raise_error(f"Static method '{member_name}' must be called on its class", member)
            bindings = self._class_type_bindings(receiver_type, class_symbol)
            signature = self._method_signature(class_symbol, receiver_type, member_name, method.type, bindings)
            method_owner = self._method_owner(class_symbol, member_name)
            member.metadata["resolved_method_owner"] = method_owner
            member.metadata["receiver_class"] = class_name
            member.metadata["receiver_type"] = receiver_type
            if method.type_parameters:
                for argument in member.children:
                    self._safe_visit(argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument)
                if method_owner is not None and method_owner != class_symbol.name:
                    bindings = self._base_type_bindings(class_symbol, method_owner, receiver_type)  # type: ignore[attr-defined]
                signature = self._specialize_call(member, signature, method, receiver_bindings=bindings)
                member.metadata["virtual_slot_root"] = self._virtual_method_root(class_symbol, member_name)
            self._check_call(member, signature, bound=not method.is_static)
            self._check_effects(signature.effects, member)
            self._record_type(member, signature.returns)
            self._record_type(node, signature.returns)
            return node
        attribute = self._find_attribute(class_symbol, member_name)
        if attribute is None:
            self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
        self._validate_class_member_visibility(class_symbol, member_name, attribute, member, "attribute")
        if not self._checking_assignment_target and node.value == "self":
            self._check_constructor_field_read(member)
        attribute_type = self._member_type(class_symbol, receiver_type, member_name)
        if member.children:
            member.metadata["receiver_type"] = attribute_type
            self._safe_visit(member)
            attribute_type = self._node_type(member)
        self._record_type(member, attribute_type)
        self._record_type(node, attribute_type)
        return node

    def _check_constructor_field_read(self, field: ASTNode) -> None:
        if (
            self._constructor_initialized_fields is not None
            and str(field.value) not in self._constructor_initialized_fields
        ):
            self._raise_error(f"Field '{field.value}' read before constructor initialization", field)

    def _may_be_receiver(self: Any, value: ASTNode, names: frozenset[str] = frozenset()) -> bool:
        """Report whether an expression can evaluate to the object under construction."""
        if value.type == ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(str(value.value))
            return value.value == "self" or value.value in names or id(symbol) in self._receiver_aliases
        if value.type == ASTType.TERNARY_EXPRESSION:
            condition, *arms = value.children
            if condition.type == ASTType.BOOLEAN_LITERAL:
                arms = arms[:1] if str(condition.value).lower() == "true" else arms[1:]
            return any(self._may_be_receiver(arm, names) for arm in arms)
        if value.type == ASTType.COALESCE_EXPRESSION:
            return any(self._may_be_receiver(child, names) for child in value.children)
        if value.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._may_be_receiver(value.children[1], names)
        if value.type == ASTType.MATCH_EXPRESSION:
            return any(self._may_be_receiver(arm.children[-1], names) for arm in value.children if arm.children)
        return False

    def _track_receiver_aliases(self: Any, bindings: list[tuple[VariableSymbol, ASTNode | None]]) -> None:
        """Record bindings of the receiver; forget one only when every later read sees the new value."""
        if self._constructor_initialized_fields is None:
            return
        receivers = [value is not None and self._may_be_receiver(value) for _, value in bindings]
        for (symbol, _), receiver in zip(bindings, receivers, strict=True):
            if receiver:
                self._receiver_aliases[id(symbol)] = symbol
            elif self.current_scope.symbols.get(symbol.name) is symbol:
                self._receiver_aliases.pop(id(symbol), None)

    def _track_destructured_receivers(
        self: Any, targets: list[tuple[str, VariableSymbol]], pattern: ASTNode, value: ASTNode
    ) -> None:
        sources = self._destructuring_sources(pattern, value)
        self._track_receiver_aliases([(symbol, sources.get(name)) for name, symbol in targets])

    def _track_loop_receiver_aliases(self: Any, body: list[ASTNode]) -> None:
        """Include bindings that a previous iteration may have pointed at the receiver."""
        if self._constructor_initialized_fields is None:
            return
        nodes = list(body)
        for node in nodes:
            nodes.extend(child for child in node.children if isinstance(child, ASTNode))
            if isinstance(node.value, ASTNode):
                nodes.append(node.value)
        bindings: list[tuple[str, ASTNode]] = []
        for node in nodes:
            if node.type == ASTType.ASSIGNMENT_EXPRESSION and node.children[0].type == ASTType.IDENTIFIER:
                bindings.append((str(node.children[0].value), node.children[1]))
            elif node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} and node.children:
                bindings.append((node.value.name, node.children[0]))
            elif node.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                bindings.extend(self._destructuring_sources(node.children[1], node.children[0]).items())
        names: frozenset[str] = frozenset()
        while added := {name for name, value in bindings if name not in names and self._may_be_receiver(value, names)}:
            names |= added
        for name in names:
            symbol = self.current_scope.lookup(name)
            if isinstance(symbol, VariableSymbol):
                self._receiver_aliases[id(symbol)] = symbol

    def _check_constructor_pattern_reads(self: Any, pattern: ASTNode, value: ASTNode) -> None:
        pending = [(pattern, value)]
        while pending:
            selected, source = pending.pop()
            if selected.metadata.get("class_pattern"):
                if self._may_be_receiver(source):
                    for field in selected.children:
                        self._check_constructor_field_read(field)
            elif selected.type == ASTType.TUPLE_PATTERN and source.type == ASTType.TUPLE_LITERAL:
                pending.extend(reversed(list(zip(selected.children, source.children))))
            elif selected.type == ASTType.TUPLE_PATTERN and source.type == ASTType.TERNARY_EXPRESSION:
                pending.extend((selected, child) for child in source.children[1:])

    def _validate_class_member_visibility(
        self,
        class_symbol: ClassSymbol,
        member_name: str,
        member_symbol: FunctionSymbol | VariableSymbol,
        node: ASTNode,
        member_kind: str,
    ) -> None:
        if member_symbol.is_pub:
            return
        owner = class_symbol
        member_table = "methods" if isinstance(member_symbol, FunctionSymbol) else "attributes"
        if getattr(class_symbol, member_table).get(member_name) is not member_symbol:
            for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
                base = class_symbol.base_symbols.get(base_name) or self.current_scope.lookup(base_name)
                if isinstance(base, ClassSymbol) and getattr(base, member_table).get(member_name) is member_symbol:
                    owner = base
                    break
        if owner.codegen_name != qualified_codegen_name(self._module_namespace, owner.name):
            self._raise_error(f"Cannot access private {member_kind} '{member_name}'", node)

    def _class_type_bindings(self, receiver_type: SemanticType, class_symbol: ClassSymbol) -> dict[str, SemanticType]:
        if not isinstance(receiver_type, GenericType):
            return {}
        return dict(zip(class_symbol.type_parameters, receiver_type.arguments, strict=True))

    def _method_owner(self, class_symbol: ClassSymbol, name: str) -> str | None:
        for owner in class_symbol.mro or (class_symbol.name,):
            symbol = class_symbol.base_symbols.get(owner) or self.current_scope.lookup(owner)
            if isinstance(symbol, ClassSymbol) and name in symbol.methods:
                return owner
        return None

    def _virtual_method_root(self, class_symbol: ClassSymbol, name: str) -> str:
        for owner in reversed(class_symbol.mro or (class_symbol.name,)):
            symbol = class_symbol.base_symbols.get(owner) or self.current_scope.lookup(owner)
            if isinstance(symbol, ClassSymbol) and name in symbol.methods:
                return owner
        return class_symbol.name

    def _member_type(self, class_symbol: ClassSymbol, receiver_type: SemanticType, name: str) -> SemanticType:
        bindings = self._class_type_bindings(receiver_type, class_symbol)
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return self._substitute_type(attribute.type, bindings)
        for index, base_name in enumerate(class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases):
            base = class_symbol.base_symbols.get(base_name) or self.current_scope.lookup(base_name)
            if not isinstance(base, ClassSymbol):
                continue
            base_bindings = dict(bindings)
            if index < len(class_symbol.base_types):
                base_type = self._substitute_type(class_symbol.base_types[index], bindings)
                if isinstance(base_type, GenericType):
                    base_bindings.update(dict(zip(base.type_parameters, base_type.arguments, strict=True)))
            attribute = self._find_attribute(base, name)
            if attribute is not None:
                return self._substitute_type(attribute.type, base_bindings)
        return UnknownType(f"unknown member: {name}")

    def _find_method(self, class_symbol: ClassSymbol, name: str) -> FunctionSymbol | None:
        method = class_symbol.methods.get(name)
        if method is not None:
            return method
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.base_symbols.get(base_name) or self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol) and name in base.methods:
                return base.methods[name]
        return None

    def _find_attribute(self, class_symbol: ClassSymbol, name: str) -> VariableSymbol | None:
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return attribute
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.base_symbols.get(base_name) or self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol) and name in base.attributes:
                return base.attributes[name]
        return None
