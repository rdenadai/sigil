"""Module-wide prepass that infers `Blocking` and default-argument effects.

Every function, method, protocol requirement and nested local function is
scanned for the calls it makes (see `calls.CallScanner`). Two worklists
then propagate `Blocking` and unhandled user effects through those calls,
and the results are written back into the function and constructor
signatures before the main analysis pass runs.
"""

from collections import defaultdict, deque
from dataclasses import replace
from typing import Any

from src.analyzer.effects.inference.calls import CallScanner
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.type_system.bounds import protocol_base
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    OptionType,
    ProtocolType,
    SemanticType,
    TupleType,
    TypeParameterType,
)
from src.lexer.token import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType


class BlockingEffectInference:
    """State shared by one run of the blocking-effect prepass over a module."""

    def __init__(self, analyzer: Any) -> None:
        self.analyzer = analyzer
        self.functions: dict = {
            node.value.name: node
            for declaration in analyzer._ast.get("body", [])
            if (node := analyzer._decorated_declaration(declaration)).type
            in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}
        }
        self.local_symbols: dict = {}
        self.prepass_symbols: dict = {}
        self.declaration_symbols: dict = {}
        self.class_methods: dict = {}
        self.declared_methods: dict[int, FunctionSymbol] = {}
        self.method_owners: dict = {}
        self.classes: dict = {}
        self.protocol_requirements: dict[str, dict[str, FunctionSymbol]] = {}
        self.captured_aliases: dict = {}
        self.parameter_symbols: dict = {}
        self.callable_results: dict = {}
        self.bound_method_calls: set = set()
        self.field_symbols: dict = {}

    def run(self) -> None:
        self.collect_protocol_methods()
        self.collect_class_methods()
        self.collect_local_functions()
        self.collect_calls()
        self.collect_class_initializers()
        self.infer_blocking()
        self.infer_user_effects()
        self.apply_function_effects()
        self.apply_method_effects()
        self.apply_constructor_signatures()

    # Collection of every callable the prepass tracks.

    def parameter_type(self, parameter, owner=None):
        if parameter.name == "self" and owner is not None:
            return owner.type
        if parameter.value == TokenAnnotationTypes.CALLABLE and parameter.declared_type is not None:
            return FunctionType("callable", effects=frozenset(parameter.declared_type.metadata.get("effects", ())))
        target = self.analyzer.current_scope.lookup(parameter.type_name) if parameter.type_name else None
        return target.type if isinstance(target, (ClassSymbol, ProtocolSymbol)) else SemanticType("<local parameter>")

    def collect_protocol_methods(self):
        for declaration in self.analyzer._ast.get("body", []):
            node = self.analyzer._decorated_declaration(declaration)
            if node.type != ASTType.PROTOCOL_DECLARATION:
                continue
            protocol = self.analyzer.current_scope.lookup(str(getattr(node.value, "name", node.value)))
            if not isinstance(protocol, ProtocolSymbol):
                continue
            requirements = self.protocol_requirements.setdefault(protocol.name, {})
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
                            TypeParameterType("Self") if parameter.name == "self" else self.parameter_type(parameter)
                            for parameter in function.params
                        ),
                        SemanticType("<protocol return>"),
                        tuple(parameter.name for parameter in function.params),
                        tuple(parameter.default for parameter in function.params),
                        self.analyzer._canonical_effects(function.effects),
                    ),
                    declaration=source,
                )
                requirements[function.name] = symbol
                self.functions[method_name] = source
                self.prepass_symbols[method_name] = symbol

    def protocol_requirement(self, protocol, name):
        """Find a method that a protocol, or one that it extends, requires."""
        for kind in self.analyzer._protocol_closure(protocol.type):
            symbol = self.analyzer._protocol_symbol(protocol_base(kind).name)
            found = self.protocol_requirements.get(symbol.name, {}).get(name) or symbol.methods.get(name)
            if found is not None:
                return found
        return None

    def collect_class_methods(self):
        for declaration in self.analyzer._ast.get("body", []):
            node = self.analyzer._decorated_declaration(declaration)
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            owner = self.analyzer.current_scope.lookup(str(node.value))
            if not isinstance(owner, ClassSymbol):
                continue
            self.classes[owner.name] = owner
            for member in node.children:
                if member.type != ASTType.CLASS_METHOD:
                    continue
                method = member.value.fn
                method_name = f"{owner.name}.<method:{method.name}>"
                source = ASTNode(ASTType.FUNCTION_DECLARATION, method, member.children, member.token)
                signature = FunctionType(
                    method_name,
                    tuple(self.parameter_type(parameter, owner) for parameter in method.params),
                    SemanticType("<method return>"),
                    tuple(parameter.name for parameter in method.params),
                    tuple(parameter.default for parameter in method.params),
                    self.analyzer._canonical_effects(method.effects),
                )
                symbol = FunctionSymbol(method_name, signature, declaration=source, is_static=member.value.is_static)
                self.functions[method_name] = source
                self.prepass_symbols[method_name] = symbol
                self.class_methods[(owner.name, method.name)] = symbol
                self.declared_methods[id(member)] = symbol
                self.method_owners[method_name] = owner

    def called_method(self, call):
        """The method that an earlier analysis of the module found for a call, if there was one."""
        method = self.analyzer._called_methods.get(id(call))
        return self.declared_methods.get(id(method.declaration), method) if method is not None else None

    def known_effects(self, kind):
        """Yield the facts of one kind whose effects an earlier analysis found, with those effects."""
        return [(fact[1:], effects) for fact, effects in self.analyzer._known_effects.items() if fact[0] == kind]

    def class_method(self, owner, ancestor, method_name):
        method = self.class_methods.get((ancestor, method_name))
        if method is not None:
            return method
        candidate = owner if ancestor == owner.name else owner.base_symbols.get(ancestor)
        if not isinstance(candidate, ClassSymbol):
            candidate = self.analyzer.current_scope.lookup(ancestor) or self.analyzer._lookup_symbol_by_codegen_name(
                ancestor
            )
        return candidate.methods.get(method_name) if isinstance(candidate, ClassSymbol) else None

    @staticmethod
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

    def collect_local_functions(self):
        queue: list = [(name, node, {}) for name, node in self.functions.items()]
        while queue:
            owner, node, inherited = queue.pop()
            defaults = [parameter.default for parameter in node.value.params if parameter.default is not None]
            local_nodes = list(self.local_declarations([*defaults, *node.children]))
            direct_nodes = {id(child) for child in node.children}
            visible = dict(inherited)
            additions = []
            for index, child in enumerate(local_nodes):
                local_name = f"{owner}.<local:{index}:{child.value.name}>"
                signature = FunctionType(
                    local_name,
                    tuple(self.parameter_type(parameter) for parameter in child.value.params),
                    SemanticType("<local return>"),
                    tuple(parameter.name for parameter in child.value.params),
                    tuple(parameter.default for parameter in child.value.params),
                    self.analyzer._canonical_effects(child.value.effects),
                )
                local_symbol = FunctionSymbol(local_name, signature, declaration=child)
                self.prepass_symbols[local_name] = local_symbol
                self.declaration_symbols[id(child)] = local_symbol
                if id(child) in direct_nodes:
                    visible[child.value.name] = local_symbol
                additions.append((local_name, child, local_symbol))
            self.local_symbols[owner] = visible
            for local_name, child, local_symbol in additions:
                self.functions[local_name] = child
                queue.append((local_name, child, {**visible, child.value.name: local_symbol}))

    def record_defaults(self, node):
        record = self.analyzer.current_scope.lookup(str(node.value))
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

    def performs(self, node: ASTNode, handlers: tuple[set[tuple[str, str]], ...] = (), records=frozenset()):
        while node.type == ASTType.COALESCE_EXPRESSION:
            left, node = node.children
            yield from self.performs(left, handlers, records)
        if node.type == ASTType.RECORD_LITERAL and id(node) not in records:
            for default in self.record_defaults(node):
                yield from self.performs(default, handlers, records | {id(node)})
        if node.type == ASTType.HANDLE_EXPRESSION:
            handled = {(self.analyzer._effect_name(clause.value[0]), clause.value[1]) for clause in node.children[1:]}
            yield from self.performs(node.children[0], (*handlers, handled), records)
            for clause in node.children[1:]:
                yield from self.performs(clause, handlers, records)
            return
        if node.type == ASTType.PERFORM_EXPRESSION:
            operation = (self.analyzer._effect_name(node.value[0]), node.value[1])
            if not any(operation in handler for handler in handlers):
                yield operation[0]
        if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
            return
        if isinstance(node.value, ASTNode):
            yield from self.performs(node.value, handlers, records)
        elif isinstance(node.value, (list, tuple)):
            for child in node.value:
                if isinstance(child, ASTNode):
                    yield from self.performs(child, handlers, records)
        for child in node.children:
            if isinstance(child, ASTNode):
                yield from self.performs(child, handlers, records)

    def class_field(self, owner, name):
        key = (id(owner), name)
        if key in self.field_symbols:
            return self.field_symbols[key]
        result = None
        for candidate in owner.mro or (owner.name,):
            current = owner if candidate == owner.name else owner.base_symbols.get(candidate)
            if not isinstance(current, ClassSymbol):
                current = self.analyzer.current_scope.lookup(candidate)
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
                    target = self.analyzer.current_scope.lookup(type_name) if type_name else None
                    if isinstance(target, ClassSymbol):
                        result = VariableSymbol(name, target.type)
                    break
        self.field_symbols[key] = result
        return result

    def bounded_parameter_type(self, node, kind):
        if isinstance(kind, TypeParameterType):
            bounds = dict(zip(node.value.type_parameters, node.value.type_parameter_bounds, strict=True))
            bound = bounds.get(kind.name)
            protocol = self.analyzer._bound_symbol(bound)
            if protocol is not None:
                return protocol.type
        return kind

    # Call collection.

    def function_calls(self, name: str, node: ASTNode, *, expression=None, scope_override=None):
        symbol = self.prepass_symbols.get(name) or self.analyzer.current_scope.lookup(name)
        signature = symbol.type if isinstance(symbol, FunctionSymbol) else None
        aliases: dict[str, tuple] = {local: (target,) for local, target in self.local_symbols[name].items()}
        aliases.update(self.captured_aliases.get(name, {}))
        for index, parameter in enumerate(node.value.params):
            kind = signature.parameters[index] if isinstance(signature, FunctionType) else None
            kind = self.bounded_parameter_type(node, kind)
            if isinstance(kind, (FunctionType, ClassType, ProtocolType, OptionType, TupleType)) or (
                isinstance(kind, GenericType) and isinstance(kind.base, (ClassType, ProtocolType))
            ):
                target = self.parameter_symbols.setdefault((name, index), VariableSymbol(parameter.name, kind))
                aliases[parameter.name] = (target,)
            else:
                aliases[parameter.name] = ()
        if scope_override is not None:
            aliases = dict(scope_override)
        scanner = CallScanner(self, name)
        if expression is None:
            yield from scanner.scan(node.children, aliases)
        else:
            yield from scanner.expression_calls(expression, aliases)

    def collect_calls(self):
        """Rescan bodies and defaults until the aliases captured by local functions settle."""
        while True:
            before = {name: dict(scope) for name, scope in self.captured_aliases.items()}
            self.body_calls = {
                name: [(call, resolved) for call, resolved, _ in self.function_calls(name, node)]
                for name, node in self.functions.items()
            }
            for name, owner in self.method_owners.items():
                if self.functions[name].value.name != "new" or any(
                    call.value == "super" for call, _ in self.body_calls[name]
                ):
                    continue
                implicit = ASTNode(ASTType.CALL_EXPRESSION, value="super")
                self.body_calls[name].extend(
                    (implicit, self.class_methods[(ancestor, "new")])
                    for ancestor in owner.mro[1:]
                    if (ancestor, "new") in self.class_methods
                )
            default_scopes = self.default_scopes()
            self.default_entries = {
                (name, index): list(
                    self.function_calls(
                        name, node, expression=param.default, scope_override=default_scopes[(name, index)]
                    )
                )
                for name, node in self.functions.items()
                for index, param in enumerate(node.value.params)
                if param.default is not None
            }
            if before == self.captured_aliases:
                break
        self.default_calls = {
            key: [(call, resolved) for call, resolved, _ in entries] for key, entries in self.default_entries.items()
        }

    def default_scopes(self):
        default_scopes = {}
        for name, node in self.functions.items():
            symbol = self.prepass_symbols.get(name) or self.analyzer.current_scope.lookup(name)
            default_signature = symbol.type if isinstance(symbol, FunctionSymbol) else None
            scope = dict(self.captured_aliases.get(name, {}))
            for index, parameter in enumerate(node.value.params):
                if parameter.default is not None:
                    default_scopes[(name, index)] = dict(scope)
                kind = default_signature.parameters[index] if isinstance(default_signature, FunctionType) else None
                kind = self.bounded_parameter_type(node, kind)
                if isinstance(kind, (FunctionType, ClassType, ProtocolType, OptionType, TupleType)) or (
                    isinstance(kind, GenericType) and isinstance(kind.base, (ClassType, ProtocolType))
                ):
                    target = self.parameter_symbols.setdefault((name, index), VariableSymbol(parameter.name, kind))
                    scope[parameter.name] = (target,)
                else:
                    scope[parameter.name] = ()
        return default_scopes

    def collect_class_initializers(self):
        self.class_initializers: dict = {}
        self.class_initializer_entries: dict = {}
        self.class_initializer_values: dict = {}
        if not self.functions:
            return
        context_name, context_node = next(iter(self.functions.items()))
        for name, class_symbol in self.classes.items():
            fields = {}
            for owner_name in reversed(class_symbol.mro or (class_symbol.name,)):
                owner = class_symbol.owner(owner_name)
                if not isinstance(owner, ClassSymbol) or not isinstance(owner.declaration, ASTNode):
                    continue
                for field in owner.declaration.children:
                    if field.type == ASTType.CLASS_ATTRIBUTE:
                        fields[field.value.name] = field.children[0] if field.children else None
            receiver = VariableSymbol("self", class_symbol.type)
            self.class_initializer_values[name] = [
                initializer for initializer in fields.values() if initializer is not None
            ]
            self.class_initializer_entries[name] = [
                (call, resolved, handlers)
                for initializer in fields.values()
                if initializer is not None
                for call, resolved, handlers in self.function_calls(
                    context_name, context_node, expression=initializer, scope_override={"self": (receiver,)}
                )
            ]
            self.class_initializers[name] = [
                (call, resolved) for call, resolved, _ in self.class_initializer_entries[name]
            ]

    # Blocking propagation.

    def constructor_methods(self, constructor):
        own = self.class_method(constructor, constructor.name, "new")
        if own is not None:
            return (own,)
        return tuple(
            found
            for owner in constructor.mro[1:]
            if (found := self.class_method(constructor, owner, "new")) is not None
        )

    def call_blocks(self, entry: tuple[ASTNode, FunctionSymbol | VariableSymbol | ClassSymbol | None]) -> bool:
        call, resolved = entry
        name = resolved.name if isinstance(resolved, FunctionSymbol) else str(call.value)
        constructor = resolved or self.analyzer.current_scope.lookup(name)
        if isinstance(constructor, ClassSymbol):
            self.bound_method_calls.add(id(call))
            return (
                constructor.name in self.blocking_classes
                or "Blocking" in self.analyzer._class_initializer_effects(constructor)
                or any(self.call_blocks((call, method)) for method in self.constructor_methods(constructor))
            )
        if (
            name == "input"
            and self.builtin_input
            and (resolved is None or isinstance(resolved, FunctionSymbol) and resolved.is_builtin)
        ):
            return True
        local_function = name in self.functions and (
            resolved is None
            or resolved is self.prepass_symbols.get(name)
            or resolved is self.analyzer.current_scope.lookup(name)
        )
        if name in self.blocking and local_function:
            return True
        if local_function and isinstance(resolved, FunctionSymbol) and "Blocking" in resolved.type.effects:  # type: ignore[attr-defined]
            return True
        callee = self.functions.get(name) if local_function else None
        signature = resolved or self.analyzer.current_scope.lookup(name)
        if callee is not None:
            offset = int(
                (name in self.method_names or id(call) in self.bound_method_calls)
                and isinstance(resolved, FunctionSymbol)
                and not resolved.is_static
                and bool(callee.value.params)
                and callee.value.params[0].name == "self"
            )
            parameters = tuple(parameter.name for parameter in callee.value.params[offset:])
            effects = [((name, index + offset) in self.blocking_defaults) for index in range(len(parameters))]
        elif isinstance(signature, (FunctionSymbol, VariableSymbol)) and isinstance(signature.type, FunctionType):
            parameters = signature.type.parameter_names
            effects = ["Blocking" in effect for effect in signature.type.default_effects]
            if id(call) in self.bound_method_calls and parameters and parameters[0] == "self":
                parameters = parameters[1:]
                effects = effects[1:]
            if "Blocking" in signature.type.effects:
                return True
        else:
            return False
        supplied = self.analyzer._supplied_call_parameters(parameters, call)
        return any(effect and param not in supplied for param, effect in zip(parameters, effects, strict=False))

    def infer_blocking(self):
        input_symbol = self.analyzer.current_scope.lookup("input")
        self.builtin_input = isinstance(input_symbol, FunctionSymbol) and input_symbol.is_builtin
        self.blocking = {name for (name,), effects in self.known_effects("body") if "Blocking" in effects}
        self.blocking_defaults = {key for key, effects in self.known_effects("default") if "Blocking" in effects}
        self.blocking_classes = {name for (name,), effects in self.known_effects("class") if "Blocking" in effects}
        self.method_names = {symbol.name for symbol in self.class_methods.values()}
        operations_by_fact: dict[tuple, list] = {
            **{("body", name): operations for name, operations in self.body_calls.items()},
            **{("default", *key): operations for key, operations in self.default_calls.items()},
            **{("class", name): operations for name, operations in self.class_initializers.items()},
        }
        self.function_dependents: defaultdict = defaultdict(set)
        self.class_dependents: defaultdict = defaultdict(set)
        for fact, operations in operations_by_fact.items():
            for call, resolved in operations:
                name = resolved.name if isinstance(resolved, FunctionSymbol) else str(call.value)
                target = resolved or self.analyzer.current_scope.lookup(name)
                if isinstance(target, ClassSymbol):
                    self.class_dependents[target.name].add(fact)
                    for method in self.constructor_methods(target):
                        self.function_dependents[method.name].add(fact)
                else:
                    self.function_dependents[name].add(fact)
        pending = deque(operations_by_fact)
        queued = set(pending)
        while pending:
            fact = pending.popleft()
            queued.remove(fact)
            kind, name, *fact_index = fact
            if kind == "body" and (name in self.blocking or "predecorated_signature" in self.functions[name].metadata):
                continue
            if kind == "default" and (name, fact_index[0]) in self.blocking_defaults:
                continue
            if kind == "class" and name in self.blocking_classes:
                continue
            if not any(map(self.call_blocks, operations_by_fact[fact])):
                continue
            if kind == "body":
                self.blocking.add(name)
            elif kind == "default":
                self.blocking_defaults.add((name, fact_index[0]))
            else:
                self.blocking_classes.add(name)
            dependents = self.class_dependents[name] if kind == "class" else self.function_dependents[name]
            for dependent in dependents - queued:
                pending.append(dependent)
                queued.add(dependent)

    # User effect propagation.

    def call_user_effects(self, call, symbol):
        if isinstance(symbol, ClassSymbol):
            pending = set(
                self.class_user_effects[symbol.name]
                if self.classes.get(symbol.name) is symbol
                else self.analyzer._class_initializer_effects(symbol)
            )
            own = self.class_method(symbol, symbol.name, "new")
            methods = (
                (own,)
                if own is not None
                else tuple(
                    found
                    for ancestor in symbol.mro[1:]
                    if (found := self.class_method(symbol, ancestor, "new")) is not None
                )
            )
            self.bound_method_calls.add(id(call))
            for method in methods:
                pending.update(self.call_user_effects(call, method))
            return pending - {"Blocking"}
        if not isinstance(symbol, (FunctionSymbol, VariableSymbol)) or not isinstance(symbol.type, FunctionType):
            return set()
        signature = symbol.type
        pending = set(signature.effects) - {"Blocking"}
        offset = int(
            (symbol.name in self.method_names or id(call) in self.bound_method_calls)
            and isinstance(symbol, FunctionSymbol)
            and not symbol.is_static
            and bool(signature.parameter_names)
            and signature.parameter_names[0] == "self"
        )
        parameters = signature.parameter_names[offset:]
        supplied = self.analyzer._supplied_call_parameters(parameters, call)
        for position, parameter_name in enumerate(parameters, start=offset):
            if parameter_name in supplied:
                continue
            if symbol.name in self.functions and (
                symbol is self.prepass_symbols.get(symbol.name)
                or symbol is self.analyzer.current_scope.lookup(symbol.name)
            ):
                pending.update(self.user_defaults.get((symbol.name, position), ()))
            elif position < len(signature.default_effects):
                pending.update(signature.default_effects[position] - {"Blocking"})
        return pending

    def unhandled_call_effects(self, entries):
        for call, symbol, handlers in entries:
            for effect in self.call_user_effects(call, symbol):
                operations = self.analyzer._effect_operations.get(effect)
                covered = {operation for handler in handlers for owner, operation in handler if owner == effect}
                if operations is None or covered != set(operations):
                    yield effect

    def infer_user_effects(self):
        self.user_defaults = {
            (name, index): set(self.performs(param.default))
            for name, node in self.functions.items()
            for index, param in enumerate(node.value.params)
            if param.default is not None
        }
        self.class_user_effects = {
            name: {effect for initializer in initializers for effect in self.performs(initializer)}
            for name, initializers in self.class_initializer_values.items()
        }
        for (name,), effects in self.known_effects("class"):
            self.class_user_effects[name] |= effects - {"Blocking"}
        for key, effects in self.known_effects("default"):
            self.user_defaults.setdefault(key, set()).update(effects - {"Blocking"})
        user_facts = {("default", *key) for key in self.user_defaults} | {
            ("class", name) for name in self.class_user_effects
        }
        pending = deque(user_facts)
        queued = set(pending)
        while pending:
            fact = pending.popleft()
            queued.remove(fact)
            kind, name, *fact_index = fact
            effects = self.user_defaults[(name, fact_index[0])] if kind == "default" else self.class_user_effects[name]
            entries = (
                self.default_entries[(name, fact_index[0])]
                if kind == "default"
                else self.class_initializer_entries[name]
            )
            new_effects = set(self.unhandled_call_effects(entries)) - effects
            if not new_effects:
                continue
            effects.update(new_effects)
            dependents = self.function_dependents[name] if kind == "default" else self.class_dependents[name]
            for dependent in (dependents & user_facts) - queued:
                pending.append(dependent)
                queued.add(dependent)

    # Write-back into the analyzer's symbols.

    def apply_function_effects(self):
        for name, class_symbol in self.classes.items():
            class_symbol.initializer_effects = frozenset(self.class_user_effects.get(name, ())) | (
                {"Blocking"} if name in self.blocking_classes else set()
            )
        # Only a decorator that the prepass did not resolve adds a user effect to a declared signature.
        decorated = {name: effects - {"Blocking"} for (name,), effects in self.known_effects("body")}
        for name, node in self.functions.items():
            symbol = self.analyzer.current_scope.lookup(name)
            if not isinstance(symbol, FunctionSymbol) or not isinstance(symbol.type, FunctionType):
                continue
            signature = symbol.type
            effective = FunctionType(
                signature.name,
                signature.parameters,
                signature.returns,
                signature.parameter_names,
                signature.defaults,
                signature.effects | ({"Blocking"} if name in self.blocking else set()),
                tuple(
                    frozenset({"Blocking"} if (name, index) in self.blocking_defaults else ())
                    | frozenset(self.user_defaults[(name, index)])
                    if param.default is not None
                    else frozenset()
                    for index, param in enumerate(node.value.params)
                ),
                signature.pure,
            )
            if added := decorated.get(name, frozenset()) - effective.effects:
                node.metadata.setdefault("predecorated_signature", effective)
                effective = replace(effective, effects=effective.effects | added)
            symbol.type = effective
            symbol.signature = effective

    def default_effects(self, name, function):
        return tuple(
            frozenset({"Blocking"} if (name, index) in self.blocking_defaults else ())
            | frozenset(self.user_defaults.get((name, index), ()))
            for index in range(len(function.params))
        )

    def apply_method_effects(self):
        requirements = [method for methods in self.protocol_requirements.values() for method in methods.values()]
        for symbol in (*self.class_methods.values(), *requirements):
            function = self.functions[symbol.name].value
            self.analyzer._method_effects[id(function)] = (
                frozenset({"Blocking"} if symbol.name in self.blocking else ()),
                self.default_effects(symbol.name, function),
            )

    def apply_constructor_signatures(self):
        analyzer = self.analyzer
        for (class_name, method_name), symbol in self.class_methods.items():
            if method_name != "new":
                continue
            owner = self.classes[class_name]
            node = self.functions[symbol.name]
            method = next(
                member
                for member in owner.declaration.children
                if member.type == ASTType.CLASS_METHOD and member.value.fn is node.value
            )
            method_parameters = analyzer._type_parameter_names(node.value.type_parameters, method)
            analyzer._push_type_parameters(
                tuple(owner.type_parameters) + method_parameters,
                (*owner.type_parameter_bounds, *node.value.type_parameter_bounds),
            )
            try:
                self_type = (
                    GenericType(owner.type, tuple(TypeParameterType(name) for name in owner.type_parameters))
                    if owner.type_parameters
                    else owner.type
                )
                parameters = tuple(
                    self_type
                    if param.name == "self" or param.type_name == "Self"
                    else analyzer._type_from_ast(param.declared_type)
                    if param.declared_type is not None
                    else analyzer._annotation_type(param.value, param.type_name, node)
                    for param in node.value.params
                )
            finally:
                analyzer._pop_type_parameters()
            signature = FunctionType(
                "new",
                parameters,
                self_type,
                tuple(param.name for param in node.value.params),
                tuple(param.default for param in node.value.params),
                analyzer._canonical_effects(node.value.effects)
                | ({"Blocking"} if symbol.name in self.blocking else set()),
                self.default_effects(symbol.name, node.value),
                node.value.is_pure,
            )
            owner.methods["new"] = FunctionSymbol(
                "new",
                signature,
                declaration=method,
                type_parameters=method_parameters,
                type_parameter_bounds=node.value.type_parameter_bounds,
            )


__all__ = ["BlockingEffectInference"]
