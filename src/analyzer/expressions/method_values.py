"""Methods without parentheses, `users.show`: a lambda that calls the method of the object that it remembers."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from src.analyzer.core_methods import RETURNS, TAKE_TWO
from src.analyzer.expressions.builtin_members import builtin_methods
from src.analyzer.ownership.marks import finishes_object, type_symbol
from src.analyzer.json_methods import json_signature
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import STRING, FunctionType, OptionType, SemanticType, TypeParameterType
from src.analyzer.walk import executed_nodes
from src.lexer import TokenAnnotationTypes
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

# The variable that keeps the object. A program cannot write this name.
OBJECT = "$object"
_EXPRESSION = "junction_receiver_expression"
_SAFE = "$safe_receiver"


class MethodRead(Exception):
    """Ends the analysis of a member access that names a method, and says what the lambda in its place takes.

    `signature` is None for a method whose type parameters the place decides.
    """

    def __init__(self, signature: FunctionType | None, effects: frozenset[str], on_type: bool) -> None:
        self.signature = signature
        self.effects = tuple(sorted(effects))
        self.on_type = on_type


class MethodValueAnalyzerMixin:
    """Turn `users.show` into `match users: object => lambda request => object.show(request)`."""

    def _visit_ClassMemberAccess(self: Any, node: ASTNode) -> ASTNode:
        nested = "receiver_type" in node.metadata and node.value != _SAFE and _EXPRESSION not in node.metadata
        try:
            return super()._visit_ClassMemberAccess(node)  # type: ignore[misc]
        except MethodRead as read:
            if nested:
                raise  # The start of the chain takes the place of all of it.
            return self._bind_method(node, read)

    def _bind_method(self: Any, node: ASTNode, read: MethodRead) -> ASTNode:
        safe_kind = node.metadata.get("receiver_type") if node.value == _SAFE else None
        names = [node]
        while names[-1].children:
            names.append(names[-1].children[0])
        written = ".".join(
            str(part.value) for part in names if _EXPRESSION not in part.metadata and part.value != _SAFE
        )
        member = names.pop()
        written += _parentheses(read.signature)
        if "expression_statement" in node.metadata:
            self._reject_uncalled(member, written)
        expected = self._method_place(member, read)
        parameters = [
            ASTTypeValue(name, TokenAnnotationTypes.NONE)
            for name in expected.parameter_names or [f"value{index}" for index in range(len(expected.parameters))]
        ]
        arguments = [ASTNode(ASTType.IDENTIFIER, parameter.name, token=member.token) for parameter in parameters]
        call = ASTNode(ASTType.CALL_EXPRESSION, member.value, arguments, member.token)
        if "type_arguments" in member.metadata:
            call.metadata["type_arguments"] = member.metadata["type_arguments"]
        declaration = ASTFunctionDeclaration("<lambda>", parameters, None, effects=read.effects, is_pure=expected.pure)
        if read.on_type:
            node.type, node.value, node.children = ASTType.LAMBDA_EXPRESSION, declaration, [_chain(names, call)]
            node.metadata = {}
        else:
            owner = _chain(names)
            body = ASTNode(ASTType.CLASS_MEMBER_ACCESS, OBJECT, [call], member.token)
            function = ASTNode(ASTType.LAMBDA_EXPRESSION, declaration, [body], member.token, {"method_value": written})
            pattern = ASTNode(ASTType.IDENTIFIER_PATTERN, OBJECT, token=member.token)
            node.type, node.value = ASTType.MATCH_EXPRESSION, owner
            node.children = [ASTNode(ASTType.MATCH_ARM, None, [pattern, function], member.token)]
            node.metadata = {}
        # For the messages, and a name takes every object.
        node.metadata["method_value"] = written
        previous = self.current_scope
        if safe_kind is not None:
            # `user?.show`: the value inside the Option has this name only while its member is read.
            self._enter_scope().define(_SAFE, VariableSymbol(_SAFE, safe_kind, is_initialized=True))
        visited = self._visit_expecting(node, expected)
        self._leave_scope(previous)
        if not read.on_type:
            self._reject_object_cycle(node, node.value, str(member.value))
        return visited

    def _reject_uncalled(self: Any, member: ASTNode, written: str) -> None:
        self._raise_error(
            f"The method '{member.value}' is not called", member, code="E0371", help=f"Did you mean `{written}`?"
        )

    def _method_place(self: Any, member: ASTNode, read: MethodRead) -> FunctionType:
        """Return the type of the function; the place gives the one of a method with open type parameters."""
        if read.signature is not None:
            return read.signature
        place = self._expected_expression_type
        while isinstance(place, OptionType):
            place = place.inner
        if not isinstance(place, FunctionType) or any(self._is_open(kind) for kind in place.parameters):
            self._raise_error(
                f"Cannot infer the type arguments of method '{member.value}'",
                member,
                code="E0372",
                help=f"Write them, `{member.value}[...]`, or give the variable a type",
            )
        return place

    def _reject_object_cycle(self: Any, node: ASTNode, owner: ASTNode, name: str) -> None:
        """Reject a function that remembers `self`, as a lambda that names it is rejected."""
        if not self._class_stack or self.current_scope.lookup("self") is None:
            return
        from_self = any(
            part.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and (part.value == "super" or self._comes_from_receiver(str(part.value)))
            for part in executed_nodes([owner])
        )
        kind = self._node_type(owner)
        if from_self and (kind == self._class_stack[-1].type or self._can_own_receiver(kind)):
            self._raise_error(
                f"The method '{name}' cannot be a value here: it would remember self, and an object that keeps it "
                "would never be freed",
                node,
                code="E0381",
                help="Make the value outside of the class, from a variable that has the object",
            )

    # What a member names when it is no field. Each method returns when it is no method either.

    def _read_builtin_method(self: Any, member: ASTNode, kind: SemanticType) -> None:
        """Read a method that the compiler provides for `kind`."""
        name = str(member.value)
        builtin = builtin_methods(kind)
        signature = builtin[1].get(name) if builtin is not None else None
        if signature is None and (name == "to_string" or name in RETURNS):
            taken = (kind,) if name in TAKE_TWO else ()
            returns = RETURNS.get(name, STRING)
            itself = kind if isinstance(returns, TypeParameterType) else returns
            signature = FunctionType(name, taken, itself, parameter_names=("other",) * len(taken))
        if signature is None and name == "to_json" and self._has_json_method(name):
            signature = json_signature(kind, name)
        self._read_method(member, signature)

    def _read_class_method(
        self: Any, member: ASTNode, symbol: ClassSymbol, kind: SemanticType, *, on_type: bool
    ) -> None:
        name = str(member.value)
        method = self._find_method(symbol, name)
        if method is None or name == "new" or self._checking_assignment_target:
            return
        self._validate_class_member_visibility(symbol, name, method, member, "method")
        if method.is_static != on_type:
            place = "its class" if method.is_static else f"an instance of '{symbol.name}'"
            self._raise_error(f"Method '{name}' must be read on {place}", member, code="E0368")
        self._reject_finishing(symbol, name, member)
        signature = None
        written = member.metadata.get("type_arguments", ())
        if not method.type_parameters or written:
            bindings = self._written_bindings(method.type_parameters, written) if written else {}
            signature = self._substitute_type(method.type, bindings)
            bindings = self._class_type_bindings(kind, symbol)
            signature = self._method_signature(symbol, kind, name, signature, bindings)
        self._read_method(member, signature, on_type=on_type, open_effects=method.type.effects)

    def _names_generic_method(self: Any, node: ASTNode, receiver: Any) -> bool:
        """Report whether `users.first[int32]` writes the type arguments of a method."""
        kind = node.metadata.get("receiver_type") or getattr(receiver, "type", None)
        symbol = type_symbol(self, kind)
        member = node.children[0]
        method = self._find_method(symbol, str(member.value)) if isinstance(symbol, ClassSymbol) else None
        return method is not None and bool(method.type_parameters) and not member.children

    def _read_protocol_method(
        self: Any, member: ASTNode, protocol: ProtocolSymbol, bindings: dict[str, SemanticType]
    ) -> None:
        method = protocol.methods.get(str(member.value))
        if method is None or method.is_static:
            return
        self._reject_finishing(protocol, method.name, member)
        self._read_method(member, self._substitute_type(method.type, bindings))

    def _reject_finishing(self: Any, owner: ClassSymbol | ProtocolSymbol, name: str, member: ASTNode) -> None:
        if finishes_object(owner, name):
            self._raise_error(
                f"The method '{name}' ends its object, so it cannot be a value: it could be called twice",
                member,
                code="E0371",
                help=f"Call it, `{name}()`",
            )

    def _read_method(
        self: Any,
        member: ASTNode,
        signature: FunctionType | None,
        *,
        on_type: bool = False,
        open_effects: frozenset[str] | None = None,
    ) -> None:
        if signature is None and open_effects is None or self._checking_assignment_target:
            return
        if signature is not None and signature.parameter_names[:1] == ("self",):
            signature = replace(
                signature,
                parameters=signature.parameters[1:],
                parameter_names=signature.parameter_names[1:],
                defaults=(),
                default_effects=(),
            )
        if member.children:
            self._reject_uncalled(member, f"{member.value}{_parentheses(signature)}")
        effects = signature.effects if signature is not None else open_effects
        raise MethodRead(signature, effects or frozenset(), on_type)


def _parentheses(signature: FunctionType | None) -> str:
    return "()" if signature is not None and not signature.parameters else "(...)"


def _chain(names: list[ASTNode], call: ASTNode | None = None) -> ASTNode:
    """Copy `a.b.c` without what the analysis of the member access wrote into it, with a call at its end."""
    if _EXPRESSION in names[0].metadata and call is None:
        return names[0].metadata[_EXPRESSION]
    end = [call] if call is not None else []
    for part in reversed(names):
        written = part.metadata.get("type_arguments")
        metadata = {"type_arguments": written} if written else {}
        kind = ASTType.CLASS_MEMBER_ACCESS if end or len(names) > 1 else ASTType.IDENTIFIER
        end = [ASTNode(kind, part.value, end, part.token, metadata)]
    return end[0]
