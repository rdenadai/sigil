"""Call-target resolution for the blocking-effect prepass.

A `CallScanner` walks one function body or expression and yields
`(call, target, handlers)` for every call it can resolve. It tracks which
callables each local name may hold, so calls through aliases, parameters,
fields and returned callables reach their real targets.
"""

from typing import Any

from src.analyzer.symbols import ClassSymbol, EnumSymbol, FunctionSymbol, ModuleSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import ClassType, FunctionType, GenericType, OptionType, ProtocolType, TupleType, UnknownType
from src.lexer.token import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType


def merge(scope, branches):
    for local in scope:
        values = {}
        for branch, declared in branches:
            for target in scope[local] if local in declared else branch[local]:
                values[id(target)] = target
        scope[local] = tuple(values.values())


def tuple_annotation_shape(annotation):
    if annotation is None or annotation.type != ASTType.GENERIC_TYPE:
        return None
    if annotation.value == TokenAnnotationTypes.TUPLE and all(
        child.type != ASTType.ELLIPSIS_LITERAL for child in annotation.children
    ):
        return TupleType(tuple(UnknownType() for _ in annotation.children))
    if str(annotation.value).lower() == "option" and len(annotation.children) == 1:
        inner = tuple_annotation_shape(annotation.children[0])
        if inner is not None:
            return OptionType(inner)
    return None


