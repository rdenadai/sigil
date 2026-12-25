"""Check the body of a generic function or method again, with the types of a call."""

from __future__ import annotations

from typing import Any

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import FunctionSymbol
from src.analyzer.type_parts import live_arms, too_deep_to_specialize
from src.analyzer.types import FunctionType, SemanticType, TypeParameterType
from src.parser.schema import ASTNode, ASTType


class SpecializedBodyMixin:
    def _validate_specialized_generic_body(
        self: Any,
        declaration: ASTNode,
        bindings: dict[str, SemanticType],
        call_node: ASTNode,
        valid: set[tuple[int, tuple[tuple[str, SemanticType], ...]]],
    ) -> None:
        """Check a generic body with concrete types, and every specialization that it calls.

        `valid` holds the specializations that earlier calls checked, and gets the ones found here.
        """
        seen: set[tuple[int, tuple[tuple[str, SemanticType], ...]]] = set()
        pending = [(declaration, bindings)]
        while pending:
            declaration, bindings = pending.pop()
            key = id(declaration), tuple(sorted(bindings.items()))
            if key in seen or key in valid:
                continue
            seen.add(key)
            if any(too_deep_to_specialize(value) for value in bindings.values()):
                function = getattr(declaration.value, "fn", declaration.value)
                function_name = getattr(function, "name", str(declaration.value))
                self._raise_error(
                    f"Generic specialization of '{function_name}' recursively expands type arguments",
                    call_node,
                    TypeMismatchError,
                    code="E0379",
                )
            pending.extend(self._check_specialized_body(declaration, bindings, call_node))
        valid |= seen

    def _check_specialized_body(
        self: Any, declaration: ASTNode, bindings: dict[str, SemanticType], call_node: ASTNode
    ) -> list[tuple[ASTNode, dict[str, SemanticType]]]:
        """Check one body and return the specializations that it calls."""
        called: list[tuple[ASTNode, dict[str, SemanticType]]] = []
        pending_nodes = [declaration]
        body_types = declaration.metadata.get("specialization_node_types", {})
        while pending_nodes:
            body_node = pending_nodes.pop()
            if body_node.type == ASTType.MAIN_DECLARATION:
                continue
            if body_node is not declaration and body_node.type == ASTType.FUNCTION_DECLARATION:
                if body_node.value.type_parameters:
                    continue
            body_type = body_types.get(id(body_node), self.node_types.get(id(body_node)))
            if body_type is not None:
                body_type = self._substitute_type(body_type, bindings)
                self._validate_complex_collection_types(body_type, call_node)
                self._check_copies_end(body_type, body_node, call_node)
            if (ordered := body_node.metadata.get("deferred_sorted_element")) is not None:
                problem, sorted_element = ordered
                sorted_element = self._substitute_type(sorted_element, bindings)
                if not isinstance(sorted_element, TypeParameterType):
                    self._check_sorted_element(problem, sorted_element, call_node)
            if (matrix_source := body_node.metadata.get("matrix_source")) is not None:
                name, element, source = matrix_source
                element, source = (self._substitute_type(kind, bindings) for kind in (element, source))
                self._check_matrix_source(name, element, source, call_node)
            self._check_specialized_handle_rules(body_node, body_type, bindings, call_node)
            if (element := body_node.metadata.get("deferred_iteration_element")) is not None:
                self._reject_complex_collection_element(self._substitute_type(element, bindings), call_node)
            if (field_type := body_node.metadata.get("deferred_field_type")) is not None:
                self._validate_record_storage(self._substitute_type(field_type, bindings), call_node)
            print_type = body_node.metadata.get("deferred_print_argument_type")
            if print_type is not None:
                self._check_specialized_text(body_node, self._substitute_type(print_type, bindings), call_node)
            if body_node.type == ASTType.CALL_EXPRESSION or (
                body_node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                and isinstance(body_node.metadata.get("resolved_symbol"), FunctionSymbol)
            ):
                target = body_node.metadata.get("resolved_symbol")
                type_arguments = tuple(body_node.metadata.get("resolved_type_arguments", ()))
                target_declaration = getattr(target, "declaration", None)
                target_parameters = getattr(target, "type_parameters", ())
                nested_bindings = None
                method_body = body_node.metadata.get("specialized_method_body")
                if method_body is not None:
                    target_declaration, method_bindings = method_body
                    nested_bindings = {
                        name: self._substitute_type(kind, bindings) for name, kind in method_bindings.items()
                    }
                elif isinstance(target_declaration, ASTNode) and type_arguments:
                    nested_bindings = {name: value for name, value in bindings.items() if name not in target_parameters}
                    concrete_arguments = tuple(self._substitute_type(argument, bindings) for argument in type_arguments)
                    nested_bindings.update(zip(target_parameters, concrete_arguments, strict=True))
                if nested_bindings is not None and isinstance(target_declaration, ASTNode):
                    signature = body_node.metadata.get("specialized_signature")
                    if isinstance(signature, FunctionType):
                        specialized_signature = self._substitute_type(signature, bindings)
                        for parameter in specialized_signature.parameters:
                            self._validate_complex_collection_types(parameter, call_node)
                        self._validate_complex_collection_types(specialized_signature.returns, call_node)
                    called.append((target_declaration, nested_bindings))
            pending_nodes.extend(live_arms(body_node, bindings))
            if isinstance(body_node.value, ASTNode):
                pending_nodes.append(body_node.value)
            for key in ("junction_receiver_expression", "junction_callable_receiver_expression"):
                if isinstance(receiver := body_node.metadata.get(key), ASTNode):
                    pending_nodes.append(receiver)
        return called


__all__ = ["SpecializedBodyMixin"]
