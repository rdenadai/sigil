"""Lambdas, with their parameters and captures."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.place_help import place_help
from src.analyzer.symbols import VariableSymbol
from src.analyzer.types import NONE, FunctionType, OptionType, ResultType, SemanticType, UnknownType
from src.parser.generics import type_place
from src.parser.schema import ASTNode, ASTType


class LambdaAnalyzerMixin(AnalyzerBase):
    """Checks a lambda against the type that its place expects."""

    def _visit_lambda_default(self, param, parameter_type: SemanticType) -> frozenset[str]:
        if param.default is None:
            return frozenset()
        try:
            return self._visit_parameter_default(param, parameter_type)  # type: ignore[attr-defined]
        except SemanticError as error:
            # Report it here, so that the lambda's scope is left and its body is checked.
            self._record_semantic_error(param.default, error)
            return frozenset()

    def _visit_LambdaExpression(self, node: ASTNode) -> ASTNode:
        """Analyze a lambda expression in its parameter scope."""
        declaration = node.value
        self._validate_effect_names(node)
        self._reject_receiver_capture(node)  # type: ignore[attr-defined]
        expected = self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        expected_parameters = expected.parameters if isinstance(expected, FunctionType) else ()
        for param in declaration.params:
            if not param.has_annotation and not isinstance(expected, FunctionType):
                self._raise_error(
                    f"Cannot infer the type of parameter '{param.name}'",
                    node,
                    code="E0373",
                    help=f"Write it, such as `lambda {param.name}: int32 => ...`",
                )
        parameters = tuple(
            self._type_from_ast(param.declared_type)
            if param.declared_type is not None
            else (
                expected_parameters[index]
                if index < len(expected_parameters) and not param.has_annotation
                else self._validate_named_type(param.type_name, type_place(param, node))
                if param.type_name
                else self._annotation_type(param.value, param.type_name, type_place(param, node))
            )
            for index, param in enumerate(declaration.params)
        )
        self._reject_static_protocol_types(parameters, node)
        unannotated = (
            declaration.return_type_node is None
            and declaration.return_type_name is None
            and declaration.return_type is None
        )
        # A call has yet to infer this return type, so the body decides it.
        open_return = unannotated and isinstance(expected, FunctionType) and self._is_open(expected.returns)  # type: ignore[attr-defined]
        infers_return = unannotated and (
            not isinstance(expected, FunctionType) or isinstance(expected.returns, UnknownType) or open_return
        )
        if declaration.return_type_node is not None:
            return_type = self._type_from_ast(declaration.return_type_node)
        elif unannotated and isinstance(expected, FunctionType):
            return_type = expected.returns
        elif declaration.return_type_name:
            return_type = self._validate_named_type(declaration.return_type_name, type_place(declaration, node))
        else:
            return_type = self._annotation_type(
                declaration.return_type, declaration.return_type_name, type_place(declaration, node)
            )
        previous_scope = self.current_scope
        previous_loop_depth = self._loop_depth
        self._enter_scope().is_function = True
        default_effects = []
        for param, parameter_type in zip(declaration.params, parameters, strict=True):
            default_effects.append(self._visit_lambda_default(param, parameter_type))
            self.current_scope.define(
                param.name, VariableSymbol(param.name, parameter_type, is_mutable=True, is_initialized=True)
            )
        self._function_return_types.append(return_type)
        self._loop_depth = 0
        previous_expected = self._expected_expression_type
        previous_effects = self._current_effects
        self._current_effects = self._canonical_effects(declaration.effects)
        previous_clauses = self._effect_clauses
        self._effect_clauses = []
        previous_handlers = self._effect_handlers
        self._effect_handlers = []
        self._inferred_effects.append(set())
        self._expected_expression_type = None if infers_return and not open_return else return_type
        previous_finally = self._in_finally
        self._in_finally = False
        self._async_contexts.append(False)
        if node.children[0].type == ASTType.MATCH_EXPRESSION and not infers_return and return_type != NONE:
            self._declare_wide_literal(node.children[0], return_type)
        try:
            self._safe_visit(node.children[0])
            if infers_return:
                return_type = self._value_type(node.children[0])
            else:
                self._check_lambda_body(node.children[0], return_type)
        finally:
            self._async_contexts.pop()
            self._in_finally = previous_finally
            self._expected_expression_type = previous_expected
            self._current_effects = previous_effects
            self._effect_clauses = previous_clauses
            self._effect_handlers = previous_handlers
            inferred_effects = self._inferred_effects.pop()
            self._function_return_types.pop()
            self._loop_depth = previous_loop_depth
            self._leave_scope(previous_scope)
        if len(node.children) == 1:
            self._convert_storage(node.children[0], return_type, element=True)
        self._record_type(
            node,
            FunctionType(
                "<lambda>",
                parameters,
                return_type,
                tuple(param.name for param in declaration.params),
                tuple(param.default for param in declaration.params),
                self._canonical_effects(declaration.effects) | inferred_effects,
                tuple(default_effects),
                declaration.is_pure,
            ),
        )
        return node

    def _check_lambda_body(self, body: ASTNode, expected: SemanticType) -> None:
        """Hold the body expression to the return type, as a return statement does."""
        if expected == NONE:
            return  # The body runs for its effects and its value is dropped.
        self._contextualize_literal(body, expected)  # type: ignore[attr-defined]
        if body.type == ASTType.TRY_EXPRESSION and isinstance(expected, ResultType):
            expected = expected.success  # A successful `try` is wrapped in Ok again.
        actual = self._placed_type(body, expected)  # type: ignore[attr-defined]
        if not self._is_assignable(expected, actual, body):
            self._raise_error(
                f"Cannot return {actual} from lambda returning {expected}",
                body,
                TypeMismatchError,
                code="E0300",
                help=place_help(body, actual, expected, f"Use a body of type {expected}"),
            )


__all__ = ["LambdaAnalyzerMixin"]
