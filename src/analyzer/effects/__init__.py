"""Type checking for effect operations and handlers."""

from dataclasses import dataclass, field, replace
from typing import Any

from src.analyzer.conversions import COLLECTION_LITERALS
from src.analyzer.core_methods import is_clone_override
from src.analyzer.effects.fixpoint import EffectFixpointMixin
from src.analyzer.effects.inference import BlockingEffectInference
from src.analyzer.refinements.analysis import signed_literal
from src.analyzer.symbols import (
    ClassSymbol,
    EffectSymbol,
    FunctionSymbol,
    ModuleSymbol,
    VariableSymbol,
    qualified_codegen_name,
)
from src.analyzer.type_system.bounds import bound_text
from src.analyzer.types import (
    STRING,
    FunctionType,
    SemanticType,
    OptionType,
    TupleType,
    UnionType,
)
from src.parser.generics import type_place, type_text
from src.parser.schema import ASTNode, ASTType
from src.specialization.base_fields import class_owners, has_several_bases
from src.specialization.nodes import walk_nodes


@dataclass
class _Computation:
    """What the computation of a `handle` does in the function around it, which its visit collects."""

    depth: int
    exit: ASTNode | None = None
    suspending: list[ASTNode] = field(default_factory=list)


class EffectsAnalyzerMixin(EffectFixpointMixin):
    _in_finally: bool
    _computations: list[_Computation]

    def _effect_name(self, name: str) -> str:
        symbol = self.current_scope.lookup(name)
        return (symbol.codegen_name or symbol.name) if isinstance(symbol, EffectSymbol) else name

    def _canonical_effects(self, names: tuple[str, ...]) -> frozenset[str]:
        return frozenset(self._effect_name(name) for name in names)

    def _supplied_call_parameters(self, parameters: tuple[str, ...], call: ASTNode) -> set[str]:
        positional = 0
        for argument in call.children:
            if argument.type == ASTType.NAMED_ARGUMENT:
                continue
            if argument.type == ASTType.SPREAD_EXPRESSION:
                source = argument.children[0]
                if source.type == ASTType.TUPLE_LITERAL:
                    positional += len(source.children)
                else:
                    kind = self.node_types.get(id(source))  # type: ignore[attr-defined]
                    if isinstance(kind, TupleType) and not kind.variadic:
                        positional += len(kind.elements)
                    else:
                        positional += argument.metadata.get("prepass_spread_arity", 0)
            else:
                positional += 1
        supplied = set(parameters[:positional])
        supplied.update(str(argument.value) for argument in call.children if argument.type == ASTType.NAMED_ARGUMENT)
        return supplied

    def _omitted_default_effects(self, signature: FunctionType, call: ASTNode) -> frozenset[str]:
        supplied = self._supplied_call_parameters(signature.parameter_names, call)
        return frozenset().union(
            *(
                effects
                for name, effects in zip(signature.parameter_names, signature.default_effects, strict=False)
                if name not in supplied
            )
        )

    def _capture_initializer_effects(
        self, node: ASTNode, kind: SemanticType | None = None
    ) -> tuple[ASTNode, frozenset[str]]:
        previous = self._collecting_initializer_effects
        self._collecting_initializer_effects = True
        self._inferred_effects.append(set())
        try:
            value = self._visit_declared(node, kind)
        finally:
            effects = frozenset(self._inferred_effects.pop())
            self._collecting_initializer_effects = previous
        return value, effects

    def _pending_initializer_effects(
        self, node: ASTNode, handlers: tuple[set[tuple[str, str]], ...] = ()
    ) -> frozenset[str]:
        if node.type == ASTType.HANDLE_EXPRESSION:
            handled = {(self._effect_name(clause.value[0]), clause.value[1]) for clause in node.children[1:]}
            effects = set(self._pending_initializer_effects(node.children[0], (*handlers, handled)))
            for clause in node.children[1:]:
                effects.update(self._pending_initializer_effects(clause, handlers))
            return frozenset(effects)
        effects = set()
        if node.type == ASTType.PERFORM_EXPRESSION:
            effect = self._effect_name(node.value[0])
            if not any((effect, node.value[1]) in handler for handler in handlers):
                effects.add(effect)
        elif node.type == ASTType.CALL_EXPRESSION:
            target = self.current_scope.lookup(str(node.value))
            if isinstance(target, (FunctionSymbol, VariableSymbol)) and isinstance(target.type, FunctionType):
                effects.update(target.type.effects)
                effects.update(self._omitted_default_effects(target.type, node))
                effects = {
                    effect
                    for effect in effects
                    if effect not in self._effect_operations
                    or {op for handler in handlers for owner, op in handler if owner == effect}
                    != set(self._effect_operations[effect])
                }
        for child in node.children:
            if isinstance(child, ASTNode):
                effects.update(self._pending_initializer_effects(child, handlers))
        return frozenset(effects)

    def _class_initializer_effects(self, symbol: ClassSymbol) -> frozenset[str]:
        selected = {}
        for owner_name in reversed(symbol.mro or (symbol.name,)):
            owner = symbol.owner(owner_name)
            if isinstance(owner, ClassSymbol):
                for field in owner.declaration.children if isinstance(owner.declaration, ASTNode) else ():
                    if field.type == ASTType.CLASS_ATTRIBUTE and field.value.name not in owner.attributes:
                        selected[field.value.name] = self._pending_initializer_effects(field.children[0])
                selected.update((name, field.initializer_effects) for name, field in owner.attributes.items())
        effects = set().union(*selected.values()) if selected else set()
        # The prepass resolves initializer effects without depending on
        # declaration order, so a field that constructs another class keeps
        # the effects performed by the nested initializer.
        return frozenset(effects | set(symbol.initializer_effects))

    def _validate_effect_mro_contracts(self) -> None:
        for class_symbol in self.current_scope.symbols.values():
            if not isinstance(class_symbol, ClassSymbol) or len(class_symbol.mro) < 3:
                continue
            self._validate_shared_layout(class_symbol)
            if (
                not class_symbol.is_abstract
                and has_several_bases(class_symbol)
                and any(owner.is_abstract for owner in class_owners(class_symbol))
            ):
                self._validate_super_targets(class_symbol)
            methods: dict[str, tuple[str, FunctionSymbol]] = {}
            for owner_name in class_symbol.mro:
                owner = class_symbol.owner(owner_name)
                if not isinstance(owner, ClassSymbol):
                    continue
                for name, method in owner.methods.items():
                    if name == "new":
                        continue
                    if name not in methods:
                        methods[name] = (owner_name, method)
                        continue
                    selected_owner, selected = methods[name]
                    if selected.is_static and method.is_static:
                        # Static methods are called on their own owner, so they
                        # never share a dispatch slot with a sibling base.
                        continue
                    selected_type = self._substitute_type(
                        selected.type, self._base_type_bindings(class_symbol, selected_owner)
                    )
                    expected_type = self._inherited_signature(class_symbol, owner_name, method, selected)  # type: ignore[attr-defined]
                    selected_offset = 0 if selected.is_static else 1
                    expected_offset = 0 if method.is_static else 1
                    if (
                        selected.is_static != method.is_static
                        or len(selected.type_parameters) != len(method.type_parameters)
                        or tuple(map(bound_text, selected.type_parameter_bounds))
                        != tuple(map(bound_text, method.type_parameter_bounds))
                        or selected_type.parameters[selected_offset:] != expected_type.parameters[expected_offset:]
                        or selected_type.parameter_names[selected_offset:]
                        != expected_type.parameter_names[expected_offset:]
                        or selected_type.returns != expected_type.returns
                        and not is_clone_override(class_symbol.owner(selected_owner), selected, method)
                    ):
                        self._raise_error(
                            f"C3-selected method '{name}' has incompatible signature with base '{owner_name}'",
                            class_symbol.declaration,
                            code="E0377",
                        )
                    if not selected_type.effects <= expected_type.effects:
                        self._raise_error(
                            f"C3-selected method '{name}' adds effects to base '{owner_name}'",
                            class_symbol.declaration,
                            code="E0375",
                        )

    def _validate_super_targets(self: Any, class_symbol: ClassSymbol) -> None:
        """Reject an order of bases in which `super` of an inherited method finds an abstract one."""
        owners = class_owners(class_symbol)
        names = dict.fromkeys(name for owner in owners for name in owner.methods if name != "new")
        # The methods that an object of this class runs, each with the place of its class in the order.
        pending = [(name, 0) for name in names] + [("new", index) for index in range(len(owners))]
        visited = set()
        while pending:
            name, start = pending.pop()
            index = next((i for i in range(start, len(owners)) if name in owners[i].methods), None)
            if index is None or (name, index) in visited:
                continue
            visited.add((name, index))
            method = owners[index].methods[name]
            if method.is_abstract:
                if start:
                    self._raise_error(
                        f"In class '{class_symbol.name}', 'super.{name}' of a base calls the abstract method of "
                        f"base '{owners[index].name}'",
                        class_symbol.declaration,
                        code="E0377",
                        help=f"Override '{name}' without 'super', or change the order of the bases",
                    )
                continue
            for node in walk_nodes(method.declaration):
                if node.type == ASTType.CLASS_MEMBER_ACCESS and node.value == "super" and node.children:
                    pending.append((str(node.children[0].value), index + 1))

    def _validate_shared_layout(self: Any, class_symbol: ClassSymbol) -> None:
        """Reject bases that need two types for one field, or one base with two sets of type arguments."""
        fields: dict[str, tuple[str, SemanticType, bool]] = {}
        bases: dict[str, SemanticType] = {}
        for owner_name in class_symbol.mro:
            owner = class_symbol.owner(owner_name)
            if not isinstance(owner, ClassSymbol):
                continue
            bindings = self._base_type_bindings(class_symbol, owner_name)
            if owner is not class_symbol:
                for name, field in owner.attributes.items():
                    kind = self._substitute_type(field.type, bindings)
                    first, expected, is_const = fields.setdefault(name, (owner_name, kind, field.is_const))
                    if kind != expected:
                        self._raise_error(
                            f"Class '{class_symbol.name}' inherits field '{name}' as {expected} from '{first}' "
                            f"and as {kind} from '{owner_name}'",
                            class_symbol.declaration,
                            code="E0377",
                        )
                    if field.is_const != is_const:
                        constant, variable = (first, owner_name) if is_const else (owner_name, first)
                        self._raise_error(
                            f"Class '{class_symbol.name}' inherits field '{name}' as a constant from '{constant}' "
                            f"and as a variable from '{variable}'",
                            class_symbol.declaration,
                            code="E0377",
                        )
            for base_name, base_type in zip(owner.bases, owner.base_types, strict=False):
                kind = self._substitute_type(base_type, bindings)
                expected = bases.setdefault(owner.base_symbols[base_name].unique_name, kind)
                if kind != expected:
                    self._raise_error(
                        f"Class '{class_symbol.name}' inherits from both {expected} and {kind}",
                        class_symbol.declaration,
                        code="E0377",
                    )

    def _apply_inferred_effects(
        self, node: ASTNode, scope, inferred: set[str], defaults: tuple[frozenset[str], ...]
    ) -> None:
        method = self._class_stack[-1].methods.get(node.value.name) if self._class_stack else None
        symbol = (
            method
            if isinstance(method, FunctionSymbol) and method.declaration.value.fn is node.value
            else scope.lookup(node.value.name)
        )
        if not isinstance(symbol, FunctionSymbol) or not isinstance(symbol.type, FunctionType):
            return
        signature = symbol.type
        effective = FunctionType(
            signature.name,
            signature.parameters,
            signature.returns,
            signature.parameter_names,
            signature.defaults,
            signature.effects | inferred,
            defaults,
            signature.pure,
        )
        symbol.type = effective
        symbol.signature = effective

    def _computation_here(self: Any) -> _Computation | None:
        """Return the computation of a `handle` that holds the visited expression, outside a function or a clause."""
        computation = self._computations[-1] if self._computations else None
        return computation if computation and computation.depth == len(self._function_return_types) else None

    def _check_computation(self: Any, computation: ASTNode, done: _Computation) -> None:
        """Reject a `try` in a computation that is more than one call.

        Such a computation runs in a function of its own, which the `try` cannot leave for the one around it.
        """
        call = computation
        while call.type == ASTType.CLASS_MEMBER_ACCESS and call.children:
            call = call.children[0]
        if done.exit is None or not done.suspending:
            return
        if call.type != ASTType.CALL_EXPRESSION or any(node is not call for node in done.suspending):
            self._raise_error(
                "'try' cannot leave the computation of this `handle`",
                done.exit,
                code="E0430",
                help="Use `try` on the value of the `handle`, or bind the value of the `try` with a `let` before it",
            )

    def _check_effects(self: Any, effects: frozenset[str], node: ASTNode, *, default: bool = False) -> None:
        """Check the effects of a call, or those of a `default` that it evaluates."""
        for effect in effects:
            effect = self._effect_name(effect)
            if effect != "Blocking":
                if not default:
                    node.metadata["callee_effects"] = node.metadata.get("callee_effects", frozenset()) | {effect}
                if (computation := self._computation_here()) is not None:
                    computation.suspending.append(node)
                # For the check of `linear` variables, which must know every call that can suspend.
                node.metadata["performed_effects"] = node.metadata.get("performed_effects", frozenset()) | {effect}
            if self._in_finally and effect != "Blocking":
                self._raise_error("finally cannot suspend", node, code="E0375")
            covered = {operation for handler in self._effect_handlers for operation in handler.get(effect, ())}
            declared = self._effect_operations.get(effect)
            if (self._collecting_initializer_effects or self._collecting_default_effects) and self._inferred_effects:
                if effect == "Blocking" or declared is None or covered != set(declared):
                    self._inferred_effects[-1].add(effect)
                continue
            if effect == "Blocking":
                self._check_blocking_in_async(node)  # type: ignore[attr-defined]
                if self._inferred_effects:
                    self._inferred_effects[-1].add(effect)
                continue
            if effect not in self._current_effects and (declared is None or covered != set(declared)):
                self._raise_error(f"Unhandled effect '{effect}'", node, code="E0375")

    def _predeclare_effect_functions(self) -> None:
        self._predeclare_functions()
        constants = {
            node.value.name: node.children[0]
            for node in self._ast.get("body", [])
            if node.type == ASTType.CONSTANT_DECLARATION and node.children
        }
        for declaration in self._ast.get("body", []):
            wrappers = []
            target = declaration
            while target.type == ASTType.DECORATOR and target.children:
                wrappers.append(target.value)
                target = target.children[0]
            if not wrappers or target.type != ASTType.FUNCTION_DECLARATION:
                continue
            symbol = self.current_scope.lookup(target.value.name)
            if not isinstance(symbol, FunctionSymbol) or not isinstance(symbol.type, FunctionType):
                continue
            effects = symbol.type.effects
            for wrapper in reversed(wrappers):
                followed: set[object] = set()
                while wrapper.type == ASTType.IDENTIFIER and wrapper.value in constants.keys() - followed:
                    followed.add(wrapper.value)
                    wrapper = constants[wrapper.value]
                expression = wrapper
                decorator = None
                if wrapper.type == ASTType.CLASS_MEMBER_ACCESS and wrapper.children:
                    module = self.current_scope.lookup(str(wrapper.value))
                    expression = wrapper.children[0]
                    if isinstance(module, ModuleSymbol):
                        decorator = module.members.get(str(expression.value))
                elif wrapper.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
                    decorator = self.current_scope.lookup(str(wrapper.value))
                signature = decorator.type if isinstance(decorator, (FunctionSymbol, VariableSymbol)) else None
                if expression.type == ASTType.CALL_EXPRESSION and isinstance(signature, FunctionType):
                    signature = signature.returns
                if not isinstance(signature, FunctionType) or not isinstance(signature.returns, FunctionType):
                    break
                effects = signature.returns.effects
            else:
                target.metadata["predecorated_signature"] = symbol.type
                symbol.type = replace(symbol.type, effects=effects)
                symbol.signature = symbol.type
        self._add_implicit_constructors()  # type: ignore[attr-defined]
        self._infer_blocking_effects()

    @staticmethod
    def _blocking_input_symbol() -> FunctionSymbol:
        return FunctionSymbol(
            "input",
            FunctionType("input", parameters=(), returns=STRING, effects=frozenset({"Blocking"})),
            is_builtin=True,
        )

    def _validate_effect_names(self, node: ASTNode, names: tuple[str, ...] | None = None) -> None:
        if node.metadata.get("implicit_constructor") or "method_value" in node.metadata:
            # Copied from the bases, or from the method that a value calls. Their module can use an effect that this one does not import.
            return
        for effect in node.value.effects if names is None else names:
            if effect not in self._effect_operations and effect != "Blocking":
                self._raise_error(f"Unknown effect '{effect}'", node, code="E0361")

    def _predeclare_effect_names(self) -> None:
        for alias, symbol in self.current_scope.symbols.items():
            if isinstance(symbol, EffectSymbol):
                self._effect_operations[alias] = symbol.operations
                self._effect_operations[symbol.codegen_name or symbol.name] = symbol.operations
        for node in self._ast.get("body", []):
            if node.type != ASTType.EFFECT_DECLARATION:
                continue
            if (
                node.value == "Blocking"
                or node.value in self._effect_operations
                or self.current_scope.contains_local(node.value)
            ):
                self._raise_error(f"Effect '{node.value}' is reserved or already declared", node, code="E0360")
            operations = {}
            codegen_name = qualified_codegen_name(self._module_namespace, node.value)
            self._effect_operations[node.value] = operations
            self._effect_operations[codegen_name] = operations
            self.current_scope.define(
                node.value,
                EffectSymbol(
                    node.value,
                    SemanticType(f"effect.{node.value}"),
                    operations=operations,
                    codegen_name=codegen_name,
                ),
            )

    def _predeclare_effects(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.EFFECT_DECLARATION:
                continue
            operations = self._effect_operations[node.value]
            for operation in node.children:
                declaration = operation.value
                if declaration.name in operations:
                    self._raise_error(f"Duplicate effect operation '{declaration.name}'", operation, code="E0360")
                parameters = tuple(
                    self._type_from_ast(param.declared_type)
                    if param.declared_type is not None
                    else self._validate_named_type(param.type_name, type_place(param, operation))
                    if param.type_name is not None
                    else self._annotation_type(param.value, param.type_name, type_place(param, operation))
                    for param in declaration.params
                )
                for param, parameter_type in zip(declaration.params, parameters, strict=True):
                    if self._contains_unknown(parameter_type):
                        self._raise_error(
                            f"Unknown type '{param.type_name or type_text(param.declared_type)}'",
                            operation,
                            code="E0361",
                        )
                result = self._type_from_ast(declaration.return_type_node)
                if self._contains_unknown(result):
                    self._raise_error(
                        f"Unknown type '{type_text(declaration.return_type_node)}'", operation, code="E0361"
                    )
                operations[declaration.name] = (parameters, result)

    def _infer_blocking_effects(self) -> None:
        BlockingEffectInference(self).run()

    def _visit_EffectDeclaration(self, node: ASTNode) -> None:
        if self._function_return_types or self.current_scope.enclosing_scope is not None:
            self._raise_error("Effect declarations require module scope", node, code="E0371")
        return None

    def _visit_PerformExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally:
            self._raise_error("finally cannot suspend", node, code="E0375")
        effect, operation = node.value
        effect = self._effect_name(effect)
        signature = self._effect_operations.get(effect, {}).get(operation)
        if signature is None:
            self._raise_error(f"Unknown effect operation '{effect}.{operation}'", node, code="E0362")
        node.metadata["resolved_effect"] = effect
        parameters, result = signature
        if len(node.children) != len(parameters):
            self._raise_error(
                f"Effect operation '{effect}.{operation}' expects {len(parameters)} arguments", node, code="E0306"
            )
        if (computation := self._computation_here()) is not None:
            computation.suspending.append(node)
        for argument, expected in zip(node.children, parameters, strict=True):
            self._visit_declared(argument, expected)
            argument_type = self._placed_type(argument, expected)  # type: ignore[attr-defined]
            if not self._is_assignable(expected, argument_type, argument):
                self._raise_error(
                    f"Effect operation '{effect}.{operation}' argument type mismatch", argument, code="E0307"
                )
            self._convert_storage(argument, expected)
        covered = any(operation in handler.get(effect, ()) for handler in self._effect_handlers)
        if (
            not covered
            and (self._collecting_initializer_effects or self._collecting_default_effects)
            and self._inferred_effects
        ):
            self._inferred_effects[-1].add(effect)
        elif not covered and effect not in self._current_effects:
            self._raise_error(f"Unhandled effect '{effect}'", node, code="E0375")
        self._record_type(node, result)
        return node

    def _visit_HandleExpression(self, node: ASTNode) -> ASTNode:
        clauses = node.children[1:]
        covered: dict[str, set[str]] = {}
        for clause in clauses:
            effect, operation, bindings = clause.value
            effect = self._effect_name(effect)
            signature = self._effect_operations.get(effect, {}).get(operation)
            if signature is None:
                self._raise_error(f"Unknown effect operation '{effect}.{operation}'", clause, code="E0362")
            clause.metadata["resolved_effect"] = effect
            if operation in covered.get(effect, set()):
                self._raise_error(f"Duplicate handler for '{effect}.{operation}'", clause, code="E0360")
            if len(bindings) != len(signature[0]):
                self._raise_error(
                    f"Handler for '{effect}.{operation}' has incorrect binding count", clause, code="E0375"
                )
            covered.setdefault(effect, set()).add(operation)
        self._effect_handlers.append(covered)
        if node.children[0].type == ASTType.MATCH_EXPRESSION:
            self._declare_wide_literal(node.children[0], node.metadata.get("declared_type"))  # type: ignore[attr-defined]
        self._computations.append(_Computation(len(self._function_return_types)))  # type: ignore[attr-defined]
        try:
            computation = self._safe_visit(node.children[0])
            result = self._value_type(computation)  # type: ignore[attr-defined]
        finally:
            self._effect_handlers.pop()
            done = self._computations.pop()
        self._check_computation(computation, done)
        if (outer := self._computation_here()) is not None:
            outer.suspending.append(node)
            outer.exit = outer.exit or done.exit
        expected = self._expected_expression_type  # type: ignore[attr-defined]
        if expected is not None and (computation.type in COLLECTION_LITERALS or signed_literal(computation)):
            result = self._declared_result(computation, expected)
        for clause in clauses:
            effect, operation, bindings = clause.value
            effect = self._effect_name(effect)
            parameters, operation_result = self._effect_operations[effect][operation]
            previous_scope = self.current_scope
            self._enter_scope()
            for name, parameter_type in zip(bindings, parameters, strict=True):
                self.current_scope.define(name, VariableSymbol(name, parameter_type, is_initialized=True))
            self._effect_clauses.append((operation_result, result))
            previous_function = self._current_function_name
            enclosing_function = (
                self._handler_enclosing_functions[-1]
                if previous_function == "<handler>" and self._handler_enclosing_functions
                else (previous_function, previous_scope)
            )
            self._handler_enclosing_functions.append(enclosing_function)
            self._current_function_name = "<handler>"
            self._function_return_types.append(result)
            try:
                aborted = False
                clause.children = self._hoist_resumed_patterns(clause.children)  # type: ignore[attr-defined]
                for statement in clause.children:
                    if aborted:
                        self._raise_error("abort is terminal within a handler clause", statement, code="E0375")
                    self._safe_visit(statement)
                    aborted = statement.type == ASTType.ABORT_EXPRESSION
                if not clause.metadata.get("short_form") and not self._block_guarantees_return(clause.children):
                    self._raise_error("Handler clause must return a handle result or abort", clause, code="E0375")
            finally:
                self._function_return_types.pop()
                self._current_function_name = previous_function
                self._handler_enclosing_functions.pop()
                self._effect_clauses.pop()
                self.current_scope = previous_scope
        self._record_type(node, result)
        return node

    def _declared_result(self: Any, computation: ASTNode, expected: SemanticType) -> SemanticType:
        """Give a literal under a `handle` the type of the place of the result, and return the type it has then."""
        self._contextualize_literal(computation, expected)
        actual = self._placed_type(computation, expected)
        if self._is_assignable(expected, actual, computation):
            self._convert_storage(computation, expected)
            if isinstance(expected, (OptionType, UnionType)):
                # A handler returns its result as it is, so the value is an Option or a Union before it gets there.
                self._enter_union(computation, expected)
        return self._value_type(computation)

    def _visit_ResumeExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally:
            self._raise_error("resume is not allowed inside finally", node, code="E0375")
        if not self._effect_clauses:
            self._raise_error("resume requires a handler clause", node, code="E0375")
        if self._computation_here() is not None:
            self._raise_error(
                "'resume' is not allowed in the computation of a `handle`",
                node,
                code="E0430",
                help="Bind the value of the `resume` with a `let` before this statement",
            )
        parameter_type, result_type = self._effect_clauses[-1]
        self._visit_expecting(node.children[0], parameter_type)
        value_type = self._placed_type(node.children[0], parameter_type)  # type: ignore[attr-defined]
        if not self._is_assignable(parameter_type, value_type, node.children[0]):
            self._raise_error("resume value does not match operation return type", node, code="E0375")
        self._convert_storage(node.children[0], parameter_type)
        self._record_type(node, result_type)
        return node

    def _visit_AbortExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally:
            self._raise_error("abort is not allowed inside finally", node, code="E0375")
        if not self._effect_clauses:
            self._raise_error("abort requires a handler clause", node, code="E0375")
        result_type = self._effect_clauses[-1][1]
        self._visit_expecting(node.children[0], result_type)  # type: ignore[attr-defined]
        value_type = self._placed_type(node.children[0], result_type)  # type: ignore[attr-defined]
        if not self._is_assignable(result_type, value_type, node.children[0]):
            self._raise_error("abort value does not match handle result type", node, code="E0375")
        self._convert_storage(node.children[0], result_type)
        self._record_type(node, result_type)
        return node


__all__ = ["EffectsAnalyzerMixin"]
