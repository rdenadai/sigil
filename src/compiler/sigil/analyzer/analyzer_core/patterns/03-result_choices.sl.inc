    fn check_result_payload(self, constructor: string, value: Node, actual: string, required: string,
                            note: string = '') -> bool:
        let placed = self.record_numeric_literal(required, actual, value)
        if required == 'int8' and not self.fits_narrow_literal(required, value):
            return false
        if required == 'sigil_module_3_std_8_language_4_core___Error':
            let reason = self.records.value_conformance(placed, required, self.active_generics)
            if reason != '':
                self.error(value.token, 'E0305', reason)
                return false
        else if not self.can_store(required, placed, value):
            self.error(value.token, 'E0307', `{constructor} payload {placed} is not assignable to {required}`, note=note)
            return false
        return true

    fn needs_variant_context(self, node: Node) -> bool:
        if node.kind != 'RecordLiteral' or not node.value.contains('.'):
            return false
        for field in node.children:
            if field.kind == 'NamedArgument' and self.needs_collection_context(field.children.get(0)):
                return true
        return false

    fn infer_call_argument(self, template: string, actual: string, fixed: map[string, string], bindings: map[string, string]) -> string:
        let family = self.records.base(template)
        if family == 'Option' and actual != 'none' and self.records.base(actual) != 'Option':
            let payload = self.records.arguments(template).get(0)
            # A plain argument only decides a bare Option[T] if neither
            # the other parameters nor the expected result determine T.
            # specialize_call revisits these in its missing-parameter pass.
            if payload.starts_with('$') and self.records.base(payload) == payload:
                return ''
            return self.records.infer(payload, actual, fixed, bindings)
        if family == 'Union':
            # Substitution can reorder members. Compare the resolved union
            # before pairing generic arguments by position.
            let placed = self.records.substitute(template, bindings)
            if not placed.contains('$') and self.records.accepts(placed, actual):
                return ''
        return self.records.infer(template, actual, fixed, bindings)

    fn unplaced_variant(self, value: Node) -> bool:
        if value.kind != 'ClassMemberAccess' or value.children.len() != 1:
            return false
        let owner = self.records.enum_type(value.value)
        if owner is not EnumLayout or owner.generics.names.len() == 0:
            return false
        let member = value.children.get(0)
        return member.children.len() == 0 and owner.records.contains(member.value)

    # Infer the missing arguments of sibling variants without evaluating
    # their operands again. A concrete argument must agree in every arm.
    fn join_enum_choices(self, first: string, second: string) -> string:
        let name = self.records.base(first)
        if name != self.records.base(second) or self.records.enum_type(first) is None:
            return ''
        let left = self.records.arguments(first)
        let right = self.records.arguments(second)
        if left.len() != right.len():
            return ''
        let arguments: list[string] = []
        for index in 0..left.len():
            let a = left.get(index)
            let b = right.get(index)
            let resolved = self.merge_variant_argument(a, b)
            if resolved == '':
                return ''
            arguments.append(resolved)
        return self.records.apply_type(name, arguments)

    fn merge_variant_argument(self, a: string, b: string) -> string:
        if a == b or b == 'Unknown':
            return a
        if a == 'Unknown':
            return b
        if a == '@open':
            return b
        if b == '@open':
            return a
        if self.records.base(a) != self.records.base(b):
            return ''
        let first = self.records.arguments(a)
        let second = self.records.arguments(b)
        if first.len() != second.len() or first.len() == 0 or a == JSON_TYPE or b == JSON_TYPE:
            return ''
        let parts: list[string] = []
        for index in 0..first.len():
            let part = self.merge_variant_argument(first.get(index), second.get(index))
            if part == '':
                return ''
            parts.append(part)
        return self.records.apply_type(self.records.base(a), parts)

    fn place_enum_choice(self, value: Node, target: string) -> None:
        if not self.capture_types and not self.capture_purity:
            return
        let index = self.annotations.len()
        let found = false
        loop index > 0:
            index -= 1
            let item = self.annotations.get(index)
            if item.token != value.token or item.kind != value.kind or item.value != value.value:
                if found:
                    break
                continue
            self.annotations.set(index, Annotation { ...item, inferred: target })
            found := true
            if item.variant != '':
                break

    fn close_enum_choices(self, values: list[Node], kinds: list[string]) -> Option[string]:
        if kinds.len() < 2 or self.records.enum_type(kinds.get(0)) is None:
            return None
        let whole = kinds.get(0)
        for index in 1..kinds.len():
            whole := self.join_enum_choices(whole, kinds.get(index))
            if whole == '':
                return None
        for index in 0..kinds.len():
            if kinds.get(index) != whole:
                self.place_enum_choice(values.get(index), whole)
        return whole

    fn close_result_choices(self, values: list[Node], kinds: list[string], token: Token) -> Option[string]:
        if kinds.len() < 2 or self.records.base(kinds.get(0)) != 'Result':
            return self.close_enum_choices(values, kinds)
        let whole = ''
        let successes: list[string] = []
        let failures: list[string] = []
        let pending: list[int64] = []
        for index in 0..kinds.len():
            let kind = kinds.get(index)
            if self.records.base(kind) != 'Result':
                return None
            let parts = self.records.arguments(kind)
            let success = parts.get(0)
            let failure = parts.get(1)
            if success != 'Unknown':
                successes.append(success)
            if failure != 'Unknown':
                failures.append(failure)
            if success == 'Unknown' or failure == 'Unknown':
                pending.append(index)
            else if whole == '':
                whole := kind
        if pending.len() == 0 or successes.len() == 0 or failures.len() == 0:
            return None
        if whole == '':
            let success = self.join_match_types(successes)
            let failure = self.join_match_types(failures)
            if success == '' or failure == '':
                self.skip(token)
                return ''
            whole := self.records.apply_type('Result', [success, failure])
        for index in pending:
            if not self.close_result_choice(values.get(index), kinds.get(index), whole):
                return ''
            kinds.set(index, whole)
        let joined = self.join_match_types(kinds)
        if joined == '':
            self.skip(token)
        return joined

    fn close_result_choice(self, value: Node, actual: string, target: string) -> bool:
        if value.kind in ['Parenthesized', 'TernaryExpression', 'MatchExpression']:
            # Equal partial arms may have already joined before a surrounding
            # choice provides the missing Result type. Close each constructor.
            let first: int64 = value.kind == 'Parenthesized' ? 0 : 1
            for position in first..value.children.len():
                let child = value.children.get(position)
                let branch = value.kind == 'MatchExpression' ? child.children.get(child.children.len() - 1) : child
                if not self.close_result_choice(branch, actual, target):
                    return false
            self.annotate(value, target, '@closed-result')
            return true
        if value.kind != 'CallExpression' or value.value not in ['Ok', 'Err'] or value.children.len() != 1:
            self.skip(value.token)
            return false
        let index: int64 = value.value == 'Ok' ? 0 : 1
        let source = self.records.arguments(actual).get(index)
        let required = self.records.arguments(target).get(index)
        let payload = value.children.get(0)
        if self.is_open(source):
            self.close_literal(payload, required)
            source := self.close_type(source, required)
        let actual_payload = numeric_type(source) and numeric_type(required) and required not in ['byte', 'complex'] ?
            self.adapt_junction_operand(payload, source, required) : source
        if actual_payload == '' or not self.check_result_payload(value.value, payload, actual_payload, required,
                                                                 note=`The other arms have the type {self.records.shown(target)}`):
            return false
        for entry in 0..self.open_results.len():
            if self.open_results.get(entry).token == value.token:
                let _ = self.open_results.remove(entry)
                break
        self.annotate(value, target, '@closed-result')
        return true

    # Generic argument inference sees only the payload of Ok or Err.
    # Once substitution is complete, fill the unused arm in place without
    # evaluating any payload a second time or changing stored collections.
    fn close_result_argument(self, value: Node, actual: string, wanted: string) -> bool:
        if actual == wanted:
            return true
        let family = self.records.base(wanted)
        if family != self.records.base(actual):
            return false
        let source = self.records.arguments(actual)
        let target = self.records.arguments(wanted)
        if family == 'Result' and value.kind == 'CallExpression' and value.value in ['Ok', 'Err']:
            let missing = value.value == 'Ok' ? 1 : 0
            if source.get(missing) != 'Unknown' or value.children.len() != 1:
                return false
            return self.close_result_choice(value, actual, wanted)
        else if family in ['list', 'array'] and value.kind in ['ListLiteral', 'ArrayLiteral']:
            if family == 'array' and source.get(1) != target.get(1):
                return false
            for item in value.children:
                if not self.close_result_argument(item, source.get(0), target.get(0)):
                    return false
        else:
            return false
        self.place_enum_choice(value, wanted)
        return true
