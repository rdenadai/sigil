"""Type checking for effect operations and handlers."""

from collections import defaultdict, deque
from dataclasses import replace

from src.analyzer.symbols import (
    ClassSymbol,
    EffectSymbol,
    FunctionSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    VariableSymbol,
    qualified_codegen_name,
)
from src.analyzer.types import (
    STRING,
    ClassType,
    FunctionType,
    GenericType,
    OptionType,
    ProtocolType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnknownType,
)
from src.lexer.token import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType


class EffectsAnalyzerMixin:
    _in_finally: bool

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

    def _capture_initializer_effects(self, node: ASTNode) -> tuple[ASTNode, frozenset[str]]:
        previous = self._collecting_initializer_effects
        self._collecting_initializer_effects = True
        self._inferred_effects.append(set())
        try:
            value = self._safe_visit(node)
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
            owner = symbol.base_symbols.get(owner_name) or self.current_scope.lookup(owner_name)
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

    def _implicit_super_effects(self, symbol: ClassSymbol) -> frozenset[str]:
        effects = set()
        for owner_name in symbol.mro[1:]:
            owner = symbol.base_symbols.get(owner_name) or self.current_scope.lookup(owner_name)
            if isinstance(owner, ClassSymbol) and (constructor := owner.methods.get("new")) is not None:
                effects.update(constructor.type.effects)
                effects.update(frozenset().union(*constructor.type.default_effects))
        return frozenset(effects)

    def _validate_effect_mro_contracts(self) -> None:
        for class_symbol in self.current_scope.symbols.values():
            if not isinstance(class_symbol, ClassSymbol) or len(class_symbol.mro) < 3:
                continue
            methods: dict[str, tuple[str, FunctionSymbol]] = {}
            for owner_name in class_symbol.mro:
                owner = class_symbol.base_symbols.get(owner_name) or self.current_scope.lookup(owner_name)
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
                    expected_type = self._substitute_type(
                        method.type, self._base_type_bindings(class_symbol, owner_name)
                    )
                    selected_offset = 0 if selected.is_static else 1
                    expected_offset = 0 if method.is_static else 1
                    if (
                        selected.is_static != method.is_static
                        or len(selected.type_parameters) != len(method.type_parameters)
                        or selected.type_parameter_bounds != method.type_parameter_bounds
                        or selected_type.parameters[selected_offset:] != expected_type.parameters[expected_offset:]
                        or selected_type.parameter_names[selected_offset:]
                        != expected_type.parameter_names[expected_offset:]
                        or selected_type.returns != expected_type.returns
                    ):
                        self._raise_error(
                            f"C3-selected method '{name}' has incompatible signature with base '{owner_name}'",
                            class_symbol.declaration,
                        )
                    if not selected_type.effects <= expected_type.effects:
                        self._raise_error(
                            f"C3-selected method '{name}' adds effects to base '{owner_name}'",
                            class_symbol.declaration,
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
        )
        symbol.type = effective
        symbol.signature = effective

    def _check_effects(self, effects: frozenset[str], node: ASTNode) -> None:
        for effect in effects:
            effect = self._effect_name(effect)
            if self._in_finally and effect != "Blocking":
                self._raise_error("finally cannot suspend", node)
            covered = {operation for handler in self._effect_handlers for operation in handler.get(effect, ())}
            declared = self._effect_operations.get(effect)
            if (self._collecting_initializer_effects or self._collecting_default_effects) and self._inferred_effects:
                if effect == "Blocking" or declared is None or covered != set(declared):
                    self._inferred_effects[-1].add(effect)
                continue
            if effect == "Blocking":
                if self._inferred_effects:
                    self._inferred_effects[-1].add(effect)
                continue
            if effect not in self._current_effects and (declared is None or covered != set(declared)):
                self._raise_error(f"Unhandled effect '{effect}'", node)

    def _predeclare_effect_functions(self) -> None:
        self._predeclare_functions()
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
                expression = wrapper
                decorator = None
                if wrapper.type == ASTType.CLASS_MEMBER_ACCESS and wrapper.children:
                    module = self.current_scope.lookup(str(wrapper.value))
                    expression = wrapper.children[0]
                    if isinstance(module, ModuleSymbol):
                        decorator = module.members.get(str(expression.value))
                elif wrapper.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
                    decorator = self.current_scope.lookup(str(wrapper.value))
                signature = decorator.type if isinstance(decorator, FunctionSymbol) else None
                if expression.type == ASTType.CALL_EXPRESSION and isinstance(signature, FunctionType):
                    signature = signature.returns
                if not isinstance(signature, FunctionType) or not isinstance(signature.returns, FunctionType):
                    break
                effects = signature.returns.effects
            else:
                target.metadata["predecorated_signature"] = symbol.type
                symbol.type = replace(symbol.type, effects=effects)
                symbol.signature = symbol.type
        self._infer_blocking_effects()

    @staticmethod
    def _blocking_input_symbol() -> FunctionSymbol:
        return FunctionSymbol(
            "input",
            FunctionType("input", parameters=(), returns=STRING, effects=frozenset({"Blocking"})),
            is_builtin=True,
        )

    def _validate_effect_names(self, node: ASTNode, names: tuple[str, ...] | None = None) -> None:
        for effect in node.value.effects if names is None else names:
            if effect not in self._effect_operations and effect != "Blocking":
                self._raise_error(f"Unknown effect '{effect}'", node)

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
                self._raise_error(f"Effect '{node.value}' is reserved or already declared", node)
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
                    self._raise_error(f"Duplicate effect operation '{declaration.name}'", operation)
                parameters = tuple(
                    self._type_from_ast(param.declared_type)
                    if param.declared_type is not None
                    else self._validate_named_type(param.type_name, operation)
                    if param.type_name is not None
                    else self._annotation_type(param.value, param.type_name)
                    for param in declaration.params
                )
                for param, parameter_type in zip(declaration.params, parameters, strict=True):
                    if self._contains_unknown(parameter_type):
                        self._raise_error(f"Unknown type '{param.type_name or param.declared_type.value}'", operation)
                result = self._type_from_ast(declaration.return_type_node)
                if self._contains_unknown(result):
                    self._raise_error(f"Unknown type '{declaration.return_type_node.value}'", operation)
                operations[declaration.name] = (parameters, result)

    def _infer_blocking_effects(self) -> None:
        functions = {
            node.value.name: node
            for declaration in self._ast.get("body", [])
            if (node := self._decorated_declaration(declaration)).type
            in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}
        }
        local_symbols = {}
        prepass_symbols = {}
        declaration_symbols = {}
        class_methods = {}
        method_owners = {}
        classes = {}
        protocol_requirements: dict[str, dict[str, FunctionSymbol]] = {}

        def parameter_type(parameter, owner=None):
            if parameter.name == "self" and owner is not None:
                return owner.type
            if parameter.value == TokenAnnotationTypes.CALLABLE and parameter.declared_type is not None:
                return FunctionType("callable", effects=frozenset(parameter.declared_type.metadata.get("effects", ())))
            target = self.current_scope.lookup(parameter.type_name) if parameter.type_name else None
            return (
                target.type if isinstance(target, (ClassSymbol, ProtocolSymbol)) else SemanticType("<local parameter>")
            )

        for declaration in self._ast.get("body", []):
            node = self._decorated_declaration(declaration)
            if node.type != ASTType.PROTOCOL_DECLARATION:
                continue
            protocol = self.current_scope.lookup(str(getattr(node.value, "name", node.value)))
            if not isinstance(protocol, ProtocolSymbol):
                continue
            requirements = protocol_requirements.setdefault(protocol.name, {})
            for member in node.children:
                if member.type != ASTType.PROTOCOL_METHOD:
                    continue
                function = member.value.fn
                method_name = f"{protocol.name}.<protocol:{function.name}>"
                source = ASTNode(ASTType.FUNCTION_DECLARATION, function, [], member.token)
                symbol = FunctionSymbol(
                    method_name,
                    FunctionType(
                        method_name,
                        tuple(
                            TypeParameterType("Self") if parameter.name == "self" else parameter_type(parameter)
                            for parameter in function.params
                        ),
                        SemanticType("<protocol return>"),
                        tuple(parameter.name for parameter in function.params),
                        tuple(parameter.default for parameter in function.params),
                        self._canonical_effects(function.effects),
                    ),
                    declaration=source,
                )
                requirements[function.name] = symbol
                functions[method_name] = source
                prepass_symbols[method_name] = symbol

        for declaration in self._ast.get("body", []):
            node = self._decorated_declaration(declaration)
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            owner = self.current_scope.lookup(str(node.value))
            if not isinstance(owner, ClassSymbol):
                continue
            classes[owner.name] = owner
            for member in node.children:
                if member.type != ASTType.CLASS_METHOD:
                    continue
                method = member.value.fn
                method_name = f"{owner.name}.<method:{method.name}>"
                source = ASTNode(ASTType.FUNCTION_DECLARATION, method, member.children, member.token)
                signature = FunctionType(
                    method_name,
                    tuple(parameter_type(parameter, owner) for parameter in method.params),
                    SemanticType("<method return>"),
                    tuple(parameter.name for parameter in method.params),
                    tuple(parameter.default for parameter in method.params),
                    self._canonical_effects(method.effects),
                )
                symbol = FunctionSymbol(method_name, signature, declaration=source, is_static=member.value.is_static)
                functions[method_name] = source
                prepass_symbols[method_name] = symbol
                class_methods[(owner.name, method.name)] = symbol
                method_owners[method_name] = owner

        def class_method(owner, ancestor, method_name):
            method = class_methods.get((ancestor, method_name))
            if method is not None:
                return method
            candidate = owner if ancestor == owner.name else owner.base_symbols.get(ancestor)
            if not isinstance(candidate, ClassSymbol):
                candidate = self.current_scope.lookup(ancestor) or self._lookup_symbol_by_codegen_name(ancestor)
            return candidate.methods.get(method_name) if isinstance(candidate, ClassSymbol) else None

        def local_declarations(value):
            pending = [value]
            while pending:
                current = pending.pop()
                if isinstance(current, ASTNode):
                    if current.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
                        yield current
                        continue
                    pending.extend(reversed(current.children))
                    if isinstance(current.value, (ASTNode, list, tuple)):
                        pending.append(current.value)
                elif isinstance(current, (list, tuple)):
                    pending.extend(reversed(current))

        queue: list = [(name, node, {}) for name, node in functions.items()]
        while queue:
            owner, node, inherited = queue.pop()
            defaults = [parameter.default for parameter in node.value.params if parameter.default is not None]
            local_nodes = list(local_declarations([*defaults, *node.children]))
            direct_nodes = {id(child) for child in node.children}
            visible = dict(inherited)
            additions = []
            for index, child in enumerate(local_nodes):
                local_name = f"{owner}.<local:{index}:{child.value.name}>"
                signature = FunctionType(
                    local_name,
                    tuple(parameter_type(parameter) for parameter in child.value.params),
                    SemanticType("<local return>"),
                    tuple(parameter.name for parameter in child.value.params),
                    tuple(parameter.default for parameter in child.value.params),
                    self._canonical_effects(child.value.effects),
                )
                local_symbol = FunctionSymbol(local_name, signature, declaration=child)
                prepass_symbols[local_name] = local_symbol
                declaration_symbols[id(child)] = local_symbol
                if id(child) in direct_nodes:
                    visible[child.value.name] = local_symbol
                additions.append((local_name, child, local_symbol))
            local_symbols[owner] = visible
            for local_name, child, local_symbol in additions:
                functions[local_name] = child
                queue.append((local_name, child, {**visible, child.value.name: local_symbol}))

        def record_defaults(node):
            record = self.current_scope.lookup(str(node.value))
            if not isinstance(record, RecordSymbol) or not isinstance(record.declaration, ASTNode):
                return ()
            if any(field.type == ASTType.SPREAD_EXPRESSION for field in node.children):
                return ()
            supplied = {str(field.value) for field in node.children}
            return tuple(
                field.children[0]
                for field in record.declaration.children
                if field.type == ASTType.RECORD_FIELD and field.value.name not in supplied and field.children
            )

        def performs(node: ASTNode, handlers: tuple[set[tuple[str, str]], ...] = (), records=frozenset()):
            while node.type == ASTType.COALESCE_EXPRESSION:
                left, node = node.children
                yield from performs(left, handlers, records)
            if node.type == ASTType.RECORD_LITERAL and id(node) not in records:
                for default in record_defaults(node):
                    yield from performs(default, handlers, records | {id(node)})
            if node.type == ASTType.HANDLE_EXPRESSION:
                handled = {(self._effect_name(clause.value[0]), clause.value[1]) for clause in node.children[1:]}
                yield from performs(node.children[0], (*handlers, handled), records)
                for clause in node.children[1:]:
                    yield from performs(clause, handlers, records)
                return
            if node.type == ASTType.PERFORM_EXPRESSION:
                operation = (self._effect_name(node.value[0]), node.value[1])
                if not any(operation in handler for handler in handlers):
                    yield operation[0]
            if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
                return
            if isinstance(node.value, ASTNode):
                yield from performs(node.value, handlers, records)
            elif isinstance(node.value, (list, tuple)):
                for child in node.value:
                    if isinstance(child, ASTNode):
                        yield from performs(child, handlers, records)
            for child in node.children:
                if isinstance(child, ASTNode):
                    yield from performs(child, handlers, records)

        captured_aliases: dict = {}
        parameter_symbols: dict = {}
        callable_results: dict = {}
        bound_method_calls = set()
        field_symbols: dict = {}

        def class_field(owner, name):
            key = (id(owner), name)
            if key in field_symbols:
                return field_symbols[key]
            result = None
            for candidate in owner.mro or (owner.name,):
                current = owner if candidate == owner.name else owner.base_symbols.get(candidate)
                if not isinstance(current, ClassSymbol):
                    current = self.current_scope.lookup(candidate)
                if not isinstance(current, ClassSymbol):
                    continue
                field = current.attributes.get(name)
                if field is not None:
                    result = field
                    break
                if isinstance(current.declaration, ASTNode):
                    declaration = next(
                        (
                            child.value
                            for child in current.declaration.children
                            if child.type == ASTType.CLASS_ATTRIBUTE and child.value.name == name
                        ),
                        None,
                    )
                    if declaration is not None:
                        type_name = declaration.type_name
                        if type_name is None and declaration.declared_type is not None:
                            type_name = str(declaration.declared_type.value)
                        target = self.current_scope.lookup(type_name) if type_name else None
                        if isinstance(target, ClassSymbol):
                            result = VariableSymbol(name, target.type)
                        break
            field_symbols[key] = result
            return result

        def bounded_parameter_type(node, kind):
            if isinstance(kind, TypeParameterType):
                bounds = dict(zip(node.value.type_parameters, node.value.type_parameter_bounds, strict=True))
                bound = bounds.get(kind.name)
                bound_name = str(bound.value) if isinstance(bound, ASTNode) else bound
                protocol = self.current_scope.lookup(bound_name) if bound_name else None
                if isinstance(protocol, ProtocolSymbol):
                    return protocol.type
            return kind

        def function_calls(name: str, node: ASTNode, *, expression=None, scope_override=None):
            function_name = name
            symbol = prepass_symbols.get(name) or self.current_scope.lookup(name)
            signature = symbol.type if isinstance(symbol, FunctionSymbol) else None
            aliases = {local: (target,) for local, target in local_symbols[name].items()}
            aliases.update(captured_aliases.get(name, {}))
            for index, parameter in enumerate(node.value.params):
                kind = signature.parameters[index] if isinstance(signature, FunctionType) else None
                kind = bounded_parameter_type(node, kind)
                if isinstance(kind, (FunctionType, ClassType, ProtocolType, OptionType, TupleType)) or (
                    isinstance(kind, GenericType) and isinstance(kind.base, (ClassType, ProtocolType))
                ):
                    target = parameter_symbols.setdefault((name, index), VariableSymbol(parameter.name, kind))
                    aliases[parameter.name] = (target,)
                else:
                    aliases[parameter.name] = ()
            if scope_override is not None:
                aliases = dict(scope_override)
            expanding_records = set()
            loop_cache: dict = {}
            loop_dependencies: dict = {}

            def loop_names_for(statement):
                key = id(statement)
                if key in loop_dependencies:
                    return loop_dependencies[key]
                names = set()
                pending = [statement]
                while pending:
                    current = pending.pop()
                    if not isinstance(current, ASTNode):
                        continue
                    if current.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
                        loop_dependencies[key] = None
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
                loop_dependencies[key] = frozenset(names)
                return loop_dependencies[key]

            def member_owner(owner):
                if isinstance(owner, VariableSymbol):
                    kind = owner.type.base if isinstance(owner.type, GenericType) else owner.type
                    if isinstance(kind, (ClassType, ProtocolType)):
                        return self.current_scope.lookup(kind.name) or self._lookup_symbol_by_codegen_name(kind.name)
                    return None
                return owner

            def member_call_targets(name, member_name, scope):
                owners = scope[name] if name in scope else (self.current_scope.lookup(name),)
                for receiver in owners:
                    owner = member_owner(receiver)
                    bound = isinstance(receiver, VariableSymbol)
                    if isinstance(owner, ModuleSymbol):
                        yield owner.members.get(member_name), False
                    elif isinstance(owner, ProtocolSymbol) and bound:
                        requirement = protocol_requirements.get(owner.name, {}).get(member_name) or owner.methods.get(
                            member_name
                        )
                        if requirement is not None:
                            yield requirement, True
                    elif isinstance(owner, ClassSymbol):
                        for candidate in owner.mro or (owner.name,):
                            if (method := class_method(owner, candidate, member_name)) is not None:
                                yield method, bound
                                break

            def expression_calls(expression, scope, member_call=False, handlers=()):
                while expression.type == ASTType.COALESCE_EXPRESSION:
                    left, expression = expression.children
                    yield from expression_calls(left, scope, handlers=handlers)
                    member_call = False
                if expression.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
                    return
                if expression.type == ASTType.CALL_EXPRESSION:
                    for argument in expression.children:
                        if argument.type != ASTType.SPREAD_EXPRESSION:
                            continue
                        source = argument.children[0]
                        if source.type == ASTType.TUPLE_LITERAL:
                            continue
                        kinds = spread_source_types(source, scope)
                        arities = {
                            len(kind.elements) for kind in kinds if isinstance(kind, TupleType) and not kind.variadic
                        }
                        if (
                            kinds
                            and len(arities) == 1
                            and all(isinstance(kind, TupleType) and not kind.variadic for kind in kinds)
                        ):
                            argument.metadata["prepass_spread_arity"] = arities.pop()
                        else:
                            argument.metadata.pop("prepass_spread_arity", None)
                if expression.type == ASTType.RECORD_LITERAL and id(expression) not in expanding_records:
                    expanding_records.add(id(expression))
                    try:
                        for default in record_defaults(expression):
                            yield from expression_calls(default, {}, handlers=handlers)
                    finally:
                        expanding_records.remove(id(expression))
                if expression.type == ASTType.STRING_TEMPLATE:
                    for child in expression.children:
                        for target in callable_targets(child, scope):
                            kind = target.type.base if isinstance(target.type, GenericType) else target.type
                            if not isinstance(kind, ClassType):
                                continue
                            owner = self.current_scope.lookup(kind.name) or self._lookup_symbol_by_codegen_name(
                                kind.name
                            )
                            if not isinstance(owner, ClassSymbol):
                                continue
                            for candidate in owner.mro or (owner.name,):
                                method = class_method(owner, candidate, "to_string")
                                if method is not None:
                                    yield child, method, handlers
                                    break
                if expression.type in {ASTType.MATCH_EXPRESSION, ASTType.MATCH_STATEMENT}:
                    yield from expression_calls(expression.value, scope, handlers=handlers)
                    subject = callable_targets(expression.value, scope)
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
                            yield from expression_calls(child, arm_scope, handlers=handlers)
                    return
                if expression.type == ASTType.HANDLE_EXPRESSION:
                    handled = {
                        (self._effect_name(clause.value[0]), clause.value[1]) for clause in expression.children[1:]
                    }
                    yield from expression_calls(expression.children[0], scope, handlers=(*handlers, handled))
                    branches = [(dict(scope), set())]
                    for clause in expression.children[1:]:
                        clause_scope = dict(scope)
                        bindings = set(clause.value[2])
                        clause_scope.update({binding: () for binding in bindings})
                        declared = yield from scan(clause.children, clause_scope, handlers)
                        branches.append((clause_scope, declared | bindings))
                    merge(scope, branches)
                    return
                if expression.type == ASTType.SAFE_MEMBER_EXPRESSION:
                    receiver, member = expression.children
                    yield from expression_calls(receiver, scope, handlers=handlers)
                    if receiver.type == ASTType.IDENTIFIER:
                        name = str(receiver.value)
                        narrowed = []
                        for target in scope.get(name, (self.current_scope.lookup(name),)):
                            if isinstance(target, VariableSymbol) and isinstance(target.type, OptionType):
                                narrowed.append(VariableSymbol(name, target.type.inner))
                        access = ASTNode(ASTType.CLASS_MEMBER_ACCESS, name, [member], expression.token)
                        yield from expression_calls(access, {**scope, name: tuple(narrowed)}, handlers=handlers)
                    else:
                        yield from expression_calls(member, scope, member_call=True, handlers=handlers)
                    return
                if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
                    member = expression.children[0]
                    name = str(expression.value)
                    if member.type == ASTType.CALL_EXPRESSION:
                        for target, bound in member_call_targets(name, str(member.value), scope):
                            if bound:
                                bound_method_calls.add(id(member))
                            yield member, target, handlers
                    elif member.type == ASTType.CLASS_MEMBER_ACCESS:
                        owners = scope[name] if name in scope else (self.current_scope.lookup(name),)
                        handled_chain = False
                        for receiver in owners:
                            owner = member_owner(receiver)
                            if isinstance(owner, ClassSymbol) and (field := class_field(owner, str(member.value))):
                                nested_scope = {**scope, str(member.value): (field,)}
                                yield from expression_calls(member, nested_scope, handlers=handlers)
                                handled_chain = True
                        if handled_chain:
                            return
                if expression.type == ASTType.CALL_EXPRESSION and not member_call:
                    call_name = str(expression.value)
                    receiver = expression.metadata.get("junction_callable_receiver_expression")
                    if (
                        call_name == "__junction_index_call"
                        and isinstance(receiver, ASTNode)
                        and receiver.type == ASTType.INDEX_EXPRESSION
                        and receiver.children[0].type == ASTType.IDENTIFIER
                    ):
                        indexed_name = str(receiver.children[0].value)
                        targets = scope.get(indexed_name, (self.current_scope.lookup(indexed_name),))
                        for target in targets:
                            if isinstance(target, FunctionSymbol):
                                yield expression, target, handlers
                    if call_name == "super" and function_name in method_owners:
                        owner = method_owners[function_name]
                        for ancestor in owner.mro[1:]:
                            target = class_method(owner, ancestor, "new")
                            if target is not None:
                                bound_method_calls.add(id(expression))
                                yield expression, target, handlers
                    elif call_name in scope:
                        for target in scope[call_name]:
                            yield expression, target, handlers
                    else:
                        yield expression, self.current_scope.lookup(call_name), handlers
                if isinstance(expression.value, ASTNode):
                    yield from expression_calls(expression.value, scope, handlers=handlers)
                for child in expression.children:
                    if isinstance(child, ASTNode):
                        yield from expression_calls(
                            child,
                            scope,
                            expression.type == ASTType.CLASS_MEMBER_ACCESS and child.type == ASTType.CALL_EXPRESSION,
                            handlers,
                        )

            def merge(scope, branches):
                for local in scope:
                    values = {}
                    for branch, declared in branches:
                        for target in scope[local] if local in declared else branch[local]:
                            values[id(target)] = target
                    scope[local] = tuple(values.values())

            def capture_scope(local, scope):
                captured = captured_aliases.setdefault(local.name, {})
                for key, targets in scope.items():
                    known = {id(target): target for target in captured.get(key, ())}
                    known.update({id(target): target for target in targets})
                    captured[key] = tuple(known.values())

            def callable_targets(expression, scope):
                if expression is None:
                    return ()
                if expression.type == ASTType.TUPLE_LITERAL:
                    key = (id(expression), 0)
                    kind = TupleType(tuple(UnknownType() for _ in expression.children))
                    return (callable_results.setdefault(key, VariableSymbol("$tuple", kind)),)
                if expression.type == ASTType.IDENTIFIER:
                    name = str(expression.value)
                    candidates = scope[name] if name in scope else (self.current_scope.lookup(name),)
                    return tuple(item for item in candidates if isinstance(item, (FunctionSymbol, VariableSymbol)))
                if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
                    owner_name = str(expression.value)
                    owner = None if owner_name in scope else self.current_scope.lookup(owner_name)
                    member = expression.children[0]
                    if isinstance(owner, ModuleSymbol) and member.type == ASTType.CLASS_MEMBER_ACCESS:
                        target = owner.members.get(str(member.value))
                        if isinstance(target, (FunctionSymbol, VariableSymbol)):
                            return (target,)
                if expression.type == ASTType.TERNARY_EXPRESSION:
                    candidates = {}
                    for branch in expression.children[1:]:
                        candidates.update({id(target): target for target in callable_targets(branch, scope)})
                    return tuple(candidates.values())
                if expression.type == ASTType.LAMBDA_EXPRESSION:
                    local = declaration_symbols.get(id(expression))
                    if local is not None:
                        capture_scope(local, scope)
                        return (local,)
                if expression.type == ASTType.CALL_EXPRESSION:
                    name = str(expression.value)
                    sources = scope[name] if name in scope else (self.current_scope.lookup(name),)
                    results = []
                    for source in sources:
                        if isinstance(source, ClassSymbol):
                            key = (id(expression), id(source))
                            results.append(callable_results.setdefault(key, VariableSymbol(name, source.type)))
                            continue
                        signature = getattr(source, "type", None)
                        if isinstance(signature, FunctionType) and (
                            isinstance(signature.returns, (FunctionType, ClassType, TupleType, OptionType))
                            or isinstance(signature.returns, GenericType)
                            and isinstance(signature.returns.base, ClassType)
                        ):
                            key = (id(expression), id(source))
                            results.append(callable_results.setdefault(key, VariableSymbol(name, signature.returns)))
                    return tuple(results)
                if expression.type == ASTType.MATCH_EXPRESSION:
                    candidates = {}
                    for arm in expression.children:
                        candidates.update({id(target): target for target in callable_targets(arm.children[-1], scope)})
                    return tuple(candidates.values())
                if expression.type == ASTType.HANDLE_EXPRESSION:
                    candidates = {id(target): target for target in callable_targets(expression.children[0], scope)}
                    pending = list(expression.children[1:])
                    while pending:
                        current = pending.pop()
                        if current.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
                            continue
                        if (
                            current.type
                            in {ASTType.RETURN_STATEMENT, ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION}
                            and current.children
                        ):
                            value = current.children[0]
                            if value.type in {ASTType.RESUME_EXPRESSION, ASTType.ABORT_EXPRESSION} and value.children:
                                value = value.children[0]
                            candidates.update({id(target): target for target in callable_targets(value, scope)})
                        pending.extend(child for child in current.children if isinstance(child, ASTNode))
                        if isinstance(current.value, (list, tuple)):
                            pending.extend(child for child in current.value if isinstance(child, ASTNode))
                    return tuple(candidates.values())
                return ()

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

            def spread_source_types(expression, scope):
                if expression.type == ASTType.COALESCE_EXPRESSION:
                    return tuple(
                        kind.inner if isinstance(kind, OptionType) else None
                        for kind in spread_source_types(expression.children[0], scope)
                    )
                if expression.type == ASTType.CLASS_MEMBER_ACCESS and expression.children:
                    member = expression.children[0]
                    if member.type == ASTType.CALL_EXPRESSION:
                        kinds = []
                        for target, _ in member_call_targets(str(expression.value), str(member.value), scope):
                            signature = getattr(target, "type", None)
                            kind = signature.returns if isinstance(signature, FunctionType) else None
                            if not isinstance(kind, (TupleType, OptionType)):
                                declaration = getattr(target, "declaration", None)
                                kind = tuple_annotation_shape(
                                    getattr(getattr(declaration, "value", None), "return_type_node", None)
                                )
                            kinds.append(kind)
                        return tuple(kinds)
                return tuple(target.type for target in callable_targets(expression, scope))

            def scan(statements, scope, handlers=()):
                declared = set()
                for statement in statements:
                    if statement.type == ASTType.FUNCTION_DECLARATION:
                        local = declaration_symbols.get(id(statement))
                        scope[statement.value.name] = (local,) if local is not None else ()
                        declared.add(statement.value.name)
                        if local is not None:
                            capture_scope(local, scope)
                        continue
                    if statement.type == ASTType.CONDITIONAL_STATEMENT:
                        branches = []
                        for arm in statement.children:
                            if isinstance(arm.value, ASTNode):
                                yield from expression_calls(arm.value, scope, handlers=handlers)
                            branch = dict(scope)
                            branch_declared = yield from scan(arm.children, branch, handlers)
                            branches.append((branch, branch_declared))
                        if not statement.children or statement.children[-1].type != ASTType.ELSE_STATEMENT:
                            branches.append((dict(scope), set()))
                        merge(scope, branches)
                        continue
                    if statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
                        dependencies = loop_names_for(statement)
                        key = (
                            id(statement),
                            tuple(
                                (name, tuple(id(target) for target in scope[name]))
                                for name in sorted(dependencies or ())
                                if name in scope
                            ),
                            tuple(frozenset(handler) for handler in handlers),
                        )
                        if dependencies is not None and key in loop_cache:
                            cached_scope, cached_calls = loop_cache[key]
                            scope.update(cached_scope)
                            yield from cached_calls
                            continue
                        calls = []
                        if statement.type == ASTType.FOR_STATEMENT:
                            count = len(statement.value)
                            calls.extend(expression_calls(statement.children[count], scope, handlers=handlers))
                            body = statement.children[count + 1 :]
                            loop_names = {str(item.value) for item in statement.value}
                        else:
                            body = statement.children
                            loop_names = set()
                        incoming = dict(scope)
                        while True:
                            if statement.type == ASTType.LOOP_STATEMENT and isinstance(statement.value, ASTNode):
                                calls.extend(expression_calls(statement.value, incoming, handlers=handlers))
                            branch = dict(incoming)
                            branch.update({local: () for local in loop_names})
                            nested = scan(body, branch, handlers)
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
                            loop_cache[key] = (
                                {name: incoming[name] for name in dependencies if name in incoming},
                                tuple(calls),
                            )
                        yield from calls
                        continue
                    if statement.type == ASTType.TRY_STATEMENT:
                        protected = dict(scope)
                        protected_declared = yield from scan(statement.value, protected, handlers)
                        branches = [(protected, protected_declared)]
                        for clause in statement.children:
                            if clause.type == ASTType.CATCH_CLAUSE:
                                branch = dict(scope)
                                branch_declared = yield from scan(clause.children, branch, handlers)
                                branches.append((branch, branch_declared))
                        merge(scope, branches)
                        for clause in statement.children:
                            if clause.type == ASTType.FINALLY_CLAUSE:
                                final_scope = dict(scope)
                                final_declared = yield from scan(clause.children, final_scope, handlers)
                                merge(scope, [(final_scope, final_declared)])
                        continue
                    yield from expression_calls(statement, scope, handlers=handlers)
                    if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                        target = statement.value.name
                        initializer = statement.children[0] if statement.children else None
                        declared.add(target)
                    elif (
                        statement.type == ASTType.ASSIGNMENT_EXPRESSION
                        and statement.children[0].type == ASTType.IDENTIFIER
                    ):
                        target = str(statement.children[0].value)
                        initializer = statement.children[1]
                    else:
                        continue
                    scope[target] = callable_targets(initializer, scope)
                    if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                        annotation = statement.value.type_name
                        if annotation is None and statement.value.declared_type is not None:
                            annotation = str(statement.value.declared_type.value)
                        declared_class = self.current_scope.lookup(annotation) if annotation else None
                        if isinstance(declared_class, ClassSymbol):
                            key = (id(statement), id(declared_class))
                            scope[target] = (
                                callable_results.setdefault(key, VariableSymbol(target, declared_class.type)),
                            )
                return declared

            if expression is None:
                yield from scan(node.children, aliases)
            else:
                yield from expression_calls(expression, aliases)

        while True:
            before = {name: dict(scope) for name, scope in captured_aliases.items()}
            body_calls = {
                name: [(call, resolved) for call, resolved, _ in function_calls(name, node)]
                for name, node in functions.items()
            }
            for name, owner in method_owners.items():
                if functions[name].value.name != "new" or any(call.value == "super" for call, _ in body_calls[name]):
                    continue
                implicit = ASTNode(ASTType.CALL_EXPRESSION, value="super")
                body_calls[name].extend(
                    (implicit, class_methods[(ancestor, "new")])
                    for ancestor in owner.mro[1:]
                    if (ancestor, "new") in class_methods
                )
            default_scopes = {}
            for name, node in functions.items():
                symbol = prepass_symbols.get(name) or self.current_scope.lookup(name)
                default_signature = symbol.type if isinstance(symbol, FunctionSymbol) else None
                scope = dict(captured_aliases.get(name, {}))
                for index, parameter in enumerate(node.value.params):
                    if parameter.default is not None:
                        default_scopes[(name, index)] = dict(scope)
                    kind = default_signature.parameters[index] if isinstance(default_signature, FunctionType) else None
                    kind = bounded_parameter_type(node, kind)
                    if isinstance(kind, (FunctionType, ClassType, ProtocolType, OptionType, TupleType)) or (
                        isinstance(kind, GenericType) and isinstance(kind.base, (ClassType, ProtocolType))
                    ):
                        target = parameter_symbols.setdefault((name, index), VariableSymbol(parameter.name, kind))
                        scope[parameter.name] = (target,)
                    else:
                        scope[parameter.name] = ()
            default_entries = {
                (name, index): list(
                    function_calls(name, node, expression=param.default, scope_override=default_scopes[(name, index)])
                )
                for name, node in functions.items()
                for index, param in enumerate(node.value.params)
                if param.default is not None
            }
            if before == captured_aliases:
                break
        default_calls = {
            key: [(call, resolved) for call, resolved, _ in entries] for key, entries in default_entries.items()
        }
        class_initializers = {}
        class_initializer_entries = {}
        class_initializer_values = {}
        if functions:
            context_name, context_node = next(iter(functions.items()))
            for name, class_symbol in classes.items():
                fields = {}
                for owner_name in reversed(class_symbol.mro or (class_symbol.name,)):
                    owner = class_symbol.base_symbols.get(owner_name) or self.current_scope.lookup(owner_name)
                    if not isinstance(owner, ClassSymbol) or not isinstance(owner.declaration, ASTNode):
                        continue
                    for field in owner.declaration.children:
                        if field.type == ASTType.CLASS_ATTRIBUTE:
                            fields[field.value.name] = field.children[0] if field.children else None
                receiver = VariableSymbol("self", class_symbol.type)
                class_initializer_values[name] = [
                    initializer for initializer in fields.values() if initializer is not None
                ]
                class_initializer_entries[name] = [
                    (call, resolved, handlers)
                    for initializer in fields.values()
                    if initializer is not None
                    for call, resolved, handlers in function_calls(
                        context_name, context_node, expression=initializer, scope_override={"self": (receiver,)}
                    )
                ]
                class_initializers[name] = [(call, resolved) for call, resolved, _ in class_initializer_entries[name]]
        input_symbol = self.current_scope.lookup("input")
        builtin_input = isinstance(input_symbol, FunctionSymbol) and input_symbol.is_builtin
        blocking: set[str] = set()
        blocking_defaults: set[tuple[str, int]] = set()
        blocking_classes: set[str] = set()
        method_names = {symbol.name for symbol in class_methods.values()}

        def constructor_methods(constructor):
            own = class_method(constructor, constructor.name, "new")
            if own is not None:
                return (own,)
            return tuple(
                found for owner in constructor.mro[1:] if (found := class_method(constructor, owner, "new")) is not None
            )

        def call_blocks(entry: tuple[ASTNode, FunctionSymbol | VariableSymbol | ClassSymbol | None]) -> bool:
            call, resolved = entry
            name = resolved.name if isinstance(resolved, FunctionSymbol) else str(call.value)
            constructor = resolved or self.current_scope.lookup(name)
            if isinstance(constructor, ClassSymbol):
                bound_method_calls.add(id(call))
                return (
                    constructor.name in blocking_classes
                    or "Blocking" in self._class_initializer_effects(constructor)
                    or any(call_blocks((call, method)) for method in constructor_methods(constructor))
                )
            if (
                name == "input"
                and builtin_input
                and (resolved is None or isinstance(resolved, FunctionSymbol) and resolved.is_builtin)
            ):
                return True
            local_function = name in functions and (
                resolved is None or resolved is prepass_symbols.get(name) or resolved is self.current_scope.lookup(name)
            )
            if name in blocking and local_function:
                return True
            if local_function and isinstance(resolved, FunctionSymbol) and "Blocking" in resolved.type.effects:
                return True
            callee = functions.get(name) if local_function else None
            signature = resolved or self.current_scope.lookup(name)
            if callee is not None:
                offset = int(
                    (name in method_names or id(call) in bound_method_calls)
                    and isinstance(resolved, FunctionSymbol)
                    and not resolved.is_static
                    and bool(callee.value.params)
                    and callee.value.params[0].name == "self"
                )
                parameters = tuple(parameter.name for parameter in callee.value.params[offset:])
                effects = [((name, index + offset) in blocking_defaults) for index in range(len(parameters))]
            elif isinstance(signature, (FunctionSymbol, VariableSymbol)) and isinstance(signature.type, FunctionType):
                parameters = signature.type.parameter_names
                effects = ["Blocking" in effect for effect in signature.type.default_effects]
                if id(call) in bound_method_calls and parameters and parameters[0] == "self":
                    parameters = parameters[1:]
                    effects = effects[1:]
                if "Blocking" in signature.type.effects:
                    return True
            else:
                return False
            supplied = self._supplied_call_parameters(parameters, call)
            return any(effect and param not in supplied for param, effect in zip(parameters, effects, strict=False))

        operations_by_fact: dict[tuple, list] = {
            **{("body", name): operations for name, operations in body_calls.items()},
            **{("default", *key): operations for key, operations in default_calls.items()},
            **{("class", name): operations for name, operations in class_initializers.items()},
        }
        function_dependents = defaultdict(set)
        class_dependents = defaultdict(set)
        for fact, operations in operations_by_fact.items():
            for call, resolved in operations:
                name = resolved.name if isinstance(resolved, FunctionSymbol) else str(call.value)
                target = resolved or self.current_scope.lookup(name)
                if isinstance(target, ClassSymbol):
                    class_dependents[target.name].add(fact)
                    for method in constructor_methods(target):
                        function_dependents[method.name].add(fact)
                else:
                    function_dependents[name].add(fact)
        pending = deque(operations_by_fact)
        queued = set(pending)
        while pending:
            fact = pending.popleft()
            queued.remove(fact)
            kind, name, *fact_index = fact
            if kind == "body" and (name in blocking or "predecorated_signature" in functions[name].metadata):
                continue
            if kind == "default" and (name, fact_index[0]) in blocking_defaults:
                continue
            if kind == "class" and name in blocking_classes:
                continue
            if not any(map(call_blocks, operations_by_fact[fact])):
                continue
            if kind == "body":
                blocking.add(name)
            elif kind == "default":
                blocking_defaults.add((name, fact_index[0]))
            else:
                blocking_classes.add(name)
            dependents = class_dependents[name] if kind == "class" else function_dependents[name]
            for dependent in dependents - queued:
                pending.append(dependent)
                queued.add(dependent)
        user_defaults = {
            (name, index): set(performs(param.default))
            for name, node in functions.items()
            for index, param in enumerate(node.value.params)
            if param.default is not None
        }
        class_user_effects = {
            name: {effect for initializer in initializers for effect in performs(initializer)}
            for name, initializers in class_initializer_values.items()
        }

        def call_user_effects(call, symbol):
            if isinstance(symbol, ClassSymbol):
                pending = set(
                    class_user_effects[symbol.name]
                    if classes.get(symbol.name) is symbol
                    else self._class_initializer_effects(symbol)
                )
                own = class_method(symbol, symbol.name, "new")
                methods = (
                    (own,)
                    if own is not None
                    else tuple(
                        found
                        for ancestor in symbol.mro[1:]
                        if (found := class_method(symbol, ancestor, "new")) is not None
                    )
                )
                bound_method_calls.add(id(call))
                for method in methods:
                    pending.update(call_user_effects(call, method))
                return pending - {"Blocking"}
            if not isinstance(symbol, (FunctionSymbol, VariableSymbol)) or not isinstance(symbol.type, FunctionType):
                return set()
            signature = symbol.type
            pending = set(signature.effects) - {"Blocking"}
            offset = int(
                (symbol.name in method_names or id(call) in bound_method_calls)
                and isinstance(symbol, FunctionSymbol)
                and not symbol.is_static
                and bool(signature.parameter_names)
                and signature.parameter_names[0] == "self"
            )
            parameters = signature.parameter_names[offset:]
            supplied = self._supplied_call_parameters(parameters, call)
            for position, parameter_name in enumerate(parameters, start=offset):
                if parameter_name in supplied:
                    continue
                if symbol.name in functions and (
                    symbol is prepass_symbols.get(symbol.name) or symbol is self.current_scope.lookup(symbol.name)
                ):
                    pending.update(user_defaults.get((symbol.name, position), ()))
                elif position < len(signature.default_effects):
                    pending.update(signature.default_effects[position] - {"Blocking"})
            return pending

        def unhandled_call_effects(entries):
            for call, symbol, handlers in entries:
                for effect in call_user_effects(call, symbol):
                    operations = self._effect_operations.get(effect)
                    covered = {operation for handler in handlers for owner, operation in handler if owner == effect}
                    if operations is None or covered != set(operations):
                        yield effect

        user_facts = {("default", *key) for key in user_defaults} | {("class", name) for name in class_user_effects}
        pending = deque(user_facts)
        queued = set(pending)
        while pending:
            fact = pending.popleft()
            queued.remove(fact)
            kind, name, *fact_index = fact
            effects = user_defaults[(name, fact_index[0])] if kind == "default" else class_user_effects[name]
            entries = default_entries[(name, fact_index[0])] if kind == "default" else class_initializer_entries[name]
            new_effects = set(unhandled_call_effects(entries)) - effects
            if not new_effects:
                continue
            effects.update(new_effects)
            dependents = function_dependents[name] if kind == "default" else class_dependents[name]
            for dependent in (dependents & user_facts) - queued:
                pending.append(dependent)
                queued.add(dependent)
        for name, class_symbol in classes.items():
            class_symbol.initializer_effects = frozenset(class_user_effects.get(name, ()))
        for name, node in functions.items():
            symbol = self.current_scope.lookup(name)
            if not isinstance(symbol, FunctionSymbol) or not isinstance(symbol.type, FunctionType):
                continue
            signature = symbol.type
            effective = FunctionType(
                signature.name,
                signature.parameters,
                signature.returns,
                signature.parameter_names,
                signature.defaults,
                signature.effects | ({"Blocking"} if name in blocking else set()),
                tuple(
                    frozenset({"Blocking"} if (name, index) in blocking_defaults else ())
                    | frozenset(user_defaults[(name, index)])
                    if param.default is not None
                    else frozenset()
                    for index, param in enumerate(node.value.params)
                ),
            )
            symbol.type = effective
            symbol.signature = effective
        for (class_name, method_name), symbol in class_methods.items():
            if method_name != "new":
                continue
            owner = classes[class_name]
            node = functions[symbol.name]
            method = next(
                member
                for member in owner.declaration.children
                if member.type == ASTType.CLASS_METHOD and member.value.fn is node.value
            )
            method_parameters = self._type_parameter_names(node.value.type_parameters, method)
            self._push_type_parameters(tuple(owner.type_parameters) + method_parameters)
            try:
                self_type = (
                    GenericType(owner.type, tuple(TypeParameterType(name) for name in owner.type_parameters))
                    if owner.type_parameters
                    else owner.type
                )
                parameters = tuple(
                    self_type
                    if param.name == "self" or param.type_name == "Self"
                    else self._type_from_ast(param.declared_type)
                    if param.declared_type is not None
                    else self._annotation_type(param.value, param.type_name)
                    for param in node.value.params
                )
            finally:
                self._pop_type_parameters()
            signature = FunctionType(
                "new",
                parameters,
                self_type,
                tuple(param.name for param in node.value.params),
                tuple(param.default for param in node.value.params),
                self._canonical_effects(node.value.effects) | ({"Blocking"} if symbol.name in blocking else set()),
                tuple(
                    frozenset({"Blocking"} if (symbol.name, index) in blocking_defaults else ())
                    | frozenset(user_defaults.get((symbol.name, index), ()))
                    for index in range(len(node.value.params))
                ),
            )
            owner.methods["new"] = FunctionSymbol(
                "new",
                signature,
                declaration=method,
                type_parameters=method_parameters,
                type_parameter_bounds=node.value.type_parameter_bounds,
            )

    def _visit_EffectDeclaration(self, node: ASTNode) -> None:
        if self._function_return_types or self.current_scope.enclosing_scope is not None:
            self._raise_error("Effect declarations require module scope", node)
        return None

    def _visit_PerformExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally:
            self._raise_error("finally cannot suspend", node)
        effect, operation = node.value
        effect = self._effect_name(effect)
        signature = self._effect_operations.get(effect, {}).get(operation)
        if signature is None:
            self._raise_error(f"Unknown effect operation '{effect}.{operation}'", node)
        node.metadata["resolved_effect"] = effect
        parameters, result = signature
        if len(node.children) != len(parameters):
            self._raise_error(f"Effect operation '{effect}.{operation}' expects {len(parameters)} arguments", node)
        for argument, expected in zip(node.children, parameters, strict=True):
            self._safe_visit(argument)
            if not self._is_assignable(expected, self._node_type(argument), argument):
                self._raise_error(f"Effect operation '{effect}.{operation}' argument type mismatch", argument)
            self._convert_storage(argument, expected)
        covered = any(operation in handler.get(effect, ()) for handler in self._effect_handlers)
        if (
            not covered
            and (self._collecting_initializer_effects or self._collecting_default_effects)
            and self._inferred_effects
        ):
            self._inferred_effects[-1].add(effect)
        elif not covered and effect not in self._current_effects:
            self._raise_error(f"Unhandled effect '{effect}'", node)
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
                self._raise_error(f"Unknown effect operation '{effect}.{operation}'", clause)
            clause.metadata["resolved_effect"] = effect
            if operation in covered.get(effect, set()):
                self._raise_error(f"Duplicate handler for '{effect}.{operation}'", clause)
            if len(bindings) != len(signature[0]):
                self._raise_error(f"Handler for '{effect}.{operation}' has incorrect binding count", clause)
            covered.setdefault(effect, set()).add(operation)
        self._effect_handlers.append(covered)
        try:
            computation = self._safe_visit(node.children[0])
            result = self._node_type(computation)
        finally:
            self._effect_handlers.pop()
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
                for statement in clause.children:
                    if aborted:
                        self._raise_error("abort is terminal within a handler clause", statement)
                    self._safe_visit(statement)
                    aborted = statement.type == ASTType.ABORT_EXPRESSION
                if not clause.metadata.get("short_form") and not self._block_guarantees_return(clause.children):
                    self._raise_error("Handler clause must return a handle result or abort", clause)
            finally:
                self._function_return_types.pop()
                self._current_function_name = previous_function
                self._handler_enclosing_functions.pop()
                self._effect_clauses.pop()
                self.current_scope = previous_scope
        self._record_type(node, result)
        return node

    def _visit_ResumeExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally:
            self._raise_error("resume is not allowed inside finally", node)
        if not self._effect_clauses:
            self._raise_error("resume requires a handler clause", node)
        parameter_type, result_type = self._effect_clauses[-1]
        previous_expected = self._expected_expression_type
        self._expected_expression_type = parameter_type
        try:
            self._safe_visit(node.children[0])
        finally:
            self._expected_expression_type = previous_expected
        if not self._is_assignable(parameter_type, self._node_type(node.children[0]), node.children[0]):
            self._raise_error("resume value does not match operation return type", node)
        self._convert_storage(node.children[0], parameter_type)
        self._record_type(node, result_type)
        return node

    def _visit_AbortExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally:
            self._raise_error("abort is not allowed inside finally", node)
        if not self._effect_clauses:
            self._raise_error("abort requires a handler clause", node)
        result_type = self._effect_clauses[-1][1]
        self._safe_visit(node.children[0])
        if not self._is_assignable(result_type, self._node_type(node.children[0]), node.children[0]):
            self._raise_error("abort value does not match handle result type", node)
        self._convert_storage(node.children[0], result_type)
        self._record_type(node, result_type)
        return node


__all__ = ["EffectsAnalyzerMixin"]
