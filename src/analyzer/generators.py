"""Semantic rules for generators: functions whose body contains `yield`."""

from __future__ import annotations

from typing import Any

from src.analyzer.core_protocols import PIPELINE_ERROR
from src.analyzer.types import NONE, ArrayType, CollectionType, IteratorType, ResultType, SemanticType
from src.parser.schema import ASTNode, ASTType

# The body of a generator is checked like a function returning this type: `for` over an
# iterator and `try` on a pipeline Result end the generator with a sticky error.
GENERATOR_BODY_RESULT = ResultType(NONE, PIPELINE_ERROR)

YIELDS = {ASTType.YIELD_STATEMENT, ASTType.YIELD_FROM_STATEMENT}
# Code inside these nodes belongs to another function body.
NESTED_BODIES = {ASTType.FUNCTION_DECLARATION, ASTType.DECORATOR, ASTType.LAMBDA_EXPRESSION, ASTType.CLASS_DECLARATION}
# Marks a lambda body on the yield context stack.
LAMBDA = object()


def _nodes(value: object) -> list[ASTNode]:
    if isinstance(value, ASTNode):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, ASTNode)]
    return []


def _yields_below(nodes: list[ASTNode]) -> list[tuple[ASTNode, bool]]:
    """Return the yields under these nodes, and whether each sits in a `handle`, outside nested bodies."""
    found: list[tuple[ASTNode, bool]] = []
    pending = [(child, False) for child in nodes]
    while pending:
        current, handled = pending.pop()
        if current.type in NESTED_BODIES:
            continue
        if current.type in YIELDS:
            found.append((current, handled))
        handled = handled or current.type == ASTType.HANDLE_EXPRESSION
        pending.extend((child, handled) for child in (*current.children, *_nodes(current.value)))
    return found


