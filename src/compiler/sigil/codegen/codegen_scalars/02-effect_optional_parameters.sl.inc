
    # A concrete constructor establishes both the class and the presence
    # of the optional receiver. Bind its method defaults in parameter order
    # so later requests can use each earlier answer independently.
    fn expose_optional_parameters(self, commands: list[Node], operation: string, placeholders: list[string],
                                  routine: Signature, invocation: Node) -> list[Node]:
        if (commands.len() != 1 or invocation.kind != 'CallExpression' or
            commands.get(0).kind != 'ReturnStatement' or commands.get(0).children.len() != 1):
            return commands
        let step = commands.get(0)
        let returned = step.children.get(0)
        let safe = returned.kind == 'CoalesceExpression' ? returned.children.get(0) : returned
        if safe.kind != 'SafeMemberExpression' or safe.children.get(0).kind != 'Identifier':
            return commands
        let receiver = safe.children.get(0)
        let site = routine.parameter_index(receiver.value)
        let member = safe.children.get(1)
        if site < 0 or site >= invocation.children.len() or member.kind != 'CallExpression':
            return commands
        let original = invocation.children.get(site)
        let kind = option_part(routine.parameter_types.get(site))
        if original.kind != 'CallExpression' or self.node_kind(original) != kind:
            return commands
        let info = self.kinds.get(key(original.kind, original.token, original.value))
        let layout = self.layouts.object_layout(kind)
        if (info is not Annotation or info.reference_module != '@new' or layout is not LoweredClass or
            layout.bindings.len() != 0):
            return commands
        let declared = layout.method(member.value)
        if declared is not ClassMethod or declared.is_static:
            return commands
        let method = declared.signature
        if (method.asynchronous or method.generics.names.len() != 0 or method.measure_group != '' or
            method.module_name != self.scope or leading_contracts(method.body).len() != 0):
            return commands
        let pending: list[Node] = []
        let values: list[Node] = []
        let names: map[string, Node] = {}
        if member.children.len() == 1:
            let spread = member.children.get(0)
            if spread.kind != 'SpreadExpression' or spread.children.len() != 1:
                return commands
            let call = spread.children.get(0)
            let helper = self.signatures.get(qualified(self.scope, call.value))
            if (call.kind != 'CallExpression' or call.children.len() != 0 or helper is not Signature or
                helper.parameters.len() != 0 or helper.asynchronous or helper.generics.names.len() != 0 or
                helper.body.len() != 1 or helper.body.get(0).kind != 'ReturnStatement' or helper.body.get(0).children.len() != 1):
                return commands
            let tuple_value = helper.body.get(0).children.get(0)
            if tuple_value.kind != 'TupleLiteral' or tuple_value.children.len() > method.parameters.len():
                return commands
            for field in tuple_value.children:
                let index = values.len()
                let target = method.parameter_types.get(index)
                if (target != self.node_kind(field) or not self.suspension_type(target) or
                    not self.stage_literal(field, {}) and (field.kind != 'PerformExpression' or field.children.len() != 1 or
                    self.effect_key(field.children.get(0)) != operation)):
                    return commands
                let held = self.stage_binding(field, target, pending, placeholders)
                names.set(method.parameters.get(index).value, held)
                values.append(held)
        else if member.children.len() != 0:
            return commands
        let body_request = method.parameters.len() == 0 and method.body.len() == 1 and method.body.get(0).kind == 'ReturnStatement'
        let count = body_request ? 1 : method.parameters.len()
        for index in values.len()..count:
            let source = body_request ? method.body.get(0) : method.parameters.get(index)
            if source.children.len() != (body_request ? 1 : 2):
                return commands
            let request = source.children.get(source.children.len() - 1)
            let target = body_request ? method.return_type : method.parameter_types.get(index)
            if (request.kind != 'PerformExpression' or request.children.len() > 2 or
                self.effect_key(request.children.get(request.children.len() - 1)) != operation or
                not self.suspension_type(target) or self.node_kind(request) != target):
                return commands
            if request.children.len() == 2:
                let arg = request.children.get(0)
                let prior = names.get(arg.value)
                if arg.kind == 'Identifier' and prior is Node:
                    arg := prior
                else if (arg.kind == 'ClassMemberAccess' and arg.value == 'self' and arg.children.len() == 1 and
                    arg.children.get(0).kind == 'ClassMemberAccess' and arg.children.get(0).children.len() == 0):
                    let read = self.staged_member(Node('Identifier', receiver.value, safe.token, []), kind, placeholders)
                    let held = self.stage_binding(read, kind, pending, placeholders)
                    let access = Node(arg.kind, held.value, arg.token, arg.children)
                    arg := self.staged_member(access, self.node_kind(arg), placeholders)
                else if not self.stage_literal(arg, {}):
                    return commands
                request := Node(request.kind, request.value, request.token, [arg, request.children.get(1)])
            let held = self.stage_binding(request, target, pending, placeholders)
            if not body_request:
                names.set(source.value, held)
            values.append(held)
        if self.count_effect_requests(pending, operation) == 0:
            return commands
        let applied = Node(member.kind, member.value, member.token, values)
        let result = Node(safe.kind, safe.value, safe.token, [receiver, applied])
        if body_request:
            if self.node_kind(returned) != method.return_type:
                return commands
            result := values.get(0)
        else if returned.kind == 'CoalesceExpression':
            result := Node(returned.kind, returned.value, returned.token, [result, returned.children.get(1)])
        pending.append(Node(step.kind, step.value, step.token, [result]))
        return pending

    fn option_test(self, source: Node, present: bool, placeholders: list[string]) -> Node:
        let absent = Node('NoneLiteral', 'None', source.token, [])
        let wildcard = Node('WildcardPattern', '', source.token, [])
        let yes = Node('BooleanLiteral', 'true', source.token, [])
        let no = Node('BooleanLiteral', 'false', source.token, [])
        let check = Node('MatchExpression', '@match.gate', source.token, [
            source, Node('MatchArm', '', source.token, [absent, present ? no : yes]),
            Node('MatchArm', '', source.token, [wildcard, present ? yes : no])])
        return self.staged_member(check, 'bool', placeholders)

    # Both arms of a coalescing optional method may select the same
    # operation. Dispatch once after pattern success; a literal fallback
    # instead needs the additional receiver presence test.
    fn optional_match_requests(self, step: Node, operation: string, pending: list[Node], placeholders: list[string]) -> bool:
        if step.kind != 'ReturnStatement' or step.children.len() != 1:
            return false
        let expr = step.children.get(0)
        if expr.kind != 'MatchExpression' or expr.children.len() != 3:
            return false
        let source = expr.children.get(0)
        let arm = expr.children.get(1)
        if (source.kind != 'Identifier' or list_element(self.node_kind(source)) == '' or
            arm.children.len() != 2 or arm.children.get(0).kind != 'ListPattern'):
            return false
        let action = arm.children.get(1)
        if action.kind != 'CoalesceExpression':
            return false
        let safe = action.children.get(0)
        let fallback = action.children.get(1)
        if safe.kind != 'SafeMemberExpression' or safe.children.get(0).kind != 'Identifier':
            return false
        let receiver = safe.children.get(0)
        let call = safe.children.get(1)
        if call.kind != 'CallExpression' or call.children.len() != 1 or option_part(self.node_kind(call)) != '':
            return false
        let argument = call.children.get(0)
        let request = argument.kind == 'BinaryExpression' ? argument.children.get(0) : argument
        let shared = fallback.kind == 'PerformExpression' and fallback.children.len() == 1 and self.effect_key(fallback.children.get(0)) == operation
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or self.effect_key(request.children.get(0)) != operation or
            not shared and fallback.kind != 'IntegerLiteral' or self.count_effect_requests([expr], operation) != (shared ? 2 : 1)):
            return false
        let snapshot = Node('EffectListSnapshot', '', source.token, [source])
        let held = self.stage_binding(snapshot, self.node_kind(source), pending, placeholders)
        let accepted = shared ? Node('BooleanLiteral', 'true', arm.token, []) : self.option_test(receiver, true, placeholders)
        let rejected = Node('BooleanLiteral', 'false', arm.token, [])
        let wildcard = Node('WildcardPattern', '', arm.token, [])
        let check = Node('MatchExpression', '@match.gate', expr.token, [
            held, Node('MatchArm', '', arm.token, [arm.children.get(0), accepted]),
            Node('MatchArm', '', arm.token, [wildcard, rejected])])
        let _ = self.stage_binding(self.staged_member(check, 'bool', placeholders), 'bool', pending, placeholders)
        let answer = self.gated_answer(request, pending, placeholders)
        let replacement = self.replace_literal_answer(arm, {operation: answer})
        let resumed = Node(expr.kind, expr.value, expr.token, [held, replacement, expr.children.get(2)])
        pending.append(Node(step.kind, step.value, step.token, [resumed]))
        return true

    fn coalesced_reply(self, step: Node, operation: string, pending: list[Node], placeholders: list[string]) -> bool:
        if step.kind not in ['VariableDeclaration', 'DestructuringDeclaration'] or step.children.len() == 0:
            return false
        let index = step.kind == 'DestructuringDeclaration' ? 0 : step.children.len() - 1
        let expr = step.children.get(index)
        if expr.kind != 'CoalesceExpression' or expr.children.get(0).kind != 'Identifier':
            return false
        let value = expr.children.get(1)
        if (value.kind not in ['BinaryExpression', 'TupleLiteral'] or value.children.len() != 2 or
            not self.stage_literal(value.children.get(0), {})):
            return false
        let request = value.children.get(1)
        if request.kind != 'PerformExpression' or request.children.len() != 1 or self.effect_key(request.children.get(0)) != operation:
            return false
        let gate = self.option_test(expr.children.get(0), false, placeholders)
        let _ = self.stage_binding(gate, 'bool', pending, placeholders)
        let answer = self.gated_answer(request, pending, placeholders)
        pending.append(self.replace_literal_answer(step, {operation: answer}))
        return true

    # Record rest keeps the unmentioned fields by name. Reading one for
    # an optional fallback only needs that field in the entry frame. The
    # remainder still performs the regular destructuring for later uses.
    fn project_record_choice(self, step: Node, next_step: Node, operation: string, pending: list[Node],
                             placeholders: list[string]) -> bool:
        let source = step.children.get(0)
        let pattern = step.children.get(1)
        if (source.kind != 'Identifier' or self.layouts.record_layout(self.node_kind(source)) is not LoweredRecord or
            pattern.kind != 'StructPattern' or pattern.children.len() == 0 or
            next_step.kind != 'VariableDeclaration' or next_step.children.len() == 0):
            return false
        let rest = pattern.children.get(pattern.children.len() - 1)
        let last = next_step.children.len() - 1
        let choice = next_step.children.get(last)
        if rest.kind != 'RestPattern' or choice.kind != 'CoalesceExpression':
            return false
        let access = choice.children.get(0)
        let fallback = choice.children.get(1)
        if (access.kind != 'ClassMemberAccess' or access.value != rest.value or access.children.len() != 1 or
            access.children.get(0).kind != 'ClassMemberAccess' or access.children.get(0).children.len() != 0 or
            fallback.kind != 'PerformExpression' or fallback.children.len() != 1 or
            self.effect_key(fallback.children.get(0)) != operation or option_part(self.node_kind(access)) == ''):
            return false
        let read = Node(access.kind, source.value, access.token, access.children)
        let field = self.staged_member(read, self.node_kind(access), placeholders)
        let value = self.stage_binding(Node('EffectWriteInput', '', read.token, [field]), self.node_kind(access), pending, placeholders)
        let fields: list[Node] = [...next_step.children]
        fields.set(last, Node(choice.kind, choice.value, choice.token, [value, fallback]))
        pending.append(Node(next_step.kind, next_step.value, next_step.token, fields))
        pending.append(step)
        return true
