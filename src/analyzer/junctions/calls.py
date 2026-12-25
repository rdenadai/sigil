"""Junction calls: callable junctions, printing and distributed arguments."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, RefinementSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    FunctionType,
    INT8,
    INT32,
    INT64,
    NONE,
    JunctionType,
    SemanticType,
    STRING,
    TaskType,
    TupleType,
    UnknownType,
    takes_junction,
)
from src.parser.schema import ASTNode, ASTType


TASKS_IN_A_LIST = "Keep the values in a list, and loop over it with one Task for each value"


class JunctionCallAnalyzerMixin:
    @staticmethod
    def _junction_default_shape(node: ASTNode):
        symbol = node.metadata.get("resolved_symbol")
        binding = node.metadata.get("codegen_name") or getattr(symbol, "codegen_name", None)
        return (
            node.type,
            node.value,
            binding,
            tuple(JunctionCallAnalyzerMixin._junction_default_shape(child) for child in node.children),
        )

    @staticmethod
    def _junction_default_references(
        node: ASTNode, parameter_names: tuple[str, ...], *, include_receiver: bool = False
    ) -> bool:
        return (
            node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and (str(node.value) in parameter_names or (include_receiver and node.value == "self"))
        ) or any(
            JunctionCallAnalyzerMixin._junction_default_references(
                child, parameter_names, include_receiver=include_receiver
            )
            for child in node.children
        )

    def _visit_CallExpression(self: Any, node: ASTNode) -> ASTNode:
        if self._c_pointer_constructor(node):
            return self._visit_c_pointer_constructor(node)
        receiver_expression = node.metadata.get("junction_callable_receiver_expression")
        if receiver_expression is not None:
            specialized = self._visit_indexed_callable_receiver(node, receiver_expression)
            if specialized is not None:
                return specialized
        symbol = node.metadata.get("resolved_symbol") or self.current_scope.lookup(str(node.value))
        if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, JunctionType):
            return self._visit_callable_junction_call(node, symbol)
        if self._is_junction_print(node, symbol):
            return self._visit_junction_print(node)

        previous_binding = getattr(self, "_junction_call_binding", False)
        self._junction_call_binding = True
        try:
            visited = super()._visit_CallExpression(node)  # type: ignore[misc]
        finally:
            self._junction_call_binding = previous_binding

        if isinstance(symbol, FunctionSymbol) and symbol.is_builtin and node.value == "print":
            self._check_spread_junction_print(node)
        if isinstance(symbol, RefinementSymbol):
            return visited  # It became a call of the function that checks, which distributes already.
        return self._distribute_call_arguments(node, visited)

    def _visit_indexed_callable_receiver(self: Any, node: ASTNode, receiver_expression: ASTNode) -> ASTNode | None:
        """Resolve an indexed call receiver; return the analyzed call when the index was a type argument."""
        receiver = self.visit(receiver_expression)
        receiver_type = self._node_type(receiver)
        receiver_symbol = receiver.metadata.get("resolved_symbol")
        if receiver.metadata.get("type_arguments") and (
            isinstance(receiver_type, FunctionType)
            and isinstance(receiver_symbol, FunctionSymbol)
            or isinstance(receiver_symbol, ClassSymbol)
        ):
            node.value = receiver.value
            node.metadata.pop("junction_callable_receiver_expression")
            node.metadata["type_arguments"] = receiver.metadata["type_arguments"]
            node.metadata["resolved_symbol"] = receiver_symbol
            node.metadata["codegen_name"] = receiver.metadata.get("codegen_name") or receiver_symbol.codegen_name
            return self._visit_CallExpression(node)
        if not isinstance(receiver_type, JunctionType) or self._junction_callable_members(receiver_type) is None:
            self._raise_error("Indexed call requires a callable junction", node, TypeMismatchError, code="E0364")
        node.metadata["resolved_symbol"] = VariableSymbol(str(node.value), receiver_type)
        return None

    def _visit_callable_junction_call(self: Any, node: ASTNode, symbol: VariableSymbol) -> ASTNode:  # type: ignore[return]
        members = symbol.type.members  # type: ignore[attr-defined]
        callables = self._junction_callable_members(symbol.type)
        if callables:
            self._check_callable_junction_members(node, callables)
            for member in callables:
                self._check_member_call(node, member.effects, member.returns)
            signature = callables[0]
            previous_binding = getattr(self, "_junction_call_binding", False)
            self._junction_call_binding = True
            try:
                self._bind_call_arguments(node, signature)
            finally:
                self._junction_call_binding = previous_binding
            if any(argument.metadata.get("invalid_spread") for argument in node.children):
                # The number of arguments is unknown, and the spread is already reported.
                self._error_nodes.add(id(node))
                self._record_type(node, UnknownType())
                return node
            self._check_callable_junction_defaults(node, callables)
            distributed = [
                (index, self._node_type(argument))
                for index, argument in enumerate(node.metadata["bound_arguments"])
                if isinstance(self._node_type(argument), JunctionType)
                and not takes_junction(signature.parameters[index])
            ]
            source_indices = tuple(node.metadata.get("bound_argument_source_indices", ()))
            distributed.sort(
                key=lambda item: source_indices.index(item[0])
                if item[0] in source_indices
                else len(source_indices) + item[0]
            )
            combinations = [(member,) for member in members]
            for _, junction_type in distributed:
                combinations = [(*combo, member) for combo in combinations for member in junction_type.members]  # type: ignore[misc]
            node.metadata["junction_callable_receiver"] = True
            node.metadata["junction_callable_signature"] = signature
            node.metadata["junction_callable_distributed_arguments"] = tuple(index for index, _ in distributed)
            node.metadata["resolved_symbol"] = symbol
            return (
                self._record_type(
                    node,
                    JunctionType(
                        symbol.type.mode,  # type: ignore[attr-defined]
                        tuple(self._junction_nested_call_result(combo, signature.returns) for combo in combinations),
                    ),
                )
                and node
            )
        self._raise_error(f"'{node.value}' is not callable", node, TypeMismatchError, code="E0364")

    def _check_callable_junction_members(self: Any, node: ASTNode, callables: tuple[FunctionType, ...]) -> None:
        if node.metadata.get("type_arguments"):
            self._raise_error("Callable junctions do not accept type arguments", node, TypeMismatchError, code="E0382")
        signature = callables[0]
        if any(
            member.parameters != signature.parameters or member.returns != signature.returns for member in callables[1:]
        ):
            self._raise_error(
                "Callable junction members require compatible signatures", node, TypeMismatchError, code="E0382"
            )
        if any(child.type == ASTType.NAMED_ARGUMENT for child in node.children) and any(
            member.parameter_names != signature.parameter_names for member in callables[1:]
        ):
            self._raise_error(
                "Callable junction members require compatible parameter names", node, TypeMismatchError, code="E0382"
            )

    def _check_callable_junction_defaults(self: Any, node: ASTNode, callables: tuple[FunctionType, ...]) -> None:
        signature = callables[0]
        names = node.metadata["bound_argument_names"]
        if any(
            is_default
            and (
                index >= len(member.defaults)
                or member.defaults[index] is None
                or self._junction_default_shape(signature.defaults[index])
                != self._junction_default_shape(member.defaults[index])
            )
            for member in callables[1:]
            for index, is_default in enumerate(node.metadata["bound_argument_defaults"])
        ):
            self._raise_error(
                "Callable junction members require identical defaults for omitted arguments",
                node,
                TypeMismatchError,
                code="E0382",
            )
        if any(
            is_default and self._junction_default_references(argument, names)
            for argument, is_default in zip(
                node.metadata["bound_arguments"], node.metadata["bound_argument_defaults"], strict=True
            )
        ):
            self._raise_error(
                "Callable junctions cannot use parameter-dependent defaults", node, TypeMismatchError, code="E0382"
            )

    def _is_junction_print(self: Any, node: ASTNode, symbol: object) -> bool:
        return (
            isinstance(symbol, FunctionSymbol)
            and symbol.is_builtin
            and node.value == "print"
            and len(node.children) == 1
            and node.children[0].type != ASTType.SPREAD_EXPRESSION
            and self._is_junction_expression(
                node.children[0].children[0] if node.children[0].type == ASTType.NAMED_ARGUMENT else node.children[0]
            )
        )

    def _visit_junction_print(self: Any, node: ASTNode) -> ASTNode:
        argument = node.children[0].children[0] if node.children[0].type == ASTType.NAMED_ARGUMENT else node.children[0]
        self._safe_visit(argument)
        argument_type = self._node_type(argument)
        self._validate_builtin_arguments(node, (argument,))
        if isinstance(argument_type, JunctionType) and not self._junction_printable(argument_type):
            self._raise_error(
                f"print does not support junction member type in '{argument_type}'",
                node,
                TypeMismatchError,
                code="E0382",
            )
        self._record_type(node, NONE)
        node.metadata["is_builtin_call"] = True
        return node

    def _check_spread_junction_print(self: Any, node: ASTNode) -> None:
        arguments = node.metadata.get("builtin_spread_arguments", ())
        if not arguments and len(node.children) == 1 and node.children[0].type == ASTType.SPREAD_EXPRESSION:
            arguments = node.children
        if len(arguments) == 1:
            argument_type = self._node_type(arguments[0])
            if isinstance(argument_type, JunctionType) and not self._junction_printable(argument_type):
                self._raise_error(
                    f"print does not support junction member type in '{argument_type}'",
                    node,
                    TypeMismatchError,
                    code="E0382",
                )

    def _check_member_call(self: Any, node: ASTNode, effects: Iterable[str], returns: SemanticType) -> None:
        """Reject a call that the runtime makes for each member of a junction and that can suspend."""
        if isinstance(returns, TaskType):
            self._raise_error(
                "The call would start one Task for each member of the junction, and nothing can await them",
                node,
                TypeMismatchError,
                code="E0382",
                help=TASKS_IN_A_LIST,
            )
        performed = sorted(effect for effect in effects if effect != "Blocking")
        if performed:
            self._raise_error(
                f"A junction cannot call a function with effects for each member: it performs {', '.join(performed)}",
                node,
                TypeMismatchError,
                code="E0431",
                help="Handle the effect inside the function, or keep the values in a list and loop over it",
            )

    def _distribute_call_arguments(self: Any, node: ASTNode, visited: ASTNode) -> ASTNode:
        """Type a call whose junction arguments bind to scalar parameters as a junction of results."""
        distributed = []
        bound_types = node.metadata.get("bound_argument_types", ())
        bound_arguments = node.metadata.get("bound_arguments", ())
        names = node.metadata.get("bound_argument_names", ())
        if not bound_types:
            return visited
        source_indices = node.metadata.get("bound_argument_source_indices", ())
        source_arguments = [
            argument
            for child in node.children
            for argument in (child.metadata["spread_items"] if child.type == ASTType.SPREAD_EXPRESSION else [child])
        ]
        for source_position, source_argument in enumerate(source_arguments):
            if source_position >= len(source_indices):
                continue
            parameter_index = source_indices[source_position]
            argument = (
                source_argument.children[0] if source_argument.type == ASTType.NAMED_ARGUMENT else source_argument
            )
            if parameter_index >= len(bound_types) or parameter_index >= len(bound_arguments):
                continue
            argument_type = self._node_type(argument)
            parameter_type = bound_types[parameter_index]
            if isinstance(argument_type, JunctionType) and not takes_junction(parameter_type):
                distributed.append((parameter_index, argument_type))
        if distributed:
            self._check_member_call(node, node.metadata.get("callee_effects", ()), self._node_type(visited))
            defaults = node.metadata.get("bound_argument_defaults", ())
            for index, is_default in enumerate(defaults):
                if is_default and self._junction_default_references(bound_arguments[index], names):
                    self._raise_error(
                        "Distributed calls cannot use parameter-dependent defaults",
                        node,
                        TypeMismatchError,
                        code="E0382",
                    )
            result_type = self._value_type(visited)
            combinations = [()]
            for _, junction_type in distributed:
                combinations = [(*combo, member) for combo in combinations for member in junction_type.members]  # type: ignore[misc]
            result_type = JunctionType(
                distributed[0][1].mode,
                tuple(self._junction_nested_call_result(members, result_type) for members in combinations),
            )
            self._record_type(visited, result_type)
            node.metadata["junction_distributed_arguments"] = tuple(index for index, _ in distributed)
            node.metadata["junction_argument_modes"] = tuple(
                (index, junction_type.mode) for index, junction_type in distributed
            )
            node.metadata["junction_result_mode"] = distributed[0][1].mode
        return visited

    @classmethod
    def _junction_nested_call_result(cls, members: tuple[SemanticType, ...], result_type: SemanticType) -> SemanticType:
        nested = [(index, member) for index, member in enumerate(members) if isinstance(member, JunctionType)]
        if not nested:
            return result_type
        combinations = [members]
        for index, junction in nested:
            combinations = [
                (*combo[:index], child, *combo[index + 1 :]) for combo in combinations for child in junction.members
            ]
        return JunctionType(
            nested[0][1].mode,
            tuple(cls._junction_nested_call_result(combo, result_type) for combo in combinations),
        )

    @classmethod
    def _junction_callable_members(cls, semantic_type: SemanticType) -> tuple[FunctionType, ...] | None:
        if isinstance(semantic_type, FunctionType):
            return (semantic_type,)
        if not isinstance(semantic_type, JunctionType):
            return None
        signatures = []  # type: ignore[var-annotated]
        for member in semantic_type.members:
            nested = cls._junction_callable_members(member)
            if nested is None:
                return None
            signatures.extend(nested)
        return tuple(signatures)

    @classmethod
    def _junction_printable(cls, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, JunctionType):
            return all(cls._junction_printable(member) for member in semantic_type.members)
        if isinstance(semantic_type, TupleType):
            return not semantic_type.variadic and all(
                member != NONE and cls._junction_printable(member) for member in semantic_type.elements
            )
        return (semantic_type.wide or semantic_type) in {
            NONE,
            BOOL,
            BYTE,
            CHAR,
            COMPLEX,
            FLOAT32,
            FLOAT64,
            INT8,
            INT32,
            INT64,
            STRING,
        }
