    fn arity_error(self, node: Node, signature: Signature, supplied: int64) -> None:
        let expected = signature.parameters.len()
        let missing: list[string] = []
        if supplied < expected:
            for part in supplied..expected:
                missing.append(`'{signature.parameters.get(part).value}'`)
        let detail = missing.len() == 0 ? '' : `: missing {', '.join(missing)}`
        let help = missing.len() == 0 ? `Provide {expected} arguments` : `Provide {', '.join(missing)}`
        if signature.native_intrinsic == 'compare':
            help := missing.len() == 0 ? 'Provide 1 arguments' : `Provide 'other'`
        let name = node.value.starts_with('.literal.') ? signature.name : node.value
        self.error(node.token, 'E0306', `'{name}' expects {expected} arguments, got {supplied}{detail}`, help=help)

    fn blocking_input(self, node: Node) -> string:
        let expanded: list[Node] = []
        for argument in node.children:
            if argument.kind == 'SpreadExpression':
                if not self.expand_spread(argument, expanded):
                    return ''
            else:
                expanded.append(argument)
        if expanded.len() > 1:
            self.error(node.token, 'E0306', `input expects at most 1 argument(s), got {expanded.len()}`,
                       help='Pass one prompt, or nothing')
            return ''
        if expanded.len() == 1:
            let prompt = expanded.get(0)
            if prompt.kind in ['NamedArgument', 'TypeArguments']:
                self.error(prompt.token, 'E0306', 'input takes its prompt by position')
                return ''
            let kind = self.expression_type(prompt, 'string')
            if kind == '':
                return ''
            if refinement_storage(kind) != 'string':
                self.error(prompt.token, 'E0307', `input expects a string prompt, got {self.records.shown(kind, source_types=true)}`)
                return ''
        if self.in_async_function():
            self.error(node.token, 'E0374', 'Blocking call in async fn would stop every Task',
                       help='Await io.read_line() from std.files.io instead of calling input()')
            return ''
        let collecting = self.collecting_effects
        if collecting is set[string]:
            collecting.add('Blocking')
            self.annotate(node, 'string', '@blocking-input')
            return 'string'
        if self.lambda_depth > 0 and (self.infer_lambda_blocking or self.lambda_effects.contains('Blocking')):
            if not self.lambda_effects.contains('Blocking'):
                self.lambda_effects.append('Blocking')
            self.annotate(node, 'string', '@blocking-input')
            return 'string'
        if self.lambda_depth > 0 or self.current_signature is None and self.current_class != '':
            self.skip(node.token)
            return ''
        let current = self.current_signature
        if current is Signature:
            current.blocking := true
        self.annotate(node, 'string', '@blocking-input')
        return 'string'

    fn track_blocking_call(self, node: Node, callee: Signature) -> None:
        if self.callback_lambda:
            self.c_callback_references.append(FunctionReference(callee, node.token))
        if self.collecting_effects is set[string]:
            self.note_omission(node.token, {}, callee)
            return
        # Creating a closure does not execute its body. Attach a known
        # blocking call to the lambda, as for input(), not to its creator.
        if self.lambda_depth > 0 and callee.blocking and not self.checking_default:
            if self.infer_lambda_blocking or self.lambda_effects.contains('Blocking'):
                if not self.lambda_effects.contains('Blocking'):
                    self.lambda_effects.append('Blocking')
                return
        let current = self.current_signature
        if current is Signature:
            self.blocking_calls.append(BlockingEdge(current, callee, node.token,
                                                      not self.checking_default and self.lambda_depth == 0))
        else if self.current_class != '':
            self.function_references.append(FunctionReference(callee, node.token))

    fn validate_blocking_overrides(self) -> None:
        for layout in self.class_order:
            for candidate in layout.methods.values():
                let name = candidate.node.value
                if not candidate.signature.blocking or name == 'new':
                    continue
                let owner = self.find_class_owner(layout, name, true, inherited=true)
                if owner is ClassLayout:
                    let previous = owner.methods.get(name)
                    if previous is ClassMethod and not previous.signature.blocking:
                        self.error(candidate.node.token, 'E0375', `Override '{name}' adds effects to base method`)

    fn validate_bounds_after_effects(self) -> None:
        for layout in self.class_order:
            let parents = layout.node.children.get(1).children
            for index in 0..layout.base_types.len():
                let issue = self.records.type_bound_issue(layout.base_types.get(index), layout.generics, parents.get(index).token)
                if issue is AnalysisIssue:
                    let _ = self.annotation_issue(issue)
        for kind in self.annotated_classes.keys():
            let token = self.annotated_classes.get(kind)
            if token is Token:
                let issue = self.records.type_bound_issue(kind, self.empty_generics, token)
                if issue is AnalysisIssue:
                    let _ = self.annotation_issue(issue)
        for use in self.bound_checks:
            let issue = self.records.validate_bounds(use.generics, use.bindings, use.active, use.token)
            if issue is AnalysisIssue:
                let _ = self.annotation_issue(issue)

    fn check_generator_blocking(self, signature: Signature) -> None:
        if signature.generator_element != '' and signature.blocking:
            self.error(signature.token, 'E0328', 'A generator cannot call a function with effects {Blocking}',
                       note='Pulling a value from an Iterator cannot block or perform an effect')

    infer_lambda_blocking: bool = false
    tracked_references: set[string] = {}
    callback_reassignments: list[FunctionReference] = []

    fn remember_callable(self, index: int64, value: Node) -> None:
        if value.kind in ['Parenthesized', 'HandleExpression']:
            self.remember_callable(index, value.children.get(0))
            return
        if value.kind == 'TernaryExpression':
            self.remember_callable(index, value.children.get(1))
            self.remember_callable(index, value.children.get(2))
            return
        if value.kind == 'MatchExpression':
            for part in 1..value.children.len():
                let arm = value.children.get(part)
                self.remember_callable(index, arm.children.get(arm.children.len() - 1))
            return
        let target = self.top_level_routine(value)
        let sources = self.blocking_sources.get(index, [])
        if target is Signature:
            sources.append(FunctionReference(target, value.token))
        else if value.kind == 'Identifier':
            let original = self.lookup(value.value)
            if original != index:
                let aliases = self.callable_aliases.get(index, [])
                aliases.append(original)
                self.callable_aliases.set(index, aliases)
                for source in self.blocking_sources.get(original, []):
                    sources.append(source)
        self.blocking_sources.set(index, sources)

    callable_aliases: map[int64, list[int64]] = {}
    indirect_defaults: map[int64, list[FunctionReference]] = {}
    deferred_arities: list[AnalysisIssue] = []

    fn note_indirect_defaults(self, node: Node, index: int64, kind: string, count: int64) -> None:
        let caller = self.current_signature
        if (caller is Signature and self.lambda_depth == 0 and not self.checking_default and
            self.collecting_effects is None and self.blocking_sources.contains(index) and
            count < self.records.arguments(kind).len() - 1):
            for argument in node.children:
                if argument.kind == 'NamedArgument':
                    return
            let sites = self.indirect_defaults.get(index, [])
            let site = FunctionReference(caller, node.token)
            site.supplied := count
            sites.append(site)
            self.indirect_defaults.set(index, sites)

    fn indirect_arguments(self, node: Node, kind: string, index: int64, indices: list[string]) -> string:
        let required = self.bindings.get(index).callable_required
        let supplied = node.children.len()
        let count = self.records.arguments(kind).len() - 1
        # Defaults may turn the caller into a blocking function. Check its
        # assignment before reporting an unresolved arity inside that function.
        if required < 0 and supplied < count and self.indirect_defaults.contains(index):
            let message = `'{node.value}' expects {count} arguments, got {supplied}`
            self.deferred_arities.append(AnalysisIssue { token: node.token, code: 'E0306', message: message, note: '', help: '' })
            required := supplied
        return self.check_callable_arguments(node, kind, required, indices)

    fn callable_sources(self, index: int64) -> list[FunctionReference]:
        let pending = [index]
        let visited: set[int64] = {}
        let sources: list[FunctionReference] = []
        let next_index: int64 = 0
        loop next_index < pending.len():
            let current = pending.get(next_index)
            next_index += 1
            if not visited.add(current):
                continue
            for source in self.blocking_sources.get(current, []):
                sources.append(source)
            for alias in self.callable_aliases.get(current, []):
                pending.append(alias)
        return sources

    fn link_default_effects(self) -> bool:
        let changed = false
        for index in self.indirect_defaults.keys():
            for source in self.callable_sources(index):
                let signature = source.target
                for site in self.indirect_defaults.get(index, []):
                    let caller = site.target
                    let supplied = site.supplied
                    if caller.blocking or caller.asynchronous:
                        continue
                    for slot in supplied..signature.parameters.len():
                        let name = signature.parameters.get(slot).value
                        let effects = signature.default_effects.get(name)
                        if effects is set[string] and effects.contains('Blocking'):
                            caller.blocking := true
                            changed := true
                            break
        return changed

    fn link_indirect_calls(self) -> None:
        # Collect writes before linking. A later assignment can reach an
        # earlier call on the next iteration, including through nested loops.
        for index in self.indirect_calls.keys():
            let linked: set[string] = {}
            for source in self.callable_sources(index):
                self.tracked_references.add(`{source.token.line}.{source.token.column}`)
                let target = source.target
                if not linked.add(`{target.module_name}:{target.name}`):
                    continue
                for call in self.indirect_calls.get(index, []):
                    self.blocking_calls.append(BlockingEdge(call.target, target, call.token, true))

    fn check_blocking_assignments(self) -> None:
        for reference in self.function_references:
            if reference.assignment and reference.target.blocking:
                let described = ''.join([reference.target.name, ' & {Blocking}'])
                let slot = self.errors.len()
                loop slot > 0 and self.errors.get(slot - 1).token.line > reference.token.line:
                    slot -= 1
                self.errors.insert(slot, AnalysisIssue { token: reference.token, code: 'E0300',
                    message: `Cannot assign {described} to callable`, note: 'The declaration requires callable',
                    help: 'Provide a value of type callable' })

    # The variant of a provider for asynchronous scopes (SEP-123) is refused
    # at the scope that uses it, not where it is written.
    fn blocking_scopes(self) -> set[string]:
        let blocked: set[string] = {}
        let changed = true
        loop changed:
            changed := false
            for call in self.blocking_calls:
                if not cleanup_variant(call.caller.name):
                    continue
                if call.callee.blocking or blocked.contains(`{call.callee.module_name}:{call.callee.name}`):
                    changed := blocked.add(`{call.caller.module_name}:{call.caller.name}`) or changed
        return blocked

    fn blocking_scope_call(self, call: BlockingEdge) -> None:
        if not cleanup_variant(call.caller.name):
            self.error(call.token, 'E0374', 'Blocking call in async fn would stop every Task',
                       help='A provider of this scope reads input or uses files: an asynchronous scope cannot inject it')

    fn validate_blocking_calls(self) -> None:
        infer_blocking(self.blocking_calls)
        self.validate_blocking_overrides()
        self.validate_bounds_after_effects()
        for placement in self.protocol_placements:
            let failure = self.protocol_value_issue(placement.concrete, placement.requirement, placement.generics, placement.token)
            if failure is AnalysisIssue:
                let _ = self.annotation_issue(failure)
        for use in self.class_text_uses:
            if use.method.blocking:
                self.annotate(use.node, use.kind, '@class-text')
        for use in self.checked_methods:
            if use.method.blocking:
                self.error(use.token, use.code, use.message, note=use.note, help=use.help)
        for signature in self.local_functions.values():
            self.check_generator_blocking(signature)
        for signature in self.signatures:
            self.check_generator_blocking(signature)
        for layout in self.class_order:
            for method in layout.methods.values():
                self.check_generator_blocking(method.signature)
        let managed = self.blocking_scopes()
        for call in self.blocking_calls:
            if managed.contains(`{call.callee.module_name}:{call.callee.name}`):
                self.blocking_scope_call(call)
                continue
            if not call.callee.blocking or cleanup_variant(call.caller.name):
                continue
            if not call.precise:
                self.skip(call.token)
            else if call.caller.asynchronous:
                self.error(call.token, 'E0374', 'Blocking call in async fn would stop every Task',
                           help='The call reads input, uses files, or computes for long. Await io.read_line(), io.read_text() or io.write_text() instead, or do it in a worker')
        self.check_blocking_assignments()
        for write in self.callback_reassignments:
            if write.target.blocking:
                self.error(write.token, 'E0300', `Cannot assign {write.target.name} & \{Blocking\} to callable`)
        if self.errors.len() == 0:
            for reference in self.function_references:
                let site = `{reference.token.line}.{reference.token.column}`
                if reference.target.blocking and not self.tracked_references.contains(site):
                    self.skip(reference.token)

    fn pipe_type(self, node: Node, expected: string) -> string:
        let left = node.children.get(0)
        let stage = node.children.get(1)
        let previous_errors = self.errors.len()
        let hint = left.kind == 'ListLiteral' ? self.matrix_pipe_hint(left, stage, expected) : ''
        let kind = self.expression_type(left, hint)
        return self.pipe_step(node, expected, kind, previous_errors)

    fn pipe_step(self, node: Node, expected: string, kind: string, previous_errors: int64) -> string:
        let left = node.children.get(0)
        let stage = node.children.get(1)
        if kind == '':
            if (self.errors.len() > previous_errors and stage.value == 'collect' and self.lookup('collect') < 0 and
                self.functions.get('collect') is None and self.imported_functions.get('collect') is None):
                self.error(node.token, 'E0361', `Unknown callable 'collect'`)
            else if (self.errors.len() > previous_errors and stage.kind in ['Identifier', 'CallExpression'] and
                     self.lookup(stage.value) < 0 and self.functions.get(stage.value) is None and
                     self.imported_functions.get(stage.value) is None and not self.records.builtin_function(stage.value) and
                     self.unresolved_name(stage.value)):
                # The reference still reads the stage after a piped value that fails.
                self.error(node.token, 'E0361', `Unknown callable '{stage.value}'`)
            if self.errors.len() > previous_errors and stage.kind == 'CallExpression':
                for argument in stage.children:
                    if argument.kind == 'Identifier' and self.unresolved_name(argument.value) and not self.functions.contains(argument.value):
                        let _ = self.expression_type(argument)
            return ''
        if (stage.kind == 'ClassMemberAccess' or stage.kind == 'IndexedCall' and stage.children.len() == 1 or
            stage.kind == 'ReceiverMember' and stage.children.get(0).kind == 'IndexExpression' and
            stage.children.get(1).kind == 'ClassMemberAccess' and stage.children.get(1).children.len() == 0):
            return self.pipe_call(node, left, kind, stage, expected, route='@pipe-member')
        if stage.kind not in ['Identifier', 'CallExpression']:
            return self.pipe_call(node, left, kind, stage, expected, route='@pipe-expression')
        let local_index = self.lookup(stage.value)
        let function_index = self.functions.get(stage.value, -1)
        let imported = self.imported_functions.get(stage.value)
        if self.records.base(kind) in ['list', 'set']:
            if stage.kind == 'Identifier' and stage.value == 'collect':
                self.error(stage.token, 'E0385', 'collection pipes must use to_list() instead of collect')
                return ''
            if local_index < 0 and (function_index >= 0 or imported is Signature and imported.native_intrinsic == ''):
                self.error(stage.token, 'E0385', 'collection pipes must use transform(callback) instead of a bare function')
                return ''
        return self.pipe_call(node, left, kind, stage, expected)

    fn pipe_call(self, node: Node, left: Node, kind: string, stage: Node, expected: string, route: string = '@pipe-call') -> string:
        let call = route == '@pipe-expression' ? replace_pipe_placeholder(stage, left) :
            lower_pipe_stage(stage, left, route == '@pipe-member' ? stage.token : node.token)
        let previous = self.pipe_input
        let previous_kind = self.pipe_input_kind
        self.pipe_input := left
        self.pipe_input_kind := kind
        let inferred = self.expression_type(call, expected)
        self.pipe_input := previous
        self.pipe_input_kind := previous_kind
        self.annotate(node, inferred, route, stage.value)
        return inferred

    fn place_pipe_input(self, node: Node, expected: string) -> string:
        let actual = self.pipe_input_kind
        if actual == 'float32' and self.floating_literal_target(expected) == 'float64' and self.literal_arithmetic(node):
            if not self.widen_float_arithmetic(node):
                return ''
            self.pipe_input_kind := 'float64'
            return 'float64'
        if self.records.base(actual) != 'Result' or self.records.base(expected) != 'Result':
            return actual
        let parts = self.records.arguments(actual)
        let missing = parts.get(0) == 'Unknown' ? 0 : parts.get(1) == 'Unknown' ? 1 : -1
        if missing < 0:
            return actual
        let requested = self.records.arguments(expected).get(missing)
        if requested == 'Unknown' or requested.contains('$'):
            return actual
        let placed = self.records.apply_type('Result', missing == 0 ? [requested, parts.get(1)] : [parts.get(0), requested])
        if not self.close_result_choice(node, actual, placed):
            return ''
        self.pipe_input_kind := placed
        return placed

    # Walk direct calls with a known first parameter without stacking a
    # call checker per argument. Each call still goes through call_signature
    # in the original evaluation order, including its remaining arguments.
    fn infer_nested_calls(self, node: Node, expected: string) -> string:
        let pending: list[Node] = []
        let frames: list[tuple[int64, string]] = []
        let current = node
        let hint = expected
        loop current.kind == 'CallExpression' and current.children.len() > 0 and current.children.get(0).kind == 'CallExpression':
            let index = self.functions.get(current.value, -1)
            if index < 0 or self.lookup(current.value) >= 0 or current.value in ['main', 'super', 'ptr']:
                break
            let signature = self.signatures.get(index)
            if (signature.generics.names.len() != 0 or signature.parameter_types.len() != current.children.len() or
                signature.effects.len() != 0 or signature.proof_only or signature.c_import_name != '' or
                signature.native_intrinsic != '' or is_c_callback(signature.parameter_types.get(0)) or
                current.children.get(current.children.len() - 1).kind == 'TypeArguments'):
                break
            self.track_blocking_call(current, signature)
            self.statics.depend(`function:{signature.name}`)
            pending.append(current)
            frames.append((index, hint))
            current := current.children.get(0)
            hint := signature.parameter_types.get(0)
        if pending.len() == 0:
            return self.call_type(node, expected)
        let actual = self.expression_type(current, hint, explicit_place=true)
        loop pending.len() > 0:
            let site = pending.remove(pending.len() - 1)
            let (index, target) = frames.remove(frames.len() - 1)
            let signature = self.signatures.get(index)
            actual := self.call_signature(site, signature, target, first_type=actual)
            if self.module_name != '':
                self.annotate(site, actual, self.module_name, signature.name)
            if pending.len() > 0:
                actual := self.finish_expression(site, target, true, actual, false)
        return actual

    fn alias_cast(self, call: Node, target: string, origin: Node) -> string:
        if target in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'byte', 'char', 'string'] and call.children.len() == 1:
            let operand = call.children.get(0)
            if operand.kind not in ['NamedArgument', 'TypeArguments']:
                let inferred = self.cast_expression(Node('CastExpression', target.upper(), call.token, [operand]))
                self.annotate(origin, inferred, '@alias-cast', target)
                return inferred
        self.error(call.token, 'E0364', `'{call.value}' names a type, not a function`)
        return ''

    # The call that `@parametrize` and `@case` write names its function by the type of the source.
    fn table_source_call(self, node: Node) -> bool:
        let source = node.children.get(0)
        let found = self.lookup(source.value)
        if found < 0:
            return false
        let kind = self.bindings.get(found).type_name
        # The source already has its error.
        if kind == '' and self.errors.len() > 0:
            return false
        let unsupported = self.records.unsupported_record_class(kind)
        if unsupported != '':
            let held = self.records.shown(unsupported, source_types=true)
            self.error(node.token, 'E0300', `A row or a case cannot hold '{held}': rows and cases are values, not objects`)
            return false
        # A cursor or a task inside an item has no value to freeze.
        let cursor = kind.starts_with('Iterator[')
        if kind.slice(cursor ? 9 : 0, kind.len()).contains('Iterator[') or kind.contains('Task['):
            self.error(node.token, 'E0300', 'A row or a case cannot hold an iterator or a task: rows and cases are values')
            return false
        if kind.starts_with('map['):
            node.value := 'sigil_rows_map'
        else if kind.starts_with('list['):
            node.value := 'sigil_rows_list'
        else if kind.starts_with('array['):
            node.value := 'sigil_rows_array'
            node.children.set(0, Node('CallExpression', 'to_list', source.token, [source]))
        else if cursor:
            node.value := 'sigil_rows_cursor'
        else if kind != '':
            let shown = self.records.shown(kind, source_types=true)
            self.error(node.token, 'E0300', `The source of a table or of cases must be a list, an array, an iterator or a map with string keys, not '{shown}'`)
            return false
        return true

    fn call_type(self, node: Node, expected_result: string = '') -> string:
        if node.value == 'sigil_table_rows' and not self.table_source_call(node):
            return ''
        let binding = self.lookup(node.value)
        let routine = self.local_functions.get(binding)
        if routine is Signature:
            self.track_blocking_call(node, routine)
            let result = self.call_signature(node, routine, expected_result)
            self.annotate(node, result, '@local-function', binding_index=binding, variant=self.local_generic_owner)
            return result
        if binding >= 0:
            let declared = self.bindings.get(binding).type_name
            let kind = self.narrowed.get(binding, declared)
            if self.records.is_callable_kind(kind):
                return self.callable_value(node, binding, kind, narrowed=kind != declared)
            if self.records.junction(kind):
                return self.junction_callable(node, kind, binding)
        let index = self.functions.get(node.value, -1)
        if node.value == 'super' and self.current_class == '' and self.lookup('super') < 0:
            self.error(node.token, 'E0371', 'super is only valid in a derived constructor')
            return ''
        if node.value == 'super' and self.current_class != '':
            return self.super_constructor(node)
        if node.value == 'ptr' and self.builtin_pointer_name():
            return self.pointer_constructor(node)
        if index < 0 and self.lookup(node.value) < 0:
            if node.value.starts_with('.refined.'):
                let conversion = self.records.refinements.get(node.value)
                if conversion is RefinementLayout:
                    return self.refinement_cast(node, conversion)
            if self.records.named_type(node.value):
                let refinement = self.records.named_refinement(node.value)
                if refinement is RefinementLayout:
                    return self.refinement_cast(node, refinement)
                let target = match self.records.alias_type(node.value):
                    Ok(kind) => kind
                    Err(issue) => self.annotation_issue(issue)
                let owner = self.classes.get(self.records.base(target))
                if owner is ClassLayout:
                    return self.construct_class(node, owner, target, self.alias_arguments(node, target))
                return self.alias_cast(node, target, node)
            let layout = self.classes.get(self.records.class_types.get(node.value, ''))
            if layout is ClassLayout:
                return self.construct_class(node, layout, expected_result)
        if index < 0 and binding < 0:
            let value = self.imported_values.get(node.value)
            if value is Binding:
                let kind = value.callable_kind != '' ? value.callable_kind : value.type_name
                if self.records.is_callable_kind(kind):
                    let indices: list[string] = []
                    let result = self.check_callable_arguments(node, kind, value.callable_required, indices)
                    if result != '':
                        # A directly imported callable has no ClassMemberAccess
                        # node. Keep its storage identity apart from the
                        # argument positions distributed over junctions.
                        self.annotate(Node('ImportedCallable', node.value, node.token, []), kind, value.module_name, value.name)
                        if indices.len() > 0:
                            self.annotate(node, result, '@junction-callable', kind, variant=','.join(indices))
                    if result != '' and value.mutable and node.children.len() < self.records.arguments(kind).len() - 1:
                        self.note_callable_default(node.token, -1, value.module_name, value.name)
                    return result
        if index < 0 and self.lookup(node.value) < 0:
            let imported = self.imported_functions.get(node.value)
            if imported is Signature:
                self.track_blocking_call(node, imported)
                let inferred = self.call_signature(node, imported, expected_result)
                self.annotate(node, inferred, imported.module_name, imported.name)
                return inferred
        # The reference ignores type arguments written on these builtins, so lowering never sees them.
        if (index < 0 and binding < 0 and node.value in ['print', 'len', 'input', 'reversed', 'hash'] and
            self.lookup(node.value) < 0 and node.children.len() > 0 and
            node.children.get(node.children.len() - 1).kind == 'TypeArguments'):
            node.children.pop()
        if (index < 0 and binding < 0 and self.lookup(node.value) < 0 and node.children.len() > 0 and
            node.children.get(node.children.len() - 1).kind == 'TypeArguments' and
            node.value in ['abs', 'min', 'max', 'sum', 'some', 'every', 'iter', 'next', 'take', 'skip', 'transform',
                           'filter', 'reduce', 'each', 'to_list']):
            self.error(node.token, 'E0372', `Built-in '{node.value}' takes no type arguments`)
            return ''
        if index < 0 and binding < 0 and node.value != 'input' and self.records.builtin_function(node.value):
            for argument in node.children:
                if argument.kind == 'NamedArgument':
                    self.error(argument.token, 'E0306', `'{node.value}' takes no named arguments`, help='Pass the values by position')
                    return ''
        if index < 0 and (node.value == 'Ok' or node.value == 'Err') and self.lookup(node.value) < 0:
            return self.result_constructor(node, expected_result)
        if index < 0 and binding < 0 and node.value in ['spawn', 'cancel']:
            return self.task_builtin(node)
        if index < 0 and node.value == 'input' and binding < 0:
            return self.blocking_input(node)
        if index < 0 and node.value == 'print' and self.lookup(node.value) < 0:
            return self.print_type(node)
        if index < 0 and node.value == 'range' and binding < 0:
            return self.builtin_range(node)
        if index < 0 and binding < 0 and node.value in ['transform', 'filter', 'reduce', 'each']:
            return self.iterator_callback(node)
        if index < 0 and binding < 0 and node.value == 'reversed':
            return self.reversed_call(node)
        if index < 0 and binding < 0 and node.value in ['iter', 'next', 'take', 'skip', 'to_list']:
            return self.iterator_call(node)
        if index < 0 and binding < 0 and node.value in ['abs', 'min', 'max']:
            return self.numeric_builtin(node)
        if index < 0 and binding < 0 and node.value in ['sum', 'some', 'every']:
            return self.reduction_call(node)
        if index < 0 and binding < 0 and node.value == 'clone':
            return self.clone_call(node)
        if index < 0 and binding < 0 and node.value == 'hash':
            return self.hash_call(node)
        if index < 0 and node.value == 'len' and self.lookup(node.value) < 0:
            return self.length_type(node)
        if index < 0 and binding < 0 and (self.unresolved_name(node.value) or self.records.get(node.value) is RecordLayout):
            # A rejected decorator has no generated callback binding.
            if node.value.starts_with('.decorator.') and self.errors.len() > 0:
                return ''
            self.error(node.token, 'E0361', `Unknown callable '{node.value}'`)
            return ''
        if binding >= 0 and self.bindings.get(binding).type_name != '':
            self.error(node.token, 'E0364', `'{node.value}' is not callable`)
            return ''
        if index < 0 or self.lookup(node.value) >= 0 or node.value == 'main':
            self.skip(node.token)
            return ''
        let signature = self.signatures.get(index)
        self.track_blocking_call(node, signature)
        self.statics.depend(`function:{signature.name}`)
        let inferred = self.call_signature(node, signature, expected_result)
        if self.module_name != '':
            self.annotate(node, inferred, self.module_name, signature.name)
        return inferred

    fn length_type(self, node: Node) -> string:
        let arguments: list[Node] = []
        for child in node.children:
            if child.kind == 'SpreadExpression':
                if not self.expand_spread(child, arguments, node.children.len() == 1 ? 'len' : ''):
                    return ''
            else:
                arguments.append(child)
        if arguments.len() != 1:
            self.error(node.token, 'E0306', `len expects 1 argument(s), got {arguments.len()}`,
                       help='Provide 1 arguments')
            return ''
        let argument = arguments.get(0)
        let receiver = self.expression_type(argument)
        if receiver == '':
            return ''
        let family = self.records.base(receiver)
        if refinement_storage(receiver) == 'string' or receiver == 'tuple[]' or family in ['list', 'map', 'set', 'tuple', 'tuple...', 'array', 'range', 'Matrix']:
            return 'int64'
        let sized = self.records.protocol_layout(CORE_SIZED) is None ? 'Sized' : CORE_SIZED
        if receiver.starts_with('$') and self.records.covers(receiver, sized, self.active_generics):
            if self.spread_length_receiver(node):
                return ''
            self.annotate(node, 'int64', '@bound-length')
            return 'int64'
        if receiver.starts_with('$'):
            let bounds = self.active_generics.bounds.get(receiver.slice(1, receiver.len()), [])
            for bound in self.method_bounds(bounds, 'len'):
                let required = self.records.protocol_layout(bound)
                if required is RecordLayout:
                    let method = required.methods.get('len')
                    if method is ClassMethod:
                        let signature = self.bound_method_signature(required, bound, method, receiver)
                        if not self.check_length_method(node, required.source_name, method, signature):
                            return ''
                        self.annotate(node, 'int64', '@bound-length')
                        return 'int64'
        let member = Node('CallExpression', 'len', node.token, [])
        let layout = self.classes.get(family)
        if layout is ClassLayout:
            let owner = self.find_class_owner(layout, 'len', true)
            if owner is ClassLayout:
                let method = owner.methods.get('len')
                if method is ClassMethod:
                    let signature = self.member_signature(receiver, owner, method)
                    if not self.check_length_method(node, layout.node.value, method, signature):
                        return ''
                    let identifier = argument.kind == 'Identifier'
                    let binding = identifier ? self.lookup(argument.value) : -1
                    let access = Node('ValueMemberExpression', identifier ? argument.value : '', node.token, [argument, member])
                    let result = self.class_member(access, layout, member, binding, receiver_kind=receiver)
                    self.annotate(node, result, '@length-method', receiver)
                    return result
        let interface_layout = self.records.protocol_layout(receiver)
        if interface_layout is RecordLayout:
            let method = interface_layout.methods.get('len')
            if method is ClassMethod:
                let signature = self.bound_method_signature(interface_layout, receiver, method, receiver)
                if not self.check_length_method(node, interface_layout.source_name, method, signature):
                    return ''
                let result = self.protocol_member(node, receiver, member, interface_layout, -1)
                self.annotate(node, result, '@length-method', receiver)
                return result
        let message = `len does not support argument type {self.records.shown(receiver, source_types=true)}`
        self.error(node.token, 'E0307', message, help='Define a method len(self) -> int64 on the type to give it a length')
        return ''

    fn spread_length_receiver(self, node: Node) -> bool:
        for part in node.children:
            if part.kind == 'SpreadExpression':
                self.error(node.token, 'E0307', 'len cannot spread a value with a len method')
                return true
        return false

    fn check_length_method(self, node: Node, name: string, method: ClassMethod, signature: Signature) -> bool:
        if method.is_static or signature.parameters.len() != 0 or signature.return_type != 'int64':
            self.error(node.token, 'E0307', `len needs '{name}.len' to be a method len(self) -> int64`)
            return false
        return not self.spread_length_receiver(node)

    fn numeric_builtin(self, node: Node) -> string:
        let name = node.value
        let expected: int64 = name == 'abs' ? 1 : 2
        let arguments: list[Node] = []
        let kinds: list[string] = []
        let spread = false
        for argument in node.children:
            if argument.kind == 'NamedArgument':
                self.error(argument.token, 'E0306', `'{name}' takes no named arguments`)
                return ''
            if argument.kind == 'TypeArguments':
                self.skip(argument.token)
                return ''
            if argument.kind == 'SpreadExpression':
                spread := true
                let before = arguments.len()
                if not self.expand_spread(argument, arguments, name == 'abs' and node.children.len() == 1 ? name : ''):
                    return ''
                for index in before..arguments.len():
                    kinds.append(self.expression_type(arguments.get(index)))
            else:
                arguments.append(argument)
                kinds.append(self.expression_type(argument))
        if arguments.len() == 1 and name != 'abs':
            if kinds.get(0) == '':
                return ''
            let anchor = spread ? node.children.get(0).token : arguments.get(0).token
            return self.reduced(node, arguments, [anchor], kinds.get(0), spread)
        if arguments.len() != expected:
            let wanted = arguments.len() == 0 and name != 'abs' ? '1 or 2' : string(expected)
            self.error(node.token, 'E0306', `{name} expects {wanted} argument(s), got {arguments.len()}`,
                       help=`Provide {wanted} arguments`)
            return ''
        if kinds.contains(''):
            return ''
        let left = refinement_storage(kinds.get(0))
        if name == 'abs':
            if not numeric_type(left) or left == 'complex':
                self.error(node.token, 'E0307', `abs expects a numeric argument, got {self.records.shown(left)}`)
                return ''
            if spread:
                self.annotate(node, left, '@builtin-spread')
            return left
        let right = refinement_storage(kinds.get(1))
        if left != right and numeric_type(left) and numeric_type(right):
            if spread:
                self.error(node.token, 'E0307', `{name} expects arguments with the same type`)
                return ''
            let lhs = arguments.get(0)
            let rhs = arguments.get(1)
            let common = argument_rank(lhs) <= argument_rank(rhs) ? left : right
            if self.can_place_numeric_literals(common, left, lhs) and self.can_place_numeric_literals(common, right, rhs):
                if not self.place_numeric_literals(common, left, lhs) or not self.place_numeric_literals(common, right, rhs):
                    return ''
                left := common
                right := common
        for kind in (left == right ? [left] : [left, right]):
            let display = self.records.shown(kind, source_types=true)
            let message = `{name} expects values that have an order, got {display}`
            let problem = self.records.order_problem(kind, self.active_generics)
            if problem is OrderProblem:
                self.error(node.token, 'E0307', message, note=problem.note, help=problem.help)
                return ''
            self.check_order_effects(kind, node.token, 'E0307', message)
        if left != right:
            self.error(node.token, 'E0307', `{name} expects arguments with the same type`)
            return ''
        if spread:
            self.annotate(node, left, '@builtin-spread')
        return left

    fn builtin_pointer_name(self) -> bool:
        return (self.lookup('ptr') < 0 and self.functions.get('ptr', -1) < 0 and not self.imported_name('ptr') and
                not self.records.named_type('ptr') and not self.records.contains('ptr') and
                self.records.class_types.get('ptr') is None and self.records.enum_type('ptr') is None and
                self.records.protocol_layout('ptr') is None)

    fn pointer_constructor(self, node: Node, origin: Option[Node] = None) -> string:
        let parameters = node.children.len()
        if parameters == 0:
            self.skip(node.token)
            return ''
        let arguments = node.children.get(parameters - 1)
        if arguments.kind != 'TypeArguments' or arguments.children.len() != 1:
            self.skip(node.token)
            return ''
        let pointee = self.annotation(arguments.children.get(0))
        if pointee == '':
            return ''
        let kind = self.records.apply_type('ptr', [pointee])
        if parameters > 1:
            let source = node.children.get(0)
            let valid = parameters == 2 and source.kind not in ['NamedArgument', 'SpreadExpression']
            let actual = valid ? self.expression_type(source) : ''
            if not valid or actual != '' and not is_c_pointer(actual):
                self.error(node.token, 'E0354', `{kind}(...) takes no argument, for a null pointer, or one C pointer to convert`)
                return ''
            if actual == '':
                return ''
        self.annotate(origin ?? node, kind, '@c-pointer-constructor')
        return kind

    fn unresolved_name(self, name: string) -> bool:
        return (self.unsupported is None and self.lookup(name) != FAILED_BINDING and
                not self.import_conflict(name) and
                self.records.prelude.get(name) is None and not self.records.named_type(name) and
                not self.records.contains(name) and self.records.class_types.get(name) is None and
                self.records.enum_type(name) is None and self.records.protocol_layout(name) is None and
                not self.active_generics.names.contains(name))
