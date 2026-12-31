    fn coerce_constant(self, kind: string, value: ConstantValue, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if self.exhausted(depth):
            return Err(step_limit())
        if kind == value.kind or kind == value.proven_refinement or kind in ['', 'Unknown']:
            return Ok(value)
        let refinement = self.records.refinements.get(kind)
        if refinement is RefinementLayout:
            return self.prove_constant_refinement(refinement.node, refinement, value, depth + 1)
        let family = self.records.base(kind)
        let source = self.records.base(value.kind)
        let types = self.records.arguments(kind)
        if family == 'Result' and source == 'Result' and value.items.len() == 1:
            let index = value.variant == 'Ok' ? 0 : 1
            let payload = try self.coerce_constant(types.get(index), value.items.get(0), depth + 1)
            return Ok(ConstantValue(kind, items=[payload], variant=value.variant))
        if family == 'Option':
            let input = value
            if value.kind == 'none':
                return Ok(ConstantValue(kind))
            if source == 'Option' and not self.records.accepts(types.get(0), value.kind):
                if value.items.len() == 0:
                    return Ok(ConstantValue(kind))
                input := value.items.get(0)
            let payload = try self.coerce_constant(types.get(0), input, depth + 1)
            return Ok(ConstantValue(kind, items=[payload]))
        if family == 'Union':
            let input = source == 'Union' and value.items.len() == 1 ? value.items.get(0) : value
            let target = ''
            if types.contains(input.kind):
                target := input.kind
            else:
                for candidate in ['int32', 'int64', 'float32', 'float64']:
                    if types.contains(candidate) and self.records.accepts(candidate, input.kind):
                        target := candidate
                        break
                if target == '':
                    for candidate in types:
                        if self.records.accepts(candidate, input.kind):
                            target := candidate
                            break
            if target != '':
                let payload = try self.coerce_constant(target, input, depth + 1)
                return Ok(ConstantValue(kind, items=[payload]))
        if source == 'Union' or source == 'Option':
            return Err(ConstantProblem { message: `cannot convert comptime value '{value.kind}' to '{kind}'` })
        if self.records.class_layouts.contains(family) and self.records.accepts(kind, value.kind):
            return Ok(value)
        return constant_cast(kind, value)

    fn constant_payload(self, value: ConstantValue, kind: string) -> Option[ConstantValue]:
        if value.kind == kind or self.records.class_layouts.contains(self.records.base(kind)) and self.records.accepts(kind, value.kind):
            return value
        let family = self.records.base(value.kind)
        if family in ['Option', 'Union'] and value.items.len() == 1:
            return self.constant_payload(value.items.get(0), kind)
        return None

    fn constant_absent(self, value: ConstantValue) -> bool:
        return value.kind == 'none' or self.records.base(value.kind) == 'Option' and value.items.len() == 0

    fn constant_type_test_kind(self, node: Node, scope: ConstantScope) -> string:
        let target = node.children.get(1)
        let annotation = target
        if node.kind != 'TypeTest':
            if target.kind not in ['Identifier', 'ClassMemberAccess'] or scope.owner(target.value) is ConstantScope:
                return ''
            let part = target
            let name = target.value
            loop part.children.len() == 1 and part.children.get(0).kind == 'ClassMemberAccess':
                part := part.children.get(0)
                name := `{name}.{part.value}`
            if part.children.len() != 0:
                return ''
            annotation := Node('TypeAnnotation', name, target.token, [])
        return self.bound_annotation(annotation, scope)

    fn constant_type_test(self, node: Node, scope: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let value = try self.evaluate(node.children.get(0), scope, depth + 1)
        let kind = self.constant_type_test_kind(node, scope)
        if kind == '':
            return Err(unsupported(node))
        let matches = kind == 'none' ? self.constant_absent(value) : self.constant_payload(value, kind) is ConstantValue
        return Ok(boolean_value(matches != (node.value == 'is not')))

    fn narrow_constant_condition(self, node: Node, outer: ConstantScope, branch: ConstantScope, truth: bool) -> None:
        if node.kind == 'Parenthesized':
            self.narrow_constant_condition(node.children.get(0), outer, branch, truth)
        else if node.kind == 'UnaryExpression' and node.token.kind == 'NOT':
            self.narrow_constant_condition(node.children.get(0), outer, branch, not truth)
        else if node.kind == 'LogicalExpression' and (truth and node.token.kind == 'AND' or not truth and node.token.kind == 'OR'):
            for child in node.children:
                self.narrow_constant_condition(child, outer, branch, truth)
        else if (node.kind == 'TypeTest' or node.token.kind == 'IS') and truth != (node.value == 'is not'):
            let subject = node.children.get(0)
            if subject.kind != 'Identifier':
                return
            let value = outer.value(subject.value)
            let kind = self.constant_type_test_kind(node, outer)
            if value is ConstantValue and kind not in ['', 'none']:
                let payload = self.constant_payload(value, kind)
                if payload is ConstantValue:
                    branch.narrowed.set(subject.value, NarrowedConstant(value, payload))

    fn constant_membership(self, value: ConstantValue, container: ConstantValue, depth: int64) -> Result[bool, ConstantProblem]:
        if container.kind == 'string' and value.kind in ['string', 'char']:
            return Ok(container.text.contains(try constant_text(value)))
        let family = self.records.base(container.kind)
        if family in ['list', 'set', 'array', 'map']:
            let kind = self.records.arguments(container.kind).get(0)
            let key = try self.coerce_constant(kind, value, depth)
            return Ok((try self.hashed_index(container.items, key, family == 'map')) >= 0)
        return Err(ConstantProblem { message: `comptime membership does not support '{container.kind}' yet` })

    fn constant_try(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let result = try self.evaluate(node.children.get(0), locals, depth + 1)
        if self.records.base(result.kind) != 'Result' or result.items.len() != 1:
            return Err(unsupported(node))
        if result.variant == 'Ok':
            return Ok(result.items.get(0))
        self.propagated_result := result
        return Err(ConstantProblem { code: '@return-result', message: 'try would return an error outside a compile-time function' })

    fn run_constant_body(self, body: list[Node], locals: ConstantScope, depth: int64,
                         kind: string) -> Result[ConstantControl, ConstantProblem]:
        let evaluated = self.block(body, locals, depth, kind)
        let outcome: Result[ConstantControl, ConstantProblem] = match evaluated:
            Ok(control) => Ok(control)
            Err(fault) => self.catch_constant_return(fault, kind, depth)
        let completed = try outcome
        for clause in body:
            if clause.kind == 'ContractClause' and clause.value == 'ensures':
                let result = completed.value ?? ConstantValue('none')
                let scope = ConstantScope({'result': result}, locals, writable=false)
                try self.constant_condition(clause, scope, depth + 1, 'postcondition')
        return Ok(completed)

    fn catch_constant_return(self, fault: ConstantProblem, kind: string, depth: int64) -> Result[ConstantControl, ConstantProblem]:
        if fault.code != '@return-result':
            return Err(fault)
        let result = self.propagated_result
        self.propagated_result := None
        if result is not ConstantValue or self.records.base(kind) != 'Result':
            return Err(ConstantProblem { message: fault.message })
        return Ok(ConstantControl('return', try self.coerce_constant(kind, result, depth)))