class GeneratorAnalyzerMixin:
    """Find generators, check `yield`, and keep their bodies free of effects."""

    def _own_yields(self: Any, node: ASTNode) -> list[ASTNode]:
        """Return the yields of a function body, rejecting one inside a `handle`."""
        found = _yields_below(node.children)
        for current, handled in found:
            if handled:
                self._raise_error(
                    "yield is not allowed inside a handle in a generator",
                    current,
                    code="E0328",
                    help="Move the yield out of the handled computation and its clauses",
                )
        return [current for current, _ in found]

    def _enter_generator_body(self: Any, node: ASTNode, return_type: SemanticType) -> SemanticType:
        """Push the yield context of a function body; return the type its body is checked against."""
        yields = self._own_yields(node)
        if not yields:
            self._yield_contexts.append(None)
            return return_type
        if node.value.is_async:
            # Pulling an Iterator never awaits.
            self._raise_error("yield is not allowed in an async function", yields[-1], code="E0326")
        element = return_type.element if isinstance(return_type, IteratorType) else None
        if element is None:
            self._raise_error(
                f"A function containing yield must return Iterator[T], not {return_type}",
                yields[-1],
                code="E0326",
                help="Declare the return type as Iterator[T]",
            )
        if element == NONE:
            self._raise_error("A generator cannot produce None values", node, code="E0326")
        if node.value.effects:
            self._raise_error(
                "A generator cannot declare effects",
                node,
                code="E0328",
                note="Pulling a value from an Iterator cannot perform an effect",
            )
        self._uses_generators = True
        self._pipeline_error()
        node.metadata["generator_element"] = element
        self._yield_contexts.append(element)
        return GENERATOR_BODY_RESULT

    def _leave_generator_body(self: Any, node: ASTNode, inferred: set[str]) -> None:
        if self._yield_contexts.pop() is not None and inferred:
            self._raise_error(
                f"A generator cannot call a function with effects {{{', '.join(sorted(inferred))}}}",
                node,
                code="E0328",
                note="Pulling a value from an Iterator cannot block or perform an effect",
            )

    def _active_generator_element(self: Any) -> SemanticType | None:
        """The element type of the generator whose body is being checked, if any."""
        context = self._yield_contexts[-1] if self._yield_contexts else None
        return None if context is LAMBDA else context

    def _generator_element(self: Any, node: ASTNode, keyword: str) -> Any:
        """Return the element type of the generator that a yield or return belongs to."""
        context = self._yield_contexts[-1] if self._yield_contexts else None
        if context is LAMBDA:
            self._raise_error(f"{keyword} is not allowed in a lambda", node, code="E0326")
        if context is None:
            self._raise_error(f"{keyword} is only allowed in a function body", node, code="E0326")
        if self._in_finally:
            self._raise_error(f"{keyword} is not allowed inside finally", node, code="E0326")
        return context

    def _visit_YieldStatement(self: Any, node: ASTNode) -> None:
        element = self._generator_element(node, "yield")
        value = self._visit_expecting(node.children[0], element)
        self._contextualize_literal(value, element)
        actual = self._placed_type(value, element)
        if not self._is_assignable(element, actual, node.children[0]):
            self._raise_error(
                f"Cannot yield {actual} from a generator of Iterator[{element}]",
                node.children[0],
                code="E0300",
                help=f"Yield a value of type {element}",
            )
        self._convert_storage(value, element)
        self._record_type(node, NONE)

    def _visit_YieldFromStatement(self: Any, node: ASTNode) -> None:
        """Check `yield from source`: every value of `iter(source)`, or of an Iterator, in order."""
        element = self._generator_element(node, "yield from")
        source_type = self._node_type(self._safe_visit(node.children[0]))
        source_element = self._iterator_element_type(source_type)
        if source_element is None:
            self._raise_error(
                f"yield from requires an Iterator or a source accepted by iter(), not {source_type}",
                node.children[0],
                code="E0300",
            )
        self._reject_complex_iteration(node, source_type)
        if source_element != element:
            self._raise_error(
                f"Cannot yield {source_element} from a generator of Iterator[{element}]",
                node.children[0],
                code="E0300",
                help=f"Delegate to a source of {element} values",
            )
        node.metadata["yield_from_element"] = source_element
        self._record_type(node, NONE)

    def _visit_ReturnStatement(self: Any, node: ASTNode) -> None:
        # A handle clause returns the handle result, not from the generator.
        if self._active_generator_element() is None or self._current_function_name == "<handler>":
            return super()._visit_ReturnStatement(node)  # type: ignore[misc]
        if self._in_finally:
            self._raise_error("return is not allowed inside finally", node, code="E0370")
        if node.children:
            self._raise_error(
                "A generator cannot return a value",
                node,
                code="E0327",
                note="Exhausting an Iterator carries no value",
                help="Use a bare return to finish the generator, or yield the value first",
            )
        self._record_type(node, NONE)

    def _visit_ForStatement(self: Any, node: ASTNode) -> None:
        super()._visit_ForStatement(node)  # type: ignore[misc]
        if self._active_generator_element() is None:
            return
        bindings = node.value if isinstance(node.value, list) else []
        if not self._consumer_runs_in_loop(node):
            return
        if isinstance(self._node_type(node.children[len(bindings)]), (ArrayType, CollectionType)):
            # The consumer runs between pulls and may change the source: check it like an iterator.
            node.metadata["generator_cursor"] = True

    def _consumer_runs_in_loop(self: Any, node: ASTNode) -> bool:
        """Report whether a loop yields, so that the code that pulls from the generator runs between its steps."""
        if self._active_generator_element() is None or self._in_finally:
            return False
        return bool(_yields_below(node.children[len(node.value) + 1 :]))

    def _visit_LambdaExpression(self: Any, node: ASTNode) -> ASTNode:
        self._yield_contexts.append(LAMBDA)
        try:
            return super()._visit_LambdaExpression(node)  # type: ignore[misc]
        finally:
            self._yield_contexts.pop()


__all__ = ["GENERATOR_BODY_RESULT", "GeneratorAnalyzerMixin"]
