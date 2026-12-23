"""Runtime dispatch for tagged effectful Callable results."""

from dataclasses import replace

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import FunctionType
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

from .classes import ClassCPSCodegenMixin
from .clauses import ClauseCPSCodegenMixin
from .dispatch import DispatchCPSCodegenMixin
from .handlers import HandlerSignatureCPSCodegenMixin


class RuntimeCPSCodegenMixin(
    ClassCPSCodegenMixin,
    ClauseCPSCodegenMixin,
    DispatchCPSCodegenMixin,
    HandlerSignatureCPSCodegenMixin,
):
    def _emit_lambda_cps_body(self, node, function, signature):
        """Lower an effectful lambda body as a function whose parameters are its captures and its own.

        Continuations outlive the lambda call, so they cannot read the closure environment; passing each
        capture as a parameter lets the body keep it in its frame like any other local.
        """
        statement = ASTNode(ASTType.RETURN_STATEMENT, None, [node.children[0]], node.token)
        arguments = [self._builder.load(self._locals[parameter.name]) for parameter in node.value.params]
        outcome = self._emit_captured_cps_body(
            node, self._cps_surface_statement(statement), function, signature, arguments
        )
        self._release_active_lambda_parameters()
        self._builder.ret(outcome)

    def _emit_handled_value(self, node, shared_environment=None):
        """Run a `handle` in the dispatch loop of its clauses, or return None for an unsupported shape.

        The caller of a ``shared_environment``, a function with effects, gets an outcome: the handler passes on the
        operations that it does not handle.
        """
        self._cps_name_computation(node)
        result_type = self._node_semantic_type(node)
        if self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        signature = self._runtime_cps_signature(node.children[0])
        propagates = shared_environment is not None
        if (
            signature is None
            or not self._cps_supported_operation_result(result_type)
            or propagates
            and not self._cps_unmatched_operations_supported(signature)
        ):
            return None
        for clause in node.children[1:]:
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            operation = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
            if operation is None or not all(
                self._cps_supported_operation_result(kind) for kind in (*operation[0], operation[1])
            ):
                return None
        captures = self._cps_outer_handler_captures(node) if shared_environment is None else shared_environment[2]
        layout = shared_environment[1] if shared_environment is not None else self._cps_handler_layout(captures)
        actions = self._emit_cps_dispatch_clauses(node, result_type, layout, captures)
        if actions is None:
            return None
        step = self._emit_expression(node.children[0])
        if step.type != self._effect_outcome_type(result_type):
            return None
        environment = (
            shared_environment[0] if shared_environment is not None else self._cps_handler_environment(captures, layout)
        )
        return self._emit_dispatched_handle(
            node,
            actions,
            step,
            signature,
            (environment, layout, captures),
            propagates=propagates,
            shared=shared_environment is not None,
        )

    def _cps_plain_call(self, node):
        """Report whether an expression is one call that suspends, with arguments and defaults that do not."""
        if self._runtime_cps_signature(node) is None:
            return False
        call = node.children[0] if node.type == ASTType.CLASS_MEMBER_ACCESS and node.children else node
        return all(self._handle_computation_is_pure(item) for item in call.metadata.get("bound_arguments") or ())

    def _cps_name_computation(self, node):
        """Make the computation of a `handle` a call: of itself, or of a local function made of the expression."""
        computation = node.children[0]
        if "cps_computation" in computation.metadata or self._cps_plain_call(computation):
            return
        # Defaults, callbacks and `to_string` methods that perform become calls that show their effects.
        computation = self._rewrite_omitted_default_calls(computation)
        if self._cps_plain_call(computation):
            node.children = [computation, *node.children[1:]]
            return
        kind = self._node_semantic_type(computation)
        effects = frozenset(self._cps_clause_outward_effects([computation]) - {"Blocking"})
        if not effects or not self._cps_supported_operation_result(kind):
            return
        node.children = [self._cps_computation_call(computation, kind, effects), *node.children[1:]]

    def _cps_computation_call(self, computation, kind, effects):
        """Return a call of a local function that holds one expression, so that the expression suspends as a call."""
        name = f".sigil.effect.computation.{len(self._synthetic_nodes)}"
        returned = ASTNode(ASTType.RETURN_STATEMENT, None, [computation], computation.token)
        self._cps_surface_type(returned, kind)
        declaration = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(name, [], None),
            self._cps_surface_statement(returned),
            computation.token,
        )
        signature = FunctionType(name, (), kind, effects=effects)
        self._cps_surface_type(declaration, signature)
        call = ASTNode(
            ASTType.CALL_EXPRESSION,
            name,
            token=computation.token,
            metadata={"specialized_signature": signature, "cps_computation": declaration},
        )
        self._cps_surface_type(call, kind)
        return call

    def _emit_handled_computation(self, node):
        signature = self._substitute_type(node.metadata["specialized_signature"], self._type_substitutions)
        closure = self._emit_local_function(node.metadata["cps_computation"], signature=signature)
        environment = self._builder.extract_value(closure, 1)
        step = self._builder.call(self._builder.extract_value(closure, 0), (environment,))
        self._release_managed(closure, signature)
        return step

    def _emit_captured_cps_body(self, node, statements, function, signature, arguments, closures=None):
        """Call a function made of `statements` whose parameters are the captures, `closures` and those of `node`."""
        closures = closures or {}
        captures = sorted(self._active_captures.items())
        names = [*(name for name, _ in captures), *closures]
        names.extend(parameter.name for parameter in node.value.params)
        body_signature = replace(
            signature,
            parameters=(
                *(capture_type for _, (_, capture_type, _) in captures),
                *(kind for _, kind in closures.values()),
                *signature.parameters,
            ),
            parameter_names=(),
            defaults=(),
            default_effects=(),
        )
        declaration = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(f"{function.name}.body", [ASTTypeValue(name, None) for name in names], None),
            statements,
            node.token,
            {"cps_captured": True},
        )
        body = ir.Function(self.module, self._callable_function_type(body_signature), name=f"{function.name}.body")
        body.linkage = "private"
        saved = self._active_captures, getattr(self, "_active_lambda_parameters", [])
        saved_recursion = getattr(self, "_recursive_functions", {})
        self._active_captures, self._active_lambda_parameters, self._recursive_functions = {}, [], {}
        try:
            self._emit_effect_trap(declaration, body.name, body_signature)
        finally:
            self._active_captures, self._active_lambda_parameters = saved
            self._recursive_functions = saved_recursion
        passed = [function.args[0]]
        for _, (environment, _, index) in captures:
            field = self._builder.gep(
                environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            passed.append(self._builder.load(field))
        return self._builder.call(
            body, (*passed, *(value for value, _ in closures.values()), *arguments), name="body_outcome"
        )

    def _cps_unmatched_operations_supported(self, signature):
        """Report whether an outer handler can receive every operation of the computation."""
        for name in signature.effects - {"Blocking"}:
            effect = self._effect_symbol(name)
            if not isinstance(effect, EffectSymbol) or any(
                not self._cps_supported_operation_result(returned) for _, returned in effect.operations.values()
            ):
                return False
        return True
