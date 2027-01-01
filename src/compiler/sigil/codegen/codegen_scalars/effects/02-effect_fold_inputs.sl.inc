    # A local counter that is initialized to zero, tested once per iteration
    # and incremented exactly once can use the range fold's cursor. Neither
    # the suspended expression nor the accumulator may inspect the counter.
    fn counted_effect_fold(self, statements: list[Node]) -> list[Node]:
        if statements.len() != 4 or statements.get(2).kind != 'LoopStatement':
            return statements
        let counter = statements.get(0)
        let initial = statements.get(1)
        let iteration = statements.get(2)
        let returned = statements.get(3)
        if (counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or self.node_kind(counter) != 'int32' or
            initial.kind != 'VariableDeclaration' or initial.value == counter.value or
            self.references_loop_index([initial, returned], counter.value) or iteration.children.len() != 2):
            return statements
        let expanded = self.counter_range(counter, iteration)
        if expanded is not Node or self.references_loop_index(expanded.children.get(2).children, counter.value):
            return statements
        return [initial, expanded, returned]

    # The cursor is private to the caller. Check that the original step and
    # the half-open range enumerate the same values without integer overflow.
    fn counter_range(self, counter: Node, iteration: Node, only_step: bool = false) -> Option[Node]:
        let zero = counter.children.get(counter.children.len() - 1)
        let condition = iteration.children.get(0)
        let block = iteration.children.get(1)
        if (zero.kind != 'IntegerLiteral' or zero.value != '0' or condition.kind != 'Condition' or
            condition.children.len() > 1 or block.kind != 'Block' or block.children.len() < (only_step ? 1 : 2)):
            return None
        let body: list[Node] = [...block.children]
        let comparison = '<'
        let test = condition
        if condition.children.len() == 1:
            test := condition.children.get(0)
        else:
            let last = body.get(body.len() - 1)
            if last.kind != 'ConditionalStatement' or last.children.len() != 2:
                return None
            let positive = last.children.get(0)
            let negative = last.children.get(1)
            if (positive.kind != 'IfStatement' or positive.children.len() != 2 or positive.children.get(1).children.len() != 1 or
                positive.children.get(1).children.get(0).kind != 'BreakStatement' or negative.kind != 'ElseStatement' or
                negative.children.len() != 1 or negative.children.get(0).kind != 'ContinueStatement'):
                return None
            comparison := '>='
            test := positive.children.get(0)
            let _ = body.pop()
        if (test.kind != 'LogicalExpression' or test.token.value != comparison or test.children.len() != 2 or
            test.children.get(0).kind != 'Identifier' or test.children.get(0).value != counter.value):
            return None
        let limit = test.children.get(1)
        if (limit.kind != 'IntegerLiteral' or not self.positive_loop_count(limit.value) or int64(limit.value) > 2147483647):
            return None
        let increment = body.get(body.len() - 1)
        if (increment.kind != 'AssignmentExpression' or increment.token.value != ':=' or
            increment.children.get(0).kind != 'Identifier' or increment.children.get(0).value != counter.value):
            return None
        let value = increment.children.get(1)
        if (value.kind != 'BinaryExpression' or value.token.value != '+' or value.children.get(0).kind != 'Identifier' or
            value.children.get(0).value != counter.value or value.children.get(1).kind != 'IntegerLiteral' or
            value.children.get(1).value != '1'):
            return None
        let _ = body.pop()
        let domain = Node('RangeExpression', '..', iteration.token, [zero, limit])
        let index = Node('IdentifierPattern', counter.value, counter.token, [])
        let bindings = Node('ForBindings', '', iteration.token, [index])
        let steps = Node(block.kind, block.value, block.token, body)
        return Node('ForStatement', '', iteration.token, [bindings, domain, steps])

    # Immutable strings need no frame slot. Substitute only reads in the
    # accumulator update, and only when the operation and loop header never
    # mention the binding. Leave general managed temporaries in their scope.
    fn fold_string_input(self, statements: list[Node]) -> list[Node]:
        if statements.len() not in [3, 4]:
            return statements
        let offset = statements.len() - 3
        let initial = statements.get(offset)
        let iteration = statements.get(offset + 1)
        let returned = statements.get(offset + 2)
        if iteration.kind != 'ForStatement' or iteration.children.get(1).kind != 'RangeExpression':
            return statements
        let block = iteration.children.get(2)
        if block.children.len() + offset != 3:
            return statements
        let binding = offset == 1 ? statements.get(0) : block.children.get(0)
        let item = block.children.get(1 - offset)
        let update = block.children.get(2 - offset)
        if (binding.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or binding.children.len() == 0 or
            self.node_kind(binding) != 'string' or item.kind != 'VariableDeclaration' or
            update.kind != 'AssignmentExpression' or update.token.value != ':=' or
            self.references_loop_index([initial, iteration.children.get(0), iteration.children.get(1), item, returned,
                                        update.children.get(0)], binding.value)):
            return statements
        let string_value = binding.children.get(binding.children.len() - 1)
        if string_value.kind != 'StringLiteral' or not self.suspension_input_call(update.children.get(1)):
            return statements
        let expression = self.fold_string_reads(update.children.get(1), binding.value, string_value)
        if expression is not Node:
            return statements
        let replaced = Node(update.kind, update.value, update.token, [update.children.get(0), expression])
        let steps = Node(block.kind, block.value, block.token, [item, replaced])
        let inputs = [iteration.children.get(0), iteration.children.get(1), steps]
        return [initial, Node(iteration.kind, iteration.value, iteration.token, inputs), returned]

    fn fold_string_reads(self, node: Node, name: string, string_value: Node) -> Option[Node]:
        if node.kind == 'Identifier':
            return node.value == name ? string_value : node
        if node.kind not in ['CallExpression', 'BinaryExpression', 'CastExpression', 'IntegerLiteral', 'Parenthesized'] or node.value == name:
            return None
        let parts: list[Node] = []
        for part in node.children:
            let substituted = self.fold_string_reads(part, name, string_value)
            if substituted is not Node:
                return None
            parts.append(substituted)
        return Node(node.kind, node.value, node.token, parts)

    # Adjacent literal ranges with no intervening work share one cursor
    # when both indices are unobservable. Restrict the product to int32 so
    # checked arithmetic in the compiler never overflows.
    fn flatten_range_folds(self, statements: list[Node]) -> list[Node]:
        if statements.len() != 3 or statements.get(1).kind != 'ForStatement':
            return statements
        let iteration = statements.get(1)
        let domain = iteration.children.get(1)
        let total: int64 = 1
        let depth: int64 = 0
        loop:
            let range_input = iteration.children.get(1)
            let bindings = iteration.children.get(0).children
            let body = iteration.children.get(2)
            if (bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern' or
                range_input.kind != 'RangeExpression' or range_input.value != '..' or range_input.children.len() != 2 or
                self.references_loop_index(body.children, bindings.get(0).value)):
                return statements
            let first = range_input.children.get(0)
            let last = range_input.children.get(1)
            if (first.kind != 'IntegerLiteral' or first.value != '0' or last.kind != 'IntegerLiteral' or
                not self.positive_loop_count(last.value) or int64(last.value) > 2147483647):
                return statements
            total *= int64(last.value)
            if total > 2147483647:
                return statements
            depth += 1
            if body.children.len() != 1 or body.children.get(0).kind != 'ForStatement':
                if depth == 1:
                    return statements
                let limit = Node('IntegerLiteral', `{total}`, last.token, [])
                let range_node = Node(domain.kind, domain.value, domain.token, [first, limit])
                let loop_node = Node(iteration.kind, iteration.value, iteration.token, [iteration.children.get(0), range_node, body])
                return [statements.get(0), loop_node, statements.get(2)]
            iteration := body.children.get(0)

    # A finite range may leave one pending handler suffix per iteration.
    # When every answer is the same literal and the deferred work is
    # independent of the loop variable, the range represents that stack.
    # A copied continuation reruns the suffix; a discard only unwinds it.
    fn delegated_range(self, statements: list[Node], routine: Signature) -> list[Node]:
        if statements.len() not in [2, 4] or routine.asynchronous or routine.measure_group != '':
            return statements
        let index: int64 = statements.len() == 2 ? 0 : 1
        let output = statements.get(index)
        if output.kind != 'VariableDeclaration' or output.children.len() == 0:
            return statements
        let nested = output.children.get(output.children.len() - 1)
        if nested.kind != 'HandleExpression' or nested.children.len() != 2:
            return statements
        let call = nested.children.get(0)
        let clause = nested.children.get(1)
        let size = clause.children.len() - 2
        if (call.kind != 'CallExpression' or call.children.len() != 0 or size not in [2, 3, 4] or
            clause.children.get(size + 1).children.len() != 0 or routine.parameter_index(call.value) >= 0):
            return statements
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        let source = self.signatures.get(qualified(self.scope, call.value))
        if (source is not Signature or source.body.len() != 1 or source.asynchronous or source.generics.names.len() != 0 or
            source.measure_group != '' or source.parameters.len() != 0 or source.return_type != self.node_kind(output) or
            info is not Annotation or info.reference_module != self.scope or info.reference_name != call.value):
            return statements
        let protected = source.body.get(0)
        if protected.kind != 'TryStatement' or protected.children.len() != 2:
            return statements
        let cleanup = protected.children.get(1)
        let body = protected.children.get(0).children
        if (cleanup.kind != 'FinallyClause' or not self.effect_append_cleanup(cleanup.children, {}) or
            body.len() not in [3, 4] or body.get(0).kind != 'VariableDeclaration' or body.get(0).children.len() == 0):
            return statements
        let initial = body.get(0)
        let iteration = body.get(1)
        let last = body.get(body.len() - 1)
        if (iteration.kind != 'ForStatement' or iteration.children.len() != 3 or
            last.kind != 'ReturnStatement' or last.children.len() != 1 or
            initial.children.get(initial.children.len() - 1).kind != 'IntegerLiteral' or
            initial.value == output.value or routine.parameter_index(initial.value) >= 0):
            return statements
        let bounds = iteration.children.get(1)
        let items = iteration.children.get(2).children
        if (bounds.kind != 'RangeExpression' or bounds.value != '..' or bounds.children.len() != 2 or
            bounds.children.get(0).kind != 'IntegerLiteral' or bounds.children.get(1).kind != 'IntegerLiteral' or
            items.len() not in [1, 2] or iteration.children.get(0).children.len() != 1):
            return statements
        let variable = iteration.children.get(0).children.get(0)
        if (variable.kind != 'IdentifierPattern' or self.references_loop_index(clause.children, variable.value) or
            self.references_loop_index(clause.children, initial.value)):
            return statements
        let update = items.get(items.len() - 1)
        if (update.kind != 'AssignmentExpression' or update.children.len() != 2 or update.token.value != ':=' or
            update.children.get(0).kind != 'Identifier' or update.children.get(0).value != initial.value):
            return statements
        let sum = update.children.get(1)
        if (sum.kind != 'BinaryExpression' or sum.children.get(0).kind != 'Identifier' or sum.children.get(0).value != initial.value):
            return statements
        let request = sum.children.get(1)
        if items.len() == 2:
            let picked = items.get(0)
            if (picked.kind != 'VariableDeclaration' or picked.children.len() == 0 or request.kind != 'Identifier' or
                request.value != picked.value or self.node_kind(picked) != self.node_kind(picked.children.get(picked.children.len() - 1))):
                return statements
            request := picked.children.get(picked.children.len() - 1)
        let operation = self.effect_key(clause.children.get(size))
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != operation or self.count_effect_requests(body, operation) != 1):
            return statements
        let answer = self.range_clause_answer(statements, clause, routine)
        if answer is not Node or self.node_kind(answer) != self.node_kind(request):
            return statements
        let prefix: list[Node] = []
        let tail: list[Node] = []
        if index == 1:
            let counter = statements.get(0)
            if counter.value == initial.value or counter.value == variable.value:
                return statements
            prefix.append(counter)
        prefix.append(initial)
        let step = Node(sum.kind, sum.value, sum.token, [sum.children.get(0), answer])
        let command = Node(update.kind, update.value, update.token, [update.children.get(0), step])
        let actions = [command]
        let discarded = cleanup.children
        let completed = cleanup.children
        if size == 3:
            # A tail resume consumes the active copy immediately. Its
            # discarded predecessor closes before the next iteration.
            actions := [clause.children.get(1), command, ...cleanup.children]
        else:
            let unwind = self.repeat_clause(iteration, cleanup.children)
            discarded := [...cleanup.children, unwind]
            completed := discarded
            if size == 4:
                let final_value = statements.get(3).children.get(0)
                let suffix = clause.children.get(3).children.get(0)
                let captured = clause.children.get(1)
                let fields: list[Node] = [...captured.children]
                fields.set(fields.len() - 1, final_value)
                let held = Node(captured.kind, captured.value, captured.token, fields)
                let assign = Node(update.kind, update.value, update.token, [final_value, suffix])
                let entries = [clause.children.get(0), held, clause.children.get(2), assign, ...cleanup.children]
                completed := [...cleanup.children, self.repeat_clause(iteration, entries)]
        prefix.append(self.repeat_clause(iteration, actions))
        let pending: list[Node] = []
        if body.len() == 4:
            let next = body.get(2)
            if next.kind != 'VariableDeclaration' or next.children.len() == 0 or routine.parameter_index(next.value) >= 0:
                return statements
            pending.append(next)
        let values: list[Node] = [...output.children]
        values.set(values.len() - 1, last.children.get(0))
        pending.append(Node(output.kind, output.value, output.token, values))
        for i in (index + 1)..statements.len():
            tail.append(statements.get(i))
        let clauses = [Node('Block', '', call.token, pending), Node('FinallyClause', '', cleanup.token, discarded),
                       Node('Block', '', call.token, tail), Node('FinallyClause', '', cleanup.token, completed)]
        prefix.append(Node('EffectBoundTry', '', protected.token, clauses))
        return prefix

    fn repeat_clause(self, iteration: Node, commands: list[Node]) -> Node:
        let block = Node('Block', '', iteration.token, commands)
        return Node('ForStatement', '@repeat.clause', iteration.token, [iteration.children.get(0), iteration.children.get(1), block])

    fn range_clause_answer(self, statements: list[Node], clause: Node, routine: Signature) -> Option[Node]:
        let size = clause.children.len() - 2
        let last = clause.children.get(size - 1)
        if last.kind != 'ReturnStatement' or last.children.len() != 1:
            return None
        let value = last.children.get(0)
        let action = value
        if size != 2:
            if statements.len() != 4 or statements.get(3).kind != 'ReturnStatement' or statements.get(3).children.len() != 1:
                return None
            let slot = statements.get(3).children.get(0)
            let counter = statements.get(0)
            if (slot.kind != 'Identifier' or slot.value != statements.get(1).value or
                counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or
                counter.children.get(counter.children.len() - 1).kind != 'IntegerLiteral' or
                self.node_kind(counter) != 'int32'):
                return None
            let update = clause.children.get(size - 2)
            if (update.kind != 'AssignmentExpression' or update.token.value != ':=' or update.children.len() != 2 or
                update.children.get(0).value != counter.value or update.children.get(0).kind != 'Identifier'):
                return None
            let increment = update.children.get(1)
            if (increment.kind != 'BinaryExpression' or increment.token.value != '+' or
                increment.children.get(0).kind != 'Identifier' or increment.children.get(0).value != counter.value):
                return None
            if size == 3:
                # The scalar starts nonnegative and only increases. Signed
                # overflow traps, hence the negative arm cannot be entered.
                let check = clause.children.get(0)
                if check.kind != 'ConditionalStatement' or check.children.len() != 1:
                    return None
                let guard = check.children.get(0).children.get(0)
                if (guard.kind != 'LogicalExpression' or guard.token.value != '<' or guard.children.get(0).kind != 'Identifier' or
                    guard.children.get(0).value != counter.value or guard.children.get(1).kind != 'IntegerLiteral' or
                    guard.children.get(1).value != '0' or increment.children.get(1).kind != 'IntegerLiteral'):
                    return None
            else:
                # Reconstruct a deferred template only from immutable
                # inputs. Never replay a read, a call or a mutable capture.
                let parameters: set[string] = {}
                for parameter in routine.parameters:
                    if parameter.value != counter.value and parameter.value != slot.value:
                        parameters.add(parameter.value)
                let text = clause.children.get(0)
                if (text.kind != 'VariableDeclaration' or text.children.len() == 0 or
                    text.children.get(text.children.len() - 1).kind != 'StringTemplate' or
                    not self.stage_literal(text.children.get(text.children.len() - 1), parameters) or
                    value.kind != 'BinaryExpression' or value.children.get(1).kind != 'IntegerLiteral'):
                    return None
                let delta = increment.children.get(1)
                if delta.kind == 'CastExpression' and delta.token.value in ['int32', 'int64'] and delta.children.len() == 1:
                    delta := delta.children.get(0)
                if (delta.kind != 'CallExpression' or delta.value != 'len' or delta.children.len() != 1 or
                    self.signatures.get(qualified(self.scope, 'len')) is Signature or
                    delta.children.get(0).kind != 'Identifier' or delta.children.get(0).value != text.value):
                    return None
                value := value.children.get(0)
        if size != 3:
            let held_value = clause.children.get(size == 2 ? 0 : 1)
            if (held_value.kind != 'VariableDeclaration' or held_value.children.len() == 0 or
                value.kind != 'Identifier' or value.value != held_value.value):
                return None
            action := held_value.children.get(held_value.children.len() - 1)
        if action.kind != 'ResumeExpression' or action.children.len() != 1 or action.children.get(0).kind != 'IntegerLiteral':
            return None
        return action.children.get(0)

    # A runtime bound determines the initial countdown, including descending
    # ranges. An empty range bypasses the handler altogether, so the original
    # call still evaluates its entry contract, initial value and cleanup.
    fn runtime_fold_limit(self, node: Node, clause: Node, kind: string, routine: Signature, operation: Signature,
                          operation_key: string, statements: list[Node], cleanup: list[Node], bounds: Node) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let bound = bounds.children.get(1)
        if (bounds.children.get(0).value != '0' or routine.parameter_types.len() != 1 or
            routine.parameter_types.get(0) != 'int32' or routine.parameter_index(bound.value) != 0 or
            statements.get(0).value == bound.value or subject.children.len() != 1):
            return Err(unsupported(bound))
        let argument = subject.children.get(0)
        if argument.kind not in ['Identifier', 'IntegerLiteral'] or self.node_kind(argument) != 'int32':
            return Err(unsupported(argument))
        let count = try self.expression(argument)
        let wide = self.output(`sext i32 {count.value} to i64`)
        let negative = self.output(`icmp slt i64 {wide}, 0`)
        let reversed = self.output(`sub i64 0, {wide}`)
        let limit = self.output(`select i1 {negative}, i64 {reversed}, i64 {wide}`)
        let empty = self.output(`icmp eq i64 {limit}, 0`)
        let ty = self.layouts.payload_type(kind)
        let slot = self.entry_slot(ty)
        let id = self.next_label()
        self.lines.append(`    br i1 {empty}, label %fold_empty{id}, label %fold_values{id}`)
        self.lines.append(`fold_empty{id}:`)
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let initial = try self.expression(subject)
        self.effect_signal := previous
        self.lines.append(`    store {ty} {initial.value}, ptr {slot}`)
        self.lines.append(`    br label %fold_join{id}`)
        self.lines.append(`fold_values{id}:`)
        let result = try self.handle_fold_stage(node, clause, kind, routine, operation, operation_key, statements,
                                                cleanup, dynamic_limit=limit)
        self.lines.append(`    store {ty} {result.value}, ptr {slot}`)
        self.lines.append(`    br label %fold_join{id}`)
        self.lines.append(`fold_join{id}:`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`) })

    # Ordinary calls and split entries use the same range plan. In an
    # ordinary call the handler signal unwinds the discard path. Normal
    # completion runs the pending suffix before the outer return.
    fn delegated_range_body(self, node: Node) -> Result[bool, CodegenError]:
        let cleanup = node.children.get(1).children
        let frame = TryFrame(self.values, cleanup, self.managed_slots.len(), self.loops.len(), self.task_scopes.len())
        self.try_frames.append(frame)
        let exited = try self.block(node.children.get(0).children, scoped=false)
        let _ = self.try_frames.pop()
        if exited:
            return Ok(true)
        if try self.block(node.children.get(3).children, scoped=true):
            return Ok(true)
        return self.block(node.children.get(2).children, scoped=false)

    # Range bounds run left to right before the first iteration. A lower
    # bound may have observable work even though it does not suspend.
    fn split_range_bounds(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        let result: list[Node] = []
        for command in commands:
            if command.kind != 'ForStatement' or command.children.len() != 3:
                result.append(command)
                continue
            let domain = command.children.get(1)
            if domain.kind != 'RangeExpression' or domain.children.len() != 2:
                result.append(command)
                continue
            let lower = domain.children.get(0)
            let upper = domain.children.get(1)
            if (upper.kind != 'PerformExpression' or self.effect_key(upper.children.get(upper.children.len() - 1)) != operation or
                not self.suspension_prefix_expression(lower) or self.node_kind(upper) not in ['int32', 'int64'] or
                self.node_kind(lower) != self.node_kind(upper) or self.count_effect_requests([command], operation) != 1):
                result.append(command)
                continue
            let start = self.stage_binding(lower, self.node_kind(lower), result, placeholders)
            let stop = self.stage_binding(upper, self.node_kind(upper), result, placeholders)
            let span = Node(domain.kind, domain.value, domain.token, [start, stop])
            result.append(Node(command.kind, command.value, command.token, [command.children.get(0), span, command.children.get(2)]))
        return result

    # The counter is branch-local. A negative answer exits without
    # incrementing; a positive one advances to the next condition unless
    # the bound has already been reached.
    fn conditional_counter(self, commands: list[Node], routine: Signature, operation: string) -> Option[EffectSuspension]:
        if commands.len() != 3:
            return None
        if commands.get(1).kind == 'PolledCounter':
            return self.polled_counter_frame(commands, routine, operation)
        if routine.parameters.len() != 0:
            return None
        let counter = commands.get(0)
        let iteration = commands.get(1)
        let returned = commands.get(2)
        if (counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or self.node_kind(counter) != 'int32' or
            iteration.kind != 'LoopStatement' or iteration.children.len() != 2 or iteration.children.get(0).children.len() != 1 or
            iteration.children.get(1).children.len() != 1 or returned.kind != 'ReturnStatement' or returned.children.len() != 1 or
            not self.tail_capture_quiet(returned.children.get(0))):
            return None
        let condition = iteration.children.get(0)
        let test = condition.children.get(0)
        if test.kind != 'LogicalExpression' or test.token.value != 'and' or test.children.len() != 2:
            return None
        let request = test.children.get(1)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or self.effect_key(request.children.get(0)) != operation or
            self.node_kind(request) != 'bool'):
            return None
        let check = Node(condition.kind, condition.value, condition.token, [test.children.get(0)])
        let bounded = Node(iteration.kind, iteration.value, iteration.token, [check, iteration.children.get(1)])
        let domain = self.counter_range(counter, bounded, only_step=true)
        if domain is not Node:
            return None
        let contract = match self.effect_operation(request.children.get(0)):
            Ok(signature) => signature
            Err(_) => None
        if contract is not Signature:
            return None
        let limit = domain.children.get(1).children.get(1)
        let stage = Node('GuardFeedback', limit.value, test.token, iteration.children.get(1).children)
        let result = EffectSuspension(routine, contract, request, [], [counter], [counter], 0, [returned], ['int32', 'int64'], None)
        result.stages := [EffectAppendStage(stage, request)]
        return result

    # An unconditional break after a discarded resume bounds the range
    # to its first element. Preserve outer locals when the loop variable
    # shadows a managed binding, and append the suffix after the request.
    fn forward_break_resume(self, callback: Signature, clause: Node, returned: Node,
                            placeholders: list[string]) -> list[Node]:
        let count = clause.children.len() - 2
        if (callback.body.len() not in [2, 3] or clause.children.get(0).kind != 'VariableDeclaration' or
            clause.children.get(1).kind != 'ForStatement' or clause.children.get(count - 1).kind != 'ReturnStatement'):
            return []
        let iteration = clause.children.get(1)
        let domain = iteration.children.get(1)
        let block = iteration.children.get(2)
        if (domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2 or
            domain.children.get(0).kind != 'IntegerLiteral' or domain.children.get(1).kind != 'IntegerLiteral' or
            domain.children.get(0).value != '0' and not self.positive_loop_count(domain.children.get(0).value) or
            not self.positive_loop_count(domain.children.get(1).value) or
            int64(domain.children.get(1).value) - int64(domain.children.get(0).value) != 1 or
            block.children.len() != 2 or block.children.get(0).kind != 'ResumeExpression' or
            block.children.get(1).kind != 'BreakStatement'):
            return []
        let commands = [clause.children.get(0)]
        for index in 0..count:
            if index != 1 and not self.terminal_clause_value(clause.children.get(index)):
                return []
        let source = callback
        if callback.body.len() == 3:
            let second = callback.body.get(1)
            let completed = callback.body.get(2)
            if (second.kind != 'VariableDeclaration' or second.children.len() == 0 or completed.kind != 'ReturnStatement' or
                completed.children.len() != 1 or completed.children.get(0).kind != 'BinaryExpression'):
                return []
            let result = completed.children.get(0)
            let next = second.children.get(second.children.len() - 1)
            if (result.children.get(0).kind != 'Identifier' or result.children.get(0).value != callback.body.get(0).value or
                result.children.get(1).kind != 'Identifier' or result.children.get(1).value != second.value or
                next.kind != 'PerformExpression' or self.node_kind(next) != self.node_kind(second)):
                return []
            let expression = Node(result.kind, result.value, result.token, [result.children.get(0), next])
            let tail = Node(completed.kind, completed.value, completed.token, [expression])
            source := Signature(callback.name, callback.token, [], [], callback.return_type, [callback.body.get(0), tail], GenericParameters())
        let parts: list[Node] = [...iteration.children]
        parts.set(2, Node(block.kind, block.value, block.token, [block.children.get(0)]))
        let bounded = Node(iteration.kind, iteration.value, iteration.token, parts)
        let shorter = Node(clause.kind, clause.value, clause.token, [
            bounded, clause.children.get(count - 1), clause.children.get(count), clause.children.get(count + 1)])
        let expanded = self.forwarded_range_requests(source, shorter, returned, placeholders)
        if expanded.len() != 2:
            return []
        commands.append(expanded.get(0))
        for index in 2..count:
            commands.append(clause.children.get(index))
        return commands

    # A pre-increment loop passes the next counter to resume. Validate
    # the same increment and comparison as the post-increment form, then
    # shift both bounds. The synthetic upper limit is used only for the
    # bounded enumeration and never stored in the user counter.
    fn resume_counter_range(self, counter: Node, iteration: Node) -> Option[Node]:
        let plain = self.counter_range(counter, iteration)
        if plain is Node:
            return plain
        let block = iteration.children.get(1)
        if block.children.len() != 2 or block.children.get(1).kind != 'ResumeExpression':
            return None
        let reversed = Node(block.kind, block.value, block.token, [block.children.get(1), block.children.get(0)])
        let checked = Node(iteration.kind, iteration.value, iteration.token, [iteration.children.get(0), reversed])
        let counted = self.counter_range(counter, checked)
        if counted is not Node:
            return None
        let parts: list[Node] = [...counted.children]
        let domain = parts.get(1)
        let end = domain.children.get(1)
        let one = Node('IntegerLiteral', '1', domain.token, [])
        let upper = Node('IntegerLiteral', `{int64(end.value) + 1}`, end.token, [])
        parts.set(1, Node(domain.kind, domain.value, domain.token, [one, upper]))
        return Node(counted.kind, counted.value, counted.token, parts)

    # A private counter selects one discarded callback. The callback
    # continues with a second unhandled request, then returns a literal
    # whose value is unused. Preserve the handler's own result instead.
    fn forwarded_discarded_request(self, callback: Signature, clause: Node) -> list[Node]:
        let first = callback.body.get(0)
        let next = callback.body.get(1)
        let completed = callback.body.get(2)
        let counter = clause.children.get(0)
        let iteration = clause.children.get(1)
        let finish = clause.children.get(2)
        if (first.kind != 'PerformExpression' or first.children.len() != 1 or self.node_kind(first) != 'int32' or
            self.effect_key(first.children.get(0)) != self.effect_key(clause.children.get(3)) or
            next.kind != 'PerformExpression' or next.children.len() != 1 or
            self.effect_key(next.children.get(0)) == self.effect_key(first.children.get(0)) or
            completed.kind != 'ReturnStatement' or completed.children.len() != 1 or not self.stage_literal(completed.children.get(0), {}) or
            counter.kind != 'VariableDeclaration' or self.node_kind(counter) != 'int32' or counter.children.len() == 0 or
            iteration.kind != 'LoopStatement' or iteration.children.len() != 2 or
            self.references_loop_index([finish], counter.value) or not self.terminal_clause_value(finish)):
            return []
        let counted = self.resume_counter_range(counter, iteration)
        if counted is not Node or self.literal_resume_indices(counted).len() != 1:
            return []
        return [next, finish]

    # An iteration's destructuring suffix is private to its block.
    # Preserve all component evaluations, even discarded ones, and use
    # distinct slots for the same source names in successive iterations.
    fn supports_tuple_tail(self, body: list[Node], name: string) -> bool:
        if (body.len() not in [3, 4] or body.get(0).children.get(0).value != name or
            body.get(1).children.len() != 2):
            return false
        let tuple_value = body.get(1).children.get(0)
        let pattern = body.get(1).children.get(1)
        if (tuple_value.kind != 'TupleLiteral' or pattern.kind != 'TuplePattern' or
            tuple_value.children.len() != pattern.children.len()):
            return false
        for index in 0..pattern.children.len():
            let binding = pattern.children.get(index)
            let component = tuple_value.children.get(index)
            if (binding.kind not in ['IdentifierPattern', 'WildcardPattern'] or binding.value == name or
                not self.suspension_prefix_expression(component) or not self.suspension_type(self.node_kind(component))):
                return false
        if body.len() == 4:
            let middle = body.get(2)
            if (not self.stage_literal(middle, {}) and
                (middle.kind != 'PerformExpression' or middle.children.len() != 1 or not self.suspension_type(self.node_kind(middle)))):
                return false
        let echo = body.get(body.len() - 1)
        return (echo.kind == 'CallExpression' and echo.value == 'print' and self.suspension_input_call(echo) and
                not self.references_loop_index([echo], name))

    fn stage_tuple_tail(self, body: list[Node], name: string, value: Node, output: list[Node], placeholders: list[string]) -> None:
        let tuple_value = body.get(1).children.get(0)
        let pattern = body.get(1).children.get(1)
        let echo = body.get(body.len() - 1)
        for index in 0..pattern.children.len():
            let binding = pattern.children.get(index)
            let component = self.replace_lambda_parameter(tuple_value.children.get(index), name, value)
            let kept = self.stage_binding(component, self.node_kind(component), output, placeholders)
            if binding.kind == 'IdentifierPattern':
                echo := self.replace_lambda_parameter(echo, binding.value, kept)
        if body.len() == 4 and body.get(2).kind == 'PerformExpression':
            let request = body.get(2)
            let _ = self.stage_binding(request, self.node_kind(request), output, placeholders)
        output.append(echo)

    # A literal branch or one-element range enters its body exactly once.
    # Keep a shadowing declaration private by copying its answer into a
    # fresh frame slot. The body must only print that local, and the
    # following statement can still read the outer variable.
    fn eager_echo_scope(self, statement: Node, operation: string, output: list[Node], placeholders: list[string]) -> bool:
        let body: list[Node] = []
        let value = statement
        if statement.kind == 'ConditionalStatement':
            if statement.children.len() != 1:
                return false
            let arm = statement.children.get(0)
            if arm.children.get(0).kind != 'BooleanLiteral' or arm.children.get(0).value != 'true':
                return false
            body := arm.children.get(1).children
            if body.len() != 2 or body.get(0).kind != 'VariableDeclaration' or body.get(0).children.len() == 0:
                return false
            let binding = body.get(0)
            if not self.echo_identifier(body.get(1), binding.value):
                return false
            value := binding.children.get(binding.children.len() - 1)
            if self.node_kind(value) != self.node_kind(binding) or value.kind not in ['PerformExpression', 'CoalesceExpression']:
                return false
        else:
            let source = statement.children.get(1)
            let bindings = statement.children.get(0).children
            body := statement.children.get(2).children
            if (source.kind != 'RangeExpression' or source.value != '..' or source.children.len() != 2 or
                bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern' or body.len() != 2 or
                body.get(0).kind != 'DestructuringDeclaration' or body.get(0).children.len() != 2):
                return false
            let lower = source.children.get(0)
            let upper = source.children.get(1)
            if (lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
                lower.value != '0' and not self.positive_loop_count(lower.value) or not self.positive_loop_count(upper.value) or
                int64(upper.value) - int64(lower.value) != 1):
                return false
            let items = body.get(0).children.get(0)
            let pattern = body.get(0).children.get(1)
            if (items.kind != 'TupleLiteral' or items.children.len() != 2 or pattern.kind != 'TuplePattern' or pattern.children.len() != 2 or
                pattern.children.get(0).kind != 'IdentifierPattern' or pattern.children.get(1).kind != 'WildcardPattern' or
                not self.echo_identifier(body.get(1), pattern.children.get(0).value) or
                items.children.get(1).kind != 'Identifier' or items.children.get(1).value != bindings.get(0).value):
                return false
            value := items.children.get(0)
            if value.kind != 'PerformExpression' or self.references_loop_index([value], bindings.get(0).value):
                return false
        if self.count_effect_requests([value], operation) != 1 or not self.suspension_type(self.node_kind(value)):
            return false
        let held = self.stage_binding(value, self.node_kind(value), output, placeholders)
        let print_call = body.get(1)
        output.append(Node(print_call.kind, print_call.value, print_call.token, [held]))
        return true

    # A private bounded counter can disappear when the request never sees it.
    # Each suspension still needs its own answer slot on repeated resumption.
    fn stage_counter_echo(self, commands: list[Node], position: int64, operation: string, output: list[Node], placeholders: list[string]) -> bool:
        let counter = commands.get(position - 1)
        let iteration = commands.get(position)
        if (counter.kind != 'VariableDeclaration' or self.node_kind(counter) != 'int32' or counter.children.len() == 0 or
            iteration.children.len() != 2 or iteration.children.get(0).kind != 'Condition' or
            iteration.children.get(0).children.len() != 1 or iteration.children.get(1).children.len() != 3):
            return false
        let start = counter.children.get(counter.children.len() - 1)
        let test = iteration.children.get(0).children.get(0)
        let body = iteration.children.get(1).children
        let change = body.get(0)
        if (start.kind != 'IntegerLiteral' or start.value != '0' or test.kind != 'LogicalExpression' or
            test.token.value != '<' or test.children.get(0).kind != 'Identifier' or test.children.get(0).value != counter.value or
            change.kind != 'AssignmentExpression' or change.token.value != '+=' or
            change.children.get(0).kind != 'Identifier' or change.children.get(0).value != counter.value or
            change.children.get(1).kind != 'IntegerLiteral' or change.children.get(1).value != '1'):
            return false
        let limit = test.children.get(1)
        let binding = body.get(1)
        let echo = body.get(2)
        if (limit.kind != 'IntegerLiteral' or not self.positive_loop_count(limit.value) or int64(limit.value) > 8 or
            binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or
            echo.kind != 'CallExpression' or echo.value != 'print' or echo.children.len() != 1 or
            echo.children.get(0).kind != 'Identifier' or echo.children.get(0).value != binding.value or
            self.references_loop_index([binding, echo], counter.value) or self.count_effect_requests(body, operation) != 1):
            return false
        let input = binding.children.get(binding.children.len() - 1)
        if input.kind != 'PerformExpression' or self.node_kind(input) != self.node_kind(binding) or not self.suspension_type(self.node_kind(input)):
            return false
        for index in (position + 1)..commands.len():
            if self.references_loop_index([commands.get(index)], counter.value):
                return false
        for index in 0..int64(limit.value):
            let answer = self.stage_binding(input, self.node_kind(input), output, placeholders)
            output.append(Node('CallExpression', 'print', echo.token, [answer]))
        return true

    # A callback consisting of a single request returns the supplied
    # counter unchanged. Discarded resumes of that callback have no suffix.
    # The following print and increment belong to each true poll, though.
    fn polled_clause_counter(self, clause: Node, routine: Signature) -> list[Node]:
        let counter = clause.children.get(0)
        let iteration = clause.children.get(1)
        let finish = clause.children.get(2)
        if (counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or self.node_kind(counter) != 'int32' or
            routine.parameter_index(counter.value) >= 0 or iteration.kind != 'LoopStatement' or iteration.children.len() != 2 or
            iteration.children.get(0).children.len() != 1 or iteration.children.get(1).children.len() != 3 or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or finish.children.get(0).kind != 'Identifier' or
            finish.children.get(0).value != counter.value):
            return []
        let test = iteration.children.get(0).children.get(0)
        let body = iteration.children.get(1).children
        let branch = body.get(0)
        let echo = body.get(1)
        if (test.kind != 'PerformExpression' or test.children.len() != 1 or self.node_kind(test) != 'bool' or
            branch.kind != 'ConditionalStatement' or branch.children.len() != 1 or branch.children.get(0).kind != 'IfStatement' or
            echo.kind != 'CallExpression' or echo.value != 'print' or echo.children.len() != 1 or
            self.signatures.get(qualified(self.scope, 'print')) is Signature or echo.children.get(0).kind != 'Identifier' or
            routine.parameter_index(echo.children.get(0).value) < 0):
            return []
        let arm = branch.children.get(0)
        if not self.literal_index_test(arm.children.get(0), counter.value) or arm.children.get(1).children.len() != 1:
            return []
        let action = arm.children.get(1).children.get(0)
        if (action.kind != 'ResumeExpression' or action.children.len() != 1 or action.children.get(0).kind != 'Identifier' or
            action.children.get(0).value != counter.value):
            return []
        let start = counter.children.get(counter.children.len() - 1)
        let step = body.get(2)
        if (start.kind != 'IntegerLiteral' or start.value != '0' or step.kind != 'AssignmentExpression' or step.token.value != ':=' or
            step.children.get(0).kind != 'Identifier' or step.children.get(0).value != counter.value):
            return []
        let change = step.children.get(1)
        if (change.kind != 'BinaryExpression' or change.token.value != '+' or change.children.get(0).kind != 'Identifier' or
            change.children.get(0).value != counter.value or change.children.get(1).kind != 'IntegerLiteral' or
            change.children.get(1).value != '1'):
            return []
        return [counter, Node('PolledCounter', '', test.token, [test, echo, step]), finish]

    fn polled_counter_frame(self, commands: list[Node], routine: Signature, operation: string) -> Option[EffectSuspension]:
        let counter = commands.get(0)
        let actions = commands.get(1).children
        let request = actions.get(0)
        if self.effect_key(request.children.get(0)) != operation:
            return None
        let contract = match self.effect_operation(request.children.get(0)):
            Ok(signature) => signature
            Err(_) => None
        if contract is not Signature:
            return None
        # Checked int32 increment traps before this bound could be reached.
        let stage = Node('GuardFeedback', '2147483648', request.token, [actions.get(1), actions.get(2)])
        let kinds = [...routine.parameter_types, 'int32', 'int64']
        let result = EffectSuspension(routine, contract, request, [], [counter], [counter], 0, [commands.get(2)], kinds, None)
        result.stages := [EffectAppendStage(stage, request)]
        return result
