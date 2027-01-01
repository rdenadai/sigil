    fn literal_arithmetic(self, node: Node) -> bool:
        if node.kind in ['IntegerLiteral', 'FloatLiteral']:
            return true
        if node.kind == 'Parenthesized' or node.kind == 'UnaryExpression' and node.token.kind in ['+', '-']:
            return self.literal_arithmetic(node.children.get(0))
        return (node.kind == 'BinaryExpression' and node.token.kind in ['+', '-', '*', '/', '//', '%', '**'] and
                self.literal_arithmetic(node.children.get(0)) and self.literal_arithmetic(node.children.get(1)))

    fn binary_expression(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let wide = hint == 'float64' and self.literal_arithmetic(node) ? hint : ''
        let operator = node.token.kind
        # A literal expression is computed in the type of the other operand.
        let other: Option[ConstantValue] = None
        if literal_expression(node.children.get(0)) and not literal_expression(node.children.get(1)):
            other := try self.evaluate(node.children.get(1), locals, depth, wide)
        let left = try self.evaluate(node.children.get(0), locals, depth,
                                     other is ConstantValue and integer_type(other.kind) ? other.kind : wide)
        if operator == 'AND' and left.number == 0:
            return Ok(boolean_value(false))
        if operator == 'OR' and left.number != 0:
            return Ok(boolean_value(true))
        if operator == 'IS' and self.constant_type_test_kind(node, locals) != '':
            let matches = self.constant_payload(left, self.constant_type_test_kind(node, locals)) is ConstantValue
            return Ok(boolean_value(matches != (node.value == 'is not')))
        let rhs = locals
        if operator in ['AND', 'OR']:
            rhs := ConstantScope({}, locals)
            self.narrow_constant_condition(node.children.get(0), locals, rhs, operator == 'AND')
        let other_hint = literal_expression(node.children.get(1)) and integer_type(left.kind) ? left.kind : wide
        let right = other ?? (try self.evaluate(node.children.get(1), rhs, depth, other_hint))
        if operator in ['AND', 'OR']:
            return Ok(boolean_value(right.number != 0))
        if self.records.junction(left.kind) or self.records.junction(right.kind):
            return self.constant_binary_members(node, left, right, depth + 1, wide)
        if operator == 'IN' or node.value == 'not in':
            let contains = try self.constant_membership(left, right, depth)
            return Ok(boolean_value(contains != (node.value == 'not in')))
        if operator in ['IS', '==', '!='] and (left.kind == 'none' or right.kind == 'none'):
            let absent = self.constant_absent(left) and self.constant_absent(right)
            return Ok(boolean_value(absent != (operator == '!=' or node.value == 'is not')))
        if operator == 'IS':
            let family = self.records.base(left.kind)
            let same = left is right
            if not self.records.class_layouts.contains(family) and family not in ['array', 'list', 'set', 'map']:
                same := (try constant_binary('==', left, right)).number != 0
            return Ok(boolean_value(same != (node.value == 'is not')))
        return self.constant_operator(node, left, right, depth + 1, wide)

    # The operands have already been evaluated. Use locals so dispatching to a
    # user method or generated record function never repeats their effects.
    fn constant_operator(self, node: Node, left: ConstantValue, right: Option[ConstantValue],
                         depth: int64, hint: string = '') -> Result[ConstantValue, ConstantProblem]:
        let operator = node.token.kind
        let method = right is None and operator == '-' ? 'negate' : arithmetic_method(operator)
        if method != '' and (self.constant_class(left.kind) is ClassLayout or self.records.get(left.kind) is RecordLayout):
            let scope = ConstantScope({'.left': left})
            let args: list[Node] = []
            if right is ConstantValue:
                scope.values.set('.right', right)
                args.append(Node('Identifier', '.right', node.token, []))
            let owner = self.constant_class(left.kind)
            if owner is ClassLayout and self.records.has_core_method(left.kind, method):
                let invocation = Node('CallExpression', method, node.token, args)
                return self.constant_object_member(left, owner, invocation, scope, depth + 1, not left.frozen)
            let declared = self.records.record_arithmetic(left.kind, method)
            if declared is Signature:
                let operands = [Node('Identifier', '.left', node.token, []), ...args]
                let invocation = Node('CallExpression', declared.name, node.token, operands)
                return self.evaluate_signature(invocation, declared, scope, depth + 1, self.defining_module(declared, self.comptime_module))
        if right is ConstantValue:
            if operator in ['==', '!=']:
                # Compare each presence tag before looking at a payload.
                # An unwrapped operand represents a present value.
                let a = left
                let b = right
                loop self.records.base(a.kind) == 'Option' or self.records.base(b.kind) == 'Option':
                    let absent_left = self.constant_absent(a)
                    let absent_right = self.constant_absent(b)
                    if absent_left or absent_right:
                        return Ok(boolean_value((absent_left == absent_right) == (operator == '==')))
                    if self.records.base(a.kind) == 'Option':
                        a := a.items.get(0)
                    if self.records.base(b.kind) == 'Option':
                        b := b.items.get(0)
                let equal = try self.constant_equal(a, b, depth)
                return Ok(boolean_value(operator == '==' ? equal : not equal))
            return constant_binary(operator, left, right, hint)
        return constant_unary(operator, left)

    # Preserve the members for further operations. Conditions read the cached
    # reduction, including the empty identities any() = false and all() = true.
    fn constant_junction(self, mode: string, items: list[ConstantValue], hint: string = '') -> ConstantValue:
        let types: list[string] = []
        let truth = mode == 'all'
        for item in items:
            if not types.contains(item.kind):
                types.append(item.kind)
            truth := mode == 'all' ? truth and item.number != 0 : truth or item.number != 0
        let kind = self.records.base(hint) == mode ? hint : self.records.apply_type(mode, types)
        return ConstantValue(kind, truth ? 1 : 0, items=items)

    fn constant_unary_members(self, node: Node, value: ConstantValue, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        self.steps += 1
        if self.exhausted(depth):
            return Err(step_limit())
        if not self.records.junction(value.kind):
            return self.constant_operator(node, value, None, depth + 1)
        let items: list[ConstantValue] = []
        for member in value.items:
            items.append(try self.constant_unary_members(node, member, depth + 1))
        return Ok(self.constant_junction(self.records.base(value.kind), items))

    fn constant_binary_members(self, node: Node, left: ConstantValue, right: ConstantValue,
                               depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        self.steps += 1
        if self.exhausted(depth):
            return Err(step_limit())
        let first = self.records.junction(left.kind)
        let second = self.records.junction(right.kind)
        if not first and not second:
            if node.token.kind == 'IN' or node.value == 'not in':
                let contains = try self.constant_membership(left, right, depth)
                return Ok(boolean_value(contains != (node.value == 'not in')))
            return self.constant_operator(node, left, right, depth + 1, hint)
        let mode = self.records.base(first ? left.kind : right.kind)
        let items: list[ConstantValue] = []
        let lhs = first ? left.items : [left]
        let rhs = second ? right.items : [right]
        for a in lhs:
            for b in rhs:
                items.append(try self.constant_binary_members(node, a, b, depth + 1, hint))
        return Ok(self.constant_junction(mode, items))

    fn refinement_position(self, address: string, node: Node) -> string:
        let owner = self.modules.get(address)
        let filename = address == self.comptime_home ? self.home_filename : owner is ModuleExports ? owner.source_filename : ''
        if filename == '':
            return ''
        let parts = filename.split('/')
        let name = parts.get(parts.len() - 1)
        return `{name}:{node.token.line}:{node.token.column}`

    fn constant_refinement(self, node: Node, layout: RefinementLayout, caller: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let storage = refinement_storage(layout.kind)
        let source = try self.evaluate(node.children.get(0), caller, depth + 1, storage)
        return self.prove_constant_refinement(node, layout, source, depth)

    fn prove_constant_refinement(self, node: Node, layout: RefinementLayout, source: ConstantValue,
                                 depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let storage = refinement_storage(layout.kind)
        let value = try self.coerce_constant(storage, source, depth + 1)
        let checks = [layout]
        let parent = self.records.refinements.get(layout.parent)
        loop parent is RefinementLayout:
            checks.append(parent)
            parent := self.records.refinements.get(parent.parent)
        let index = checks.len()
        loop index > 0:
            index -= 1
            let part = checks.get(index)
            let predicate = part.predicate
            if predicate is not Signature:
                return Err(unsupported(node))
            let scope = ConstantScope({'value': value})
            let address = self.defining_module(predicate, self.comptime_module)
            let execution = try self.constant_call_body(predicate, scope, depth + 1, 'bool', address, false)
            let result = execution.value
            if result is not ConstantValue or result.kind != 'bool':
                return Err(unsupported(node))
            if result.number == 0:
                let failure = constant_failure(`contract violated: {layout.source_name} requires {part.clause}`)
                let at = self.refinement_position(address, part.node.children.get(1))
                let site = self.refinement_position(self.comptime_module, node)
                let note = at == '' or site == '' ? '' : `at {at}, value: {site}, blame: conversion`
                return Err(ConstantProblem { ...failure, note: note })
        # Do not attach the proof to aliases in the caller's environment.
        let proven = ConstantValue(storage, value.number, value.real, value.text, value.items, value.fields, value.variant, value.frozen)
        proven.proven_refinement := layout.kind
        return Ok(proven)

    fn function_call(self, node: Node, caller: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let name = node.value
        if node.kind == 'IndexedCall':
            if node.children.len() == 0:
                return Err(unsupported(node))
            let indexed = node.children.get(node.children.len() - 1)
            if indexed.kind != 'IndexExpression' or indexed.children.len() != 2:
                return Err(unsupported(node))
            let callee = indexed.children.get(0)
            if callee.kind != 'Identifier' or callee.children.len() != 0:
                return Err(unsupported(node))
            name := callee.value
        let callable_value = caller.value(name)
        if callable_value is ConstantValue:
            let slot = callable_value.closure_index
            if slot < 0 or slot >= self.closures.len():
                return Err(unsupported(node))
            let closure = self.closures.get(slot)
            let captured = closure.scope
            let types: map[string, string] = captured is ConstantScope ? captured.types : {}
            return self.evaluate_signature(node, closure.signature, caller, depth, closure.address,
                                           fixed=types, captured=captured)
        let signature = self.constant_module_function(name, self.comptime_module)
        if signature is Signature:
            return self.evaluate_signature(node, signature, caller, depth, self.defining_module(signature, self.comptime_module))
        if node.kind == 'CallExpression' and node.children.len() == 1:
            let layout = self.records.named_refinement(name)
            if layout is RefinementLayout:
                return self.constant_refinement(node, layout, caller, depth)
        if name == 'len' and node.kind == 'CallExpression' and node.children.len() == 1:
            let value = try self.evaluate(node.children.get(0), caller, depth)
            return Ok(ConstantValue('int64', self.length(value)))
        if name in ['print', 'input', 'read_line']:
            return Err(effectful())
        return Err(ConstantProblem { message: `cannot evaluate '{name}' at compile time` })

    fn branch_statement(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantControl, ConstantProblem]:
        for branch in node.children:
            if branch.kind == 'ElseStatement':
                return self.block(branch.children, ConstantScope({}, locals), depth + 1, hint)
            let condition = try self.evaluate(branch.children.get(0), locals, depth + 1)
            if condition.number != 0:
                let selected = ConstantScope({}, locals)
                self.narrow_constant_condition(branch.children.get(0), locals, selected, true)
                return self.block(branch.children.get(1).children, selected, depth + 1, hint)
        return Ok(ConstantControl())

    fn store_local(self, node: Node, locals: ConstantScope, depth: int64) -> Result[None, ConstantProblem]:
        let size = node.children.len()
        if size == 0 or node.children.get(size - 1).kind == 'TypeAnnotation':
            return Err(unsupported(node))
        let kind = ''
        if size == 2:
            kind := self.bound_annotation(node.children.get(0), locals)
            if kind == '':
                return Err(unsupported(node))
        let value = try self.evaluate(node.children.get(size - 1), locals, depth, kind)
        locals.values.set(node.value, kind == '' ? value : try self.coerce_constant(kind, value, depth))
        return Ok(None)

    fn unpack_local(self, node: Node, locals: ConstantScope, depth: int64) -> Result[None, ConstantProblem]:
        let source = try self.evaluate(node.children.get(0), locals, depth + 1)
        let pattern = node.children.get(1)
        let bindings = ConstantScope({}, locals)
        if not (try self.matches_pattern(pattern, source, bindings, depth + 1)):
            return Err(unsupported(pattern))
        if node.kind == 'DestructuringDeclaration':
            for name, item in bindings.values:
                locals.values.set(name, item)
            return Ok(None)
        # Capture all targets and conversions before the first write. This
        # preserves parallel assignment even when the RHS reads the targets.
        let owners: map[string, ConstantScope] = {}
        let converted: map[string, ConstantValue] = {}
        for name, item in bindings.values:
            let scope = locals.owner(name)
            if scope is not ConstantScope or not scope.writable:
                return Err(ConstantProblem { code: 'E0406', message: `comptime cannot change '{name}' outside the called function` })
            let before = scope.value(name)
            if before is not ConstantValue:
                return Err(unknown_value(name))
            owners.set(name, scope)
            converted.set(name, try self.coerce_constant(before.kind, item, depth + 1))
        for name, item in converted:
            let scope = owners.get(name)
            if scope is ConstantScope:
                scope.values.set(name, item)
        return Ok(None)

    fn assign_local(self, node: Node, locals: ConstantScope, depth: int64) -> Result[None, ConstantProblem]:
        let target = node.children.get(0)
        if target.kind != 'Identifier':
            return self.constant_object_assignment(node, target, locals, depth + 1)
        let scope = locals.owner(target.value)
        if scope is not ConstantScope or not scope.writable:
            return Err(ConstantProblem { code: 'E0406', message: `comptime cannot change '{target.value}' outside the called function` })
        let before = scope.value(target.value)
        if before is not ConstantValue:
            return Err(unknown_value(target.value))
        let right = try self.evaluate(node.children.get(1), locals, depth)
        let operator = node.token.kind
        let changed = (operator in ['=', ':='] ? right :
            try constant_binary(operator.slice(0, operator.len() - 1), before, right))
        scope.values.set(target.value, try self.coerce_constant(before.kind, changed, depth))
        return Ok(None)

    fn loop_statement(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantControl, ConstantProblem]:
        let condition = node.children.get(0).children
        let body = node.children.get(1).children
        loop not self.exhausted(depth + 1):
            self.steps += 1
            if condition.len() > 0:
                let test = try self.evaluate(condition.get(0), locals, depth)
                if test.number == 0:
                    return Ok(ConstantControl())
            let control = try self.block(body, ConstantScope({}, locals), depth, hint)
            if control.kind == 'return':
                return Ok(control)
            if control.kind == 'break':
                return Ok(ConstantControl())
        return Err(step_limit())

    fn range_bounds(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantRange, ConstantProblem]:
        let inline_range = node.kind == 'RangeExpression'
        let called = node.kind == 'CallExpression' and node.value == 'range' and self.constant_module_function('range', self.comptime_module) is None
        let count = node.children.len()
        if (not inline_range and not called) or count < 1 or count > 3:
            return Err(unsupported(node))
        let first = (count == 1 ? ConstantValue('int32', 0) :
            try self.evaluate(node.children.get(0), locals, depth))
        let last = try self.evaluate(node.children.get(count == 1 ? 0 : 1), locals, depth)
        let step: int64 = inline_range and first.number > last.number ? -1 : 1
        if count == 3:
            let written = try self.evaluate(node.children.get(2), locals, depth)
            step := written.number
        if step == 0:
            return Err(constant_failure('zero step'))
        let kind = first.kind == 'int64' or last.kind == 'int64' ? 'int64' : 'int32'
        return Ok(ConstantRange { first: first.number, last: last.number, step: step, kind: kind,
                                  inclusive: inline_range and node.value == '..=' })

    # A range whose entire body appends one scalar literal has no
    # per-iteration inputs. Run the first iteration through the normal
    # evaluator, including writability, freezing and numeric coercion.
    fn repeated_append(self, body: list[Node], name: string, locals: ConstantScope) -> Option[ConstantValue]:
        if self.cpu_budget is None or body.len() != 1:
            return None
        let call = body.get(0)
        if call.kind != 'ClassMemberAccess' or call.value == name or call.children.len() != 1:
            return None
        let method = call.children.get(0)
        if method.kind != 'CallExpression' or method.value != 'append' or method.children.len() != 1:
            return None
        if method.children.get(0).kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'CharLiteral', 'ByteLiteral', 'StringLiteral']:
            return None
        let target = locals.value(call.value)
        if target is not ConstantValue or self.records.base(target.kind) != 'list':
            return None
        let elements = self.records.arguments(target.kind)
        if elements.len() != 1:
            return None
        let element = elements.get(0)
        if element in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'char', 'byte', 'string']:
            return target
        return None

    fn for_statement(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantControl, ConstantProblem]:
        let bindings = node.children.get(0).children
        if bindings.len() != 1 or bindings.get(0).kind not in ['IdentifierPattern', 'WildcardPattern']:
            return Err(unsupported(node))
        let iterable = node.children.get(1)
        let body = node.children.get(2).children
        let name = bindings.get(0).value
        if iterable.kind != 'RangeExpression' and (iterable.kind != 'CallExpression' or iterable.value != 'range' or self.constant_module_function('range', self.comptime_module) is not None):
            let values = try self.evaluate(iterable, locals, depth)
            return self.for_values(values, body, name, locals, depth, hint, iterable)
        let bounds = try self.range_bounds(iterable, locals, depth)
        let next = bounds.first
        let target = self.repeated_append(body, name, locals)
        let repeated: Option[ConstantValue] = None
        let cost: int64 = 0
        loop not self.exhausted(depth + 1):
            self.steps += 1
            let done = bounds.step > 0 ? next > bounds.last : next < bounds.last
            if done or not bounds.inclusive and next == bounds.last:
                return Ok(ConstantControl())
            if target is ConstantValue and repeated is ConstantValue:
                target.items.append(repeated)
                target.revision += 1
                self.steps += cost
                if next == bounds.last:
                    return Ok(ConstantControl())
            else:
                let start = self.steps
                let iteration = ConstantScope({}, locals)
                iteration.values.set(name, ConstantValue(bounds.kind, next))
                let control = try self.block(body, iteration, depth, hint)
                if control.kind == 'return':
                    return Ok(control)
                if control.kind == 'break' or next == bounds.last:
                    return Ok(ConstantControl())
                if target is ConstantValue:
                    repeated := target.items.get(target.items.len() - 1)
                    cost := self.steps - start
            if ((bounds.step > 0 and next > int64.highest() - bounds.step) or
                (bounds.step < 0 and next < int64.lowest() - bounds.step)):
                return Ok(ConstantControl())
            next += bounds.step
        return Err(step_limit())

    fn for_values(self, source: ConstantValue, body: list[Node], name: string, locals: ConstantScope,
                  depth: int64, hint: string, site: Node) -> Result[ConstantControl, ConstantProblem]:
        let values: list[ConstantValue] = []
        if source.kind == 'string':
            for character in source.text:
                values.append(ConstantValue('char', int64(character)))
        else if self.records.base(source.kind) in ['list', 'array', 'tuple', 'set']:
            for value in source.items:
                values.append(value)
        else:
            return Err(unsupported(site))
        let revision = source.revision
        for value in values:
            self.steps += 1
            if self.exhausted(depth):
                return Err(step_limit())
            let iteration = ConstantScope({}, locals)
            iteration.values.set(name, value)
            let control = try self.block(body, iteration, depth, hint)
            if control.kind == 'return':
                return Ok(control)
            if control.kind == 'break':
                break
            if source.revision != revision:
                return Err(constant_failure('collection changed during iteration'))
        return Ok(ConstantControl())

    fn block(self, body: list[Node], locals: ConstantScope, depth: int64, hint: string = '') -> Result[ConstantControl, ConstantProblem]:
        for statement in body:
            self.steps += 1
            if self.exhausted(depth):
                return Err(step_limit())
            if statement.kind == 'ContractClause':
                if statement.value == 'requires':
                    try self.constant_condition(statement, locals, depth + 1, 'precondition')
                else if statement.value != 'ensures':
                    return Err(unsupported(statement))
                continue
            if statement.kind == 'ReturnStatement' and statement.value in ['@handler.resume', '@handler.abort']:
                let payload = ConstantValue('none')
                if statement.children.len() != 0:
                    payload := try self.evaluate(statement.children.get(0), locals, depth + 1,
                                                 statement.value == '@handler.resume' ? hint : '')
                return Ok(ConstantControl(statement.value, payload))
            if statement.kind == 'ReturnStatement' and statement.children.len() == 1:
                let routine = self.tail_function
                if routine is Signature:
                    return self.constant_return(statement.children.get(0), locals, depth + 1, hint, routine)
                let value = try self.evaluate(statement.children.get(0), locals, depth + 1, hint)
                return Ok(ConstantControl('return', value))
            if statement.kind == 'ReturnStatement' and statement.children.len() == 0:
                return Ok(ConstantControl('return', ConstantValue('none')))
            if statement.kind in ['BreakStatement', 'ContinueStatement']:
                return Ok(ConstantControl(statement.token.kind.lower()))
            if statement.kind == 'FunctionDeclaration':
                let routine = try self.local_callable(statement, locals, '')
                locals.values.set(statement.value, routine)
            else if statement.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                try self.store_local(statement, locals, depth + 1)
            else if statement.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
                try self.unpack_local(statement, locals, depth + 1)
            else if statement.kind == 'AssignmentExpression':
                try self.assign_local(statement, locals, depth + 1)
            else if statement.kind == 'ConditionalStatement':
                let control = try self.branch_statement(statement, locals, depth + 1, hint)
                if control.kind != '':
                    return Ok(control)
            else if statement.kind == 'LoopStatement':
                let control = try self.loop_statement(statement, locals, depth + 1, hint)
                if control.kind != '':
                    return Ok(control)
            else if statement.kind == 'ForStatement':
                let control = try self.for_statement(statement, locals, depth + 1, hint)
                if control.kind != '':
                    return Ok(control)
            else if statement.kind == 'AssertStatement':
                let condition = try self.evaluate(statement.children.get(0), locals, depth + 1)
                if condition.number == 0:
                    return Err(constant_failure('assertion failed'))
            else if statement.kind == 'UnaryExpression' and statement.token.kind in ['++', '--']:
                let _ = try self.evaluate(statement, locals, depth + 1)
            else if statement.kind in ['PipeExpression', 'CallExpression', 'IndexedCall', 'ClassMemberAccess', 'ReceiverMember', 'SafeMemberExpression',
                                          'MatchStatement', 'TryExpression']:
                let _ = try self.evaluate(statement, locals, depth + 1)
            else:
                return Err(unsupported(statement))
        return Ok(ConstantControl())
