    # A callback that returns its sole request directly has an identity
    # continuation. Normalize its handler in the caller's scope. A leading
    # perform belongs to the outer handler and keeps the caller's mutable
    # bindings, whereas the following try starts only after that perform.
    fn expose_immediate_clause(self, commands: list[Node], routine: Signature, subject: Node, placeholders: list[string], handler: Node, active: Node) -> list[Node]:
        if (routine.parameters.len() != subject.children.len() or routine.asynchronous or
            routine.measure_group != '' or routine.generics.names.len() != 0):
            return commands
        let exposed = self.forward_fixed_handler(commands, routine, subject)
        if exposed.len() > 0:
            return exposed
        let names: set[string] = {}
        for parameter in routine.parameters:
            names.add(parameter.value)
        let outer: list[Node] = []
        for command in commands:
            if command.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or command.children.len() == 0:
                return commands
            let expression = command.children.get(command.children.len() - 1)
            if expression.kind != 'HandleExpression':
                if command.kind == 'ReturnStatement' or not self.suspension_prefix_expression(expression):
                    return commands
                names.add(command.value)
                outer.append(command)
                continue
            if expression.children.len() == 3 and commands.len() == 1 and command.kind == 'ReturnStatement':
                return self.copied_clause_groups(commands, routine, expression, placeholders)
            if expression.children.len() > 2 and command.kind == 'VariableDeclaration':
                return self.linear_handler_calls(commands, outer, command, expression, names, placeholders)
            if expression.children.len() != 2:
                return commands
            let call = expression.children.get(0)
            let clause = expression.children.get(1)
            let count = clause.children.len() - 2
            if command.kind == 'ReturnStatement' and call.kind == 'CallExpression' and count in [1, 2] and outer.len() == 0:
                let relay = self.forward_protected_calls(routine, call, clause, placeholders)
                if relay.len() != 0:
                    return relay
            if call.kind == 'StringTemplate' and count == 2:
                return self.inline_template_clause(commands, outer, command, call, clause, placeholders)
            if (call.kind == 'CallExpression' and call.children.len() == 1 and command.kind == 'VariableDeclaration' and
                count == 1 and clause.children.get(2).children.len() == 0 and not names.contains(command.value)):
                if clause.children.get(0).kind == 'TryStatement':
                    let delayed = self.delayed_range_requests(commands, outer, subject, routine, call, clause, command, placeholders)
                    if delayed.len() > 0:
                        return delayed
                let forwarded = self.identity_argument_requests(subject, routine, call, clause, command)
                if forwarded.len() > 0:
                    let expanded = [...outer, ...forwarded]
                    for index in (outer.len() + 1)..commands.len():
                        expanded.append(commands.get(index))
                    return expanded
            if (call.kind != 'CallExpression' or call.children.len() != 0 or count < 1 or
                clause.children.get(count + 1).children.len() != 0):
                return commands
            let position = routine.parameter_index(call.value)
            if position < 0:
                return commands
            let argument = subject.children.get(position)
            let callback = self.static_effect_argument(argument)
            if (callback is not Signature or callback.module_name != self.scope or callback.parameters.len() != 0 or
                callback.body.len() != 1 or callback.asynchronous or callback.generics.names.len() != 0 or
                callback.measure_group != '' or callback.return_type != self.node_kind(expression)):
                return commands
            let returned = callback.body.get(0)
            if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
                return commands
            let result = returned.children.get(0)
            let request = result
            if (result.kind == 'BinaryExpression' and result.children.get(1).kind == 'IntegerLiteral' and
                self.suspension_value(callback.return_type)):
                request := result.children.get(0)
            if (request.kind != 'PerformExpression' or request.children.len() != 1 or
                self.effect_key(request.children.get(0)) != self.effect_key(clause.children.get(count))):
                return commands
            if command.kind == 'ReturnStatement' and request is result and commands.len() == 1:
                let guarded = self.guarded_callback_iteration(clause, handler, active, placeholders)
                if guarded.len() > 0:
                    return guarded
            let body: list[Node] = []
            for index in 0..(count - 1):
                let step = clause.children.get(index)
                if step.kind in ['ForStatement', 'LoopStatement'] and request is result:
                    let binding = self.single_clause_iteration(step)
                    if binding is not Node:
                        return commands
                    step := binding
                if step.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                    if names.contains(step.value) or step.value == command.value:
                        return commands
                    names.add(step.value)
                else if step.kind != 'AssignmentExpression':
                    return commands
                if not self.terminal_clause_value(step):
                    return commands
                body.append(step)
            let tail = clause.children.get(count - 1)
            let wrapped = tail.kind == 'TryStatement' and tail.children.len() == 2 and tail.children.get(1).kind == 'FinallyClause'
            let steps = wrapped ? tail.children.get(0).children : [tail]
            if steps.len() == 0:
                return commands
            let last = steps.get(steps.len() - 1)
            let answer = self.delegated_answer([last])
            if answer is not Node or self.node_kind(answer) != self.node_kind(request) or not self.suspension_input_call(answer):
                return commands
            if steps.len() > 1 and (command.kind != 'ReturnStatement' or body.len() != 0):
                return commands
            for index in 0..(steps.len() - 1):
                let item = steps.get(index)
                if item.kind != 'VariableDeclaration' or names.contains(item.value) or not self.terminal_clause_value(item):
                    return commands
                body.append(item)
            let value = answer
            if result is not request:
                value := Node(result.kind, result.value, result.token, [answer, result.children.get(1)])
            let parts: list[Node] = [...command.children]
            parts.set(parts.len() - 1, value)
            body.append(Node(command.kind, command.value, command.token, parts))
            if wrapped:
                let cleanup = tail.children.get(1)
                if not self.terminal_clause_value(cleanup):
                    return commands
                if command.kind == 'ReturnStatement':
                    let block = Node('Block', '', tail.token, self.expose_forwarded_requests(body, routine))
                    return [...outer, Node(tail.kind, tail.value, tail.token, [block, cleanup])]
                body.append(Node('EffectCleanup', '', cleanup.token, cleanup.children))
            for index in (outer.len() + 1)..commands.len():
                body.append(commands.get(index))
            return [...outer, ...self.expose_forwarded_requests(body, routine)]
        return commands

    # An unconditional break bounds this body to one iteration. A discarded
    # identity resume of a literal has no callback suffix or cleanup.
    fn single_clause_iteration(self, statement: Node) -> Option[Node]:
        let parts = statement.children
        if statement.kind == 'ForStatement':
            let domain = parts.get(1)
            if (domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2 or
                domain.children.get(0).kind != 'IntegerLiteral' or domain.children.get(0).value != '0' or
                domain.children.get(1).kind != 'IntegerLiteral' or not self.positive_loop_count(domain.children.get(1).value)):
                return None
        else if parts.get(0).children.len() != 0:
            return None
        let body = parts.get(parts.len() - 1).children
        if body.len() != 3 or body.get(2).kind != 'BreakStatement':
            return None
        let first = body.get(0)
        if first.kind != 'ResumeExpression' or first.children.len() != 1 or not self.stage_literal(first.children.get(0), {}):
            return None
        let middle = body.get(1)
        if middle.kind != 'VariableDeclaration':
            return None
        let request = middle.children.get(middle.children.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 1:
            return None
        return middle

    # An identity callback can perform requests before returning its only
    # argument. Evaluate that argument into the destination slot exactly
    # once, including assignments, before exposing any forwarded operation.
    fn identity_argument_requests(self, subject: Node, routine: Signature, call: Node, clause: Node,
                                   destination: Node) -> list[Node]:
        let index = routine.parameter_index(call.value)
        if index < 0 or self.effect_factory_binding_written(routine.body, call.value):
            return []
        let supplied = subject.children.get(index)
        let value = call.children.get(0)
        if (supplied.kind != 'Identifier' or self.local_or_global(supplied.value) is StorageSlot or
            value.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or not self.suspension_input_call(value)):
            return []
        let callback = self.signatures.get(qualified(self.scope, supplied.value))
        let kind = self.node_kind(destination)
        if (callback is not Signature or callback.generics.names.len() != 0 or callback.parameters.len() != 1 or
            callback.return_type != kind or callback.parameter_types.get(0) != kind or callback.asynchronous or
            callback.measure_group != '' or callback.body.len() < 2 or callback.module_name != self.scope):
            return []
        let last = callback.body.get(callback.body.len() - 1)
        if (last.kind != 'ReturnStatement' or last.children.len() != 1 or last.children.get(0).kind != 'Identifier' or
            last.children.get(0).value != callback.parameters.get(0).value):
            return []
        let action = clause.children.get(0)
        if action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.stage_literal(action.children.get(0), {}):
            return []
        let parts: list[Node] = [...destination.children]
        parts.set(parts.len() - 1, Node('EffectWriteInput', '', value.token, [value]))
        let steps = [Node(destination.kind, destination.value, destination.token, parts)]
        let operation = self.effect_key(clause.children.get(1))
        for slot in 0..(callback.body.len() - 1):
            let request = callback.body.get(slot)
            if request.kind != 'PerformExpression' or request.children.len() != 1:
                return []
            if self.effect_key(request.children.get(0)) != operation:
                steps.append(request)
            else if self.node_kind(request) != self.node_kind(action.children.get(0)):
                return []
        return steps

    fn static_effect_argument(self, argument: Node) -> Option[Signature]:
        if argument.kind != 'Identifier':
            return None
        let slot = self.local_or_global(argument.value)
        if slot is StorageSlot:
            let fixed = self.effect_lambdas.get(slot.address)
            if fixed is Signature and fixed.name != '' and fixed.module_name == self.scope:
                return fixed
            return None
        return self.signatures.get(qualified(self.scope, argument.value))

    # If a factory already proved the callback's final target, its pure
    # argument bindings can be forwarded to a partial handler. Delegate
    # operations outside that handler unchanged. A direct literal resume
    # consumes its own request without capturing a second frame.
    fn forward_fixed_handler(self, commands: list[Node], routine: Signature, subject: Node) -> list[Node]:
        if commands.len() != 1 or commands.get(0).kind != 'ReturnStatement' or commands.get(0).children.len() != 1:
            return []
        let returned = commands.get(0)
        let nested = returned.children.get(0)
        if nested.kind != 'HandleExpression' or nested.children.len() != 2:
            return []
        let call = nested.children.get(0)
        let clause = nested.children.get(1)
        if call.kind != 'CallExpression' or clause.children.len() != 3 or clause.children.get(2).value != 'short':
            return []
        let position = routine.parameter_index(call.value)
        if position < 0:
            return []
        let supplied = subject.children.get(position)
        if supplied.kind != 'Identifier' or self.local_or_global(supplied.value) is not StorageSlot:
            return []
        let callback = self.static_effect_argument(supplied)
        if (callback is not Signature or callback.asynchronous or callback.generics.names.len() != 0 or
            callback.measure_group != '' or callback.module_name != self.scope or callback.return_type != routine.return_type or
            callback.parameters.len() != call.children.len() or callback.body.len() == 0):
            return []
        for index in 0..call.children.len():
            let value = call.children.get(index)
            if (value.kind != 'Identifier' or value.value != callback.parameters.get(index).value or
                routine.parameter_index(value.value) < 0 or self.node_kind(value) != callback.parameter_types.get(index)):
                return []
        for command in callback.body:
            if not self.direct_handler_step(command, routine):
                return []
        let operation = self.effect_key(clause.children.get(1))
        let occurrences = self.count_effect_requests(callback.body, operation)
        if occurrences == 0:
            return callback.body
        let action = clause.children.get(0)
        if action.children.len() != 1 or not self.stage_literal(action.children.get(0), {}):
            return []
        let answer = action.children.get(0)
        if action.kind == 'ResumeExpression':
            let answers: map[string, Node] = {}
            answers.set(operation, answer)
            let body: list[Node] = []
            for command in callback.body:
                body.append(self.replace_literal_answer(command, answers))
            if self.count_effect_requests(body, operation) == 0:
                return body
        else if action.kind == 'AbortExpression' and self.node_kind(answer) == routine.return_type:
            let body: list[Node] = []
            for command in callback.body:
                if command.kind != 'VariableDeclaration' or command.children.len() == 0:
                    return []
                let value = command.children.get(command.children.len() - 1)
                if value.kind != 'PerformExpression' or value.children.len() != 1:
                    return []
                if self.effect_key(value.children.get(0)) == operation:
                    body.append(Node(returned.kind, returned.value, returned.token, [answer]))
                    return body
                body.append(command)
        return []

    fn direct_handler_step(self, command: Node, routine: Signature) -> bool:
        if command.kind == 'VariableDeclaration':
            if routine.parameter_index(command.value) >= 0 or command.value == '_':
                return false
        else if command.kind not in ['ReturnStatement', 'BinaryExpression', 'LogicalExpression', 'ConditionalStatement',
                                     'IfStatement', 'ElseStatement', 'Block', 'Identifier', 'TypeAnnotation',
                                     'IntegerLiteral', 'BooleanLiteral', 'StringLiteral', 'TemplateText', 'StringTemplate',
                                     'PerformExpression', 'OperationReference', 'OperationName']:
            return false
        for child in command.children:
            if not self.direct_handler_step(child, routine):
                return false
        return true

    # A loop over a local increasing counter can select exactly one answer
    # with an equality test. Only eliminate the copy if neither the target
    # nor its direct callees own work that would run on a discarded frame.
    fn direct_selected_answers(self, node: Node, kind: string) -> Node:
        let subject = node.children.get(0)
        if subject.kind != 'CallExpression' or self.local_or_global(subject.value) is StorageSlot:
            return node
        let parts: list[Node] = [...node.children]
        let changed = false
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.children.len() != 6 or clause.children.get(2).kind != 'LoopStatement':
                continue
            let replacement = self.selected_answer_clause(clause, kind)
            if replacement is not Node or single_shot_clause(replacement) is None:
                continue
            if not self.cleanup_free_request(subject, 0):
                return node
            parts.set(index, replacement)
            changed := true
        return changed ? Node(node.kind, node.value, node.token, parts) : node

    fn cleanup_free_request(self, node: Node, depth: int64) -> bool:
        if node.kind in ['TryStatement', 'HandleExpression', 'AwaitExpression', 'ClassMemberAccess', 'ReceiverMember',
                         'SafeMemberExpression', 'IndexedCall', 'LambdaExpression', 'FunctionDeclaration']:
            return false
        if node.kind == 'CallExpression':
            let target = self.signatures.get(qualified(self.scope, node.value))
            let reference = self.kinds.get(key(node.kind, node.token, node.value))
            if (depth > 4 or target is not Signature or target.module_name != self.scope or target.asynchronous or
                reference is not Annotation or reference.reference_module != self.scope or reference.reference_name != node.value or
                target.parameters.len() != node.children.len() or target.generics.names.len() != 0 or target.body.len() == 0):
                return false
            for statement in target.body:
                if not self.cleanup_free_request(statement, depth + 1):
                    return false
        for child in node.children:
            if not self.cleanup_free_request(child, depth):
                return false
        return true

    fn selected_answer_clause(self, clause: Node, kind: string) -> Option[Node]:
        let saved = clause.children.get(0)
        let counter = clause.children.get(1)
        let iteration = clause.children.get(2)
        let returned = clause.children.get(3)
        if (saved.kind != 'VariableDeclaration' or counter.kind != 'VariableDeclaration' or
            self.node_kind(saved) != kind or self.node_kind(counter) != 'int32' or counter.children.len() == 0 or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1 or
            returned.children.get(0).kind != 'Identifier' or returned.children.get(0).value != saved.value or
            iteration.children.len() != 2 or iteration.children.get(0).children.len() != 1):
            return None
        let lower = counter.children.get(counter.children.len() - 1)
        let test_node = iteration.children.get(0).children.get(0)
        let body = iteration.children.get(1).children
        if (lower.kind != 'IntegerLiteral' or lower.value != '0' or test_node.kind != 'LogicalExpression' or
            test_node.value != '<' or test_node.children.get(0).kind != 'Identifier' or
            test_node.children.get(0).value != counter.value or body.len() != 2 or
            body.get(0).kind != 'ConditionalStatement' or body.get(0).children.len() != 1):
            return None
        let upper = test_node.children.get(1)
        let branch = body.get(0).children.get(0)
        let condition = branch.children.get(0)
        let increment = body.get(1)
        if (upper.kind != 'IntegerLiteral' or not self.positive_loop_count(upper.value) or int64(upper.value) > 2147483647 or
            not self.literal_index_test(condition, counter.value) or increment.kind != 'AssignmentExpression' or
            increment.token.value != ':=' or increment.children.get(0).kind != 'Identifier' or
            increment.children.get(0).value != counter.value):
            return None
        let selected = condition.children.get(1)
        let update = increment.children.get(1)
        let chosen = branch.children.get(1).children
        if (selected.value != '0' and not self.positive_loop_count(selected.value) or int64(selected.value) >= int64(upper.value) or
            update.kind != 'BinaryExpression' or update.token.value != '+' or update.children.get(0).kind != 'Identifier' or
            update.children.get(0).value != counter.value or update.children.get(1).kind != 'IntegerLiteral' or
            update.children.get(1).value != '1' or chosen.len() != 2):
            return None
        let result = chosen.get(0)
        let store = chosen.get(1)
        if (result.kind != 'VariableDeclaration' or result.children.len() == 0 or self.node_kind(result) != kind or
            store.kind != 'AssignmentExpression' or store.token.value != ':=' or store.children.get(0).kind != 'Identifier' or
            store.children.get(0).value != saved.value or store.children.get(1).kind != 'Identifier' or
            store.children.get(1).value != result.value or result.value == saved.value):
            return None
        let action = result.children.get(result.children.len() - 1)
        if action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.suspension_input_call(action.children.get(0)):
            return None
        let binding = Node(counter.kind, counter.value, counter.token, [selected])
        let direct = Node(returned.kind, returned.value, returned.token, [action])
        let parts = [saved, binding, direct, clause.children.get(4), clause.children.get(5)]
        return Node(clause.kind, clause.value, clause.token, parts)

    # Template fields to the left of a handled request are evaluated
    # before the clause writes its local. Fields to the right see the
    # updated binding. Snapshot each preceding string before suspension.
    fn inline_template_clause(self, commands: list[Node], outer: list[Node], command: Node, template: Node, clause: Node,
                              placeholders: list[string]) -> list[Node]:
        let assignment = clause.children.get(0)
        let answer = self.delegated_answer([clause.children.get(1)])
        let bindings = clause.children.get(3).children
        if (assignment.kind != 'AssignmentExpression' or assignment.token.value != ':=' or bindings.len() != 1 or
            answer is not Node or self.node_kind(answer) != 'string' or not self.suspension_input_call(answer)):
            return commands
        let target = assignment.children.get(0)
        let name = bindings.get(0).value
        if target.kind != 'Identifier' or target.value == name:
            return commands
        let declared = false
        for variable in outer:
            if variable.value == target.value and self.node_kind(variable) == 'string':
                declared := true
        if not declared:
            return commands
        let operation = self.effect_key(clause.children.get(2))
        if self.count_effect_requests(template.children, operation) != 1:
            return commands
        let output: list[Node] = [...outer]
        let parts: list[Node] = []
        let handled = false
        for value in template.children:
            if handled or value.kind == 'TemplateText':
                parts.append(value)
                continue
            if value.kind != 'PerformExpression' or self.node_kind(value) != 'string' or value.children.len() != 2:
                return commands
            if self.effect_key(value.children.get(1)) != operation:
                parts.append(self.stage_binding(value, 'string', output, placeholders))
                continue
            let argument = value.children.get(0)
            if argument.kind != 'StringLiteral':
                return commands
            let update = self.replace_lambda_parameter(assignment.children.get(1), name, argument)
            if update.kind == 'StringTemplate':
                let fields: list[Node] = []
                for field in update.children:
                    if field.kind == 'PerformExpression' and self.node_kind(field) == 'string':
                        fields.append(self.stage_binding(field, 'string', output, placeholders))
                    else if field.kind in ['TemplateText', 'StringLiteral'] or field.kind == 'Identifier' and field.value == target.value:
                        fields.append(field)
                    else:
                        return commands
                update := Node(update.kind, update.value, update.token, fields)
            else if update.kind != 'StringLiteral':
                return commands
            output.append(Node(assignment.kind, assignment.value, assignment.token, [target, update]))
            parts.append(self.replace_lambda_parameter(answer, name, argument))
            handled := true
        if not handled:
            return commands
        let result: list[Node] = [...command.children]
        result.set(result.len() - 1, Node(template.kind, template.value, template.token, parts))
        output.append(Node(command.kind, command.value, command.token, result))
        for index in (outer.len() + 1)..commands.len():
            output.append(commands.get(index))
        return output

    # A local string formatter with immutable captures can be expanded
    # after its argument suspends. Evaluate that argument exactly once,
    # even when the formatter repeats it or never interpolates it.
    fn stage_template_calls(self, statements: list[Node], placeholders: list[string]) -> list[Node]:
        let names: set[string] = {}
        let output: list[Node] = []
        let formatter = ''
        let argument = ''
        let aliases: set[string] = {}
        let template: Option[Node] = None
        for step in statements:
            if formatter == '':
                if step.kind == 'VariableDeclaration' and self.node_kind(step) == 'string':
                    names.add(step.value)
                    output.append(step)
                    continue
                if (step.kind != 'FunctionDeclaration' or step.children.len() != 5 or step.children.get(0).children.len() != 1 or
                    step.children.get(2).children.len() != 1 or step.children.get(3).children.len() != 0):
                    return []
                let returned = step.children.get(2).children.get(0)
                if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
                    return []
                let value = returned.children.get(0)
                argument := step.children.get(0).children.get(0).value
                if value.kind != 'StringTemplate':
                    return []
                for field in value.children:
                    if field.kind == 'TemplateText':
                        continue
                    if (field.kind != 'Identifier' or self.node_kind(field) != 'string' or
                        field.value != argument and not names.contains(field.value)):
                        return []
                template := value
                formatter := step.value
                aliases.add(step.value)
                continue
            if step.kind == 'VariableDeclaration' and step.children.len() > 0:
                let alias = step.children.get(step.children.len() - 1)
                if alias.kind != 'Identifier' or alias.value not in aliases or callable_parts(self.node_kind(step)) != ['string', 'string']:
                    return []
                aliases.add(step.value)
                continue
            if (template is not Node or step.children.len() != 1 or step.kind != 'ReturnStatement' and
                (step.kind != 'CallExpression' or step.value != 'print' or self.signatures.get(qualified(self.scope, 'print')) is Signature)):
                return []
            let call = step.children.get(0)
            if call.kind != 'CallExpression' or call.children.len() not in [1, 2] or self.node_kind(call) != 'string':
                return []
            if call.children.len() == 1:
                if call.value not in aliases:
                    return []
            else if not self.immediate_formatter_call(call, aliases):
                return []
            let request = call.children.get(call.children.len() - 1)
            if request.kind != 'PerformExpression' or self.node_kind(request) != 'string':
                return []
            let value = self.stage_binding(request, 'string', output, placeholders)
            let text = self.replace_lambda_parameter(template, argument, value)
            output.append(Node(step.kind, step.value, step.token, [text]))
        return formatter != '' and output.len() > 0 and output.get(output.len() - 1).kind == 'ReturnStatement' ? output : []

    fn immediate_formatter_call(self, call: Node, aliases: set[string]) -> bool:
        let first = call.children.get(0)
        if first.kind != 'Identifier' or first.value not in aliases:
            return false
        let target = self.signatures.get(qualified(self.scope, call.value))
        if (target is not Signature or target.module_name != self.scope or target.parameters.len() != 2 or
            target.body.len() != 1 or target.asynchronous or target.generics.names.len() != 0 or self.has_precondition(target)):
            return false
        let last = target.body.get(0)
        if last.kind != 'ReturnStatement' or last.children.len() != 1:
            return false
        let callback = last.children.get(0)
        return (callback.kind == 'CallExpression' and callback.value == target.parameters.get(0).value and
                callback.children.len() == 1 and callback.children.get(0).kind == 'Identifier' and
                callback.children.get(0).value == target.parameters.get(1).value)

    fn closed_clause_try(self, statement: Node) -> bool:
        if statement.kind != 'TryStatement':
            return false
        if self.suspension_input_call(statement):
            return true
        return (statement.children.len() == 2 and statement.children.get(1).kind == 'FinallyClause' and
                self.terminal_clause_value(statement.children.get(0)) and self.suspension_input_call(statement.children.get(1)))

    # A discarded request must release the protected body without
    # running the suffix after the try. On completion, preserve bindings
    # across the finalizer and resume the original lexical scope.
    fn expose_clause_try(self, body: list[Node], routine: Signature, placeholders: Option[list[string]]) -> list[Node]:
        if placeholders is not list[string]:
            return body
        let prefix: list[Node] = []
        for step in body:
            if step.kind != 'TryStatement':
                prefix.append(step)
                continue
            if (step.children.len() != 2 or step.children.get(1).kind != 'FinallyClause' or
                step.children.get(0).children.len() == 0 or prefix.len() + 1 == body.len()):
                return body
            let block = step.children.get(0)
            let actions = self.expose_forwarded_requests(block.children, routine)
            let first = actions.get(0)
            if first.kind == 'DestructuringDeclaration' and first.children.len() == 2:
                let source = first.children.get(0)
                if source.kind != 'TupleLiteral' or source.children.len() == 0:
                    return body
                let target = self.first_clause_request(source.children.get(0))
                if target is not Node or not self.suspension_type(self.node_kind(target)):
                    return body
                let expanded: list[Node] = []
                let answer = self.stage_binding(target, self.node_kind(target), expanded, placeholders)
                let fields: list[Node] = [...source.children]
                fields.set(0, answer)
                let tuple_node = Node(source.kind, source.value, source.token, fields)
                expanded.append(Node(first.kind, first.value, first.token, [tuple_node, first.children.get(1)]))
                for index in 1..actions.len():
                    expanded.append(actions.get(index))
                actions := expanded
            else:
                let found = false
                for action in actions:
                    if action.kind == 'VariableDeclaration' and action.children.len() > 0:
                        let value = action.children.get(action.children.len() - 1)
                        if value.kind == 'PerformExpression':
                            found := true
                if not found:
                    return body
            let after: list[Node] = []
            for index in (prefix.len() + 1)..body.len():
                after.append(body.get(index))
            let protected = Node(block.kind, block.value, block.token, actions)
            let tail = Node(block.kind, block.value, block.token, after)
            prefix.append(Node('EffectBoundTry', '', step.token, [protected, step.children.get(1), tail]))
            return prefix
        return body

    fn first_clause_request(self, value: Node) -> Option[Node]:
        if value.kind == 'PerformExpression':
            return value
        if value.kind != 'CallExpression' or value.children.len() == 0:
            return self.forwarded_request(value)
        let info = self.kinds.get(key(value.kind, value.token, value.value))
        let helper = self.signatures.get(qualified(self.scope, value.value))
        if (info is not Annotation or info.reference_module != self.scope or info.reference_name != value.value or
            helper is not Signature or helper.parameters.len() != 1 or helper.parameter_types.get(0) != 'bool' or
            helper.generics.names.len() != 0 or helper.asynchronous or self.has_precondition(helper) or
            value.children.len() != 1 or value.children.get(0).kind != 'BooleanLiteral'):
            return None
        let branches = self.recursive_return_branches(helper, value, helper.body)
        if branches.len() != 3 or branches.get(0).kind != 'Identifier' or branches.get(0).value != helper.parameters.get(0).value:
            return None
        let selected = branches.get(value.children.get(0).value == 'true' ? 1 : 2)
        return selected.kind == 'PerformExpression' and selected.children.len() == 1 ? selected : None

    # A self-contained handle in a prefix loop finishes before the
    # surrounding operation. Prove every request is handled locally and
    # every clause resumes exactly once without an effectful suffix.
    fn closed_loop_handler(self, value: Node, locals: set[string]) -> bool:
        if (value.kind != 'BinaryExpression' or value.children.len() != 2 or
            not self.tail_capture_quiet(value.children.get(0))):
            return false
        let handled = value.children.get(1)
        if handled.kind != 'HandleExpression' or handled.children.len() != 2:
            return false
        let call = handled.children.get(0)
        let clause = handled.children.get(1)
        let count = clause.children.len() - 2
        if (call.kind != 'CallExpression' or call.children.len() != 0 or count < 1 or
            clause.children.get(count + 1).children.len() != 0 or single_shot_clause(clause) is None):
            return false
        let target = self.signatures.get(qualified(self.scope, call.value))
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        if (target is not Signature or info is not Annotation or info.reference_module != self.scope or
            info.reference_name != call.value or target.parameters.len() != 0 or target.body.len() != 1 or
            target.asynchronous or target.generics.names.len() != 0 or target.body.get(0).kind != 'ReturnStatement'):
            return false
        let answer = self.delegated_answer([clause.children.get(count - 1)])
        if answer is not Node or not self.tail_capture_quiet(answer):
            return false
        for index in 0..(count - 1):
            let step = clause.children.get(index)
            if (step.kind != 'AssignmentExpression' or step.children.get(0).kind != 'Identifier' or
                step.children.get(0).value not in locals or not self.tail_capture_quiet(step.children.get(1))):
                return false
        let operation = self.effect_key(clause.children.get(count))
        return self.only_closed_requests(target.body.get(0), operation)

    fn only_closed_requests(self, node: Node, operation: string) -> bool:
        if node.kind == 'PerformExpression':
            return node.children.len() == 1 and self.effect_key(node.children.get(0)) == operation
        if node.kind not in ['ReturnStatement', 'Parenthesized', 'BinaryExpression', 'IntegerLiteral']:
            return false
        for child in node.children:
            if not self.only_closed_requests(child, operation):
                return false
        return true

    # A local type test has no observable side effects. If both paths
    # begin with the same nullary request, capture one response and run
    # the original test inside the resumed frame to preserve narrowing.
    fn common_type_request(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        if commands.len() < 4:
            return commands
        let output: list[Node] = []
        for index in 0..(commands.len() - 2):
            let choice = commands.get(index)
            if choice.kind != 'ConditionalStatement' or choice.children.len() != 1:
                output.append(choice)
                continue
            let branch = choice.children.get(0)
            if branch.kind != 'IfStatement' or branch.children.get(0).kind != 'TypeTest':
                return commands
            let test = branch.children.get(0)
            let name = test.children.get(0)
            let block = branch.children.get(1)
            let steps = block.children
            if (name.kind != 'Identifier' or steps.len() < 2 or steps.get(steps.len() - 1).kind != 'ReturnStatement' or
                self.count_effect_requests(commands, operation) != 2):
                return commands
            let stored = false
            for previous in output:
                if previous.kind == 'VariableDeclaration' and previous.value == name.value:
                    stored := true
            if not stored:
                return commands
            let yes = steps.get(0)
            let no = commands.get(index + 1)
            for declaration in [yes, no]:
                if declaration.kind != 'VariableDeclaration' or declaration.children.len() == 0:
                    return commands
                let value = declaration.children.get(declaration.children.len() - 1)
                if (value.kind != 'PerformExpression' or value.children.len() != 1 or self.effect_key(value.children.get(0)) != operation or
                    self.node_kind(value) != self.node_kind(declaration) or not self.suspension_type(self.node_kind(value))):
                    return commands
            let request = yes.children.get(yes.children.len() - 1)
            let answer = self.stage_binding(request, self.node_kind(request), output, placeholders)
            let rewritten: list[Node] = [...steps]
            rewritten.set(0, Node(yes.kind, yes.value, yes.token, [answer]))
            let body = Node(block.kind, block.value, block.token, rewritten)
            let arm = Node(branch.kind, branch.value, branch.token, [test, body])
            output.append(Node(choice.kind, choice.value, choice.token, [arm]))
            output.append(Node(no.kind, no.value, no.token, [answer]))
            for tail in (index + 2)..commands.len():
                output.append(commands.get(tail))
            return output
        return commands

    # Keep lambda creation lazy when a helper performs while selecting
    # the first argument. Only the request belongs to the entry frame.
    fn stage_choice_call(self, statement: Node, operation: string, output: list[Node], placeholders: list[string]) -> bool:
        if statement.children.len() != 1:
            return false
        let call = statement.children.get(0)
        if call.kind != 'CallExpression' or call.children.len() == 0 or call.children.get(0).kind != 'TernaryExpression':
            return false
        let choice = call.children.get(0)
        let test = choice.children.get(0)
        if test.kind != 'CallExpression' or test.children.len() != 1 or test.children.get(0).kind != 'Identifier':
            return false
        let info = self.kinds.get(key(test.kind, test.token, test.value))
        let helper = self.signatures.get(qualified(self.scope, test.value))
        if (info is not Annotation or info.reference_module != self.scope or info.reference_name != test.value or
            helper is not Signature or helper.parameters.len() != 1 or helper.asynchronous or helper.generics.names.len() != 0 or
            helper.body.len() != 1 or helper.return_type != 'bool' or self.has_precondition(helper)):
            return false
        let last = helper.body.get(0)
        if last.kind != 'ReturnStatement' or last.children.len() != 1:
            return false
        let check = last.children.get(0)
        if check.kind != 'LogicalExpression' or check.value not in ['==', '!='] or not self.stage_literal(check.children.get(1), {}):
            return false
        let request = check.children.get(0)
        if (request.kind != 'PerformExpression' or request.children.len() != 2 or request.children.get(0).kind != 'Identifier' or
            request.children.get(0).value != helper.parameters.get(0).value or self.effect_key(request.children.get(1)) != operation or
            self.node_kind(test.children.get(0)) != helper.parameter_types.get(0) or not self.suspension_type(self.node_kind(request))):
            return false
        let forwarded = Node(request.kind, request.value, request.token, [test.children.get(0), request.children.get(1)])
        let answer = self.stage_binding(forwarded, self.node_kind(request), output, placeholders)
        let condition = Node(check.kind, check.value, check.token, [answer, check.children.get(1)])
        let parts: list[Node] = [...call.children]
        parts.set(0, Node(choice.kind, choice.value, choice.token, [condition, choice.children.get(1), choice.children.get(2)]))
        output.append(Node(statement.kind, statement.value, statement.token, [Node(call.kind, call.value, call.token, parts)]))
        return true