class CallScanner:
    """Per-scan state for one body or expression of the blocking-effect prepass."""

    def __init__(self, inference: Any, function_name: str) -> None:
        self.inference = inference
        self.analyzer = inference.analyzer
        self.function_name = function_name
        self.expanding_records: set[int] = set()
        self.loop_cache: dict = {}
        self.loop_dependencies: dict = {}

    def loop_names_for(self, statement):
        key = id(statement)
        if key in self.loop_dependencies:
            return self.loop_dependencies[key]
        names = set()
        pending = [statement]
        while pending:
            current = pending.pop()
            if not isinstance(current, ASTNode):
                continue
            if current.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
                self.loop_dependencies[key] = None
                return None
            if current.type in {
                ASTType.IDENTIFIER,
                ASTType.IDENTIFIER_PATTERN,
                ASTType.BINDING_PATTERN,
                ASTType.CALL_EXPRESSION,
                ASTType.CLASS_MEMBER_ACCESS,
            }:
                names.add(str(current.value))
            elif current.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                names.add(current.value.name)
            pending.extend(current.children)
            values = current.value if isinstance(current.value, (list, tuple)) else (current.value,)
            pending.extend(value for value in values if isinstance(value, ASTNode))
        self.loop_dependencies[key] = frozenset(names)
        return self.loop_dependencies[key]

    def member_owner(self, owner):
        if isinstance(owner, VariableSymbol):
            kind = owner.type.base if isinstance(owner.type, GenericType) else owner.type
            if isinstance(kind, (ClassType, ProtocolType)):
                return self.analyzer.current_scope.lookup(kind.name) or self.analyzer._lookup_symbol_by_codegen_name(
                    kind.name
                )
            return None
        return owner

    def member_call_targets(self, name, member_name, scope):
        owners = scope[name] if name in scope else (self.analyzer.current_scope.lookup(name),)
        for receiver in owners:
            owner = self.member_owner(receiver)
            bound = isinstance(receiver, VariableSymbol)
            if isinstance(owner, ModuleSymbol):
                yield owner.members.get(member_name), False
            elif isinstance(owner, ProtocolSymbol) and bound:
                requirement = self.inference.protocol_requirement(owner, member_name)
                if requirement is not None:
                    yield requirement, True
            elif isinstance(owner, ClassSymbol):
                for candidate in owner.mro or (owner.name,):
                    if (method := self.inference.class_method(owner, candidate, member_name)) is not None:
                        yield method, bound
                        break

    def expression_calls(self, expression, scope, member_call=False, handlers=()):
        while expression.type == ASTType.COALESCE_EXPRESSION:
            left, expression = expression.children
            yield from self.expression_calls(left, scope, handlers=handlers)
            member_call = False
        if expression.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
            return
        if expression.type == ASTType.CALL_EXPRESSION:
            self.record_spread_arities(expression, scope)
        if expression.type == ASTType.RECORD_LITERAL and id(expression) not in self.expanding_records:
            yield from self.record_default_calls(expression, handlers)
        if (
            expression.type == ASTType.STRING_TEMPLATE
            or expression.type == ASTType.CALL_EXPRESSION
            and expression.value == "print"
            or expression.type == ASTType.CAST_EXPRESSION
            and expression.value == TokenAnnotationTypes.STRING
        ):
            yield from self.template_calls(expression, scope, handlers)
        if expression.type in {ASTType.MATCH_EXPRESSION, ASTType.MATCH_STATEMENT}:
            yield from self.match_calls(expression, scope, handlers)
            return
        if expression.type == ASTType.HANDLE_EXPRESSION:
            yield from self.handle_calls(expression, scope, handlers)
            return
        if expression.type == ASTType.SAFE_MEMBER_EXPRESSION:
            yield from self.safe_member_calls(expression, scope, handlers)
            return
        if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
            if (yield from self.member_access_calls(expression, scope, handlers)):
                return
        if expression.type == ASTType.CALL_EXPRESSION and not member_call:
            yield from self.direct_calls(expression, scope, handlers)
        if isinstance(expression.value, ASTNode):
            yield from self.expression_calls(expression.value, scope, handlers=handlers)
        for child in expression.children:
            if isinstance(child, ASTNode):
                yield from self.expression_calls(
                    child,
                    scope,
                    expression.type == ASTType.CLASS_MEMBER_ACCESS and child.type == ASTType.CALL_EXPRESSION,
                    handlers,
                )

    def record_spread_arities(self, expression, scope):
        for argument in expression.children:
            if argument.type != ASTType.SPREAD_EXPRESSION:
                continue
            source = argument.children[0]
            if source.type == ASTType.TUPLE_LITERAL:
                continue
            kinds = self.spread_source_types(source, scope)
            arities = {len(kind.elements) for kind in kinds if isinstance(kind, TupleType) and not kind.variadic}
            if kinds and len(arities) == 1 and all(isinstance(kind, TupleType) and not kind.variadic for kind in kinds):
                argument.metadata["prepass_spread_arity"] = arities.pop()
            else:
                argument.metadata.pop("prepass_spread_arity", None)

    def record_default_calls(self, expression, handlers):
        self.expanding_records.add(id(expression))
        try:
            for default in self.inference.record_defaults(expression):
                yield from self.expression_calls(default, {}, handlers=handlers)
        finally:
            self.expanding_records.remove(id(expression))

    def template_calls(self, expression, scope, handlers):
        for child in expression.children:
            if (method := self.inference.called_method(child)) is not None:
                yield child, method, handlers
                continue
            for target in self.callable_targets(child, scope):
                kind = target.type.base if isinstance(target.type, GenericType) else target.type
                if not isinstance(kind, ClassType):
                    continue
                owner = self.analyzer.current_scope.lookup(kind.name) or self.analyzer._lookup_symbol_by_codegen_name(
                    kind.name
                )
                if not isinstance(owner, ClassSymbol):
                    continue
                for candidate in owner.mro or (owner.name,):
                    method = self.inference.class_method(owner, candidate, "to_string")
                    if method is not None:
                        yield child, method, handlers
                        break

    def match_calls(self, expression, scope, handlers):
        yield from self.expression_calls(expression.value, scope, handlers=handlers)
        subject = self.callable_targets(expression.value, scope)
        for arm in expression.children:
            arm_scope = dict(scope)
            pattern = arm.children[0]
            pending = [pattern]
            while pending:
                binding = pending.pop()
                if binding.type in {ASTType.IDENTIFIER_PATTERN, ASTType.BINDING_PATTERN}:
                    arm_scope[str(binding.value)] = subject if binding is pattern else ()
                pending.extend(child for child in binding.children if isinstance(child, ASTNode))
            for child in arm.children[1:]:
                yield from self.expression_calls(child, arm_scope, handlers=handlers)

    def handle_calls(self, expression, scope, handlers):
        handled = {(self.analyzer._effect_name(clause.value[0]), clause.value[1]) for clause in expression.children[1:]}
        yield from self.expression_calls(expression.children[0], scope, handlers=(*handlers, handled))
        branches = [(dict(scope), set())]
        for clause in expression.children[1:]:
            clause_scope = dict(scope)
            bindings = set(clause.value[2])
            clause_scope.update({binding: () for binding in bindings})
            declared = yield from self.scan(clause.children, clause_scope, handlers)
            branches.append((clause_scope, declared | bindings))
        merge(scope, branches)

    def safe_member_calls(self, expression, scope, handlers):
        receiver, member = expression.children
        yield from self.expression_calls(receiver, scope, handlers=handlers)
        if receiver.type == ASTType.IDENTIFIER:
            name = str(receiver.value)
            narrowed = []
            for target in scope.get(name, (self.analyzer.current_scope.lookup(name),)):
                if isinstance(target, VariableSymbol) and isinstance(target.type, OptionType):
                    narrowed.append(VariableSymbol(name, target.type.inner))
            access = ASTNode(ASTType.CLASS_MEMBER_ACCESS, name, [member], expression.token)
            yield from self.expression_calls(access, {**scope, name: tuple(narrowed)}, handlers=handlers)
        else:
            yield from self.expression_calls(member, scope, member_call=True, handlers=handlers)

    def member_access_calls(self, expression, scope, handlers):
        """Yield calls of `owner.member...`; return True when a field chain consumed the access."""
        member = expression.children[0]
        name = str(expression.value)
        receiver = expression.metadata.get("junction_receiver_expression")
        if (
            isinstance(receiver, ASTNode)
            and receiver.type == ASTType.INDEX_EXPRESSION
            and receiver.children[0].type == ASTType.IDENTIFIER
            and (indexed := str(receiver.children[0].value)) not in scope
            and isinstance(self.analyzer.current_scope.lookup(indexed), (ClassSymbol, EnumSymbol))
        ):
            # `Box[Item].make()` still reads as an index here; a type cannot be indexed, so Item is its argument.
            name = indexed
        elif isinstance(receiver, ASTNode):
            # The receiver of `make().read()` is an expression; its access has no name to look up.
            yield from self.expression_calls(receiver, scope, handlers=handlers)
            scope = {**scope, name: self.callable_targets(receiver, scope)}
        if member.type == ASTType.CALL_EXPRESSION and (method := self.inference.called_method(member)) is not None:
            if not method.is_static:
                self.inference.bound_method_calls.add(id(member))
            yield member, method, handlers
        elif member.type == ASTType.CALL_EXPRESSION:
            for target, bound in self.member_call_targets(name, str(member.value), scope):
                if bound:
                    self.inference.bound_method_calls.add(id(member))
                yield member, target, handlers
        elif member.type == ASTType.CLASS_MEMBER_ACCESS:
            owners = scope[name] if name in scope else (self.analyzer.current_scope.lookup(name),)
            handled_chain = False
            for receiver in owners:
                owner = self.member_owner(receiver)
                if isinstance(owner, ClassSymbol) and (field := self.inference.class_field(owner, str(member.value))):
                    nested_scope = {**scope, str(member.value): (field,)}
                    yield from self.expression_calls(member, nested_scope, handlers=handlers)
                    handled_chain = True
            return handled_chain
        return False

    def direct_calls(self, expression, scope, handlers):
        call_name = str(expression.value)
        receiver = expression.metadata.get("junction_callable_receiver_expression")
        if (
            call_name == "__junction_index_call"
            and isinstance(receiver, ASTNode)
            and receiver.type == ASTType.INDEX_EXPRESSION
            and receiver.children[0].type == ASTType.IDENTIFIER
        ):
            indexed_name = str(receiver.children[0].value)
            targets = scope.get(indexed_name, (self.analyzer.current_scope.lookup(indexed_name),))
            for target in targets:
                if isinstance(target, FunctionSymbol):
                    yield expression, target, handlers
        if call_name == "super" and self.function_name in self.inference.method_owners:
            owner = self.inference.method_owners[self.function_name]
            for ancestor in owner.mro[1:]:
                target = self.inference.class_method(owner, ancestor, "new")
                if target is not None:
                    self.inference.bound_method_calls.add(id(expression))
                    yield expression, target, handlers
        elif call_name in scope:
            for target in scope[call_name]:
                yield expression, target, handlers
        else:
            yield expression, self.analyzer.current_scope.lookup(call_name), handlers

    def capture_scope(self, local, scope):
        captured = self.inference.captured_aliases.setdefault(local.name, {})
        for key, targets in scope.items():
            known = {id(target): target for target in captured.get(key, ())}
            known.update({id(target): target for target in targets})
            captured[key] = tuple(known.values())

    def callable_targets(self, expression, scope):
        if expression is None:
            return ()
        if expression.type == ASTType.TUPLE_LITERAL:
            key = (id(expression), 0)
            kind = TupleType(tuple(UnknownType() for _ in expression.children))
            return (self.inference.callable_results.setdefault(key, VariableSymbol("$tuple", kind)),)
        if expression.type == ASTType.IDENTIFIER:
            name = str(expression.value)
            candidates = scope[name] if name in scope else (self.analyzer.current_scope.lookup(name),)
            return tuple(item for item in candidates if isinstance(item, (FunctionSymbol, VariableSymbol)))
        if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
            owner_name = str(expression.value)
            owner = None if owner_name in scope else self.analyzer.current_scope.lookup(owner_name)
            member = expression.children[0]
            if isinstance(owner, ModuleSymbol) and member.type == ASTType.CLASS_MEMBER_ACCESS:
                target = owner.members.get(str(member.value))
                if isinstance(target, (FunctionSymbol, VariableSymbol)):
                    return (target,)
            if member.type == ASTType.CLASS_MEMBER_ACCESS and not member.children:
                owners = map(self.member_owner, scope.get(owner_name, ()))
                fields = [
                    self.inference.class_field(owner, str(member.value))
                    for owner in owners
                    if isinstance(owner, ClassSymbol)
                ]
                return tuple(field for field in fields if field is not None)
        if expression.type == ASTType.TERNARY_EXPRESSION:
            candidates = {}
            for branch in expression.children[1:]:
                candidates.update({id(target): target for target in self.callable_targets(branch, scope)})
            return tuple(candidates.values())
        if expression.type == ASTType.LAMBDA_EXPRESSION:
            local = self.inference.declaration_symbols.get(id(expression))
            if local is not None:
                self.capture_scope(local, scope)
                return (local,)
        if expression.type == ASTType.CALL_EXPRESSION:
            return self.call_result_targets(expression, scope)
        if expression.type == ASTType.MATCH_EXPRESSION:
            candidates = {}
            for arm in expression.children:
                candidates.update({id(target): target for target in self.callable_targets(arm.children[-1], scope)})
            return tuple(candidates.values())
        if expression.type == ASTType.HANDLE_EXPRESSION:
            return self.handle_result_targets(expression, scope)
        return ()

    def call_result_targets(self, expression, scope):
        name = str(expression.value)
        sources = scope[name] if name in scope else (self.analyzer.current_scope.lookup(name),)
        results = []
        for source in sources:
            if isinstance(source, ClassSymbol):
                key = (id(expression), id(source))
                results.append(self.inference.callable_results.setdefault(key, VariableSymbol(name, source.type)))
                continue
            signature = getattr(source, "type", None)
            if isinstance(signature, FunctionType) and (
                isinstance(signature.returns, (FunctionType, ClassType, TupleType, OptionType))
                or isinstance(signature.returns, GenericType)
                and isinstance(signature.returns.base, ClassType)
            ):
                key = (id(expression), id(source))
                results.append(self.inference.callable_results.setdefault(key, VariableSymbol(name, signature.returns)))
        return tuple(results)

    def handle_result_targets(self, expression, scope):
        candidates = {id(target): target for target in self.callable_targets(expression.children[0], scope)}
        pending = list(expression.children[1:])
        while pending:
            current = pending.pop()
            if current.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
                continue
            if (
                current.type in {ASTType.RETURN_STATEMENT, ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
                and current.children
            ):
                value = current.children[0]
                if value.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION} and value.children:
                    value = value.children[0]
                candidates.update({id(target): target for target in self.callable_targets(value, scope)})
            pending.extend(child for child in current.children if isinstance(child, ASTNode))
            if isinstance(current.value, (list, tuple)):
                pending.extend(child for child in current.value if isinstance(child, ASTNode))
        return tuple(candidates.values())

    def spread_source_types(self, expression, scope):
        if expression.type == ASTType.COALESCE_EXPRESSION:
            return tuple(
                kind.inner if isinstance(kind, OptionType) else None
                for kind in self.spread_source_types(expression.children[0], scope)
            )
        if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
            member = expression.children[0]
            if member.type == ASTType.CALL_EXPRESSION:
                kinds = []
                for target, _ in self.member_call_targets(str(expression.value), str(member.value), scope):
                    signature = getattr(target, "type", None)
                    kind = signature.returns if isinstance(signature, FunctionType) else None
                    if not isinstance(kind, (TupleType, OptionType)):
                        declaration = getattr(target, "declaration", None)
                        kind = tuple_annotation_shape(
                            getattr(getattr(declaration, "value", None), "return_type_node", None)
                        )
                    kinds.append(kind)
                return tuple(kinds)
        return tuple(target.type for target in self.callable_targets(expression, scope))

    def scan(self, statements, scope, handlers=()):
        """Yield the calls of a statement list; return the names it declares."""
        declared = set()
        for statement in statements:
            if statement.type == ASTType.FUNCTION_DECLARATION:
                local = self.inference.declaration_symbols.get(id(statement))
                scope[statement.value.name] = (local,) if local is not None else ()
                declared.add(statement.value.name)
                if local is not None:
                    self.capture_scope(local, scope)
                continue
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                yield from self.conditional_calls(statement, scope, handlers)
                continue
            if statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
                yield from self.loop_calls(statement, scope, handlers)
                continue
            if statement.type == ASTType.TRY_STATEMENT:
                yield from self.try_calls(statement, scope, handlers)
                continue
            yield from self.expression_calls(statement, scope, handlers=handlers)
            self.bind_statement(statement, scope, declared)
        return declared

    def conditional_calls(self, statement, scope, handlers):
        branches = []
        for arm in statement.children:
            if isinstance(arm.value, ASTNode):
                yield from self.expression_calls(arm.value, scope, handlers=handlers)
            branch = dict(scope)
            branch_declared = yield from self.scan(arm.children, branch, handlers)
            branches.append((branch, branch_declared))
        if not statement.children or statement.children[-1].type != ASTType.ELSE_STATEMENT:
            branches.append((dict(scope), set()))
        merge(scope, branches)

    def loop_calls(self, statement, scope, handlers):
        """Rescan a loop body until its aliases settle, caching the result per incoming scope."""
        dependencies = self.loop_names_for(statement)
        key = (
            id(statement),
            tuple(
                (name, tuple(id(target) for target in scope[name]))
                for name in sorted(dependencies or ())
                if name in scope
            ),
            tuple(frozenset(handler) for handler in handlers),
        )
        if dependencies is not None and key in self.loop_cache:
            cached_scope, cached_calls = self.loop_cache[key]
            scope.update(cached_scope)
            yield from cached_calls
            return
        calls = []
        if statement.type == ASTType.FOR_STATEMENT:
            count = len(statement.value)
            calls.extend(self.expression_calls(statement.children[count], scope, handlers=handlers))
            body = statement.children[count + 1 :]
            loop_names = {str(item.value) for item in statement.value}
        else:
            body = statement.children
            loop_names = set()
        incoming = dict(scope)
        while True:
            if statement.type == ASTType.LOOP_STATEMENT and isinstance(statement.value, ASTNode):
                calls.extend(self.expression_calls(statement.value, incoming, handlers=handlers))
            branch = dict(incoming)
            branch.update({local: () for local in loop_names})
            nested = self.scan(body, branch, handlers)
            while True:
                try:
                    calls.append(next(nested))
                except StopIteration as completed:
                    branch_declared = completed.value
                    break
            merged = dict(incoming)
            merge(merged, [(incoming, set()), (branch, branch_declared | loop_names)])
            if merged == incoming:
                break
            incoming = merged
        scope.update(incoming)
        if dependencies is not None:
            self.loop_cache[key] = (
                {name: incoming[name] for name in dependencies if name in incoming},
                tuple(calls),
            )
        yield from calls

    def try_calls(self, statement, scope, handlers):
        protected = dict(scope)
        protected_declared = yield from self.scan(statement.value, protected, handlers)
        branches = [(protected, protected_declared)]
        for clause in statement.children:
            if clause.type == ASTType.CATCH_CLAUSE:
                branch = dict(scope)
                branch_declared = yield from self.scan(clause.children, branch, handlers)
                branches.append((branch, branch_declared))
        merge(scope, branches)
        for clause in statement.children:
            if clause.type == ASTType.FINALLY_CLAUSE:
                final_scope = dict(scope)
                final_declared = yield from self.scan(clause.children, final_scope, handlers)
                merge(scope, [(final_scope, final_declared)])

    def bind_statement(self, statement, scope, declared):
        """Record which callables a declaration or plain assignment binds to its target."""
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            target = statement.value.name
            initializer = statement.children[0] if statement.children else None
            declared.add(target)
        elif statement.type == ASTType.ASSIGNMENT_EXPRESSION and statement.children[0].type == ASTType.IDENTIFIER:
            target = str(statement.children[0].value)
            initializer = statement.children[1]
        else:
            return
        scope[target] = self.callable_targets(initializer, scope)
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            annotation = statement.value.type_name
            if annotation is None and statement.value.declared_type is not None:
                annotation = str(statement.value.declared_type.value)
            declared_class = self.analyzer.current_scope.lookup(annotation) if annotation else None
            if isinstance(declared_class, ClassSymbol):
                key = (id(statement), id(declared_class))
                scope[target] = (
                    self.inference.callable_results.setdefault(key, VariableSymbol(target, declared_class.type)),
                )
