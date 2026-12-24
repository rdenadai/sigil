"""Pipes: the stages of `value |> f`, and the pipes inside a piped value."""

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import FLOAT64, CollectionType, FunctionType
from src.parser.schema import ASTNode, ASTType


# A member access keeps the value it reads from in its metadata, not in its children.
_RECEIVERS = ("junction_receiver_expression", "junction_callable_receiver_expression")


def outer_pipes(value: ASTNode) -> Iterator[ASTNode]:
    """Yield the pipes in an expression that are not inside another pipe."""
    pending: list[object] = [value]
    while pending:
        node = pending.pop()
        if isinstance(node, (list, tuple)):
            pending.extend(node)
        elif isinstance(node, ASTNode):
            if node.type == ASTType.PIPE_EXPRESSION:
                yield node
                continue
            pending += (node.children, node.value, *map(node.metadata.get, _RECEIVERS))


def keep_call(pipe: ASTNode, call: ASTNode) -> None:
    """Keep in `value |> f` what the analysis of `f(value)` changed, since code generation builds the call again."""
    if call.type != ASTType.CALL_EXPRESSION:
        pipe.metadata["pipe_member_call"] = call  # `value |> len` is `value.len()`.
        return
    pipe.metadata.update(call.metadata)
    pipe.children[0] = call.children[0]


