"""Semantic analysis for member access and class member resolution."""

from __future__ import annotations

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol, ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    INT64,
    NONE,
    ArrayType,
    ClassType,
    EntryType,
    FunctionType,
    GenericType,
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
            base = self.current_scope.lookup(base_name) if base_name else None
            member = node.children[0] if node.children else None
            if not isinstance(base, ClassSymbol) or member is None:
                self._raise_error("super is only valid inside a derived class", node)
            method = self._find_method(base, str(member.value))
            if method is None or member.type != ASTType.CALL_EXPRESSION:
                self._raise_error(f"Unknown super member '{member.value}'", member)
            self._check_call(member, method.type, bound=not method.is_static)
            self._record_type(member, method.type.returns)
            self._record_type(node, method.type.returns)
            return node
        receiver = None if "receiver_type" in node.metadata else self.current_scope.lookup(str(node.value))
        if receiver is None and "receiver_type" not in node.metadata and node.value == "self" and self._class_stack:
            receiver = self._class_stack[-1]
        if receiver is None and "receiver_type" not in node.metadata:
            self._raise_error(f"Undefined variable '{node.value}'", node)
        if isinstance(receiver, ModuleSymbol):
            if not node.children:
                self._record_type(node, receiver.type)
                return node
            member = node.children[0]
            member_name = str(member.value)
            symbol = receiver.members.get(member_name)
            if symbol is None:
                self._raise_error(f"Unknown member '{member_name}' on module '{receiver.name}'", member)
            if isinstance(member, ASTNode) and member.type == ASTType.CALL_EXPRESSION:
                if isinstance(symbol, FunctionSymbol) and symbol.is_builtin:
                    for argument in member.children:
                        self._safe_visit(argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument)
                else:
                    self._check_call(member, symbol.type, bound=False)
            self._record_type(node, symbol.type.returns if isinstance(symbol.type, FunctionType) else symbol.type)
            return node
        receiver_type = node.metadata.get("receiver_type")
        if receiver_type is None:
            receiver_type = receiver.type
        if isinstance(receiver_type, EntryType) and node.children:
            member_name = str(node.children[0].value)
            if member_name not in {"key", "value"}:
                self._raise_error(f"Unknown Entry member '{member_name}'", node.children[0])
            self._record_type(node.children[0], receiver_type.elements[0 if member_name == "key" else 1])
            self._record_type(node, receiver_type.elements[0 if member_name == "key" else 1])
            return node
        from src.analyzer.types import CollectionType

        if isinstance(receiver_type, MapType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"get", "set"}:
                self._raise_error(f"Unknown map member '{member.value}'", member)
            arguments = [self._safe_visit(child) for child in member.children]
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
            arguments = [self._safe_visit(child) for child in member.children]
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
                if arguments:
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
            arguments = [self._safe_visit(child) for child in member.children]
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
                if arguments:
                    self._raise_error("collection.len expects no arguments", member)
                result_type = INT64
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node
        return self._visit_protocol_record_or_class_member(node, receiver, receiver_type)

    def _visit_protocol_record_or_class_member(
        self, node: ASTNode, receiver: object, receiver_type: SemanticType
    ) -> ASTNode:
        if (
            isinstance(receiver_type, (ProtocolType, GenericType))
            and (isinstance(receiver_type, ProtocolType) or isinstance(receiver_type.base, ProtocolType))
            and node.children
        ):
            protocol_type = receiver_type if isinstance(receiver_type, ProtocolType) else receiver_type.base
            protocol = self.current_scope.lookup(protocol_type.name)
            if not isinstance(protocol, ProtocolSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node)
            member = node.children[0]
            member_name = str(member.value)
            if member.type == ASTType.CALL_EXPRESSION:
                method = protocol.methods.get(member_name)
                if method is None:
                    self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
                bindings = {"Self": receiver_type}
                if isinstance(receiver_type, GenericType):
                    bindings.update(zip(protocol_type.type_parameters, receiver_type.arguments, strict=True))
                    bindings.update(dict(receiver_type.associated_bindings))
                bound_type = self._type_parameter_bound_type(receiver_type.name)
                if isinstance(bound_type, GenericType) and isinstance(bound_type.base, ProtocolType):
                    bindings.update(zip(bound_type.base.type_parameters, bound_type.arguments, strict=True))
                    bindings.update(dict(bound_type.associated_bindings))
                signature = self._substitute_type(method.type, bindings)
                unbound = self._unbound_associated_type(signature.returns)
                if unbound is not None:
                    self._raise_error(
                        f"Protocol '{protocol.name}' requires an associated type binding for '{unbound.name}'", member
                    )
                self._check_call(member, signature, bound=True)
                self._record_type(member, signature.returns)
                self._record_type(node, signature.returns)
                return node
            attribute = protocol.attributes.get(member_name)
            if attribute is None:
                self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
            attribute_bindings = {"Self": receiver_type}
            if isinstance(receiver_type, GenericType):
                attribute_bindings.update(zip(protocol_type.type_parameters, receiver_type.arguments, strict=True))
                attribute_bindings.update(dict(receiver_type.associated_bindings))
            attribute_type = self._substitute_type(attribute.type, attribute_bindings)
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
                    self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
                signature = self._substitute_type(method.type, bindings)
                self._check_call(member, signature, bound=True)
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
            record = self.current_scope.lookup(record_type.name)
            if not isinstance(record, RecordSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node)
            member = node.children[0]
            attribute = record.fields.get(str(member.value))
            if attribute is None:
                self._raise_error(f"Unknown member '{member.value}' on '{record.name}'", member)
            bindings = (
                dict(zip(record.type_parameters, receiver_type.arguments, strict=True))
                if isinstance(receiver_type, GenericType)
                else {}
            )
            attribute_type = self._substitute_type(attribute.type, bindings)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                self._safe_visit(member)
                attribute_type = self._node_type(member)
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
        class_symbol = self.current_scope.lookup(class_name) if hasattr(receiver_type, "name") else None
        if not isinstance(class_symbol, ClassSymbol):
            self._raise_error(f"Type '{receiver_type}' has no members", node)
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
                self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
            if method.is_static and not isinstance(receiver, ClassSymbol):
                self._raise_error(f"Static method '{member_name}' must be called on its class", member)
            bindings = self._class_type_bindings(receiver_type, class_symbol)
            signature = self._method_signature(class_symbol, receiver_type, member_name, method.type, bindings)
            member.metadata["resolved_method_owner"] = self._method_owner(class_symbol, member_name)
            member.metadata["receiver_class"] = class_name
            if method.type_parameters:
                for argument in member.children:
                    self._safe_visit(argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument)
                signature = self._specialize_call(member, signature, method)
                member.metadata["virtual_slot_root"] = self._virtual_method_root(class_symbol, member_name)
            self._check_call(member, signature, bound=not method.is_static)
            self._record_type(member, signature.returns)
            self._record_type(node, signature.returns)
            return node
        attribute = self._find_attribute(class_symbol, member_name)
        if attribute is None:
            self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
        if (
            self._constructor_initialized_fields is not None
            and not self._checking_assignment_target
            and node.value == "self"
            and member_name not in self._constructor_initialized_fields
        ):
            self._raise_error(f"Field '{member_name}' read before constructor initialization", member)
        attribute_type = self._member_type(class_symbol, receiver_type, member_name)
        if member.children:
            member.metadata["receiver_type"] = attribute_type
            self._safe_visit(member)
            attribute_type = self._node_type(member)
        self._record_type(member, attribute_type)
        self._record_type(node, attribute_type)
        return node

    def _class_type_bindings(self, receiver_type: SemanticType, class_symbol: ClassSymbol) -> dict[str, SemanticType]:
        if not isinstance(receiver_type, GenericType):
            return {}
        return dict(zip(class_symbol.type_parameters, receiver_type.arguments, strict=True))

    def _method_owner(self, class_symbol: ClassSymbol, name: str) -> str | None:
        for owner in class_symbol.mro or (class_symbol.name,):
            symbol = self.current_scope.lookup(owner)
            if isinstance(symbol, ClassSymbol) and name in symbol.methods:
                return owner
        return None

    def _virtual_method_root(self, class_symbol: ClassSymbol, name: str) -> str:
        for owner in reversed(class_symbol.mro or (class_symbol.name,)):
            symbol = self.current_scope.lookup(owner)
            if isinstance(symbol, ClassSymbol) and name in symbol.methods:
                return owner
        return class_symbol.name

    def _member_type(self, class_symbol: ClassSymbol, receiver_type: SemanticType, name: str) -> SemanticType:
        bindings = self._class_type_bindings(receiver_type, class_symbol)
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return self._substitute_type(attribute.type, bindings)
        for index, base_name in enumerate(class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases):
            base = self.current_scope.lookup(base_name)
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
            base = self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol) and name in base.methods:
                return base.methods[name]
        return None

    def _find_attribute(self, class_symbol: ClassSymbol, name: str) -> VariableSymbol | None:
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return attribute
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol) and name in base.attributes:
                return base.attributes[name]
        return None
