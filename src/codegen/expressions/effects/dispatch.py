"""Statically bounded dispatch for effectful callable values."""

from dataclasses import replace

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, EffectSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import ClassType, EnumType, FunctionType, GenericType, RecordType
from src.codegen.expressions.effects.frames import EffectAbort
from src.parser.schema import ASTNode, ASTType


class EffectDispatchCodegenMixin:
    def _effect_symbol(self, name):
        symbol = self._analysis["symbols"].get(name)
        if isinstance(symbol, EffectSymbol):
            return symbol
        return next(
            (
                candidate
                for candidate in self._analysis["symbols"].values()
                if isinstance(candidate, EffectSymbol) and (candidate.codegen_name or candidate.name) == name
            ),
            None,
        )

    def _stringable_owner(self, kind):
        """Return the class in the MRO of `kind` that defines `to_string`, and that method."""
        kind = kind.base if isinstance(kind, GenericType) else kind
        symbol = self._class_symbol_by_name(kind.name) if isinstance(kind, ClassType) else None
        owner_name = self._method_owner(kind.name, "to_string") if isinstance(symbol, ClassSymbol) else None
        owner = self._class_mro_symbol(symbol, owner_name) if owner_name is not None else None
        return (owner, owner.methods["to_string"]) if isinstance(owner, ClassSymbol) else (None, None)

    def _function_has_indirect_effect(self, node: ASTNode) -> bool:
        pending = list(node.children)
        while pending:
            child = pending.pop()
            if not isinstance(child, ASTNode) or child.type in {
                ASTType.FUNCTION_DECLARATION,
                ASTType.LAMBDA_EXPRESSION,
            }:
                continue
            if child.type == ASTType.STRING_TEMPLATE:
                for piece in child.children:
                    _, method = self._stringable_owner(self._node_semantic_type(piece))
                    if method is not None and method.type.effects - {"Blocking"}:
                        return True
            if child.type == ASTType.RECORD_LITERAL:
                kind = self._node_semantic_type(child)
                name = (
                    kind.base.name
                    if isinstance(kind, GenericType)
                    else kind.name
                    if isinstance(kind, RecordType)
                    else None
                )
                record = (
                    kind.symbol.variants[str(child.value).rpartition(".")[2]]
                    if isinstance(kind, EnumType)
                    else self._analysis["symbols"].get(name)
                )
                supplied = {str(field.value) for field in child.children}
                if isinstance(record, RecordSymbol) and any(
                    field.initializer_effects - {"Blocking"}
                    for field_name, field in record.fields.items()
                    if field_name not in supplied
                ):
                    return True
            if child.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                if (
                    child.type == ASTType.CALL_EXPRESSION
                    and child.value in {"reduce", "each"}
                    and child.children
                    and self._is_builtin_call(child.value, child)
                ):
                    callback = self._node_semantic_type(child.children[-1])
                    if isinstance(callback, FunctionType) and callback.effects - {"Blocking"}:
                        return True
                symbol = child.metadata.get("resolved_symbol")
                if (
                    child.type == ASTType.CALL_EXPRESSION
                    and isinstance(symbol, ClassSymbol)
                    and self._constructor_effects(symbol) - {"Blocking"}  # type: ignore[attr-defined]
                ):
                    # This may run for an open body, where the class has no constructor to look at yet.
                    return True
                signature = (
                    self._runtime_cps_method_signature(child)
                    if child.type == ASTType.CLASS_MEMBER_ACCESS
                    else child.metadata.get("specialized_signature") or getattr(symbol, "type", None)
                )
                if isinstance(signature, FunctionType) and signature.effects - {"Blocking"}:
                    return True
                # A method the lookup cannot see must still reach continuation lowering, which rejects what it
                # cannot lower, instead of a plain body that drops the effect.
                if (
                    child.type == ASTType.CLASS_MEMBER_ACCESS
                    and signature is None
                    and self._analyzed_member_effects(child)
                ):
                    return True
                omitted = child.metadata.get("bound_argument_defaults", ())
                default_effects = signature.default_effects if isinstance(signature, FunctionType) else ()
                if isinstance(signature, FunctionType) and signature.parameter_names[:1] == ("self",):
                    default_effects = default_effects[1:]
                if isinstance(signature, FunctionType) and any(
                    used and effects - {"Blocking"} for used, effects in zip(omitted, default_effects, strict=False)
                ):
                    return True
            pending.extend(child.children)
            if isinstance(child.value, ASTNode):
                pending.append(child.value)
            elif isinstance(child.value, (list, tuple)):
                pending.extend(value for value in child.value if isinstance(value, ASTNode))
        return False

    def _analyzed_member_effects(self, node: ASTNode) -> frozenset[str]:
        """Return the effects the analyzer resolved for a class method call."""
        member = node.children[0] if node.children else None
        if member is None or member.type != ASTType.CALL_EXPRESSION or not member.metadata.get("resolved_method_owner"):
            return frozenset()
        owner = self._method_owner_symbol(member)  # type: ignore[attr-defined]
        method = owner.methods.get(str(member.value)) if isinstance(owner, ClassSymbol) else None
        signature = member.metadata.get("specialized_signature") or getattr(method, "type", None)
        return signature.effects - {"Blocking"} if isinstance(signature, FunctionType) else frozenset()

    def _local_effect_sources(
        self, call: ASTNode, seen: frozenset[int] = frozenset()
    ) -> tuple[tuple[ASTNode, ir.Function, ASTNode | None], ...]:
        symbol = call.metadata.get("resolved_symbol")
        if not isinstance(symbol, VariableSymbol) or not isinstance(symbol.type, FunctionType) or id(symbol) in seen:
            return ()
        seen = seen | {id(symbol)}
        main = next((node for node in self._ast.get("body", ()) if node.type == ASTType.MAIN_DECLARATION), None)
        if main is None:
            return ()
        declarations = [
            node
            for node in main.children
            if node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and node.value.name == call.value
        ]
        if len(declarations) != 1 or declarations[0].metadata.get("declared_symbol") is not symbol:
            return ()

        def sources_for(value: ASTNode) -> tuple[tuple[ASTNode, ir.Function, ASTNode | None], ...]:
            if value.type == ASTType.CALL_EXPRESSION:
                selector = self._effect_source(value)
                if (
                    selector is None
                    or not self._handle_computation_is_pure(value)
                    or len(value.children) != len(selector.value.params)
                    or not selector.children
                ):
                    return ()
                aliases = {}
                if len(selector.children) > 1:
                    for declaration in selector.children[:-1]:
                        declared = declaration.metadata.get("declared_symbol")
                        if (
                            declaration.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                            or not isinstance(declared, VariableSymbol)
                            or len(declaration.children) != 1
                            or declaration.children[0].type not in {ASTType.IDENTIFIER, ASTType.LAMBDA_EXPRESSION}
                        ):
                            return ()
                        aliases[id(declared)] = declaration.children[0]
                if selector.children[-1].type == ASTType.RETURN_STATEMENT and selector.children[-1].children:
                    returned = selector.children[-1].children[0]
                    for _ in aliases:
                        if returned.type != ASTType.IDENTIFIER:
                            break
                        alias = aliases.get(id(returned.metadata.get("resolved_symbol")))
                        if alias is None:
                            break
                        returned = alias
                    if returned.type == ASTType.LAMBDA_EXPRESSION:
                        return sources_for(returned)
                    if returned.type == ASTType.IDENTIFIER and isinstance(
                        returned.metadata.get("resolved_symbol"), VariableSymbol
                    ):
                        position = next(
                            (
                                index
                                for index, parameter in enumerate(selector.value.params)
                                if parameter.name == returned.value
                            ),
                            None,
                        )
                        if position is not None and value.children[position].type == ASTType.IDENTIFIER:
                            return sources_for(value.children[position])
                    return ()
                if len(selector.children) != 1:
                    return ()
                if selector.children[0].type != ASTType.CONDITIONAL_STATEMENT:
                    return ()
                branches = selector.children[0].children
                if (
                    len(branches) != 2
                    or branches[0].type != ASTType.IF_STATEMENT
                    or branches[1].type != ASTType.ELSE_STATEMENT
                ):
                    return ()
                selected = []
                for branch in branches:
                    if (
                        len(branch.children) != 1
                        or branch.children[0].type != ASTType.RETURN_STATEMENT
                        or not branch.children[0].children
                        or branch.children[0].children[0].type not in {ASTType.IDENTIFIER, ASTType.LAMBDA_EXPRESSION}
                    ):
                        return ()
                    candidates = sources_for(branch.children[0].children[0])
                    if not candidates:
                        return ()
                    selected.extend(candidates)
                return tuple(
                    {function.name: (source, function, origin) for source, function, origin in selected}.values()
                )
            if value.type == ASTType.LAMBDA_EXPRESSION:
                function = value.metadata.get("effect_dispatch_function")
                captures = value.metadata.get("effect_captures")
                body = value.children[0] if len(value.children) == 1 else None
                suffix = body if body is not None and body.type == ASTType.BINARY_EXPRESSION else None
                called = suffix.children[0] if suffix is not None else body
                if (
                    isinstance(function, ir.Function)
                    and captures is not None
                    and body is not None
                    and len(value.value.params) == len(call.children)
                    and self._handle_computation_is_pure(body)
                ):
                    declaration = replace(value.value, name=f"{function.name}.effect")
                    returned = ASTNode(ASTType.RETURN_STATEMENT, children=[body], token=value.token)
                    source = ASTNode(
                        ASTType.FUNCTION_DECLARATION,
                        declaration,
                        [returned],
                        value.token,
                        {"cps_signature": self._analysis["node_types"][id(value)]},
                    )
                    return ((source, function, value),)
                if (
                    captures is None
                    or len(value.value.params) != len(call.children)
                    or called is None
                    or called.type not in {ASTType.CALL_EXPRESSION, ASTType.PERFORM_EXPRESSION}
                    or value.value.params
                    and called.type == ASTType.CALL_EXPRESSION
                    or suffix is not None
                    and (
                        suffix.value not in {"+", "-", "*"}
                        or suffix.children[1].type != ASTType.INTEGER_LITERAL
                        and not (
                            suffix.children[1].type == ASTType.IDENTIFIER
                            and (
                                suffix.children[1].value in captures
                                or any(parameter.name == suffix.children[1].value for parameter in value.value.params)
                            )
                            and isinstance(self._llvm_type(self._node_semantic_type(suffix.children[1])), ir.IntType)
                        )
                    )
                    or not isinstance(function, ir.Function)
                ):
                    return ()
                if any(
                    argument.type
                    not in {
                        ASTType.INTEGER_LITERAL,
                        ASTType.FLOAT_LITERAL,
                        ASTType.BOOLEAN_LITERAL,
                        ASTType.STRING_LITERAL,
                        ASTType.CHAR_LITERAL,
                        ASTType.BYTE_LITERAL,
                        ASTType.NONE_LITERAL,
                    }
                    and not (
                        argument.type == ASTType.IDENTIFIER
                        and (
                            argument.value in captures
                            or any(parameter.name == argument.value for parameter in value.value.params)
                        )
                    )
                    for argument in called.children
                ):
                    return ()
                if called.type == ASTType.PERFORM_EXPRESSION:
                    declaration = replace(value.value, name=f"{function.name}.effect")
                    returned = ASTNode(ASTType.RETURN_STATEMENT, children=[body], token=value.token)
                    source = ASTNode(
                        ASTType.FUNCTION_DECLARATION,
                        declaration,
                        [returned],
                        value.token,
                        {"cps_signature": self._analysis["node_types"][id(value)]},
                    )
                    return ((source, function, value),)
                source = self._effect_source(called)
                if source is None or len(called.children) != len(source.value.params):
                    return ()
                return ((source, function, value),) if self._function_has_perform(source) else ()
            if value.type != ASTType.IDENTIFIER:
                return ()
            resolved = value.metadata.get("resolved_symbol")
            if isinstance(resolved, VariableSymbol) and not resolved.is_mutable:
                resolved = resolved.callable_target
            if isinstance(resolved, VariableSymbol) and resolved.is_mutable:
                alias = ASTNode(ASTType.CALL_EXPRESSION, value.value, list(call.children), metadata=value.metadata)
                return self._local_effect_sources(alias, seen)
            source = next(
                (
                    source
                    for source in self._ast.get("body", ())
                    if source.type == ASTType.FUNCTION_DECLARATION
                    and resolved is self._analysis["symbols"].get(source.value.name)
                    and (
                        self._function_has_perform(source)
                        or not self._function_has_indirect_effect(source)
                        and bool(self._analysis["symbols"][source.value.name].type.effects - {"Blocking"})
                    )
                ),
                None,
            )
            if source is None:
                return ()
            symbol = self._analysis["symbols"][source.value.name]
            function = self.module.globals.get(symbol.codegen_name or source.value.name)
            return ((source, function, None),) if isinstance(function, ir.Function) else ()

        initial = sources_for(declarations[0].children[0])
        if not initial:
            return ()
        sources = {function.name: (source, function, origin) for source, function, origin in initial}

        def visit(node: ASTNode) -> bool:
            if node.type == ASTType.FUNCTION_DECLARATION:
                return False
            if node.type == ASTType.LAMBDA_EXPRESSION:
                captures = node.metadata.get("effect_captures")
                return captures is not None and call.value not in captures
            if (
                node is not declarations[0]
                and node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and node.value.name == call.value
            ):
                return False
            if node.type == ASTType.ASSIGNMENT_EXPRESSION and node.children[0].type == ASTType.IDENTIFIER:
                if node.children[0].value == call.value:
                    candidates = sources_for(node.children[1])
                    if not candidates:
                        return False
                    sources.update(
                        (function.name, (source, function, origin)) for source, function, origin in candidates
                    )
            return all(visit(child) for child in node.children if isinstance(child, ASTNode)) and (
                not isinstance(node.value, ASTNode) or visit(node.value)
            )

        if not all(visit(statement) for statement in main.children):
            return ()
        return tuple(sources.values())

    def _emit_mutable_effect_handle(
        self,
        node: ASTNode,
        sources: tuple[tuple[ASTNode, ir.Function, ASTNode | None], ...],
        suffix: ASTNode | None = None,
    ):
        call = node.children[0]
        slot = self._locals.get(str(call.value))
        result_type = self._node_semantic_type(node)
        if slot is None or (
            not isinstance(self._llvm_type(result_type), (ir.IntType, ir.FloatType, ir.DoubleType))
            and not self._supported_managed_effect_type(result_type)
        ):
            raise self._error("Continuation lowering requires a scalar, string, or list local Callable")
        callable_value = self._builder.load(slot, name="effect_callable")
        pointer = self._builder.bitcast(self._builder.extract_value(callable_value, 0), ir.IntType(8).as_pointer())
        result_slot = self._entry_alloca(self._llvm_type(result_type), "effect_dispatch_result")
        merge_block = self._builder.function.append_basic_block("effect_dispatch_merge")
        for source, function, origin in sources:
            matches = self._builder.icmp_unsigned(
                "==", pointer, self._builder.bitcast(function, ir.IntType(8).as_pointer())
            )
            matched_block = self._builder.function.append_basic_block("effect_dispatch_match")
            next_block = self._builder.function.append_basic_block("effect_dispatch_next")
            self._builder.cbranch(matches, matched_block, next_block)
            self._builder.position_at_end(matched_block)
            handled = node
            previous_locals = self._locals
            previous_types = self._local_semantic_types
            if origin is not None:
                self._locals = dict(previous_locals)
                self._local_semantic_types = dict(previous_types)
                captures = origin.metadata["effect_captures"]
                capture_types = origin.metadata["effect_capture_types"]
                environment = self._builder.extract_value(callable_value, 1)
                environment_type = self.module.context.get_identified_type(f"sigil.env.{function.name}")
                environment = self._builder.bitcast(environment, environment_type.as_pointer())
                for index, (name, semantic_type) in enumerate(zip(captures, capture_types, strict=True)):
                    self._locals[name] = self._builder.gep(
                        environment, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)), inbounds=True
                    )
                    self._local_semantic_types[name] = semantic_type
                body = origin.children[0]
                lambda_suffix = (
                    body
                    if body.type == ASTType.BINARY_EXPRESSION and body.children[0].type == ASTType.CALL_EXPRESSION
                    else None
                )
                computation = (
                    lambda_suffix.children[0]
                    if lambda_suffix is not None
                    else body
                    if body.type == ASTType.CALL_EXPRESSION
                    else ASTNode(ASTType.CALL_EXPRESSION, source.value.name, list(call.children), token=origin.token)
                )
                handled = ASTNode(
                    ASTType.HANDLE_EXPRESSION,
                    children=[computation, *node.children[1:]],
                    token=node.token,
                )
                self._synthetic_node_types[self._keep_synthetic_node(handled)] = result_type  # type: ignore[attr-defined]
            try:
                lowered = self._compose_callable_suffix(source, lambda_suffix) if origin is not None else source
                try:
                    if not self._function_has_perform(source) and suffix is None:
                        result = self._builder.extract_value(self._emit_expression(call), 1, name="effect_done")
                    else:
                        result = self._emit_suspended_function_handle(
                            handled, self._compose_callable_suffix(lowered, suffix)
                        )
                except EffectAbort as aborted:
                    result = aborted.value
            finally:
                self._locals = previous_locals
                self._local_semantic_types = previous_types
            self._builder.store(result, result_slot)
            self._builder.branch(merge_block)
            self._builder.position_at_end(next_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(merge_block)
        return self._builder.load(result_slot, name="effect_dispatch_value")
