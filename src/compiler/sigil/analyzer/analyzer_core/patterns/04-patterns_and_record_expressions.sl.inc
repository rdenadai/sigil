    fn covered_union_arm(self, subject: string, pattern: Node, earlier: list[Node]) -> bool:
        if pattern.kind in ['StructPattern', 'ListPattern', 'TuplePattern']:
            let matches = self.union_shape_members(pattern, self.union_members(subject))
            return matches.len() == 1 and self.covered_member(matches.get(0), earlier)
        if pattern.kind != 'TypePattern':
            if self.records.base(subject) != 'Union':
                return false
            for member in self.union_members(subject):
                if not self.covered_member(member, earlier, literal_coverage=false):
                    return false
            return true
        let selected = self.annotation(pattern.children.get(1))
        let members = self.records.base(selected) == 'Union' ? self.records.arguments(selected) : [selected]
        for member in members:
            if not self.covered_member(member, earlier):
                return false
        return true

    fn check_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        if pattern.kind in ['WildcardPattern', 'ImpossibleCatchPattern']:
            return true
        let option = self.records.base(subject) == 'Option'
        let selected = option ? self.records.arguments(subject).get(0) : subject
        let enumeration = self.records.enum_type(selected)
        if enumeration is EnumLayout:
            let valid = self.enum_pattern(pattern, selected, enumeration, names, option)
            if valid is not None:
                return valid ?? false
        if (enumeration is None and self.records.base(selected) != 'Union' and pattern.value.contains('.') and
            pattern.kind in ['IdentifierPattern', 'BareStructPattern', 'StructPattern']):
            let written = self.records.get(pattern.value)
            if written is RecordLayout:
                let owner = self.records.owner_of_variant(written.name)
                if owner is EnumLayout:
                    let shown = self.records.shown(subject, source_types=true)
                    self.error(pattern.token, 'E0300', `'{pattern.value}' is a variant of {owner.source_name}, and the subject is {shown}`)
                    return false
            let parts = pattern.value.split('.')
            let name = parts.pop() ?? ''
            let qualifier = '.'.join(parts)
            if self.module_paths.contains(qualifier):
                if written is None and self.pattern_nominal_kind(pattern) == '':
                    self.error(pattern.token, 'E0361', `Unknown type '{pattern.value}'`)
                    return false
                if pattern.kind == 'BareStructPattern':
                    let tick = '`'
                    let help = `Match its fields with {tick}{pattern.value} \{ ... \}{tick}, or the type with {tick}{name.lower()}: {pattern.value}{tick}`
                    self.error(pattern.token, 'E0376', `'{pattern.value}' is a type, not a variant`, help=help)
                    return false
        if self.records.base(selected) == 'Union' and pattern.kind in ['IdentifierPattern', 'BareStructPattern', 'StructPattern']:
            let choice = self.union_enum_choice(pattern, selected)
            if choice != '':
                let owner = self.records.enum_type(choice)
                if owner is EnumLayout:
                    if self.ambiguous_variant_pattern(pattern, subject, selected, owner):
                        return false
                    self.selected_pattern_types.set(constant_site(pattern), choice)
                    return self.enum_pattern(pattern, choice, owner, names, true) ?? false
        if var_pattern(pattern):
            return self.bind_pattern(pattern, subject, names)
        if pattern.kind == 'BindingPattern':
            return self.check_pattern(pattern.children.get(0), subject, names) and self.bind_pattern(pattern, subject, names)
        if pattern.kind == 'OrPattern':
            return self.alternative_pattern(pattern, subject, names)
        if (self.records.base(subject) == 'Union' or
                (self.records.base(subject) == 'Option' and self.records.base(self.records.arguments(subject).get(0)) == 'Union')):
            return self.union_pattern(pattern, subject, names)
        if option and pattern.kind in ['StructPattern', 'ListPattern', 'TuplePattern', 'ResultPattern', 'RangePattern',
                                       'IntegerLiteral', 'FloatLiteral', 'CharLiteral', 'ByteLiteral', 'StringLiteral', 'StringTemplate',
                                       'BooleanLiteral', 'CustomNumericLiteral', 'UnaryExpression']:
            return self.union_pattern(pattern, subject, names)
        if pattern.kind == 'RangePattern':
            return self.range_pattern(pattern, subject)
        if self.testable_protocol(subject) and pattern.kind in ['TypePattern', 'StructPattern']:
            return self.protocol_pattern(pattern, subject, names)
        if pattern.kind == 'StructPattern':
            return self.record_pattern(pattern, subject, names)
        let family = self.records.base(subject)
        if pattern.kind == 'TuplePattern':
            if family == 'tuple' and not self.fixed_tuple_matchable(subject):
                self.skip(pattern.token)
                return false
            return self.fixed_tuple_pattern(pattern, subject, names)
        if pattern.kind == 'ResultPattern':
            if family != 'Result':
                if family == 'Option' and self.records.base(self.records.arguments(subject).get(0)) != 'Result':
                    self.error(pattern.token, 'E0322', `a Result pattern matches no member of {subject}`)
                else if family == 'Option' or self.records.contains(subject):
                    self.skip(pattern.token)
                else:
                    self.error(pattern.token, 'E0300', 'Result pattern requires a Result value')
                return false
            let payload = self.records.arguments(subject).get(pattern.value == 'Ok' ? 0 : 1)
            self.annotate(pattern, subject)
            return self.check_pattern(pattern.children.get(0), payload, names)
        if pattern.kind == 'ListPattern':
            if family != 'list':
                self.error(pattern.token, 'E0300', 'List pattern requires a list subject')
                return false
            let element = self.records.arguments(subject).get(0)
            self.annotate(pattern, subject)
            for item in pattern.children:
                if item.kind == 'RestPattern':
                    if item.value != '_' and not self.bind_pattern(item, subject, names):
                        return false
                else if not self.check_pattern(item, element, names):
                    return false
            return true
        if family == 'Option':
            if pattern.kind == 'NoneLiteral':
                self.annotate(pattern, subject)
                return true
            if pattern.kind == 'TypePattern':
                let requested = self.annotation(pattern.children.get(1))
                let payload = self.records.arguments(subject).get(0)
                if requested != '' and requested == payload:
                    self.annotate(pattern, requested)
                    return self.check_pattern(pattern.children.get(0), requested, names)
            self.skip(pattern.token)
            return false
        if pattern.kind == 'TypePattern':
            self.reject_member_subject(subject, pattern.token)
            return false
        if pattern.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral', 'StringLiteral', 'StringTemplate', 'BooleanLiteral', 'NoneLiteral', 'CustomNumericLiteral', 'UnaryExpression']:
            let actual = self.pattern_literal(pattern, refinement_storage(subject))
            if actual == '':
                return false
            if actual != refinement_storage(subject):
                self.error(pattern.token, 'E0300', 'Match pattern type does not match subject')
                return false
            return true
        self.skip(pattern.token)
        return false

    fn fixed_tuple_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let family = self.records.base(subject)
        if family == 'Option':
            self.skip(pattern.token)
            return false
        let count = pattern.children.len()
        let rest = count > 0 and pattern.children.get(count - 1).kind == 'RestPattern'
        let prefix = rest ? count - 1 : count
        let parts = self.records.arguments(subject)
        if family == 'tuple...':
            if not rest or prefix > 1:
                self.error(pattern.token, 'E0376', 'Variadic tuple match requires one head and a rest')
                return false
            self.annotate(pattern, subject)
            if prefix == 1 and not self.check_pattern(pattern.children.get(0), parts.get(0), names):
                return false
            let tail = pattern.children.get(prefix)
            let storage = refinement_storage(subject)
            let kind = prefix == 0 ? storage : self.records.apply_type('Option', [storage])
            self.annotate(tail, kind)
            return tail.value == '_' or self.bind_pattern(tail, kind, names)
        if family != 'tuple' or prefix > parts.len() or not rest and prefix != parts.len():
            self.error(pattern.token, 'E0300', 'Tuple pattern does not match subject tuple')
            return false
        self.annotate(pattern, subject)
        for index in 0..prefix:
            if not self.check_pattern(pattern.children.get(index), parts.get(index), names):
                return false
        if rest:
            let tail = pattern.children.get(prefix)
            let remaining: list[string] = []
            for index in prefix..parts.len():
                remaining.append(parts.get(index))
            let kind = self.records.apply_type('tuple', remaining)
            if tail.value != '_':
                return self.bind_pattern(tail, kind, names)
            self.annotate(tail, kind)
        return true

    fn covers_tuple_pattern(self, pattern: Node, subject: string, nested: bool = false) -> bool:
        if self.selected_pattern_types.contains(constant_site(pattern)):
            return false
        if pattern.kind == 'BindingPattern':
            return self.covers_tuple_pattern(pattern.children.get(0), subject, nested)
        if pattern.kind == 'OrPattern':
            for choice in pattern.children:
                if self.covers_tuple_pattern(choice, subject, nested) == nested:
                    return nested
            return not nested
        if pattern.kind != 'TuplePattern' and covers_fixed_tuple(pattern):
            let payload = self.records.base(subject) == 'Option' ? self.records.arguments(subject).get(0) : subject
            let owner = self.records.enum_type(payload)
            return owner is not EnumLayout or owner.records.get(variant_name(pattern)) is None
        if pattern.kind == 'StructPattern':
            # Fixed tuples admit records directly. A class pattern needs
            # a surrounding record or a tuple with a rest pattern.
            let record_layout = self.records.get(subject)
            let layout = self.classes.get(self.records.base(subject))
            if self.records.enum_type(subject) is EnumLayout:
                return false
            if record_layout is not RecordLayout and (not nested or layout is not ClassLayout):
                return false
            for field in pattern.children:
                if field.kind == 'RestPattern':
                    continue
                let kind = ''
                if record_layout is RecordLayout:
                    let entry = record_layout.field(field.value)
                    if entry is RecordField:
                        kind := self.records.substitute(entry.kind, self.records.bindings(record_layout, subject))
                else if layout is ClassLayout:
                    let attribute = layout.fields.get(field.value)
                    if attribute is ClassField:
                        kind := self.records.substitute(attribute.kind, self.records.class_bindings(subject))
                if kind == '' or not self.covers_tuple_pattern(field.children.get(0), kind, true):
                    return false
            return true
        if pattern.kind != 'TuplePattern' or self.records.base(subject) != 'tuple':
            return false
        let types = self.records.arguments(subject)
        let allow_nominal = nested
        for child in pattern.children:
            if child.kind == 'RestPattern':
                allow_nominal := true
        let offset: int64 = 0
        for index in 0..pattern.children.len():
            let part = pattern.children.get(index)
            if part.kind == 'RestPattern':
                offset := types.len() - pattern.children.len()
                continue
            let position = index + offset
            if position < 0 or position >= types.len() or not self.covers_tuple_pattern(part, types.get(position), allow_nominal):
                return false
        return true

    fn fixed_tuple_matchable(self, subject: string) -> bool:
        for part in self.records.arguments(subject):
            let family = self.records.base(part)
            if family == 'tuple':
                if not self.fixed_tuple_matchable(part):
                    return false
            else if (self.classes.get(family) is None and not self.testable_protocol(part) and
                     self.records.enum_type(part) is None and not part.starts_with('$') and
                     not self.records.contains(part) and family not in ['list', 'Option', 'Result', 'Union'] and part not in ['none', 'complex', 'bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']):
                return false
        return true

    fn match_arm(self, arm: Node, subject: string, subject_node: Node, expected: string,
                 guard_paths: list[map[int64, int64]], names: PatternBindings) -> string:
        let pattern = arm.children.get(0)
        let site = self.active_comptime_site
        if site is Node and self.ambiguous_comptime_binding(pattern, arm, site):
            return ''
        if not self.check_pattern(pattern, subject, names):
            return ''
        if self.invalid_none_binding(pattern, subject_node, subject):
            return ''
        self.enter_scope(inherit_numbers=true)
        for name in names.ordered:
            self.local_names.set(name.name, self.bindings.len())
            self.bindings.append(Binding { name: name.name, type_name: name.kind, scope: self.scope,
                                           token: name.token, mutable: false, pattern_name: true })
        if arm.children.len() == 3:
            let guard = arm.children.get(1)
            let kind = self.expression_type(guard)
            if not self.records.accepts('bool', kind):
                if kind != '':
                    self.error(guard.token, 'E0300', 'Match guard requires bool')
                self.leave_scope()
                return ''
            guard_paths.append(self.copy_integers())
            self.apply_condition_facts(guard, true)
        let value = arm.children.get(arm.children.len() - 1)
        let result = 'none'
        if arm.kind == 'HandlerTailArm':
            let _ = self.statement(value)
        else:
            result := self.expression_type(value, expected)
        let numbers = self.known_integers
        self.leave_scope()
        self.known_integers := numbers
        return result

    fn match_reads_option(self, node: Node) -> bool:
        if node.children.len() < 2:
            return false
        let last = node.children.get(node.children.len() - 1).children.get(0)
        for index in 1..node.children.len():
            let patterns = [node.children.get(index).children.get(0)]
            loop patterns.len() > 0:
                let pattern = patterns.pop()
                if pattern is Node:
                    if pattern.kind == 'NoneLiteral':
                        return true
                    if pattern.kind == 'TypePattern' and irrefutable(last):
                        let subject = node.children.get(0)
                        let held = subject.kind == 'Identifier' ? self.narrowed.get(self.lookup(subject.value), '') : ''
                        if not self.testable_protocol(held) or self.annotation(pattern.children.get(1)) == held:
                            return true
                    if pattern.kind == 'OrPattern':
                        for entry in pattern.children:
                            patterns.append(entry)
        return false

    fn mark_direct_tuple(self, plan: Option[Node]) -> None:
        if plan is Node and plan.kind == 'TuplePattern':
            self.unpacked_prefix.set(`{plan.token.line}:{plan.token.column}`, plan.children.len())
            for child in plan.children:
                self.mark_direct_tuple(child)

    fn optional_arms_complete(self, subject: string, patterns: list[Node]) -> bool:
        if self.records.enum_type(self.records.arguments(subject).get(0)) is EnumLayout:
            return covers_match(subject, patterns, self.records)
        let absent = false
        for prior in patterns:
            absent := absent or prior.kind == 'NoneLiteral'
        for member in self.union_members(subject):
            if not self.covered_member(member, patterns, literal_coverage=false):
                return false
        return absent

    fn unknown_subject_pattern(self, pattern: Node) -> None:
        # The reference still checks the first pattern when its subject has no type.
        if pattern.kind in ['BindingPattern', 'OrPattern']:
            self.unknown_subject_pattern(pattern.children.get(0))
            return
        if pattern.kind in ['BareStructPattern', 'StructPattern'] and pattern.value.contains('.'):
            let parts = pattern.value.split('.')
            let _ = parts.pop()
            if self.records.get(pattern.value) is not RecordLayout and self.records.enum_type('.'.join(parts)) is None:
                self.error(pattern.token, 'E0361', `Unknown variant '{pattern.value}'`)
                return
        let message = match pattern.kind:
            'ResultPattern' => 'Result pattern requires a Result value'
            'RangePattern' => 'Range pattern requires an integer subject'
            'ListPattern' => 'List pattern requires a list subject'
            'TuplePattern' => 'Tuple pattern does not match subject tuple'
            'StructPattern' => 'Struct pattern requires a class subject'
            _ => ''
        if message != '':
            self.error(pattern.token, 'E0300', message)

    fn unknown_subject_match(self, node: Node) -> string:
        # Wildcards and literals need no subject type, so their arms are still read.
        let kind = ''
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let pattern = arm.children.get(0)
            if not (bare_wildcard(pattern) or pattern.kind in ['IntegerLiteral', 'UnaryExpression', 'StringLiteral', 'BooleanLiteral', 'CustomNumericLiteral']):
                self.unknown_subject_pattern(pattern)
                return ''
            kind := self.expression_type(arm.children.get(arm.children.len() - 1))
        return kind
