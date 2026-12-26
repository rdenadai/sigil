    fn check_result_payload(self, constructor: string, value: Node, actual: string, required: string,
                            note: string = '') -> bool:
        let placed = self.record_numeric_literal(required, actual, value)
        if required == 'int8' and not self.fits_narrow_literal(required, value):
            return false
        if required == 'sigil_module_3_std_8_language_4_core___Error':
            if self.records.contains_class(placed):
                self.skip(value.token)
                return false
            let reason = self.records.error_conformance(placed)
            if reason != '':
                self.error(value.token, 'E0305', reason)
                return false
        else if not self.can_store(required, placed, value):
            self.error(value.token, 'E0307', `{constructor} payload {placed} is not assignable to {required}`, note=note)
            return false
        return true

    fn close_result_choices(self, values: list[Node], kinds: list[string], token: Token) -> Option[string]:
        if kinds.len() < 2 or self.records.base(kinds.get(0)) != 'Result':
            return None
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
        if value.kind == 'Parenthesized':
            if not self.close_result_choice(value.children.get(0), actual, target):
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
