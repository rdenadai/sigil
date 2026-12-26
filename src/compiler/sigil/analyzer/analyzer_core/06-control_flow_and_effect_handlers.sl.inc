    fn conditional(self, node: Node) -> bool:
        let exits = false
        let all_return = true
        let initial = self.initialized_fields
        let initial_assigned = self.assigned_fields
        let outcomes: list[set[string]] = []
        let assigned: list[set[string]] = []
        let reachable: list[map[int64, string]] = []
        let next_branch = self.copy_narrowing(self.narrowed)
        for branch in node.children:
            self.narrowed := self.copy_narrowing(next_branch)
            if self.constructor:
                self.initialized_fields := self.copy_fields(initial)
                self.assigned_fields := self.copy_fields(initial_assigned)
            let body = branch.children
            if branch.kind == 'ElseStatement':
                exits := true
            else:
                let predicate = branch.children.get(0)
                let condition = self.expression_type(predicate)
                if condition != '' and not self.records.accepts('bool', condition):
                    self.error(branch.token, 'E0300', 'If condition requires bool')
                    return false
                let before = self.copy_narrowing(self.narrowed)
                self.apply_condition_facts(predicate, false)
                next_branch := self.narrowed
                self.narrowed := before
                self.apply_condition_facts(predicate, true)
                body := branch.children.get(1).children
            let entry = self.copy_narrowing(self.narrowed)
            let returns = self.scoped_statements(body)
            if not returns and block_falls_through(body):
                reachable.append(self.common_narrowing([entry, self.narrowed]))
            all_return := all_return and returns
            if self.constructor:
                outcomes.append(self.initialized_fields)
                assigned.append(self.assigned_fields)
        if not exits:
            reachable.append(next_branch)
        self.narrowed := self.common_narrowing(reachable)
        if self.constructor:
            if not exits:
                outcomes.append(initial)
                assigned.append(initial_assigned)
            self.initialized_fields := self.common_fields(outcomes)
            self.assigned_fields := self.common_fields(assigned)
        return exits and all_return

    fn copy_fields(self, source: set[string]) -> set[string]:
        let copied: set[string] = {}
        for name in source:
            copied.add(name)
        return copied

    fn common_fields(self, outcomes: list[set[string]]) -> set[string]:
        let common: set[string] = {}
        if outcomes.len() == 0:
            return common
        for name in outcomes.get(0):
            let present = true
            for fields in outcomes:
                present := present and fields.contains(name)
            if present:
                common.add(name)
        return common

    fn copy_integers(self) -> map[int64, int64]:
        let snapshot: map[int64, int64] = {}
        for binding in self.known_integers.keys():
            snapshot.set(binding, self.known_integers.get(binding, 0))
        return snapshot

    fn end_repeated_narrowing(self, body: list[Node], condition: list[Node], on_break: bool = false) -> None:
        if self.narrowed.len() == 0:
            return
        let writes = on_break ? loop_break_names(body) : loop_repeated_names(body, condition)
        for name in writes:
            let binding = self.lookup(name)
            if binding >= 0:
                let _ = self.narrowed.remove(binding)

    fn loop_statement(self, node: Node) -> bool:
        let condition = node.children.get(0).children
        let body = node.children.get(1).children
        self.end_repeated_narrowing(body, condition)
        if condition.len() > 0:
            let actual = self.expression_type(condition.get(0))
            if actual != '' and not self.records.accepts('bool', actual):
                self.error(node.token, 'E0300', 'Loop condition requires bool')
                return false
        let never_entered = condition.len() > 0 and condition.get(0).kind == 'BooleanLiteral' and condition.get(0).value == 'false'
        let facts = never_entered ? self.copy_integers() : {}
        let before = self.copy_narrowing(self.narrowed)
        if condition.len() > 0:
            self.apply_condition_facts(condition.get(0), true)
        self.loop_depth += 1
        let _ = self.scoped_statements(body)
        self.loop_depth -= 1
        if never_entered:
            self.known_integers := facts
            self.narrowed := before
        else:
            self.narrowed := self.common_narrowing([before, self.narrowed])
            self.end_repeated_narrowing(body, [], on_break=true)
        if condition.len() > 0 and not loop_has_break(body):
            self.apply_condition_facts(condition.get(0), false)
        return loop_never_exits(node)

    fn for_statement(self, node: Node) -> None:
        let targets = node.children.get(0).children
        let source = node.children.get(1)
        let kind = self.expression_type(source)
        if kind == '':
            return
        let range_value = self.records.base(kind) == 'range'
        let mapping = self.records.base(kind) == 'map'
        let variadic = self.records.base(kind) == 'tuple...'
        let collection = variadic or self.records.base(kind) in ['list', 'set', 'array', 'map']
        if variadic:
            let storage = self.records.apply_type('list', [self.records.arguments(kind).get(0)])
            self.annotate(source, storage, '@storage-conversion', kind)
        let object_iterator = self.core_class_method(kind, 'iter')
        let custom_iteration = (object_iterator is ClassMethod and not object_iterator.is_static and
                                object_iterator.signature.parameters.len() == 0 and
                                self.records.base(object_iterator.signature.return_type) == 'Iterator')
        let iterator = self.records.base(kind) == 'Iterator' or custom_iteration
        let consumer_runs = self.generator_type() != '' and first_yield(node.children.get(2).children) is not None
        if iterator:
            if self.finally_depth != 0:
                self.error(node.token, 'E0371', 'Iterator loops are not allowed inside finally')
                return
            if self.records.base(self.expected_return) != 'Result' or self.records.arguments(self.expected_return).get(1) not in [PIPELINE_ERROR_KIND, 'sigil_module_3_std_8_language_4_core___Error']:
                self.error(node.token, 'E0369', 'Iterator loops require a return type Result[..., PipelineError] or Result[..., Error]')
                return
            if custom_iteration:
                self.skip(source.token)
                return
        if consumer_runs and mapping:
            self.skip(node.token)
            return
        if consumer_runs and collection:
            self.annotate(node, 'none', '@generator-cursor')
        if self.records.base(kind) == 'tuple':
            self.error(source.token, 'E0300', `A loop needs a tuple[T, ...], got {kind}`)
            return
        if not range_value and not collection and not iterator and kind != 'string':
            self.error(source.token, 'E0300', 'Value is not iterable')
            return
        if range_value and targets.len() != 1:
            self.error(node.token, 'E0376', 'Indexed for requires key and value bindings')
            return
        for target in targets:
            if target.kind != 'IdentifierPattern' and target.kind != 'WildcardPattern':
                self.skip(target.token)
                return
        if targets.len() == 2 and targets.get(0).value == targets.get(1).value and targets.get(1).kind != 'WildcardPattern':
            let duplicate = targets.get(1)
            self.error(duplicate.token, 'E0360', `Loop name '{duplicate.value}' is bound more than once`)
            return
        let element = kind == 'string' ? 'char' : self.records.arguments(kind).get(0)
        if not self.check_iteration_element(element, node.token):
            return
        let body = node.children.get(2).children
        self.end_repeated_narrowing(body, [])
        let before = self.copy_narrowing(self.narrowed)
        self.enter_scope()
        self.loop_depth += 1
        let index: int64 = 0
        for target in targets:
            let binding_type = mapping ? self.records.arguments(kind).get(index) : targets.len() == 2 and index == 0 ? 'int64' : element
            let binding_index = target.kind == 'IdentifierPattern' ? self.bindings.len() : -1
            if binding_index >= 0:
                self.local_names.set(target.value, binding_index)
                self.bindings.append(Binding {
                    name: target.value, type_name: binding_type, scope: self.scope != '' ? self.scope : 'module',
                    token: target.token, mutable: true
                })
            self.annotate(target, binding_type, binding_index=binding_index)
            index += 1
        let exits = self.statements(body)
        self.loop_depth -= 1
        self.leave_scope()
        self.narrowed := exits ? before : self.common_narrowing([before, self.narrowed])
        self.end_repeated_narrowing(body, [], on_break=true)

    fn catch_binding(self, clause: Node) -> Option[Node]:
        if clause.children.len() == 1:
            return None
        let pattern = clause.children.get(0)
        let selected = pattern
        if pattern.kind == 'ResultPattern' and pattern.value == 'Err' and pattern.children.len() == 1:
            selected := pattern.children.get(0)
        if selected.kind in ['WildcardPattern', 'IdentifierPattern', 'Identifier']:
            return selected
        self.skip(pattern.token)
        return None

    fn try_statement(self, node: Node) -> bool:
        if self.constructor or self.finally_depth != 0 or self.narrowed.len() != 0:
            self.skip(node.token)
            return false
        let catches = false
        let protected = node.children.get(0).children
        self.try_scope_depth += 1
        let returned = self.scoped_statements(protected)
        self.narrowed := {}
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind == 'CatchClause':
                catches := true
        let returns_result = self.records.base(self.expected_return) == 'Result'
        if catches and not returns_result:
            self.error(node.token, 'E0300', 'catch requires the enclosing function to return Result',
                       help='Return a Result from the function, or remove the catch clause')
            self.try_scope_depth -= 1
            return false
        let all_return = returned
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind == 'FinallyClause':
                self.finally_depth += 1
                let _ = self.scoped_statements(clause.children)
                self.finally_depth -= 1
                self.narrowed := {}
            else:
                let pattern = self.catch_binding(clause)
                self.enter_scope()
                if pattern is Node and pattern.value != '_':
                    let kind = self.records.arguments(self.expected_return).get(1)
                    let location = self.bindings.len()
                    self.local_names.set(pattern.value, location)
                    self.bindings.append(Binding { name: pattern.value, type_name: kind, scope: `{self.scope}.catch`,
                                                  token: pattern.token, mutable: false, pattern_name: true })
                    self.annotate(pattern, kind, binding_index=location)
                let catch_returns = self.statements(clause.children.get(clause.children.len() - 1).children)
                self.leave_scope()
                self.narrowed := {}
                all_return := all_return and catch_returns
        self.try_scope_depth -= 1
        self.annotate(node, 'none')
        return all_return

    fn statement(self, node: Node) -> bool:
        if self.constructor and node.kind in ['LoopStatement', 'ForStatement', 'MatchStatement']:
            self.skip(node.token)
            return false
        if node.kind == 'TypeAliasDeclaration':
            if self.scope != '' or self.parent_scopes.len() != 0:
                self.error(node.token, 'E0400', `The type '{node.value}' has to be declared outside of functions`)
        else if node.kind == 'OwnedDeclaration':
            let declaration = node.children.get(0)
            if self.scope == '':
                self.error(declaration.token, 'E0371', `'{node.value}' needs a function, and '{declaration.value}' is a variable of the module`,
                           note='The paths of a module variable go through the whole program, so they cannot be followed')
            else if self.constructor or self.lambda_depth > 0:
                self.skip(node.token)
            else:
                self.declaration(declaration)
        else if node.kind == 'VariableDeclaration' or node.kind == 'ConstantDeclaration':
            self.declaration(node)
        else if node.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
            self.destructure(node)
        else if node.kind == 'AssignmentExpression':
            let _ = self.expression_type(node)
        else if (node.kind in ['CallExpression', 'IndexedCall', 'MatchStatement', 'ClassMemberAccess', 'ReceiverMember', 'AwaitExpression', 'PerformExpression', 'PipeExpression', 'TryExpression'] or
                 node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']):
            let result = self.expression_type(node)
            if node.kind != 'MatchStatement':
                self.check_discarded_value(node, result)
        else if node.kind == 'ConditionalStatement':
            return self.conditional(node)
        else if node.kind == 'LoopStatement':
            return self.loop_statement(node)
        else if node.kind == 'ForStatement':
            self.for_statement(node)
        else if node.kind == 'TryStatement':
            return self.try_statement(node)
        else if node.kind == 'UnsafeBlock':
            self.unsafe_depth += 1
            let returns = self.statements(node.children)
            self.unsafe_depth -= 1
            return returns
        else if node.kind == 'EnumDeclaration' and (self.scope != '' or self.parent_scopes.len() > 0):
            self.error(node.token, 'E0371', 'Enum declarations require module scope')
        else if node.kind == 'EffectDeclaration':
            self.error(node.token, 'E0371', 'Effect declarations require module scope')
        else if node.kind in ['HandleExpression', 'ResumeExpression', 'AbortExpression']:
            let _ = self.expression_type(node)
        else if node.kind == 'AssertStatement':
            let condition = node.children.get(0)
            let kind = self.expression_type(condition)
            if self.records.accepts('bool', kind):
                self.apply_condition_facts(condition, true)
            else if kind != '':
                self.error(node.token, 'E0300', `assert requires bool condition, got {kind}`)
        else if node.kind in ['YieldStatement', 'YieldFromStatement']:
            self.yield_statement(node)
        else if node.kind == 'BreakStatement' or node.kind == 'ContinueStatement':
            if self.loop_depth == 0:
                self.error(node.token, 'E0370', `{node.token.value} outside loop`)
        else if node.kind == 'ReturnStatement' and self.scope != '':
            if self.finally_depth != 0:
                self.error(node.token, 'E0370', 'return is not allowed inside finally')
                return true
            if self.generator_type() != '':
                if node.children.len() != 0:
                    self.error(node.token, 'E0327', 'A generator cannot return a value', note='Exhausting an Iterator carries no value',
                               help='Use a bare return to finish the generator, or yield the value first')
                return true
            if self.constructor:
                if node.children.len() != 0:
                    let value = node.children.get(0)
                    if value.kind != 'Identifier' or value.value != 'self':
                        self.error(node.token, 'E0378', 'A constructor returns the new object, and no other value')
                        return true
                self.check_constructor_initialization(node.token)
                if node.children.len() != 0:
                    let _ = self.expression_type(node.children.get(0))
                return true
            let actual = node.children.len() == 0 ? 'none' : self.expression_type(node.children.get(0), self.expected_return)
            let expected = self.expected_return
            let narrow = expected == 'int8' and actual != '' and node.children.len() > 0
            if narrow and not self.fits_narrow_literal(expected, node.children.get(0)):
                return true
            let protocol_target = self.records.protocol_layout(expected)
            if actual != '' and expected != actual and protocol_target is RecordLayout and protocol_target.name == self.records.base(expected):
                self.place_protocol(node.children.len() == 0 ? node : node.children.get(0), actual, expected, protocol_target, node.token)
                return true
            let accepts = (node.children.len() == 0 ? self.records.accepts(expected, actual) :
                           self.can_store(expected, actual, node.children.get(0)))
            if actual != '' and not accepts:
                let diagnostic_type = self.scope == 'main' and expected in ['none', 'int32'] ? 'int32' : expected
                self.error(node.token, 'E0300', `Cannot return {self.records.shown(actual)} from function returning {self.records.shown(diagnostic_type)}`)
            return true
        else:
            self.skip(node.token)
        return false

    fn generic_names(self, header: Node, owner: Token) -> GenericParameters:
        if header.children.len() == 0:
            return self.empty_generics
        let generics = GenericParameters()
        for parameter in header.children:
            if generics.names.contains(parameter.value):
                self.error(owner, 'E0360', `Duplicate type parameter '{parameter.value}'`)
                return generics
            generics.names.append(parameter.value)
        return generics

    fn check_combined_methods(self, bounds: list[string], token: Token) -> None:
        let required: map[string, string] = {}
        for bound in bounds:
            let layout = self.records.protocol_layout(bound)
            if layout is not RecordLayout:
                continue
            let bindings = self.records.bindings(layout, bound)
            for name in layout.methods.keys():
                let method = layout.methods.get(name)
                if method is not ClassMethod:
                    continue
                let parts = [method.is_static ? 'static' : 'instance', self.records.substitute(method.signature.return_type, bindings)]
                for index in 0..method.signature.parameters.len():
                    parts.append(method.signature.parameters.get(index).value)
                    parts.append(self.records.substitute(method.signature.parameter_types.get(index), bindings))
                let description = ' '.join(parts)
                let previous = required.get(name)
                if previous is not None and previous != description:
                    self.error(token, 'E0386', `Protocol '{' & '.join(bounds)}' gets two different requirements named '{name}'`)
                    return
                required.set(name, description)

    fn set_generic_bounds(self, header: Node, owner: Token, generics: GenericParameters) -> None:
        for parameter in header.children:
            if parameter.children.len() == 0:
                continue
            let written = parameter.children.get(0)
            let entries = written.kind == 'BoundTypes' ? written.children : [written]
            let bounds: list[string] = []
            for entry in entries:
                let result = self.records.read_bound(entry, generics, written.kind == 'BoundTypes' ? entry.token : owner)
                let name = match result:
                    Ok(kind) => kind
                    Err(problem) => self.annotation_issue(problem)
                if name == '':
                    return
                if bounds.contains(name):
                    self.error(entry.token, 'E0386', `Bound '{type_source(entry)}' is repeated`)
                    return
                bounds.append(name)
            if bounds.len() > 1:
                self.check_combined_methods(bounds, written.token)
            generics.bounds.set(generics.aliases.get(parameter.value, parameter.value), bounds)

    fn register_effect_names(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind == 'EffectDeclaration':
                if node.value == 'Blocking' or self.effect_catalog.get(node.value) is not None or self.records.named_type(node.value) or self.imported_name(node.value):
                    self.error(node.token, 'E0360', `Effect '{node.value}' is reserved or already declared`)
                else:
                    self.effect_catalog.set(node.value, EffectOperations())

    fn declare_effect(self, node: Node) -> None:
        let catalog = self.effect_catalog.get(node.value)
        if catalog is not EffectOperations:
            return
        for index in 2..node.children.len():
            let operation = node.children.get(index)
            if operation.kind != 'EffectOperation' or operation.children.len() != 2:
                self.skip(operation.token)
                return
            if catalog.operations.get(operation.value) is not None:
                self.error(operation.token, 'E0360', `Duplicate effect operation '{operation.value}'`)
                return
            let header = operation.children.get(1).children
            if (header.len() != 5 or header.get(0).value != '++' or header.get(3).children.len() != 0 or
                header.get(4).value != '' or header.get(1).children.len() != 1):
                self.skip(operation.token)
                return
            let parameters = header.get(0).children
            let kinds: list[string] = []
            for parameter in parameters:
                let kind = self.annotation(parameter.children.get(0))
                if kind == '':
                    return
                kinds.append(kind)
            let returned = self.annotation(header.get(1).children.get(0))
            if returned == '':
                return
            catalog.operations.set(operation.value, Signature(operation.value, operation.token, parameters,
                                                              kinds, returned, [], self.empty_generics))

    fn covered_operation(self, effect_name: string, name: string) -> bool:
        for coverage in self.effect_coverage:
            let names = coverage.operations.get(effect_name)
            if names is not None and (names ?? {}).contains(name):
                return true
        return false

    fn require_effect(self, effect_name: string, token: Token, operation: string = '') -> bool:
        let current = self.current_signature
        if self.checking_default or self.lambda_depth > 0 or current is None and self.current_class != '':
            self.skip(token)
            return false
        if current is Signature and current.effects.contains(effect_name):
            return true
        if effect_name == 'Blocking':
            if self.in_async_function():
                self.error(token, 'E0374', 'Blocking call in async fn would stop every Task')
            else:
                self.skip(token)
            return false
        if operation != '':
            if self.covered_operation(effect_name, operation):
                return true
        else:
            let catalog = self.effect_catalog.get(effect_name)
            if catalog is EffectOperations and self.effect_coverage.len() != 0:
                let all_covered = true
                for name in catalog.operations.keys():
                    if not self.covered_operation(effect_name, name):
                        all_covered := false
                        break
                if all_covered:
                    return true
        self.error(token, 'E0375', `Unhandled effect '{effect_name}'`)
        return false

    fn get_operation(self, reference: Node, token: Token) -> Option[Signature]:
        let effect_name = reference.value
        let name = reference.children.get(0).value
        let catalog = self.effect_catalog.get(effect_name)
        if catalog is EffectOperations:
            let signature = catalog.operations.get(name)
            if signature is Signature:
                return signature
        self.error(token, 'E0362', `Unknown effect operation '{effect_name}.{name}'`)
        return None

    fn perform_effect(self, node: Node) -> string:
        if self.finally_depth != 0:
            self.error(node.token, 'E0375', 'finally cannot suspend')
            return ''
        let count = node.children.len() - 1
        let reference = node.children.get(count)
        let contract = self.get_operation(reference, node.token)
        if contract is not Signature:
            return ''
        if count != contract.parameters.len():
            self.error(node.token, 'E0306', `Effect operation '{reference.value}.{contract.name}' expects {contract.parameters.len()} arguments`)
            return ''
        for index in 0..count:
            let argument = node.children.get(index)
            let wanted = contract.parameter_types.get(index)
            let actual = self.expression_type(argument, wanted)
            if actual == '':
                return ''
            if not self.can_store(wanted, actual, argument):
                self.error(argument.token, 'E0307', `Effect operation '{reference.value}.{contract.name}' argument type mismatch`)
                return ''
        if not self.require_effect(reference.value, node.token, contract.name):
            return ''
        self.annotate(node, contract.return_type, '@effect-operation', reference.value)
        return contract.return_type

    fn handle_effect(self, node: Node, expected: string) -> string:
        let coverage = HandlerCoverage()
        let clauses: list[Signature] = []
        let subject = node.children.get(0)
        if self.in_async_function() or subject.kind not in ['CallExpression', 'PerformExpression']:
            self.skip(subject.token)
            return ''
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let count = clause.children.len()
            let references = clause.children.get(count - 2)
            let bindings = clause.children.get(count - 1)
            let contract = self.get_operation(references, clause.token)
            if contract is not Signature:
                return ''
            if not coverage.add(references.value, contract.name):
                self.error(clause.token, 'E0360', `Duplicate handler for '{references.value}.{contract.name}'`)
                return ''
            if bindings.children.len() != contract.parameters.len():
                self.error(clause.token, 'E0375', `Handler for '{references.value}.{contract.name}' has incorrect binding count`)
                return ''
            clauses.append(contract)
        self.effect_coverage.append(coverage)
        let result = self.expression_type(subject, expected)
        let _ = self.effect_coverage.pop()
        if result == '':
            return ''
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let count = clause.children.len()
            let bindings = clause.children.get(count - 1)
            let contract = clauses.get(index - 1)
            if count != 3 or bindings.value != 'short':
                self.skip(clause.token)
                return ''
            let action = clause.children.get(0)
            if action.kind not in ['ResumeExpression', 'AbortExpression']:
                self.skip(action.token)
                return ''
            self.enter_scope()
            for part in 0..bindings.children.len():
                let parameter = bindings.children.get(part)
                let kind = contract.parameter_types.get(part)
                let location = self.bindings.len()
                self.local_names.set(parameter.value, location)
                self.bindings.append(Binding { name: parameter.value, type_name: kind, scope: `{self.scope}.handler`,
                                              token: parameter.token, mutable: true })
            let wanted = action.kind == 'ResumeExpression' ? contract.return_type : result
            let value = action.children.get(0)
            let actual = self.expression_type(value, wanted)
            self.leave_scope()
            if actual == '':
                return ''
            if not self.can_store(wanted, actual, value):
                let reason = action.kind == 'ResumeExpression' ? 'resume value does not match operation return type' : 'abort value does not match handle result type'
                self.error(action.token, 'E0375', reason)
                return ''
            self.annotate(clause, result, '@effect-clause', clause.children.get(count - 2).value)
            self.annotate(action, result)
        return result

    fn register_extern(self, wrapper: Node) -> None:
        let node = wrapper.children.get(wrapper.children.len() - 1)
        let abi = wrapper.children.get(0).value
        let exported = node.kind != 'ExternDeclaration'
        let category = exported ? 'C export' : 'extern'
        let original = node.value
        let name = wrapper.children.len() == 3 ? wrapper.children.get(1).value : original
        if abi != 'C':
            self.error(node.token, 'E0332', `Unsupported ABI '{abi}'; only 'C' is supported`)
            return
        if not is_c_identifier(name):
            self.error(node.token, 'E0332', `C name '{name}' of {category} '{original}' is not a C identifier`)
            return
        if name == 'main' or original == 'main' or name.starts_with('sigil_'):
            self.error(node.token, 'E0332', `{category} '{name}' uses a name reserved for the program entry point and runtime`)
            return
        if exported or node.children.len() != 5:
            self.skip(node.token)
            return
        if node.children.get(3).children.len() != 0:
            self.error(node.token, 'E0332', `extern '{original}' cannot be generic`)
            return
        let params = node.children.get(0)
        let kinds: list[string] = []
        let machine: list[string] = []
        for param in params.children:
            if param.kind == 'Variadic':
                self.skip(param.token)
                return
            if param.children.len() > 1:
                self.error(node.token, 'E0332', `extern '{original}' cannot have default arguments`)
                return
            let annotation = param.children.get(0)
            let kind = annotation.value == 'ptr' and annotation.children.len() == 0 and not self.records.named_type('ptr') ? 'ptr' : self.annotation(annotation)
            if kind == '':
                return
            if not is_c_scalar(kind) and not is_c_pointer(kind) and kind != 'string':
                self.error(node.token, 'E0333', `Parameter '{param.value}' of type {self.records.shown(kind)} cannot cross the C boundary`,
                           help='Use a C scalar, ptr[T] or cstring, or string for a C string argument')
                return
            kinds.append(kind)
            machine.append(c_llvm_type(kind))
        let returns = node.children.get(1).children
        let kind = returns.len() == 0 ? 'none' : self.annotation(returns.get(0))
        if kind == '':
            return
        if kind != 'none' and not is_c_scalar(kind) and not is_c_pointer(kind):
            self.error(node.token, 'E0333', `Return type {self.records.shown(kind)} cannot cross the C boundary`,
                       help='Return a C scalar, ptr[T], cstring or None; convert a cstring with string(...)')
            return
        if kinds.contains('string') and is_c_pointer(kind):
            self.error(node.token, 'E0333', `extern '{original}' takes a string and returns {kind}, which may point into the temporary C string freed after the call`,
                       help='Pass a C-owned buffer, a ptr[byte] or cstring that C allocated, instead of string')
            return
        let effects = node.children.get(4)
        let blocking = false
        for declared_effect in effects.children:
            if declared_effect.value != 'Blocking':
                if self.effect_catalog.get(declared_effect.value) is None:
                    self.error(node.token, 'E0361', `Unknown effect '{declared_effect.value}'`)
                else:
                    self.error(node.token, 'E0336', `extern '{original}' can only declare the Blocking effect`)
                return
            blocking := true
        let declared = compiler_c_signature(name)
        if declared != '' and declared != `{','.join(machine)}->{c_llvm_type(kind)}`:
            let parts = declared.split('->')
            let parameters = ', '.join(parts.get(0).split(','))
            self.error(node.token, 'E0335', `extern '{name}' conflicts with the declaration the compiler uses`,
                       note=`The compiler declares {name}({parameters}) -> {parts.get(1)}`)
            return
        if self.functions.get(original, -1) >= 0 or self.imported_name(original):
            self.error(node.token, 'E0360', `Function '{original}' already declared`)
            return
        let signature = Signature(original, node.token, params.children, kinds, kind, [], self.empty_generics)
        signature.module_name := self.module_name
        signature.c_import_name := name
        signature.blocking := blocking
        signature.pure := effects.value == 'explicit' and not blocking
        signature.finish_parameter := self.finish_parameters.get(original, '')
        let own = self.exports.c_imports.get(name)
        if own is Signature and (kinds != own.parameter_types or kind != own.return_type):
            self.error(node.token, 'E0335', `C symbol '{name}' is declared with two different signatures`)
            return
        for imported_unit in self.modules.values():
            let previous = imported_unit.c_imports.get(name)
            if previous is Signature and (kinds != previous.parameter_types or kind != previous.return_type):
                self.error(node.token, 'E0335', `C symbol '{name}' is declared with two different signatures`)
                return
        self.exports.c_imports.set(name, signature)
        self.functions.set(original, self.signatures.len())
        self.signatures.append(signature)

    fn register(self, node: Node) -> None:
        let name = node.value
        if self.records.named_type(name):
            self.error(node.token, 'E0360', `Function '{name}' already declared`)
            return
        if self.records.contains(name) or self.records.class_types.get(name) is not None:
            self.skip(node.token)
            return
        if self.functions.get(name, -1) >= 0 or self.imported_name(name):
            self.error(node.token, 'E0360', `Function '{name}' already declared`)
            return
        let body = node.children
        let parameters: list[Node] = []
        let parameter_types: list[string] = []
        let result = 'none'
        let asynchronous = false
        let pure = false
        let required_effects: list[string] = []
        let generics = self.empty_generics
        if body.len() != 0 and body.get(0).kind == 'Parameters':
            let params = body.get(0)
            let returns = body.get(1)
            let effects = body.get(4)
            asynchronous := params.value.starts_with('async+')
            pure := params.value in ['+pure+', 'async+pure+'] or effects.value == 'explicit' and effects.children.len() == 0
            if asynchronous and body.get(4).children.len() != 0:
                self.error(node.token, 'E0374', 'async functions cannot declare effects')
                return
            if params.value not in ['++', '+pure+', 'async++', 'async+pure+'] or pure and effects.children.len() != 0:
                self.skip(node.token)
                return
            for effect_node in effects.children:
                if self.effect_catalog.get(effect_node.value) is None and effect_node.value != 'Blocking':
                    self.error(node.token, 'E0361', `Unknown effect '{effect_node.value}'`)
                    return
                if effect_node.value == 'Blocking':
                    self.skip(node.token)
                    return
                required_effects.append(effect_node.value)
            if node.kind == 'MainDeclaration' and required_effects.len() != 0:
                self.skip(node.token)
                return
            let header = body.get(3)
            if header.children.len() > 0:
                generics := self.generic_names(header, node.token)
                self.set_generic_bounds(header, node.token, generics)
            if returns.children.len() > 0:
                let written = returns.children.get(0)
                result := self.annotation(written, generics)
                if result == '':
                    return
            for param in params.children:
                let written = param.children.get(0)
                let kind = self.annotation(written, generics)
                if kind == '':
                    return
                if param.value == '_':
                    self.skip(param.token)
                    return
                parameters.append(param)
                parameter_types.append(kind)
            body := body.get(2).children
        let entry = node.kind == 'MainDeclaration'
        let entry_result = entry and self.main_result(result, asynchronous)
        if entry and parameters.len() > 0:
            self.skip(node.token)
            return
        if entry and not entry_result and result not in ['none', 'int32']:
            let message = asynchronous ?
                'async main must return None, int32, Result[None, PipelineError], Result[None, IoError], Result[None, NetError], Result[None, ProcessError], Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], Result[None, RandomError], or Result[None, Error]' :
                'main must return None, int32, Result[None, PipelineError], Result[None, IoError], Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], Result[None, RandomError], or Result[None, Error]'
            self.error(node.token, 'E0369', message)
            return
        self.functions.set(name, self.signatures.len())
        let generated = first_yield(body)
        let generator_element = ''
        if generated is Node:
            if asynchronous:
                self.error(generated.token, 'E0326', 'yield is not allowed in an async function')
                return
            if self.records.base(result) != 'Iterator':
                let declared = entry and not entry_result ? 'int32' : self.records.shown(result)
                self.error(generated.token, 'E0326', `A function containing yield must return Iterator[T], not {declared}`,
                           help='Declare the return type as Iterator[T]')
                return
            generator_element := self.records.arguments(result).get(0)
            if generator_element == 'none':
                self.error(node.token, 'E0326', 'A generator cannot produce None values')
                return
            if required_effects.len() > 0:
                self.error(node.token, 'E0328', 'A generator cannot declare effects',
                           note='Pulling a value from an Iterator cannot perform an effect')
                return
        let output = asynchronous and node.kind != 'MainDeclaration' ? self.records.apply_type('Task', [result]) : result
        let signature = Signature(name, node.token, parameters, parameter_types, output, body, generics)
        signature.asynchronous := asynchronous
        signature.generator_element := generator_element
        signature.pure := pure
        signature.effects := required_effects
        signature.finish_parameter := self.finish_parameters.get(name, '')
        signature.module_name := self.module_name
        self.signatures.append(signature)
        self.annotate(node, output)

    fn check_discarded_value(self, node: Node, result: string, match_arm: bool = false) -> None:
        let target = node.kind == 'PipeExpression' ? node.children.get(1) : node
        let spawned = target.kind in ['CallExpression', 'Identifier'] and target.value == 'spawn' and self.lookup('spawn') < 0 and self.functions.get('spawn') is None
        let task = self.records.base(result) == 'Task'
        if task and not spawned and node.kind in ['CallExpression', 'IndexedCall', 'ClassMemberAccess', 'ReceiverMember', 'AwaitExpression', 'PipeExpression']:
            self.error(node.token, 'E0309', 'Task is discarded without running',
                note='Calling an async function creates a cold Task; its body runs only when awaited or spawned',
                help='await it, spawn it, or discard it explicitly with \'let _ = ...\'')
        let returned = task and spawned ? self.records.arguments(result).get(0) : result
        if self.records.base(returned) == 'Result' and node.kind in [
            'CallExpression', 'IndexedCall', 'ClassMemberAccess', 'ReceiverMember', 'AwaitExpression', 'PerformExpression', 'PipeExpression', 'TryExpression']:
            let place = match_arm ? '`let _ = match ...`' : '`let _ = ...`'
            self.error(node.token, 'E0437', 'A failure would go unseen: this Result is discarded',
                help=''.join(['Pass the error on with `try`, look at it with `match`, or discard it on purpose with ', place]))

    fn main_result(self, result: string, asynchronous: bool) -> bool:
        if self.records.base(result) != 'Result':
            return false
        let types = self.records.arguments(result)
        if types.get(0) != 'none':
            return false
        let failure = types.get(1)
        if failure in [PIPELINE_ERROR_KIND, 'sigil_module_3_std_8_language_4_core___Error',
            'sigil_module_3_std_5_files_2_io___IoError', 'sigil_module_3_std_6_system_6_shared___SharedError',
            'sigil_module_3_std_10_concurrent_6_worker___WorkerError', 'sigil_module_3_std_7_numbers_6_matrix___MatrixError',
            'sigil_module_3_std_7_numbers_6_random___RandomError']:
            return true
        return asynchronous and failure in ['sigil_module_3_std_7_network_3_net___NetError',
            'sigil_module_3_std_6_system_7_process___ProcessError']
