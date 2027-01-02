    fn conditional(self, node: Node) -> bool:
        let exits = false
        let all_return = true
        let initial = self.initialized_fields
        let initial_assigned = self.assigned_fields
        let aliases = self.receiver_aliases
        let after: set[int64] = {}
        let outcomes: list[set[string]] = []
        let assigned: list[set[string]] = []
        let reachable: list[map[int64, string]] = []
        let next_branch = self.copy_narrowing(self.narrowed)
        let next_numbers = self.copy_integers()
        let pending_paths: list[set[int64]] = []
        let next_pending = self.pending_integer_bindings
        let possible = true
        let numbers: list[map[int64, int64]] = []
        let outer = self.bindings.len()
        for branch in node.children:
            self.known_integers := next_numbers
            if self.deferred_comptime:
                self.pending_integer_bindings := self.copy_pending(next_pending)
            let selected = possible
            self.narrowed := self.copy_narrowing(next_branch)
            if self.constructor:
                self.initialized_fields := self.copy_fields(initial)
                self.assigned_fields := self.copy_fields(initial_assigned)
                self.receiver_aliases := self.copy_pending(aliases)
            let body = branch.children
            if branch.kind == 'ElseStatement':
                possible := false
                exits := true
            else:
                let predicate = branch.children.get(0)
                let condition = self.expression_type(predicate)
                if condition != '' and not self.records.accepts('bool', condition):
                    self.error(branch.token, 'E0300', 'If condition requires bool', help=self.method_call_help(predicate))
                    return false
                # The condition runs on both paths. Only the body is optional.
                next_numbers := self.copy_integers()
                if self.deferred_comptime:
                    next_pending := self.copy_pending(self.pending_integer_bindings)
                if predicate.kind == 'BooleanLiteral':
                    selected := possible and predicate.value == 'true'
                    possible := possible and predicate.value == 'false'
                let before = self.copy_narrowing(self.narrowed)
                self.apply_condition_facts(predicate, false)
                next_branch := self.narrowed
                self.narrowed := before
                self.apply_condition_facts(predicate, true)
                body := branch.children.get(1).children
            let entry = self.copy_narrowing(self.narrowed)
            self.enter_scope(inherit_numbers=true)
            let returns = self.statements(body)
            if selected and not returns and block_falls_through(body):
                numbers.append(self.known_integers)
                pending_paths.append(self.pending_integer_bindings)
            self.leave_scope()
            if not returns and block_falls_through(body):
                reachable.append(self.common_narrowing([entry, self.narrowed]))
            all_return := all_return and returns
            if self.constructor:
                outcomes.append(self.initialized_fields)
                assigned.append(self.assigned_fields)
                for index in self.receiver_aliases:
                    if index < outer:
                        after.add(index)
        if possible:
            numbers.append(next_numbers)
            pending_paths.append(next_pending)
        if self.deferred_comptime:
            self.pending_integer_bindings := self.merge_pending(pending_paths, numbers, outer)
        self.known_integers := self.common_integers(numbers, outer)
        if not exits:
            reachable.append(next_branch)
        self.narrowed := self.common_narrowing(reachable)
        if self.constructor:
            if not exits:
                outcomes.append(initial)
                assigned.append(initial_assigned)
                for index in aliases:
                    after.add(index)
            self.receiver_aliases := after
            self.initialized_fields := self.common_fields(outcomes)
            self.assigned_fields := self.common_fields(assigned)
        return exits and all_return

    fn common_integers(self, outcomes: list[map[int64, int64]], outer: int64) -> map[int64, int64]:
        let known: map[int64, int64] = {}
        if outcomes.len() == 0:
            return known
        for binding, value in outcomes.get(0):
            if binding >= outer:
                continue
            let same = true
            for outcome in outcomes:
                let other = outcome.get(binding)
                if other is None or other != value:
                    same := false
                    break
            if same:
                known.set(binding, value)
        return known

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
        if self.constructor and not on_break:
            self.loop_receiver_aliases(body)
        if self.narrowed.len() == 0:
            return
        let writes = on_break ? loop_break_names(body) : loop_repeated_names(body, condition)
        for name in writes:
            let binding = self.lookup(name)
            if binding >= 0:
                let _ = self.narrowed.remove(binding)

    fn loop_statement(self, node: Node) -> bool:
        let condition = node.children.get(0).children
        let statements = node.children.get(1).children
        let clauses = leading_contracts(statements)
        let body = after_contracts(statements, clauses.len())
        self.end_repeated_narrowing(body, condition)
        # The reference reads the condition before the contracts.
        let actual = condition.len() > 0 ? self.expression_type(condition.get(0)) : ''
        self.check_loop_contracts(clauses)
        if condition.len() > 0:
            if actual != '' and not self.records.accepts('bool', actual):
                self.error(node.token, 'E0300', 'Loop condition requires bool', help=self.method_call_help(condition.get(0)))
                return false
        let never_entered = condition.len() > 0 and condition.get(0).kind == 'BooleanLiteral' and condition.get(0).value == 'false'
        let facts = never_entered ? self.copy_integers() : {}
        let before = self.copy_narrowing(self.narrowed)
        if condition.len() > 0:
            self.apply_condition_facts(condition.get(0), true)
        let entry_fields = self.initialized_fields
        if self.constructor:
            self.initialized_fields := self.copy_fields(entry_fields)
        self.loop_depth += 1
        let _ = self.scoped_statements(body)
        self.loop_depth -= 1
        if self.constructor:
            self.initialized_fields := entry_fields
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
            if self.errors.len() > 0:
                let previous = self.copy_narrowing(self.narrowed)
                self.enter_scope()
                for target in targets:
                    if target.kind == 'IdentifierPattern':
                        self.local_names.set(target.value, FAILED_BINDING)
                self.loop_depth += 1
                let _ = self.statements(node.children.get(2).children)
                self.loop_depth -= 1
                self.leave_scope()
                self.narrowed := previous
            return
        let bound_element = self.records.iteration_bound_element(kind, CORE_ITERABLE, self.active_generics)
        if bound_element != '':
            kind := self.records.apply_type('Iterator', [bound_element])
        let object_method = ''
        let layout = self.classes.get(self.records.base(kind))
        if layout is ClassLayout:
            let keys = targets.len() == 1 ? self.find_class_owner(layout, 'iter_keys', true) : None
            object_method := keys is ClassLayout and keys.module_name == 'std.data.collections' ? 'iter_keys' : 'iter'
            kind := self.class_iterator(source, kind, layout, object_method)
            if kind == '':
                return
        let junction = self.records.junction(kind)
        let range_value = self.records.base(kind) == 'range'
        let mapping = self.records.base(kind) == 'map'
        let object_entry = (object_method == 'iter' or bound_element != '') and self.records.base(self.iterator_element(kind)) == 'Entry'
        let variadic = self.records.base(kind) == 'tuple...'
        let collection = variadic or self.records.base(kind) in ['list', 'set', 'array', 'map']
        # Keep tuple types on the source expression. Its branches still
        # need tuple conversions before the loop selects a collection view.
        let iterator = self.records.base(kind) == 'Iterator'
        let consumer_runs = self.generator_type() != '' and first_yield(node.children.get(2).children) is not None
        if iterator:
            if self.finally_depth != 0:
                self.error(node.token, 'E0371', 'Iterator loops are not allowed inside finally')
                return
            if not self.accepts_pipeline_failure():
                self.error(node.token, 'E0369', 'Iterator loops require a return type Result[..., PipelineError] or Result[..., Error]')
                return
            if object_method != '':
                self.annotate(node, 'none', object_entry ? '@object-entry-iterator' : '@object-iterator',
                              self.iterator_element(kind), variant=object_method)
            else if bound_element != '':
                self.annotate(node, 'none', '@bound-iterator', bound_element, variant=object_entry ? 'entry' : '')
        # The LLVM bridge iterates a variadic tuple through its frozen
        # list representation. Keep the producer's tuple annotation too.
        if variadic and not consumer_runs:
            let storage = self.records.apply_type('list', self.records.arguments(kind))
            self.annotate(source, storage, '@iterator-conversion', kind)
        if consumer_runs and collection:
            let element = self.iterator_element(kind)
            if mapping and not self.check_iteration_element(element, node.token):
                return
            self.annotate(node, 'none', '@generator-cursor', element)
        if self.records.base(kind) in ['tuple', 'Entry']:
            self.error(source.token, 'E0300', `A loop needs a tuple[T, ...], got {self.records.shown(kind, source_types=true)}`,
                       note='The elements of a fixed tuple are positions, which may have different types',
                       help='Take them apart with `let (first, second) = ...`, or use a list')
            return
        let text = refinement_storage(kind) == 'string'
        if iterator and bound_element == '' and object_method == '':
            self.ownership_iterators.add(purity_site(node))
        if not range_value and not collection and not iterator and not junction and not text:
            let name = self.records.shown(kind, source_types=true)
            let help = self.records.base(kind) == 'Matrix' ? 'Use `to_flat_list()` for its elements, or `to_rows()` for its rows' :
                       kind.starts_with('$') and self.records.core_bound_visible('Iterable') ? `Give '{name}' a bound such as [{name}: Iterable[int32]]` : ''
            self.error(source.token, 'E0300', 'Value is not iterable', help=help)
            return
        if junction and targets.len() != 1:
            self.error(node.token, 'E0376', 'Junction iteration requires one binding')
            return
        if range_value and targets.len() != 1:
            self.error(node.token, 'E0376', 'Indexed for requires key and value bindings')
            return
        if (targets.len() == 2 and targets.get(0).kind == 'IdentifierPattern' and targets.get(1).kind == 'IdentifierPattern' and
            targets.get(0).value == targets.get(1).value):
            let duplicate = targets.get(1)
            self.error(duplicate.token, 'E0360', `Loop name '{duplicate.value}' is bound more than once`)
            return
        let element = junction ? kind : text ? 'char' : self.records.arguments(kind).get(0)
        if not iterator and not self.check_iteration_element(element, node.token):
            return
        let statements = node.children.get(2).children
        let clauses = leading_contracts(statements)
        let body = after_contracts(statements, clauses.len())
        let supported_contract = (range_value ? targets.get(0).kind in ['IdentifierPattern', 'WildcardPattern'] :
                                  collection or text or iterator)
        if clauses.len() != 0 and not supported_contract:
            self.skip(clauses.get(0).token)
            return
        self.end_repeated_narrowing(body, [])
        let before = self.copy_narrowing(self.narrowed)
        let entry_fields = self.initialized_fields
        if self.constructor:
            self.initialized_fields := self.copy_fields(entry_fields)
        self.enter_scope()
        self.loop_depth += 1
        let bound = true
        let names: set[string] = {}
        let entry_types = self.records.arguments(object_entry ? element : kind)
        for index in 0..targets.len():
            let target = targets.get(index)
            let binding_type = mapping or object_entry ? entry_types.get(index) : targets.len() == 2 and index == 0 ? 'int64' : element
            if target.kind == 'WildcardPattern':
                self.annotate(target, binding_type)
                continue
            if target.kind == 'IdentifierPattern':
                if not names.add(target.value):
                    self.error(target.token, 'E0360', `Pattern name '{target.value}' is bound more than once`)
                    bound := false
                    break
                self.bind_declaration(target, binding_type, None)
                if (self.callable_written(binding_type) and index == targets.len() - 1 and
                    source.kind in ['ListLiteral', 'ArrayLiteral', 'SetLiteral']):
                    for item in source.children:
                        self.remember_callable(self.bindings.len() - 1, item)
                continue
            let leaves: list[DestructuredLeaf] = []
            if not self.destructured_leaves(target, binding_type, leaves, {}):
                bound := false
                break
            for leaf in leaves:
                let name = leaf.pattern.value
                if name != '_' and not names.add(name):
                    self.error(leaf.pattern.token, 'E0360', `Variable '{name}' already declared in this scope`)
                    bound := false
                    break
                self.bind_declaration(leaf.pattern, leaf.kind, None)
        if bound:
            if not range_value:
                self.check_collection_loop_names(clauses, names)
            self.check_loop_contracts(clauses)
        let exits = bound and self.statements(body)
        self.loop_depth -= 1
        self.leave_scope()
        if self.constructor:
            self.initialized_fields := entry_fields
        self.narrowed := exits ? before : self.common_narrowing([before, self.narrowed])
        self.end_repeated_narrowing(body, [], on_break=true)
        # A loop reads a stored tuple before it can unpack its fields. Check
        # the full value after the body, preserving earlier semantic errors.
        if self.errors.len() == 0 and (collection or iterator):
            let cycle = self.records.frozen_class_cycle(kind)
            if cycle != '':
                let anchor = source.token
                for target in targets:
                    if target.kind not in ['IdentifierPattern', 'WildcardPattern']:
                        anchor := target.token
                self.error(anchor, 'E0379', `Recursive class field involving '{cycle}'`)

    fn catch_pattern(self, clause: Node, kind: string, names: PatternBindings) -> bool:
        if clause.children.len() == 1:
            return true
        let written = clause.children.get(0)
        let pattern = catch_payload_pattern(written)
        if pattern.kind == 'Identifier':
            return pattern.value == '_' or self.bind_pattern(pattern, kind, names)
        let enumeration = self.records.enum_type(kind)
        if enumeration is EnumLayout and kind.contains('$'):
            let variant = variant_name(pattern)
            if (enumeration.variant_results.contains(variant) and self.records.variant_viable(enumeration, variant, kind) and
                self.records.variant_arguments(enumeration, variant, kind) is None):
                let result = self.records.shown(enumeration.variant_results.get(variant, ''), source_types=true)
                let given = self.show_arm_parts(kind)
                self.error(pattern.token, 'E0435', `{variant} builds {result}, and only the arm of a match can select it in {given}`,
                           help='Bind the whole value here, and match on it')
                return false
        return self.check_pattern(pattern, kind, names)

    fn try_return_kind(self) -> string:
        # A handler clause finishes the handled computation, independently of its enclosing function.
        return self.in_handler_clause() ? self.handler_computation_result : self.expected_return

    fn catches_every_error(self, pattern: Node) -> bool:
        if pattern.kind in ['Identifier', 'IdentifierPattern', 'WildcardPattern']:
            return true
        if pattern.kind == 'BindingPattern' or pattern.kind == 'ResultPattern' and pattern.value == 'Err':
            return self.catches_every_error(pattern.children.get(0))
        if pattern.kind == 'OrPattern':
            for part in pattern.children:
                if self.catches_every_error(part):
                    return true
        return false

    fn try_statement(self, node: Node) -> bool:
        # Only the protected block benefits from its catch. A failing
        # catch or finally still needs a surrounding exhaustive catch.
        let previous = self.finally_caught
        let catches = false
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind == 'CatchClause':
                catches := true
                if self.finally_depth != 0 and (clause.children.len() == 1 or self.catches_every_error(clause.children.get(0))):
                    self.finally_caught := true
        let protected = node.children.get(0).children
        let outside = self.copy_narrowing(self.narrowed)
        let normal_facts: list[map[int64, string]] = []
        let cleanup: list[Node] = []
        self.try_scope_depth += 1
        let outer = self.bindings.len()
        let enclosing_failures = self.failed_integer_paths
        self.failed_integer_paths := []
        self.enter_scope(inherit_numbers=true)
        let returned = self.statements(protected)
        self.finally_caught := previous
        let continuing: list[map[int64, int64]] = []
        if not returned:
            continuing.append(self.known_integers)
            normal_facts.append(self.copy_narrowing(self.narrowed))
        let failures = self.failed_integer_paths
        self.failed_integer_paths := enclosing_failures
        self.leave_scope()
        let after_protected = self.try_narrowing(outside, [node.children.get(0)])
        let result = self.try_return_kind()
        let returns_result = self.records.base(result) == 'Result'
        # An infallible handler can still have a catch around resume.
        # A failed try expression in that handler is rejected separately.
        let inert = catches and not returns_result and self.in_handler_clause()
        if catches and not returns_result and not inert:
            self.error(node.token, 'E0300', 'catch requires the enclosing function to return Result',
                       help='Return a Result from the function, or remove the catch clause')
            self.try_scope_depth -= 1
            return false
        let all_return = returned
        let catch_entry = self.common_integers(failures, outer)
        let prior = [node.children.get(0)]
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind == 'FinallyClause':
                cleanup.append(clause)
                self.narrowed := self.try_narrowing(outside, prior)
                if self.finally_depth == 0:
                    self.finally_caught := false
                self.finally_depth += 1
                let paths: list[map[int64, int64]] = []
                for normal in continuing:
                    paths.append(normal)
                for failed in failures:
                    paths.append(failed)
                self.known_integers := self.common_integers(paths, outer)
                self.enter_scope(inherit_numbers=true)
                let _ = self.statements(clause.children)
                continuing := [self.known_integers]
                self.leave_scope()
                self.finally_depth -= 1
                self.finally_caught := previous
            else:
                self.narrowed := self.copy_narrowing(after_protected)
                let kind = inert ? 'Unknown' : self.records.arguments(result).get(1)
                let names = PatternBindings()
                let valid = self.catch_pattern(clause, kind, names)
                self.known_integers := catch_entry
                self.known_integers := self.copy_integers()
                self.enter_scope(inherit_numbers=true)
                for name in names.ordered:
                    let location = self.bindings.len()
                    self.local_names.set(name.name, location)
                    self.bindings.append(Binding { name: name.name, type_name: name.kind, scope: `{self.scope}.catch`,
                                                  token: name.token, mutable: false, pattern_name: true })
                let catch_returns = valid and self.statements(clause.children.get(clause.children.len() - 1).children)
                if not catch_returns:
                    continuing.append(self.known_integers)
                    normal_facts.append(self.copy_narrowing(self.narrowed))
                self.leave_scope()
                all_return := all_return and catch_returns
            prior.append(clause)
        self.try_scope_depth -= 1
        if not catches and self.try_scope_depth > 0:
            for failed in failures:
                self.failed_integer_paths.append(failed)
        self.known_integers := self.common_integers(continuing, outer)
        # A return reaches finally but cannot reach the next statement.
        # The join may end an outer narrowing, never export a new one
        # from the protected body or its catches.
        normal_facts.append(outside)
        self.narrowed := self.try_narrowing(self.common_narrowing(normal_facts), cleanup)
        self.annotate(node, 'none', inert ? '@infallible-handler' : '')
        return all_return

    fn try_narrowing(self, before: map[int64, string], bodies: list[Node]) -> map[int64, string]:
        let facts = self.copy_narrowing(before)
        if facts.len() != 0:
            let changed: set[string] = {}
            for body in bodies:
                assignment_names(body, changed)
            for name in changed:
                let _ = facts.remove(self.lookup(name))
        return facts

    # This proof accepts only expressions whose values and operators have no user-defined effects.
    fn scalar_contract(self, node: Node) -> bool:
        if node.kind == 'Identifier':
            let index = self.lookup(node.value)
            if index < 0:
                return false
            let binding = self.bindings.get(index)
            return (binding.parameter or not binding.mutable) and text_scalar(binding.type_name)
        if node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            return false
        if node.kind == 'ChainedComparisonExpression':
            for operand in node.children.get(1).children:
                if not self.scalar_contract(operand):
                    return false
            return true
        if node.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'ByteLiteral', 'CharLiteral',
                             'StringLiteral', 'Parenthesized', 'UnaryExpression', 'LogicalExpression',
                             'BinaryExpression', 'TernaryExpression']:
            return false
        for child in node.children:
            if not self.scalar_contract(child):
                return false
        return true

    fn check_precondition(self, node: Node) -> None:
        let signature = self.current_signature
        if signature is Signature and signature.name == 'main' and self.current_class == '':
            self.error(node.token, 'E0400', '`main` has no caller, so it takes no contract')
            return
        if node.value != 'requires' or signature is not Signature:
            self.skip(node.token)
            return
        let condition = node.children.get(0)
        self.before_instance := self.constructor
        let kind = self.expression_type(condition)
        self.before_instance := false
        let tick = '`'
        if kind != '' and not self.records.accepts('bool', kind):
            self.error(condition.token, 'E0300', `{tick}{node.value}{tick} takes a bool, not {kind}`)
        else if kind != '':
            self.defer_contract_proof(node)
            self.apply_condition_facts(condition, true)

    fn statement(self, node: Node) -> bool:
        let previous = self.current_statement
        self.current_statement := node
        let terminated = self.analyze_statement(node)
        self.current_statement := previous
        return terminated

    failed_initializers: set[int64] = {}

    fn analyze_statement(self, node: Node) -> bool:
        if self.scope == '' and self.parent_scopes.len() == 0 and not module_initializer_kind(node.kind):
            self.error(Token { ...node.token, end_column: 0 }, 'E0387', `Top-level {node.kind} is not supported during module initialization`,
                       help='Put it in a function; the program starts at `fn main()`')
            return false
        if node.kind == 'EllipsisLiteral':
            self.annotate(node, 'ellipsis')
            return false
        if node.kind == 'ContractClause':
            if node.children.len() == 3 and node.children.get(2).kind == 'ContractMessage':
                self.message_escapes([node.children.get(2)])
            self.contract_depth += 1
            if node.value == 'ensures':
                self.check_postcondition(node)
            else if node.value == 'invariant' and self.scope.starts_with('.record.invariant.'):
                self.check_invariant(node)
            else if node.value == 'decreases':
                self.check_recursive_measure(node)
            else:
                self.check_precondition(node)
            self.contract_depth -= 1
        else if node.kind == 'MainDeclaration':
            self.error(node.token, 'E0371', 'Nested main declarations are not allowed')
        else if node.kind == 'Decorator' and self.scope != '':
            let target = node
            loop target.kind == 'Decorator':
                target := target.children.get(1)
            if target.kind == 'ClassDeclaration':
                self.error(target.token, 'E0371', 'Class decorators are only supported at module scope')
            else if target.kind == 'FunctionDeclaration':
                self.local_function(target, decorators=node)
            else:
                self.skip(node.token)
        else if node.kind == 'FunctionDeclaration':
            self.local_function(node)
        else if node.kind in ['TypeAliasDeclaration', 'RefinementDeclaration']:
            if self.scope != '' or self.parent_scopes.len() != 0:
                self.error(node.token, 'E0400', `The type '{node.value}' has to be declared outside of functions`)
        else if node.kind == 'LiteralDeclaration':
            self.error(node.token, 'E0371', 'Numeric literal declarations must be at module scope')
        else if node.kind == 'OwnedDeclaration':
            let declaration = node.children.get(0)
            if self.scope == '':
                if self.module_names.get(declaration.value, -1) == -1:
                    self.module_names.set(declaration.value, FAILED_BINDING)
                self.error(declaration.token, 'E0371', `'{node.value}' needs a function, and '{declaration.value}' is a variable of the module`,
                           note='The paths of a module variable go through the whole program, so they cannot be followed')
            else:
                self.declaration(declaration)
        else if node.kind == 'VariableDeclaration' or node.kind == 'ConstantDeclaration':
            let before = self.errors.len()
            self.declaration(node)
            if self.errors.len() > 0:
                let names = self.scope != '' or self.parent_scopes.len() > 0 ? self.local_names : self.module_names
                let index = names.get(node.value, -1)
                if index == -1:
                    names.set(node.value, FAILED_BINDING)
                else if index >= 0 and self.errors.len() > before and node.kind == 'ConstantDeclaration':
                    self.failed_initializers.add(index)
        else if node.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
            self.destructure(node)
        else if node.kind == 'AssignmentExpression':
            let _ = self.expression_type(node)
        else if node.kind == 'HandlerTailMatch':
            let _ = self.match_value(node, '')
            return true
        else if node.kind == 'MatchStatement' or discarded_expression(node.kind):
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
            return node.kind == 'AbortExpression'
        else if node.kind == 'AssertStatement':
            self.message_escapes(node.children.get(node.children.len() - 1).children)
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
        else if node.kind == 'ReturnStatement' and self.in_handler_clause():
            self.check_handler_return(node)
            return true
        else if node.kind == 'ReturnStatement' and self.scope != '':
            let routine = self.current_signature
            let setup = routine is Signature and routine.name.starts_with('.decorator.') and routine.name.ends_with('.initialize')
            if self.finally_depth != 0 and not setup:
                self.error(node.token, 'E0370', 'return is not allowed inside finally')
                return true
            if self.generator_type() != '':
                if node.children.len() != 0:
                    self.error(node.token, 'E0327', 'A generator cannot return a value', note='Exhausting an Iterator carries no value',
                               help='Use a bare return to finish the generator, or yield the value first')
                return true
            if self.constructor and self.local_function_floor < 0:
                if node.children.len() != 0:
                    let value = node.children.get(0)
                    if value.kind != 'Identifier' or value.value != 'self':
                        self.error(node.token, 'E0378', 'A constructor returns the new object, and no other value',
                                   help='Remove the value. To choose or reuse an object, write a static method that returns it')
                        return true
                self.check_constructor_initialization(node.token)
                if node.children.len() != 0:
                    let _ = self.expression_type(node.children.get(0))
                return true
            let actual = node.children.len() == 0 ? 'none' : self.expression_type(node.children.get(0), self.expected_return)
            let expected = self.expected_return
            if actual == '' and expected == 'none' and self.errors.len() > 0 and node.children.len() == 1:
                # A failed binding hides the payload type, but the Result
                # constructor alone is incompatible with a void return.
                let value = node.children.get(0)
                if value.kind == 'CallExpression' and value.value in ['Ok', 'Err'] and value.children.len() == 1:
                    let payload = value.children.get(0)
                    if payload.kind == 'Identifier' and self.lookup(payload.value) == FAILED_BINDING:
                        actual := self.records.apply_type('Result', ['Unknown', 'Unknown'])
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
                let shown = self.records.shown(diagnostic_type)
                let source = node.children.len() == 0 ? node : node.children.get(0)
                if self.predicate_owner(self.scope) != '':
                    let tick = '`'
                    self.error(source.token, 'E0300', `{tick}where{tick} takes a bool, not {self.records.shown(actual, source_types=true)}`)
                    return true
                let help = self.place_help(source, actual, diagnostic_type, `Return a value of type {shown}`)
                self.error(node.token, 'E0300', `Cannot return {self.records.shown(actual)} from function returning {shown}`,
                           note=self.union_conversion_note(diagnostic_type, actual, `The function is declared to return {shown}`), help=help)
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
        let descriptions: map[string, string] = {}
        let fields: map[string, string] = {}
        let origins: map[string, string] = {}
        for bound in bounds:
            let layout = self.records.protocol_layout(bound)
            if layout is not RecordLayout:
                continue
            let bindings = self.records.bindings(layout, bound)
            for field in layout.fields:
                let kind = self.records.substitute(field.kind, bindings)
                let previous = fields.get(field.name)
                if previous is string and previous != kind:
                    let names: list[string] = []
                    for constraint in bounds:
                        names.append(self.records.shown(constraint, source_types=true))
                    let origin = origins.get(field.name, '')
                    let first = self.records.base(previous) == 'PureCallable' ? 'callable & {}' : self.records.shown(previous)
                    let second = self.records.base(kind) == 'PureCallable' ? 'callable & {}' : self.records.shown(kind)
                    let note = `'{origin}' has a field {field.name}: {first}, and '{layout.source_name}' has a field {field.name}: {second}`
                    self.error(token, 'E0386', `Protocol '{' & '.join(names)}' gets two different requirements named '{field.name}'`,
                               note=note, help='A type could never have both. Rename one of them')
                    return
                fields.set(field.name, kind)
                origins.set(field.name, layout.source_name)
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
                    let names: list[string] = []
                    for constraint in bounds:
                        names.append(self.records.shown(constraint, source_types=true))
                    let prior = descriptions.get(name, '')
                    let note = `{prior}, and '{layout.source_name}' has {self.requirement_description(method)}`
                    self.error(token, 'E0386', `Protocol '{' & '.join(names)}' gets two different requirements named '{name}'`,
                               note=note, help='A type could never have both. Rename one of them')
                    return
                required.set(name, description)
                descriptions.set(name, `'{layout.source_name}' has {self.requirement_description(method)}`)

    fn set_generic_bounds(self, header: Node, owner: Token, generics: GenericParameters, routine: bool = false) -> None:
        for parameter in header.children:
            if parameter.children.len() == 0:
                continue
            let written = parameter.children.get(0)
            let name = generics.aliases.get(parameter.value, parameter.value)
            if written.value == 'row':
                if not routine:
                    self.error(owner, 'E0314', `Row tail parameters ('R: row') are only valid on functions and methods`)
                continue
            let entries = written.kind == 'BoundTypes' ? written.children : [written]
            let bounds: list[string] = []
            for entry in entries:
                let result = self.records.read_bound(entry, generics, written.kind == 'BoundTypes' ? entry.token : owner)
                let name = match result:
                    Ok(kind) => kind
                    Err(problem) => self.annotation_issue(problem)
                if name == '':
                    self.failed_bounds.add(generics.aliases.get(parameter.value, parameter.value))
                    return
                if bounds.contains(name):
                    self.error(entry.token, 'E0386', `Bound '{type_source(entry)}' is repeated`)
                    return
                bounds.append(name)
            if bounds.len() > 1:
                self.check_combined_methods(bounds, written.token)
            generics.bounds.set(generics.aliases.get(parameter.value, parameter.value), bounds)
