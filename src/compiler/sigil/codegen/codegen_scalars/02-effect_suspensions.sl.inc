    fn lower_single_suspension(self, original: Node, clause: Node, kind: string,
                               placeholders: list[string]) -> Result[Operand, CodegenError]:
        let node = original
        let subject = node.children.get(0)
        if subject.kind == 'ChainedComparisonExpression':
            return self.suspend_comparison_chain(node, clause, kind, placeholders)
        if subject.kind == 'EffectBranch':
            if subject.value == '@delegated':
                return self.handle_delegated_branch(node, clause, kind)
            return self.handle_match_suspension(node, clause, kind)
        let collected: Option[EffectForward] = None
        if subject.kind in ['ListLiteral', 'CallExpression'] and subject.children.len() == 1 and subject.children.get(0).kind == 'CallExpression':
            let returned = Node('ReturnStatement', '', subject.token, [subject])
            let wrapper = Signature('@result', subject.token, [], [], kind, [returned], GenericParameters())
            collected := self.suspended_result_call(wrapper, Node('CallExpression', wrapper.name, subject.token, []))
            if collected is EffectForward:
                subject := collected.invocation
                let parts: list[Node] = [...node.children]
                parts.set(0, subject)
                node := Node(original.kind, original.value, original.token, parts)
        let explicit = self.explicit_default_call(subject)
        if subject.kind == 'StringTemplate':
            explicit := self.expose_template_receiver(subject)
        let method_input = (subject.kind == 'ClassMemberAccess' and self.values.get(subject.value) is StorageSlot and
                            self.first_effect_suspension(subject, {subject.value}) is Node)
        if (subject.kind in ['TupleLiteral', 'ListLiteral', 'ArrayLiteral', 'RecordLiteral', 'MapLiteral', 'BinaryExpression', 'Parenthesized', 'CastExpression'] or
            explicit is not subject or method_input):
            let expression = Node('EffectBranch', '@expression', subject.token, [explicit])
            let parts: list[Node] = [...node.children]
            parts.set(0, expression)
            return self.handle_match_suspension(Node(node.kind, node.value, node.token, parts), clause, kind)
        let instance = subject.kind == 'ClassMemberAccess'
        if subject.kind not in ['CallExpression', 'IndexedCall'] and not instance:
            return Err(unsupported(clause))
        let binding = self.local_or_global(subject.value)
        if not instance and binding is StorageSlot:
            let known = self.effect_lambdas.get(binding.address)
            let fixed = (known is Signature and known.name != '' ? known : self.fixed_handler_callback(subject, binding))
            if fixed is Signature:
                if self.local_or_global(fixed.name) is StorageSlot or subject.children.len() != fixed.parameter_types.len():
                    return Err(unsupported(subject))
                for argument in subject.children:
                    if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
                        return Err(unsupported(argument))
                let parts: list[Node] = [...node.children]
                let known_call = Node(subject.kind, fixed.name, subject.token, subject.children)
                let site = key(known_call.kind, known_call.token, known_call.value)
                if self.kinds.get(site) is None:
                    # The zero-iteration path executes the original invocation
                    # directly and needs the same target as the split path.
                    self.kinds.set(site, Annotation { kind: known_call.kind, value: known_call.value, token: known_call.token,
                        inferred: kind, reference_name: fixed.name, reference_module: self.scope })
                    placeholders.append(site)
                parts.set(0, known_call)
                return self.handle_single_suspension(Node(node.kind, node.value, node.token, parts), clause, kind)
            return self.handle_lambda_suspension(node, clause, kind, binding)
        let entry = instance ? self.suspension_method(subject, kind) : self.suspension_routine(subject, kind)
        if collected is EffectForward:
            entry := collected.routine
        else if entry is Signature and not instance:
            let closure_call = self.forwarded_closure(entry, subject)
            if closure_call is Node:
                let parts: list[Node] = [...node.children]
                parts.set(0, closure_call)
                return self.handle_single_suspension(Node(node.kind, node.value, node.token, parts), clause, kind)
            let collector = self.suspended_result_call(entry, subject)
            if collector is EffectForward:
                subject := collector.invocation
                entry := collector.routine
                let calls: list[Node] = [...original.children]
                calls.set(0, subject)
                node := Node(original.kind, original.value, original.token, calls)
        if entry is not Signature:
            if subject.kind == 'CallExpression' and subject.value in ['reduce', 'each']:
                return self.handle_iterator_request(node, clause, kind)
            let info = self.kinds.get(key(subject.kind, subject.token, subject.value))
            if info is Annotation and info.reference_module == '@new':
                return self.handle_constructor_suspension(node, clause, kind, placeholders)
            return self.handle_provider_suspension(node, clause, kind)
        if not instance and subject.children.len() == 0 and self.projects_constructor(entry):
            let parts: list[Node] = [...node.children]
            parts.set(0, entry.body.get(0).children.get(0))
            let projected = Node(node.kind, node.value, node.token, parts)
            return self.handle_constructor_suspension(projected, clause, kind, placeholders, entry.body.get(1).children.get(0))
        if not instance and self.resumable_iterator_body(entry):
            return self.handle_iterator_request(node, clause, kind, owner=entry)
        if not instance and entry.parameters.len() == 2 and entry.body.len() == 1:
            let cursor = self.forwarded_iterator_body(entry, subject)
            if cursor.len() > 0:
                return self.handle_iterator_request(node, clause, kind, owner=entry, forwarded=cursor)
        let target = clause.children.get(clause.children.len() - 2)
        if not instance and node.children.len() == 2:
            let text_fold = try self.text_accumulator(node, clause, entry, target, placeholders)
            if text_fold is Operand:
                return Ok(text_fold)
        let early: list[Node] = []
        if not instance and node.children.len() == 2 and self.closed_nested_request(entry, target, early):
            let operation = try self.effect_operation(target)
            return self.nested_request(node, clause, entry, operation, target, early)
        let branches = self.recursive_return_branches(entry, subject, entry.body)
        if branches.len() != 0:
            let tail = self.tail_recursive_request(entry, branches)
            if tail is Node:
                return self.handle_recursive_effect(node, clause, kind, tail)
            let pending = self.recursive_accumulator(entry, branches)
            if pending is RecursiveAccumulator:
                return self.handle_recursive_effect(node, clause, kind, pending.request, accumulator=pending)
        let cleaned = self.recursive_finally_accumulator(entry, subject)
        if cleaned is RecursiveAccumulator:
            return self.handle_recursive_effect(node, clause, kind, cleaned.request, accumulator=cleaned)
        let forwarding = self.suspension_forwarding(entry)
        let computation = entry
        if forwarding is EffectForward:
            let result_kind = forwarding.discarded_result == '' ? kind : forwarding.discarded_result
            let called = self.suspension_routine(forwarding.invocation, result_kind)
            if called is not Signature or called.name == entry.name:
                return Err(unsupported(clause))
            computation := called
        let callbacks: map[string, Node] = {}
        if forwarding is None and not instance:
            callbacks := self.confirmed_callback_requests(computation, subject)
        let commands = self.expose_forwarded_requests(computation.body, computation, callbacks=callbacks)
        if forwarding is None and not instance:
            commands := self.expose_immediate_clause(commands, computation, subject, placeholders, node, clause)
            commands := self.guarded_delegate(commands, computation, clause, placeholders)
            commands := self.delegated_scope(commands, computation, subject, placeholders)
            commands := self.delegated_range(commands, computation)
            commands := self.terminal_handler_body(commands, computation, subject, placeholders=placeholders)
            commands := self.expose_default_calls(commands)
            commands := self.expand_caught_iterations(commands, computation, self.effect_key(target), placeholders)
            commands := self.split_range_bounds(commands, self.effect_key(target), placeholders)
            commands := self.expose_receiver_appends(computation, commands, placeholders)
            commands := self.expose_recursive_operand(computation, commands, subject, placeholders)
            commands := self.local_suspension_calls(computation, commands, placeholders)
            commands := self.expose_record_requests(commands, self.effect_key(target), placeholders)
            if node.children.len() > 2:
                commands := self.inline_literal_answers(node, clause, commands)
            commands := self.expose_match_gates(commands, self.effect_key(target), placeholders, computation, subject)
            commands := self.expose_result_gate(commands, self.effect_key(target), placeholders)
            if node.children.len() == 2:
                commands := self.protected_returns(commands, node, clause, computation.return_type, self.effect_key(target))
        if forwarding is None:
            if instance:
                commands := self.guarded_receiver_write(commands, self.effect_key(target), placeholders, computation)
            commands := self.normalize_effect_writes(computation, commands, self.effect_key(target), placeholders)
        if branches.len() == 3 and branches.get(0).kind == 'Identifier' and forwarding is None and not instance:
            let position = computation.parameter_index(branches.get(0).value)
            if position >= 0 and subject.children.get(position).kind == 'BooleanLiteral':
                let branch = branches.get(subject.children.get(position).value == 'true' ? 1 : 2)
                let operation = self.effect_key(target)
                if self.count_effect_requests([branch], operation) > 0:
                    commands := [Node('ReturnStatement', 'RETURN', branch.token, [branch])]
        if node.children.len() > 2 and forwarding is None and not instance:
            commands := self.inline_literal_answers(node, clause, commands)
        let statements = commands
        let cleanup: list[Node] = []
        let wrapped: Option[Node] = None
        let outer_prefix_count: int64 = 0
        let last = commands.get(commands.len() - 1)
        if last.kind == 'EffectBoundTry' or self.suspension_enclosed_by(commands, last, self.effect_key(target)):
            let combined: list[Node] = []
            outer_prefix_count := commands.len() - 1
            for index in 0..outer_prefix_count:
                combined.append(commands.get(index))
            for statement in last.children.get(0).children:
                combined.append(statement)
            wrapped := last
            cleanup := last.children.get(1).children
            statements := combined
        let count = clause.children.len()
        let bindings = clause.children.get(count - 1)
        if bindings.value == 'short':
            return Err(unsupported(clause))
        let reference = clause.children.get(count - 2)
        let operation_key = self.effect_key(reference)
        if node.children.len() == 2 and wrapped is None and forwarding is None:
            if instance and statements.len() == 2 and statements.get(0).kind == 'ForStatement':
                return self.receiver_loop(node, clause, kind, computation, statements, reference)
            if not instance:
                statements := self.scalar_cursor_loop(statements)
        if node.children.len() == 2 and forwarding is None and not instance and wrapped is None and statements.len() == 4:
            let paired = try self.paired_collection_folds(node, clause, computation, statements, operation_key)
            if paired is Operand:
                return Ok(paired)
        if ((node.children.len() == 2 or kind == 'string' or statements.len() == 3 and statements.get(0).kind == 'EffectLoopResult') and
            forwarding is None and not instance and statements.len() in [3, 4] and
            statements.get(statements.len() - 2).kind == 'ForStatement' and
            (statements.get(0).kind == 'EffectLoopResult' or self.count_effect_requests([statements.get(0)], operation_key) == 0) and
            self.fold_element(self.node_kind(statements.get(statements.len() - 2).children.get(1))) != ''):
            let operation = try self.effect_operation(reference)
            return self.handle_collection_fold(node, clause, computation, operation, operation_key, statements, cleanup)
        if node.children.len() == 2 and forwarding is None and not instance:
            let folded = self.fold_string_input(self.counted_effect_fold(statements))
            folded := self.flatten_range_folds(folded)
            if (folded.len() == 3 and folded.get(1).kind == 'ForStatement' and
                folded.get(1).children.get(1).kind == 'RangeExpression'):
                let operation = try self.effect_operation(reference)
                return self.handle_fold_stage(node, clause, kind, computation, operation, operation_key, folded, cleanup)
        if wrapped is None and forwarding is None and not instance:
            let guarded_loop = self.conditional_counter(statements, computation, operation_key)
            if guarded_loop is EffectSuspension:
                return self.emit_suspension(node, clause, kind, guarded_loop)
        if node.children.len() == 2 and wrapped is None and forwarding is None and not instance:
            let feedback = self.feedback_stage(computation, statements, operation_key)
            if feedback is EffectAppendStage:
                let operation = try self.effect_operation(reference)
                return self.handle_feedback_stage(node, clause, kind, computation, operation, feedback)
        let prefix_operations: set[string] = {}
        # Keep the existing entry path for wrapped computations so an early abort runs cleanup.
        if wrapped is None and forwarding is None:
            for index in 1..node.children.len():
                let other = node.children.get(index)
                if other is not clause and single_shot_clause(other) is not None:
                    let handled = other.children.get(other.children.len() - 2)
                    prefix_operations.add(self.effect_key(handled))
        let prefix: list[Node] = []
        let saved: list[Node] = []
        let outer_bindings: int64 = 0
        let frame_kinds = forwarding is EffectForward ? [...entry.parameter_types, ...computation.parameter_types] : computation.parameter_types.clone()
        let used: set[string] = {}
        for parameter in computation.parameters:
            used.add(parameter.value)
        let constants: map[string, Node] = {}
        if forwarding is None and not instance and computation.parameters.len() == subject.children.len():
            for index in 0..subject.children.len():
                let argument = subject.children.get(index)
                if argument.kind in ['BooleanLiteral', 'IntegerLiteral']:
                    constants.set(computation.parameters.get(index).value, argument)
        if (node.children.len() > 2 and node is original and forwarding is None and
            (not instance and subject.children.len() == entry.parameters.len() or
             instance and entry.parameters.len() == 1 and subject.children.get(0).children.len() == 0) and
            (self.inactive_argument_bindings(commands, operation_key) or self.inactive_request(commands, operation_key, constants))):
            let remaining = [subject]
            for index in 1..node.children.len():
                if node.children.get(index) is not clause:
                    remaining.append(node.children.get(index))
            let reduced = Node(node.kind, node.value, node.token, remaining)
            if (instance and remaining.len() == 2 and last.kind == 'ReturnStatement' and
                last.children.len() == 1 and last.children.get(0).kind == 'EffectReceiver'):
                let active = remaining.get(1)
                let reference = active.children.get(active.children.len() - 2)
                if self.count_effect_requests(commands, self.effect_key(reference)) == 1:
                    let bindings = active.children.get(active.children.len() - 1)
                    if bindings.value == 'short' and active.children.len() == 3 and active.children.get(0).kind == 'ResumeExpression':
                        let answer = active.children.get(0)
                        let returned = Node('ReturnStatement', 'RETURN', answer.token, [answer])
                        let values = Node(bindings.kind, '', bindings.token, bindings.children)
                        active := Node(active.kind, active.value, active.token, [returned, reference, values])
                        remaining.set(1, active)
                    return self.handle_single_suspension(reduced, active, kind)
            return self.handle_effect_value(reduced, kind)
        let request_node: Option[Node] = None
        let fallback_slot: int64 = -1
        let optional_call = false
        let condition: Option[Node] = None
        let resumed_call: Option[Node] = None
        let prefix_performs = false
        for statement in statements:
            if statement.kind == 'ContractClause':
                # Keep the prefix count aligned with the body. Check requires
                # once here, and ensures on each completed continuation.
                prefix.append(statement)
                continue
            if wrapped is Node and forwarding is None and prefix.len() == outer_prefix_count and node.children.len() == 2:
                let stages = self.effect_append_stages(statements, outer_prefix_count, used, operation_key)
                if stages.len() != 0:
                    if (subject.children.len() != computation.parameters.len() or
                        not self.effect_append_cleanup(cleanup, used)):
                        return Err(unsupported(clause))
                    for argument in subject.children:
                        if not self.tail_capture_quiet(argument):
                            return Err(unsupported(argument))
                    for earlier in prefix:
                        if earlier.kind == 'CallExpression' and not self.effect_append_cleanup([earlier], used):
                            return Err(unsupported(earlier))
                    let operation = try self.effect_operation(reference)
                    if not self.suspension_value(kind) or not self.suspension_value(operation.return_type):
                        return Err(unsupported(clause))
                    for parameter in operation.parameter_types:
                        if not self.suspension_value(parameter):
                            return Err(unsupported(clause))
                    let remainder = self.suspension_remainder(wrapped, statements, statements.len() - 2)
                    let suspension = EffectSuspension(computation, operation, stages.get(0).request, cleanup, prefix,
                                                      saved, outer_bindings, remainder, frame_kinds, None)
                    suspension.stages := stages
                    return self.emit_suspension(node, clause, kind, suspension)
            if statement.kind == 'CallExpression' and statement.value == 'print' and self.suspension_input_call(statement) or self.prefix_list_append(statement, computation, saved):
                prefix.append(statement)
                continue
            if statement.kind == 'PerformExpression':
                if self.suspension_prefix_perform(statement, prefix_operations):
                    prefix_performs := true
                    prefix.append(statement)
                    continue
                request_node := statement
                break
            if (statement.kind == 'ForStatement' and statement.value == '@repeat.clause' or
                (wrapped is None or prefix.len() < outer_prefix_count) and forwarding is None and self.suspension_prefix_control(statement, saved)):
                constants := {}
                prefix.append(statement)
                continue
            if (wrapped is None and forwarding is None and statement.kind == 'ForStatement' and
                prefix_operations.len() > 0 and self.suspension_prefix_loop(statement, prefix_operations)):
                prefix.append(statement)
                prefix_performs := true
                continue
            if self.materialized_guard(statement) and wrapped is None and forwarding is None:
                request_node := self.materialized_request(statement)
                fallback_slot := frame_kinds.len() - 1
                optional_call := true
                break
            if statement.kind == 'EffectTryGate' and wrapped is None and forwarding is None:
                request_node := statement.children.get(0)
                resumed_call := statement.children.get(1)
                fallback_slot := frame_kinds.len() - 1
                optional_call := true
                break
            if statement.kind in ['ConditionalStatement', 'MatchStatement'] and forwarding is None:
                if statement.value in ['@match.gated', '@match.action']:
                    request_node := self.gated_request(statement)
                    fallback_slot := frame_kinds.len() - 1
                    optional_call := true
                else:
                    request_node := self.branch_request(statement, constants, used)
                break
            if statement.kind == 'CallExpression' and wrapped is None and forwarding is None:
                let split = self.suspension_call_arguments(statement, used, saved, frame_kinds)
                if split is Node:
                    resumed_call := split
                    for argument in statement.children:
                        let nested = self.first_effect_suspension(argument, used)
                        if nested is Node:
                            request_node := nested
                            break
                    break
            if statement.kind == 'CallExpression':
                request_node := self.first_effect_suspension(statement, used)
                break
            if (statement.kind in ['TryStatement', 'ForStatement'] and wrapped is None and forwarding is None and
                self.count_effect_requests(commands, operation_key) == 1):
                request_node := self.protected_entry_request(statement, used, cleanup)
                outer_bindings := saved.len()
                break
            let source = self.suspended_statement_value(statement, used)
            if source is not Node:
                return Err(unsupported(clause))
            let value = source
            let request = self.first_effect_suspension(value, used)
            if request is None and forwarding is None and wrapped is None:
                request := self.branch_request(value, constants, used)
            if request is None and forwarding is None and (wrapped is None or value.kind == 'MatchExpression'):
                let fallback = self.suspension_fallback(value, used, routine=computation)
                if fallback is Node:
                    let receiver = fallback.children.get(0)
                    fallback_slot := self.capture_guard_receiver(receiver, computation, prefix_operations, saved, frame_kinds)
                    if fallback_slot >= 0 and option_part(frame_kinds.get(fallback_slot)) != '':
                        request_node := fallback.children.get(1)
                        optional_call := fallback.kind == 'SafeMemberExpression'
                        if optional_call:
                            prefix_performs := prefix_performs or receiver.kind == 'PerformExpression'
                            if value.kind == 'LogicalExpression' and value.token.value in ['and', 'or']:
                                condition := value
                            resumed_call := self.capture_optional_arguments(statement, fallback, saved, frame_kinds)
                        break
                    fallback_slot := -1
            # Operation arguments are evaluated before dispatch. Capture
            # earlier operands before invoking the inner handler and leave
            # the outer request in the resumed body.
            let nested = value.kind == 'PerformExpression' and self.count_effect_requests(value.children, operation_key) != 0
            if (request is None or nested) and forwarding is None:
                let split = self.capture_expression_prefix(statement, value, saved, frame_kinds, arguments_only=nested)
                if split is EffectAppendStage:
                    request_node := split.request
                    resumed_call := split.statement
                    break
            let prefix_perform = (self.suspension_prefix_perform(value, prefix_operations) or
                wrapped is None and forwarding is None and self.effect_handlers != 'null' and
                self.intervening_operation(value, operation_key))
            if request is Node and not prefix_perform:
                request_node := request
                break
            let stored = self.node_kind(statement)
            if (statement.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or statement.value == '_' or
                not self.suspension_type(stored) or
                (not prefix_perform and not self.suspension_prefix_expression(value)) or used.contains(statement.value) or
                self.global_slots.get(qualified(self.scope, statement.value)) is not None or
                self.signatures.get(qualified(self.scope, statement.value)) is not None):
                return Err(unsupported(statement))
            used.add(statement.value)
            if value.kind in ['BooleanLiteral', 'IntegerLiteral']:
                constants.set(statement.value, value)
            if prefix.len() < outer_prefix_count:
                outer_bindings += 1
            prefix_performs := prefix_performs or prefix_perform
            prefix.append(statement)
            saved.append(statement)
            frame_kinds.append(stored)
        let request = request_node
        if request is not Node or prefix.len() < outer_prefix_count:
            return Err(unsupported(clause))
        let remainder = self.suspension_remainder(wrapped, statements, prefix.len(), replacement=resumed_call)
        if self.effect_key(request.children.get(request.children.len() - 1)) != operation_key:
            return Err(unsupported(clause))
        let operation = try self.effect_operation(reference)
        let source = self.kinds.get(key(subject.kind, subject.token, subject.value))
        if source is Annotation and source.reference_module != '' and source.reference_module != self.scope:
            return Err(unsupported(clause))

        if prefix_performs:
            for index in 0..(request.children.len() - 1):
                if not self.suspension_input_call(request.children.get(index)):
                    return Err(unsupported(request))
        let suspension = EffectSuspension(computation, operation, request, cleanup, prefix, saved, outer_bindings,
                                          remainder, frame_kinds, forwarding, prefix_performs=prefix_performs)
        let count_requests = self.count_effect_requests(commands, operation_key)
        if (prefix_operations.len() == node.children.len() - 2 and wrapped is None and forwarding is None and prefix.len() == 0 and
            not instance and (self.wrap_suspended_match_arms(suspension, node, clause, operation_key) or
            node.children.len() == 2 and self.wrap_suspended_choices(suspension, node, clause, operation_key))):
            count_requests := 1
        if count_requests != 1:
            if wrapped is Node:
                suspension.remainder := self.suspension_remainder(None, statements, prefix.len(), replacement=resumed_call)
            let gated = suspension.remainder.len() > 0 and (suspension.remainder.get(0).kind == 'MatchStatement' or
                        self.materialized_guard(suspension.remainder.get(0)))
            if (count_requests == 0 or forwarding is EffectForward or optional_call and not gated or
                wrapped is None and prefix_operations.len() != node.children.len() - 2 or
                not self.plan_binding_stages(suspension, operation_key, count_requests, used, direct=prefix_operations)):
                return Err(unsupported(clause))
            if wrapped is Node:
                suspension.remainder := self.suspension_remainder(wrapped, suspension.remainder, 0)
        return self.emit_checked_suspension(node, clause, kind, suspension, fallback_slot, optional_call, condition)

    fn emit_suspension(self, node: Node, clause: Node, kind: string, suspension: EffectSuspension,
                          fallback_slot: int64 = -1, optional_call: bool = false,
                          provider: Option[ScalarFunction] = None, condition: Option[Node] = None) -> Result[Operand, CodegenError]:
        let operation = suspension.operation
        if operation.return_type != 'none' and not self.suspension_type(operation.return_type):
            return Err(unsupported(clause))
        for parameter in operation.parameter_types:
            if parameter != 'none' and not self.suspension_type(parameter):
                return Err(unsupported(clause))
        let subject = node.children.get(0)
        let id = self.next_label()
        let signature = encoding.hex(encoding.utf8(`{self.scope}:{subject.value}:{kind}:{','.join(self.substitutions.values())}`))
        let label = `.sigil.effect.split.{signature}.{node.token.line}.{node.token.column}.{id}`
        let outer = self.effect_handlers
        let previous_signal = self.effect_signal
        if previous_signal == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let aborted = `effect_split_abort{id}`
        let done = `effect_split_done{id}`
        let identity = self.entry_slot('i8')
        let ty = self.layouts.payload_type(kind)
        let result_slot = self.entry_slot(ty)
        let exit = EffectExit { key: identity, label: aborted, scope_start: self.managed_slots.len(),
                               try_depth: self.try_frames.len(), loop_depth: self.loops.len(),
                               task_scope_depth: self.task_scopes.len() }
        self.effect_exits.append(exit)
        for index in 1..node.children.len():
            let other = node.children.get(index)
            if other is not clause and not self.stage_dispatches(suspension, other):
                self.effect_handlers := try self.install_effect_handler(other, kind, outer, identity, result_slot)

        let start = self.managed_slots.len()
        let frame = 'null'
        let shape = self.effect_argument_type(operation)
        let arguments = self.suspended_payload(operation, shape)
        let accumulator = suspension.accumulator
        if subject.kind in ['PerformExpression', 'StringTemplate']:
            try self.save_operation_arguments(suspension.request, operation, shape, arguments)
            if suspension.live_captures.len() > 0:
                frame := try self.clause_environment(clause, outer, suspension.live_captures)
        else if accumulator is RecursiveAccumulator:
            frame := try self.capture_recursive_accumulator(subject, operation, shape, arguments, accumulator)
        else if suspension.capture_tail_call:
            try self.capture_tail_perform(label, subject, suspension.closure, operation, suspension.request, arguments)
        else:
            frame := try self.suspension_frame(suspension, subject)
            try self.operation_payload(label, frame, suspension, shape, arguments, provider=provider)
            self.keep_suspension_prefix(frame, suspension)
            if suspension.prefix_performs:
                try self.check_effect_abort()
        let original_used = self.entry_slot('i1')
        self.lines.append(`    store i1 false, ptr {original_used}`)
        let resumption = EffectResumption { callback: `@{label}.resumption`, argument: operation.return_type,
            returned: kind, handlers: self.effect_handlers, signal: self.effect_signal, original_used: original_used, frame: frame }
        let discard = `@{label}.discard`
        let staged = suspension.stages.len() != 0
        if staged and suspension.stages.get(0).statement.kind in ['FeedbackStage', 'GuardFeedback']:
            resumption := try self.emit_feedback_stage(label, resumption, discard, suspension, clause)
        else if staged and suspension.stages.get(0).statement.kind == 'BindingStage':
            try self.emit_binding_stages(label, resumption, discard, suspension, provider)
        else if staged:
            try self.emit_append_suspensions(label, resumption, discard, suspension)
        else:
            try self.emit_suspended_effect(resumption, discard, suspension, provider=provider)
        let environment = staged ? (try self.clause_environment(clause, outer, suspension.stage_captures)) : ''
        let selected = fallback_slot < 0 ? '' : self.entry_slot(ty)
        if fallback_slot >= 0:
            self.emit_option_guard(suspension, fallback_slot, resumption, selected, id, optional_call,
                                   condition=condition, environment=environment)
        let result = try self.dispatch_split_clause(label, clause, resumption, outer, suspension, arguments, environment)
        self.emit_split_discard(id, original_used, discard, frame)
        let returned = result.value
        if fallback_slot >= 0:
            self.lines.append(`    store {ty} {returned}, ptr {selected}`)
            self.lines.append(`    br label %effect_coalesced{id}`)
            self.lines.append(`effect_coalesced{id}:`)
            returned := self.output(`load {ty}, ptr {selected}`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.lines.append(`    store {ty} {returned}, ptr {result_slot}`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{aborted}:`)
        self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let _ = self.effect_exits.pop()
        self.effect_signal := previous_signal
        self.effect_handlers := outer
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {result_slot}`), owned: self.needs_storage(kind) })

    fn suspension_forwarding(self, routine: Signature) -> Option[EffectForward]:
        let last = routine.body.get(routine.body.len() - 1)
        if last.kind != 'ReturnStatement' or last.children.len() != 1:
            return None
        let value = last.children.get(0)
        if routine.body.len() == 2 and self.suspension_input_call(value):
            let dropped = routine.body.get(0)
            if dropped.kind == 'VariableDeclaration' and dropped.value == '_' and dropped.children.len() == 1:
                let call = dropped.children.get(0)
                let kind = self.node_kind(call)
                if call.kind == 'CallExpression' and kind != 'none' and self.suspension_routine(call, kind) is Signature:
                    let forward = EffectForward(routine, call, last, [])
                    forward.discarded_result := kind
                    return forward
        let first = value
        loop first.kind in ['BinaryExpression', 'Parenthesized'] and first.children.len() != 0:
            first := first.children.get(0)
        if first.kind != 'CallExpression' or self.suspension_routine(first, routine.return_type) is None:
            return None
        let prefix: list[Node] = []
        for index in 0..(routine.body.len() - 1):
            let statement = routine.body.get(index)
            if statement.kind != 'CallExpression' or statement.value != 'print' or not self.suspension_input_call(statement):
                return None
            prefix.append(statement)
        return EffectForward(routine, first, last, prefix)

    fn suspension_offset(self, suspension: EffectSuspension) -> int64:
        let forwarding = suspension.forwarding
        return forwarding is EffectForward ? forwarding.routine.parameters.len() : 0

    fn suspension_frame(self, suspension: EffectSuspension, subject: Node) -> Result[string, CodegenError]:
        let forwarding = suspension.forwarding
        let signature = forwarding is EffectForward ? forwarding.routine : suspension.computation
        let frame_type = self.effect_storage_type(suspension.frame_kinds)
        let frame = self.entry_slot(frame_type)
        if suspension.prefix_performs or suspension.stages.len() > 0:
            # A prefix can abort and later stages have not yet filled their slots.
            self.lines.append(`    store {frame_type} zeroinitializer, ptr {frame}`)
        if subject.kind == 'EffectBranch':
            try self.save_match_inputs(signature, frame, frame_type)
            return Ok(frame)
        if signature.name == '@new':
            try self.save_constructor_frame(subject, signature.parameter_types.get(0), frame, frame_type)
            return Ok(frame)
        if subject.kind == 'ClassMemberAccess':
            try self.save_method_frame(subject, frame, frame_type, signature.parameter_types.get(0))
            return Ok(frame)
        let closure = suspension.closure
        if closure is StorageSlot:
            try self.save_lambda_frame(subject, closure, frame, signature, frame_type)
            return Ok(frame)
        if subject.kind == 'CallExpression' and subject.value != signature.name:
            try self.check_decorated_suspension(subject, signature)
        let label = symbol(signature.module_name, signature.name)
        let arguments = try self.call_arguments(subject, signature, signature.module_name, label)
        for index in 0..arguments.len():
            self.save_suspension_value(frame, frame_type, index, arguments.get(index))
        if self.has_precondition(signature):
            self.mark_contract_call(subject)
        return Ok(frame)

    fn save_lambda_frame(self, subject: Node, closure: StorageSlot, frame: string, signature: Signature,
                         frame_type: string) -> Result[None, CodegenError]:
        let saved_closure = self.hold_argument(self.load_slot(closure, closure.kind))
        let arity = subject.children.len()
        for index in 0..arity:
            let node = subject.children.get(index)
            let kind = signature.parameter_types.get(index)
            let value = self.hold_argument(try self.convert(try self.expression(node), kind, node))
            self.save_suspension_value(frame, frame_type, index, value)
        if arity < signature.parameter_types.len():
            let environment = self.output(`extractvalue {CALLABLE_VALUE} {saved_closure.value}, 1`)
            let captures: list[string] = []
            for index in arity..signature.parameter_types.len():
                captures.append(signature.parameter_types.get(index))
            let shape = self.effect_storage_type(captures)
            for index in 0..captures.len():
                let kind = captures.get(index)
                let address = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 {index}`)
                let value = self.output(`load {self.layouts.payload_type(kind)}, ptr {address}`)
                self.save_suspension_value(frame, frame_type, arity + index, Operand { kind: kind, value: value })
        return Ok(None)

    fn operation_payload(self, label: string, frame: string, suspension: EffectSuspension,
                         shape: string, payload: string, provider: Option[ScalarFunction] = None) -> Result[None, CodegenError]:
        let operation = suspension.operation
        if operation.parameter_types.len() == 0 and suspension.prefix.len() == 0 and suspension.bindings.len() == 0 and suspension.forwarding is None:
            return Ok(None)
        let emitter = self.suspension_emitter(provider)
        emitter.returns := 'none'
        let members = sum_parts(suspension.computation.return_type)
        emitter.effect_catch_kind := members.len() == 2 ? members.get(1) : ''
        let prefix_performs = suspension.prefix_performs
        if prefix_performs:
            emitter.effect_handlers := '%handlers'
            emitter.effect_signal := '%signal'
            emitter.effect_returns := true
        let frame_shape = self.effect_storage_type(suspension.frame_kinds)
        let forwarding = suspension.forwarding
        let offset = self.suspension_offset(suspension)
        if forwarding is EffectForward:
            emitter.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, forwarding.routine.parameters)
            if try emitter.block(forwarding.prefix, scoped=false):
                return Err(unsupported(forwarding.returned))
            let leaf = suspension.computation
            let callee = symbol(leaf.module_name, leaf.name)
            let supplied = try emitter.call_arguments(forwarding.invocation, leaf, leaf.module_name, callee)
            for index in 0..supplied.len():
                let value = supplied.get(index)
                let held = Operand { ...value, value: emitter.retain(value) }
                emitter.save_suspension_value('%frame', frame_shape, offset + index, held)
            emitter.values := {}
        emitter.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, suspension.computation.parameters, offset=offset)
        if emitter.has_precondition(suspension.computation):
            emitter.contract_caller := emitter.take_contract_caller()
        if try emitter.block(suspension.prefix, scoped=false):
            return Err(unsupported(suspension.request))
        let prefix_start = offset + suspension.computation.parameters.len()
        for index in 0..suspension.bindings.len():
            let declaration = suspension.bindings.get(index)
            if declaration.kind == 'SuspensionInput':
                let expected = suspension.frame_kinds.get(prefix_start + index)
                try emitter.capture_suspension_input(declaration, expected, frame_shape, prefix_start + index)
                continue
            let slot = emitter.values.get(declaration.value)
            if slot is not StorageSlot:
                return Err(unsupported(declaration))
            let ty = self.layouts.payload_type(slot.kind)
            let value = Operand { kind: slot.kind, value: emitter.output(`load {ty}, ptr {slot.address}`) }
            let held = Operand { ...value, value: emitter.retain(value) }
            emitter.save_suspension_value('%frame', frame_shape, prefix_start + index, held)
        try emitter.save_operation_arguments(suspension.request, operation, shape, '%arguments')
        try emitter.emit_return_value(Operand { kind: 'none', value: '0' })
        let callback = `@{label}.arguments`
        let context = prefix_performs ? ', ptr %handlers, ptr %signal' : ''
        let header = `internal void {callback}(ptr %frame, ptr %arguments{context})`
        self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        let arguments = prefix_performs ? `, ptr {self.effect_handlers}, ptr {self.effect_signal}` : ''
        self.lines.append(`    call void {callback}(ptr {frame}, ptr {payload}{arguments})`)
        return Ok(None)

    fn first_effect_suspension(self, node: Node, saved: set[string]) -> Option[Node]:
        let spread = self.spread_request(node, saved)
        if spread is Node:
            return spread
        if node.kind == 'ClassMemberAccess' and saved.contains(node.value) and node.children.len() == 1:
            let member = node.children.get(0)
            if member.kind == 'CallExpression' and member.children.len() != 0:
                return self.first_effect_suspension(member.children.get(0), saved)
        if node.kind == 'PerformExpression':
            return node
        if node.kind in ['CallExpression', 'NamedArgument', 'TupleLiteral', 'ListLiteral', 'ArrayLiteral', 'CastExpression', 'CoalesceExpression', 'TryExpression'] and node.children.len() != 0:
            # Only descend into the first argument. Later arguments may
            # depend on side effects which must happen before suspension.
            return self.first_effect_suspension(node.children.get(0), saved)
        if node.kind == 'MapLiteral' and node.children.len() != 0:
            let entry = node.children.get(0)
            if entry.kind == 'MapEntry' and self.stage_literal(entry.children.get(0), saved):
                return self.first_effect_suspension(entry.children.get(1), saved)
        if node.kind == 'StringTemplate':
            for part in node.children:
                if part.kind != 'TemplateText':
                    return self.first_effect_suspension(part, saved)
            return None
        if node.kind == 'TernaryExpression':
            let condition = node.children.get(0)
            if condition.kind == 'LogicalExpression':
                return self.first_effect_suspension(condition.children.get(0), saved)
            return self.first_effect_suspension(condition, saved)
        if node.kind in ['BinaryExpression', 'Parenthesized'] and node.children.len() != 0:
            let left = node.children.get(0)
            let first = self.first_effect_suspension(left, saved)
            if first is Node:
                return first
            # A primitive value already saved in the frame can be loaded
            # again by each continuation without replaying computation.
            if (node.kind == 'BinaryExpression' and node.children.len() == 2 and
                node.token.value in ['+', '-', '*', '//', '%', '==', '!=', '<', '<=', '>', '>='] and
                self.suspension_value(self.node_kind(left)) and
                ((left.kind == 'Identifier' and saved.contains(left.value)) or
                 left.kind in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'CharLiteral', 'ByteLiteral'])):
                return self.first_effect_suspension(node.children.get(1), saved)
        return None

    fn emit_suspended_effect(self, resumption: EffectResumption, discard: string, suspension: EffectSuspension,
                              provider: Option[ScalarFunction] = None, staged: bool = false) -> Result[None, CodegenError]:
        let accumulator = suspension.accumulator
        if accumulator is RecursiveAccumulator:
            return self.emit_recursive_accumulator(resumption, discard, accumulator)
        let routine = suspension.computation
        let request = suspension.request
        let discarded = self.suspension_emitter(provider)
        discarded.returns := 'none'
        # The discard callback returns void but catches inside its finally
        # still bind the enclosing computation's error type.
        let result_parts = sum_parts(routine.return_type)
        if result_parts.len() == 2:
            discarded.effect_catch_kind := result_parts.get(1)
        let frame_shape = self.effect_storage_type(suspension.frame_kinds)
        let offset = self.suspension_offset(suspension)
        discarded.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, routine.parameters, offset=offset)
        let outside: list[Node] = []
        for index in 0..suspension.outer_prefix_count:
            outside.append(suspension.bindings.get(index))
        discarded.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, outside, offset=offset + routine.parameters.len())
        if suspension.cleanup.len() > 0 and suspension.live_captures.len() > 0:
            try self.bind_operand_environment(discarded, suspension.live_captures, request)
        if try discarded.block(suspension.cleanup, scoped=false):
            return Err(unsupported(request))
        try discarded.emit_return_value(Operand { kind: 'none', value: '0' })
        self.native_declarations.set(discard, '\n'.join(discarded.defined_function(`internal void {discard}(ptr %frame)`, discarded.lines)))

        let continuation = self.suspension_emitter(provider)
        let forwarding = suspension.forwarding
        continuation.returns := resumption.returned
        continuation.split_remainder := true
        if forwarding is EffectForward and forwarding.discarded_result != '':
            continuation.returns := forwarding.discarded_result
        continuation.effect_returns := true
        continuation.effect_handlers := '%handlers'
        continuation.effect_signal := '%signal'
        continuation.replaced_perform := request.token
        continuation.performed_value := resumption.argument
        continuation.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, routine.parameters, offset=offset)
        if suspension.live_captures.len() > 0:
            try self.bind_operand_environment(continuation, suspension.live_captures, request)
        continuation.prepare_postconditions(routine)
        continuation.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, suspension.bindings, offset=offset + routine.parameters.len())
        let emitted = continuation.block_with_frame_inputs(suspension.remainder, suspension.bindings, suspension.frame_kinds,
                                                           offset + routine.parameters.len())
        if not (try emitted):
            if continuation.returns != 'none':
                return Err(unsupported(request))
            try continuation.emit_return_value(Operand { kind: 'none', value: '0' })
        let callback = forwarding is EffectForward ? `{resumption.callback}.leaf` : resumption.callback
        let argument = self.layouts.payload_type(resumption.argument)
        let context = staged ? ', ptr %environment' : ''
        let header = `internal {self.layouts.llvm_type(continuation.returns)} {callback}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame{context})`
        self.native_declarations.set(callback, '\n'.join(continuation.defined_function(header, continuation.lines)))
        if forwarding is EffectForward:
            try self.emit_forwarded_resume(forwarding, suspension.frame_kinds, resumption, callback)
        return Ok(None)

    fn emit_forwarded_resume(self, forward: EffectForward, kinds: list[string], resumption: EffectResumption,
                             leaf: string) -> Result[None, CodegenError]:
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.returns := resumption.returned
        emitter.effect_returns := true
        emitter.effect_handlers := '%handlers'
        emitter.effect_signal := '%signal'
        emitter.bind_suspension_values('%frame', self.effect_storage_type(kinds), kinds, forward.routine.parameters)
        let returned = self.layouts.llvm_type(resumption.returned)
        let argument = self.layouts.payload_type(resumption.argument)
        let kind = forward.discarded_result == '' ? resumption.returned : forward.discarded_result
        let value = emitter.output(`call {self.layouts.llvm_type(kind)} {leaf}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame)`)
        try emitter.check_effect_abort()
        let answer = Operand { kind: kind, value: value, owned: self.needs_storage(kind) }
        if forward.discarded_result != '':
            # A discarded result still owns its managed payload on each
            # completed leaf, even if the wrapper returns a scalar.
            emitter.release(answer)
        else:
            emitter.replaced_call := forward.invocation.token
            emitter.forwarded_value := answer
        try emitter.statement(forward.returned)
        let header = `internal {returned} {resumption.callback}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        self.native_declarations.set(resumption.callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(None)

    fn emit_split_discard(self, id: string, original_used: string, discard: string, frame: string) -> None:
        let consumed = self.output(`load i1, ptr {original_used}`)
        self.lines.append(`    br i1 {consumed}, label %effect_split_join{id}, label %effect_split_discard{id}`)
        self.lines.append(`effect_split_discard{id}:`)
        self.lines.append(`    call void {discard}(ptr {frame})`)
        self.lines.append(`    br label %effect_split_join{id}`)
        self.lines.append(`effect_split_join{id}:`)
