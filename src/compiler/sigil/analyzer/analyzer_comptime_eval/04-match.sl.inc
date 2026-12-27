    fn match_arm(self, node: Node, subject: ConstantValue, index: int64, locals: ConstantScope,
                 depth: int64) -> Result[Option[ConstantScope], ConstantProblem]:
        let arm = node.children.get(index)
        let scope = ConstantScope({}, locals)
        if not (try self.matches_pattern(arm.children.get(0), subject, scope, depth)):
            return Ok(None)
        if arm.children.len() == 3:
            let guard = try self.evaluate(arm.children.get(1), scope, depth + 1)
            if guard.kind != 'bool':
                return Err(unsupported(arm.children.get(1)))
            if guard.number == 0:
                return Ok(None)
        return Ok(scope)

    fn evaluate_match(self, node: Node, locals: ConstantScope, depth: int64,
                      hint: string) -> Result[ConstantValue, ConstantProblem]:
        let subject = try self.evaluate(node.children.get(0), locals, depth + 1)
        for index in 1..node.children.len():
            let selected = try self.match_arm(node, subject, index, locals, depth + 1)
            if selected is ConstantScope:
                let arm = node.children.get(index)
                return self.evaluate(arm.children.get(arm.children.len() - 1), selected, depth + 1, hint)
        if node.kind == 'MatchStatement':
            return Ok(ConstantValue('none'))
        return Err(constant_failure('no match arm selected'))

    fn matches_pattern(self, pattern: Node, value: ConstantValue, scope: ConstantScope,
                       depth: int64) -> Result[bool, ConstantProblem]:
        self.steps += 1
        if self.steps > MAX_STEPS or depth > MAX_DEPTH:
            return Err(step_limit())
        let kind = pattern.kind
        if kind == 'WildcardPattern':
            return Ok(true)
        let family = self.records.base(value.kind)
        if family == 'Option' and kind in ['IdentifierPattern', 'StructPattern', 'BareStructPattern']:
            let enumeration = self.records.enum_type(self.records.arguments(value.kind).get(0))
            if enumeration is EnumLayout:
                let names = pattern.value.split('.')
                if enumeration.records.contains(names.get(names.len() - 1)):
                    if value.items.len() == 0:
                        return Ok(false)
                    return self.matches_pattern(pattern, value.items.get(0), scope, depth + 1)
        if kind in ['IdentifierPattern', 'ShorthandPattern']:
            let enumeration = self.records.enum_type(value.kind)
            if kind == 'IdentifierPattern' and enumeration is EnumLayout and enumeration.records.contains(pattern.value):
                return Ok(value.variant == pattern.value)
            scope.values.set(pattern.value, value)
            return Ok(true)
        if kind == 'BindingPattern':
            if not (try self.matches_pattern(pattern.children.get(0), value, scope, depth + 1)):
                return Ok(false)
            scope.values.set(pattern.value, value)
            return Ok(true)
        if kind == 'OrPattern':
            for alternative in pattern.children:
                let candidate = ConstantScope({}, scope)
                if try self.matches_pattern(alternative, value, candidate, depth + 1):
                    for name, bound in candidate.values:
                        scope.values.set(name, bound)
                    return Ok(true)
            return Ok(false)
        if kind == 'ResultPattern':
            if family != 'Result' or value.variant != pattern.value or value.items.len() != 1:
                return Ok(false)
            return self.matches_pattern(pattern.children.get(0), value.items.get(0), scope, depth + 1)
        if kind == 'NoneLiteral':
            return Ok(value.kind == 'none' or family == 'Option' and value.items.len() == 0)
        if kind == 'TypePattern':
            let wanted = match self.records.annotation(pattern.children.get(1)):
                Ok(kind) => kind
                Err(_) => ''
            if wanted == '':
                return Err(unsupported(pattern))
            let selected = value
            if family == 'Option' and wanted != value.kind:
                if value.items.len() == 0:
                    return Ok(false)
                selected := value.items.get(0)
            if wanted != selected.kind:
                return Ok(false)
            return self.matches_pattern(pattern.children.get(0), selected, scope, depth + 1)
        if kind in ['ListPattern', 'TuplePattern']:
            return self.matches_sequence(pattern, value, scope, depth + 1, family)
        if kind in ['StructPattern', 'BareStructPattern']:
            return self.matches_struct(pattern, value, scope, depth + 1)
        if kind == 'RangePattern':
            let low = try self.evaluate(pattern.children.get(0), scope, depth + 1, value.kind)
            let first = try constant_binary('>=', value, low)
            if first.number == 0:
                return Ok(false)
            let high = try self.evaluate(pattern.children.get(1), scope, depth + 1, value.kind)
            let last = try constant_binary(pattern.value == '..=' ? '<=' : '<', value, high)
            return Ok(last.number != 0)
        if kind in ['StringLiteral', 'CharLiteral', 'ByteLiteral', 'BooleanLiteral', 'IntegerLiteral', 'FloatLiteral', 'UnaryExpression']:
            let expected = try self.evaluate(pattern, scope, depth + 1, value.kind)
            let same = try constant_binary('==', value, expected)
            return Ok(same.number != 0)
        return Err(unsupported(pattern))

    fn matches_sequence(self, pattern: Node, value: ConstantValue, scope: ConstantScope,
                        depth: int64, family: string) -> Result[bool, ConstantProblem]:
        if family != (pattern.kind == 'ListPattern' ? 'list' : 'tuple'):
            return Ok(false)
        let length = pattern.children.len()
        let has_rest = length > 0 and pattern.children.get(length - 1).kind == 'RestPattern'
        let prefix = has_rest ? length - 1 : length
        if value.items.len() < prefix or not has_rest and value.items.len() != prefix:
            return Ok(false)
        for index in 0..prefix:
            if not (try self.matches_pattern(pattern.children.get(index), value.items.get(index), scope, depth + 1)):
                return Ok(false)
        if has_rest:
            let rest = pattern.children.get(prefix)
            if rest.value != '_':
                let items: list[ConstantValue] = []
                let types: list[string] = []
                for index in prefix..value.items.len():
                    self.steps += 1
                    if self.steps > MAX_STEPS:
                        return Err(step_limit())
                    let item = value.items.get(index)
                    items.append(item)
                    if family == 'tuple':
                        types.append(item.kind)
                let rest_kind = family == 'list' ? value.kind : self.records.apply_type(family, types)
                scope.values.set(rest.value, ConstantValue(rest_kind, items=items))
        return Ok(true)

    fn matches_struct(self, pattern: Node, value: ConstantValue, scope: ConstantScope,
                      depth: int64) -> Result[bool, ConstantProblem]:
        let names = pattern.value.split('.')
        if value.variant != '':
            if names.get(names.len() - 1) != value.variant:
                return Ok(false)
        else:
            let declared = self.records.get(pattern.value)
            if declared is not RecordLayout or self.records.base(value.kind) != declared.name:
                return Ok(false)
        for field in pattern.children:
            if field.kind == 'RestPattern':
                if field.value != '_':
                    return Err(unsupported(field))
                continue
            let position: int64 = -1
            for index in 0..value.fields.len():
                if value.fields.get(index) == field.value:
                    position := index
                    break
            if position < 0:
                return Ok(false)
            if not (try self.matches_pattern(field.children.get(0), value.items.get(position), scope, depth + 1)):
                return Ok(false)
        return Ok(true)

    fn result_literal(self, node: Node, locals: ConstantScope, depth: int64,
                      hint: string) -> Result[ConstantValue, ConstantProblem]:
        let part = node.value == 'Ok' ? 0 : 1
        let known = self.records.base(hint) == 'Result'
        let expected = known ? self.records.arguments(hint).get(part) : ''
        let value = try self.evaluate(node.children.get(0), locals, depth, expected)
        let payload = expected == '' ? value : try constant_cast(expected, value)
        let types = part == 0 ? [payload.kind, 'Unknown'] : ['Unknown', payload.kind]
        let kind = known ? hint : self.records.apply_type('Result', types)
        return Ok(ConstantValue(kind, items=[payload], variant=node.value))