class PipeAnalyzerMixin(AnalyzerBase):
    """Checks each stage of a pipe as a call with the piped value."""

    def _visit_PipeExpression(self, node: ASTNode) -> ASTNode:
        if id(node) in self._analyzed_pipes:
            return node
        # Visiting an expression can return a copy, but code generation emits the node in the tree.
        left, rhs = node.children
        self._safe_visit(left)
        # The lowered stage visits its piped value again, which would double the work at every pipe in it.
        analyzed = {id(pipe) for pipe in outer_pipes(left)} - self._analyzed_pipes
        self._analyzed_pipes |= analyzed
        try:
            return self._visit_pipe_stage(node, left, rhs)
        finally:
            self._analyzed_pipes -= analyzed

    def _visit_pipe_stage(self, node: ASTNode, left: ASTNode, rhs: ASTNode) -> ASTNode:
        """Analyze one stage of a pipe, whose piped value ``left`` is already analyzed."""

        left_type = self._node_type(left)
        if "assert_pattern" in rhs.metadata or (
            rhs.type == ASTType.IDENTIFIER
            and rhs.value == "assert_matches"
            and self.current_scope.lookup("assert_matches") is None
        ):
            # Its second argument is a pattern, which a pipe cannot supply.
            self._raise_error("assert_matches cannot be a pipe stage", rhs, code="E0385")
        if isinstance(left_type, CollectionType) and rhs.type == ASTType.IDENTIFIER and rhs.value == "collect":
            self._raise_error(
                "collection pipes must use to_list() instead of collect", rhs, TypeMismatchError, code="E0385"
            )
        # `f[Item](a)` still reads as an indexed call; the call analysis turns it into `f` with a type argument.
        indexed = rhs.metadata.get("junction_callable_receiver_expression")
        if isinstance(left_type, CollectionType) and rhs.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
            function = self.current_scope.lookup(str(rhs.value if indexed is None else indexed.children[0].value))
            if (
                isinstance(function, FunctionSymbol)
                and not function.is_builtin
                and isinstance(function.type, FunctionType)
            ):
                self._raise_error(
                    "collection pipes must use transform(callback) instead of a bare function",
                    rhs,
                    TypeMismatchError,
                    code="E0385",
                )
        if rhs.type == ASTType.IDENTIFIER:
            lowered = ASTNode(type=ASTType.CALL_EXPRESSION, value=rhs.value, children=[left], token=node.token)
            result = self._visit_CallExpression(lowered)
            keep_call(node, lowered)
            self._record_type(rhs, self._value_type(result))
            self._record_type(node, self._value_type(result))
            return result
        if rhs.type == ASTType.CALL_EXPRESSION:
            lowered = ASTNode(
                type=ASTType.CALL_EXPRESSION,
                value=rhs.value,
                children=[left, *rhs.children],
                token=node.token,
            )
            for key in ("type_arguments", "junction_callable_receiver_expression"):
                if key in rhs.metadata:
                    lowered.metadata[key] = rhs.metadata[key]
            result = self._visit_CallExpression(lowered)
            if lowered.type == ASTType.CALL_EXPRESSION:
                rhs.value = lowered.value
            keep_call(node, lowered)
            self._record_type(rhs, self._value_type(result))
            self._record_type(node, self._value_type(result))
            return result
        if rhs.type == ASTType.CLASS_MEMBER_ACCESS:
            lowered = self._pipe_member_call(rhs, left)
            result = self.visit(lowered)
            # Codegen emits this call: its member chain holds the resolution metadata.
            node.metadata["pipe_member_call"] = lowered
            original, analyzed = rhs, lowered
            while True:
                if (semantic_type := self.node_types.get(id(analyzed))) is not None:
                    self._record_copied_type(original, semantic_type)
                if not original.children or original.type == ASTType.CALL_EXPRESSION:
                    break
                original, analyzed = original.children[0], analyzed.children[0]
            self._record_type(node, self._value_type(result))
            return result
        lowered_rhs = self._replace_placeholder(rhs, left)
        result = self._safe_visit(lowered_rhs)
        if isinstance(result, ASTNode):
            self._copy_pipe_analysis(result, rhs)
        placeholders = {
            self._node_type(part)
            for part in self._run_nodes([rhs])
            if part.type == ASTType.IDENTIFIER and part.value == "_"
        }
        if placeholders == {FLOAT64}:
            # The placeholders are copies of the piped value, so a literal takes the type they found.
            self._widen_literals(left, FLOAT64)
        self._record_type(node, self._value_type(result))
        return result

    def _pipe_member_call(self, member: ASTNode, value: ASTNode) -> ASTNode:
        """Copy a `m.f` or `m.f(a)` stage as the call `m.f(value)` or `m.f(value, a)`."""
        if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            inner = self._pipe_member_call(member.children[0], value)
            return ASTNode(member.type, member.value, [inner], member.token, dict(member.metadata))
        arguments = member.children if member.type == ASTType.CALL_EXPRESSION else []
        return ASTNode(ASTType.CALL_EXPRESSION, member.value, [value, *arguments], member.token, dict(member.metadata))

    def _copy_pipe_analysis(self, analyzed: ASTNode, original: ASTNode) -> None:
        if analyzed.metadata.get("implicit_conversion") and not original.metadata.get("implicit_conversion"):
            operand = ASTNode(original.type, original.value, original.children, original.token, original.metadata)
            original.type, original.value, original.children = analyzed.type, None, [operand]
            original.metadata = {"implicit_conversion": True}
        if original.type == ASTType.IDENTIFIER and original.value == "_":
            semantic_type = self.node_types.get(id(analyzed))
            if semantic_type is not None:
                self._record_copied_type(original, semantic_type)
            return
        semantic_type = self.node_types.get(id(analyzed))
        if semantic_type is not None:
            self._record_copied_type(original, semantic_type)
        original.metadata.update(analyzed.metadata)
        for analyzed_child, original_child in zip(analyzed.children, original.children, strict=False):
            if isinstance(analyzed_child, ASTNode) and isinstance(original_child, ASTNode):
                self._copy_pipe_analysis(analyzed_child, original_child)

    def _replace_placeholder(self, node: ASTNode, value: ASTNode) -> ASTNode:
        if node.type == ASTType.IDENTIFIER and node.value == "_":
            # A conversion rewrites its operand in place, so each placeholder needs a node of its own.
            copies = {}
            for pipe in outer_pipes(value):
                piped = ASTNode(pipe.type, pipe.value, pipe.children, pipe.token, dict(pipe.metadata))
                self._record_copied_type(piped, self._node_type(pipe))
                self._analyzed_pipes.add(id(piped))
                copies[id(pipe)] = piped
            return deepcopy(value, copies)
        clone = deepcopy(node)
        clone.children = [self._replace_placeholder(child, value) for child in node.children]
        return clone


__all__ = ["PipeAnalyzerMixin", "keep_call", "outer_pipes"]
