    fn covered_union_arm(self, subject: string, pattern: Node, earlier: list[Node]) -> bool:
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
        if pattern.kind == 'WildcardPattern':
            return true
        let option = self.records.base(subject) == 'Option'
        let selected = option ? self.records.arguments(subject).get(0) : subject
        let enumeration = self.records.enum_type(selected)
        if enumeration is EnumLayout:
            let valid = self.enum_pattern(pattern, selected, enumeration, names, option)
            if valid is not None:
                return valid ?? false
        if var_pattern(pattern):
            return self.bind_pattern(pattern, subject, names)
        if pattern.kind == 'BindingPattern':
            return self.check_pattern(pattern.children.get(0), subject, names) and self.bind_pattern(pattern, subject, names)
        if pattern.kind == 'OrPattern':
            return self.alternative_pattern(pattern, subject, names)
        if (self.records.base(subject) == 'Union' or
                (self.records.base(subject) == 'Option' and self.records.base(self.records.arguments(subject).get(0)) == 'Union')):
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
            if numeric_type(subject) or subject in ['bool', 'string', 'char', 'none']:
                self.error(pattern.token, 'E0323', `Type test requires a union, Option or protocol subject, got {subject}`)
            else:
                self.skip(pattern.token)
            return false
        if pattern.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral', 'StringLiteral', 'BooleanLiteral', 'NoneLiteral', 'UnaryExpression']:
            let actual = self.pattern_literal(pattern, subject)
            if actual == '':
                return false
            if actual != subject:
                self.error(pattern.token, 'E0300', 'Match pattern type does not match subject')
                return false
            return true
        self.skip(pattern.token)
        return false

    fn fixed_tuple_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let family = self.records.base(subject)
        if family in ['tuple...', 'Option']:
            self.skip(pattern.token)
            return false
        let count = pattern.children.len()
        let rest = count > 0 and pattern.children.get(count - 1).kind == 'RestPattern'
        let prefix = rest ? count - 1 : count
        let parts = self.records.arguments(subject)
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

    fn fixed_tuple_matchable(self, subject: string) -> bool:
        for part in self.records.arguments(subject):
            let family = self.records.base(part)
            if family == 'tuple':
                if not self.fixed_tuple_matchable(part):
                    return false
            else if (self.classes.get(family) is None and not self.testable_protocol(part) and
                     part not in ['bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']):
                return false
        return true

    fn match_arm(self, arm: Node, subject: string, subject_node: Node, expected: string, defer_value: bool) -> string:
        let names = PatternBindings()
        let pattern = arm.children.get(0)
        if not self.check_pattern(pattern, subject, names):
            return ''
        for name in names.ordered:
            if name.kind == 'none' and subject_node.kind == 'NoneLiteral':
                self.error(subject_node.token, 'E0300', `Cannot infer the type of '{name.name}' from None`)
                return ''
        self.enter_scope()
        for name in names.ordered:
            self.local_names.set(name.name, self.bindings.len())
            self.bindings.append(Binding { name: name.name, type_name: name.kind, scope: self.scope,
                                           token: name.token, mutable: false, pattern_name: true })
        if arm.children.len() == 3:
            let guard = arm.children.get(1)
            let kind = self.expression_type(guard)
            if kind != 'bool':
                if kind != '':
                    self.error(guard.token, 'E0300', 'Match guard requires bool')
                self.leave_scope()
                return ''
            self.apply_condition_facts(guard, true)
        let result = defer_value ? '@empty-arm' : self.expression_type(arm.children.get(arm.children.len() - 1), expected)
        self.leave_scope()
        return result

    fn composite_enum_match(self, subject: string) -> bool:
        if self.records.base(subject) == 'Option':
            return self.records.enum_type(self.records.arguments(subject).get(0)) is not None
        let layout = self.records.get(subject)
        if layout is RecordLayout:
            for field in layout.fields:
                if self.records.enum_type(field.kind) is not None:
                    return true
        return false

    fn match_reads_option(self, node: Node) -> bool:
        if node.children.len() < 2:
            return false
        let last = node.children.get(node.children.len() - 1).children.get(0)
        for index in 1..node.children.len():
            let patterns = [node.children.get(index).children.get(0)]
            loop patterns.len() > 0:
                let pattern = patterns.pop()
                if pattern is Node:
                    if pattern.kind == 'NoneLiteral' or pattern.kind == 'TypePattern' and irrefutable(last):
                        return true
                    if pattern.kind == 'OrPattern':
                        for entry in pattern.children:
                            patterns.append(entry)
        return false

    fn match_value(self, node: Node, expected: string) -> string:
        let operand = node.children.get(0)
        let subject = self.match_reads_option(node) ? self.option_storage_type(operand) : self.expression_type(operand)
        if subject == '' or node.children.len() < 2:
            return ''
        if self.open_result_issue(node.children.get(0), subject) is AnalysisIssue:
            return ''
        let results: list[string] = []
        let values: list[Node] = []
        let pending: list[Node] = []
        let place = self.collection_context(expected)
        let absent = false
        let irrefutable_arm = false
        let patterns: list[Node] = []
        let family = self.records.base(subject)
        if family == 'tuple' and (not self.fixed_tuple_matchable(subject) or self.records.frozen_class_cycle(subject) != ''):
            self.skip(node.token)
            return ''
        let optional_class = family == 'Option' and self.classes.get(self.records.base(self.records.arguments(subject).get(0))) is ClassLayout
        if (family not in ['Result', 'tuple'] and not optional_class and self.records.contains_class(subject)) or (self.class_order.len() != 0 and self.composite_enum_match(subject)):
            self.skip(node.token)
            return ''
        let enumeration = self.records.enum_type(subject)
        let union_subject = family == 'Union' or (family == 'Option' and self.records.base(self.records.arguments(subject).get(0)) == 'Union')
        if union_subject:
            for member in self.union_members(subject):
                if self.records.enum_type(member) is not None:
                    self.skip(node.token)
                    return ''
        let before = self.copy_narrowing(self.narrowed)
        let outcomes: list[map[int64, string]] = []
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let pattern = arm.children.get(0)
            if irrefutable_arm and family != 'Option' and enumeration is None:
                let message = union_subject ? 'Match arm can never match: earlier arms cover every member it selects' : 'Match arm is unreachable after an irrefutable pattern'
                self.error(pattern.token, 'E0321', message)
                return ''
            let value = arm.children.get(arm.children.len() - 1)
            let empty = node.kind == 'MatchExpression' and self.needs_collection_context(value, direct=true)
            self.narrowed := self.copy_narrowing(before)
            let kind = self.match_arm(arm, subject, operand, empty and place != '' ? place : expected, empty and place == '')
            outcomes.append(self.narrowed)
            self.narrowed := before
            if arm.children.len() == 3:
                self.end_repeated_narrowing([], [arm.children.get(1)])
            if kind == '':
                return ''
            if union_subject and self.covered_union_arm(subject, pattern, patterns):
                self.error(pattern.token, 'E0321', 'Match arm can never match: earlier arms cover every member it selects')
                return ''
            if enumeration is EnumLayout and unreachable_variant(pattern, subject, enumeration, patterns, self.records):
                self.error(pattern.token, 'E0321', 'Match arm can never match: earlier arms cover every variant it selects')
                return ''
            if arm.children.len() == 2:
                patterns.append(pattern)
                irrefutable_arm := family == 'tuple' ? covers_fixed_tuple(pattern) : irrefutable(pattern)
            if node.kind == 'MatchStatement':
                self.check_discarded_value(value, kind, match_arm=true)
                continue
            if value.kind == 'NoneLiteral':
                absent := true
            else if kind == '@empty-arm':
                pending.append(value)
            else:
                values.append(value)
                results.append(kind)
        let last = node.children.get(node.children.len() - 1)
        let final = last.children.get(0)
        let covered = union_subject ? self.covers_union(subject, patterns) : covers_match(subject, patterns, self.records)
        if family == 'tuple' and not covered:
            for pattern in patterns:
                covered := covered or covers_fixed_tuple(pattern)
            if not covered:
                self.skip(final.token)
                return ''
        if union_subject and not covered:
            self.error(node.token, 'E0320', `match does not cover every member of {self.records.shown(subject)}`)
            return ''
        if not covered and enumeration is EnumLayout:
            if combined_variant_fields(patterns, subject, enumeration, self.records):
                self.skip(node.token)
                return ''
            self.error(node.token, 'E0320', `match does not cover every variant of {subject}`)
            return ''
        if not covered and (names_missing_cases(subject, self.records) or family == 'Option'):
            let category = family == 'Option' ? 'member' : 'case'
            self.error(node.token, 'E0320', `match does not cover every {category} of {subject}`)
            return ''
        if (not covered or final.kind == 'IdentifierPattern') and family != 'Option' and not union_subject and enumeration is None:
            let wildcard = bare_wildcard(final)
            let ending = final
            loop ending.kind == 'BindingPattern':
                ending := ending.children.get(0)
            if not wildcard and not rest_only(ending):
                self.error(node.token, 'E0376', `Match block must end with a bare '_' wildcard arm`)
                return ''
            if last.children.len() == 3:
                self.error(node.token, 'E0376', `Match wildcard '_' must be unguarded to act as the catch-all arm`)
                return ''
        if not covered:
            outcomes.append(before)
        self.narrowed := self.common_narrowing(outcomes)
        if node.kind == 'MatchStatement':
            return subject
        if absent and results.len() == 0 and pending.len() == 0 and expected == '':
            self.error(node.token, 'E0373', 'Every arm of the match is None')
            return ''
        let result = self.close_result_choices(values, results, node.token) ?? self.join_match_types(results)
        if result == '' and self.errors.len() == 0 and self.unsupported is None:
            result := self.join_disjoint_branches(results, node.token)
        if result == '':
            return ''
        if pending.len() != 0:
            let hint = self.collection_context(result)
            for value in pending:
                let placed = self.expression_type(value, hint)
                if placed == '':
                    return ''
                if not self.records.accepts(result, placed):
                    self.skip(value.token)
                    return ''
        if absent and result != 'none' and self.records.base(result) != 'Option':
            return self.records.apply_type('Option', [result])
        return result

    fn join_match_types(self, kinds: list[string]) -> string:
        if kinds.len() == 0:
            return 'none'
        for candidate in kinds:
            let fits = true
            for kind in kinds:
                let rounded = (kind == 'int32' and candidate == 'float32') or (kind == 'int64' and candidate == 'float64')
                if rounded or not self.records.accepts(candidate, kind):
                    fits := false
                    break
            if fits:
                return candidate
        return ''

    fn record_member(self, receiver: string, member: Node, anchor: Token, expected: string = '') -> string:
        if self.records.base(receiver) == 'Entry':
            if member.value not in ['key', 'value']:
                self.error(member.token, 'E0362', `Unknown Entry member '{member.value}'`)
                return ''
            let kind = self.records.arguments(receiver).get(member.value == 'key' ? 0 : 1)
            self.annotate(member, kind, '@entry-field', member.value)
            return member.children.len() == 0 ? kind : self.projected_member(member, kind, member.children.get(0), expected)
        if member.kind == 'CallExpression' and self.records.base(receiver) in ['list', 'array', 'map', 'set', 'Matrix']:
            return self.value_member(member, receiver, member, -1, expected)
        if receiver.slice(0, 1) == '$':
            return self.generic_member(receiver, member, anchor)
        let layout = self.records.get(receiver)
        if layout is RecordLayout and member.kind == 'ClassMemberAccess':
            let entry = layout.field(member.value)
            if entry is None:
                self.error(member.token, 'E0308', `Unknown member '{member.value}' on '{layout.name}'`)
                return ''
            if entry is RecordField:
                let kind = receiver == layout.name ? entry.kind : self.records.substitute(entry.kind, self.records.bindings(layout, receiver))
                if member.children.len() == 0:
                    return kind
                let next = member.children.get(0)
                let family = self.records.base(kind)
                if (not entry.mutable and next.kind == 'CallExpression' and (family == 'Matrix' and next.value == 'set' or
                    family in ['list', 'array', 'set', 'map'] and mutates_collection(next.value))):
                    self.error(member.token, 'E0366', `Cannot mutate constant {family} '{member.value}'`)
                    return ''
                return self.projected_member(member, kind, next, expected)
        self.skip(member.token)
        return ''

    fn bound_method_signature(self, layout: RecordLayout, bound: string, method: ClassMethod, receiver: string) -> Signature:
        let bindings = self.records.protocol_bindings(layout, bound, receiver)
        let declared = method.signature
        let parameters: list[string] = []
        for kind in declared.parameter_types:
            parameters.append(self.records.substitute(kind, bindings))
        let returns = self.records.substitute(declared.return_type, bindings)
        let signature = Signature(declared.name, declared.token, declared.parameters, parameters, returns, [], self.empty_generics)
        signature.blocking := declared.blocking
        signature.asynchronous := declared.asynchronous
        signature.effects := declared.effects
        return signature

    fn generic_static_member(self, node: Node, expected: string) -> string:
        let member = node.children.get(0)
        let receiver = `${node.value}`
        for bound in self.active_generics.bounds.get(node.value, []):
            let layout = self.records.protocol_layout(bound)
            if layout is not RecordLayout:
                continue
            let method = layout.methods.get(member.value)
            if method is not ClassMethod:
                continue
            if not method.is_static:
                self.error(member.token, 'E0368', `Method '{member.value}' must be called on a value of type '{node.value}'`)
                return ''
            if member.kind != 'CallExpression':
                self.skip(member.token)
                return ''
            let signature = self.bound_method_signature(layout, bound, method, receiver)
            self.track_blocking_call(member, signature)
            let result = self.call_signature(member, signature, expected)
            self.annotate(member, result, '@bound-static', bound, variant=receiver)
            self.annotate(node, result, '@bound-static', receiver, variant=receiver)
            return result
        let signature = `static fn {member.value}(...)`
        let tick = '`'
        self.error(member.token, 'E0362', `Type parameter '{node.value}' has no static method '{member.value}'`,
                   help=`Give '{node.value}' a bound that requires {tick}{signature}{tick}`)
        return ''

    fn generic_member(self, receiver: string, member: Node, anchor: Token) -> string:
        if member.kind == 'CallExpression':
            let bounds = self.active_generics.bounds.get(receiver.slice(1, receiver.len()), [])
            for bound in bounds:
                let layout = self.records.protocol_layout(bound)
                if layout is not RecordLayout:
                    continue
                let required = layout.methods.get(member.value)
                if required is not ClassMethod or required.is_static:
                    continue
                if required.signature.pure and self.current_signature is Signature and (self.current_signature ?? required.signature).pure:
                    self.skip(member.token)
                    return ''
                let signature = self.bound_method_signature(layout, bound, required, receiver)
                self.track_blocking_call(member, signature)
                let checked = self.call_signature(member, signature, '')
                let dispatch = self.records.is_equality_requirement(required) ? '@bound-equality' : '@bound-method'
                self.annotate(member, checked, dispatch, layout.name, variant=self.records.apply_type('tuple', signature.parameter_types))
                return checked
            if member.value == 'compare' and bounds.contains('Comparable'):
                return self.provided_compare(member, receiver)
            if member.value == 'to_string' and self.records.covers(receiver, 'Stringable', self.active_generics):
                if member.children.len() == 0:
                    return 'string'
                self.skip(member.token)
                return ''
            if member.value == 'equals' and self.records.covers(receiver, CORE_EQUATABLE, self.active_generics):
                return self.equality_member(member, receiver)
            if member.value == 'hash' and self.records.covers(receiver, CORE_HASHABLE, self.active_generics):
                return self.equality_member(member, receiver)
        if member.kind == 'ClassMemberAccess':
            let field = self.records.bounded_field(receiver, member.value, self.active_generics)
            if field != '':
                return member.children.len() == 0 ? field : self.record_member(field, member.children.get(0), member.token)
        if self.active_generics.bounds.get(receiver.slice(1, receiver.len())) is None:
            self.error(anchor, 'E0362', `Type '{receiver}' has no members`)
        else:
            self.skip(member.token)
        return ''

    fn record_literal(self, node: Node, expected: string) -> string:
        let kind = node.value == 'PipelineError' and not self.records.contains(node.value) ? 'sigil_module_3_std_8_language_4_core___PipelineError' : node.value
        let layout = self.records.get(kind)
        if self.lookup(node.value) >= 0:
            self.skip(node.token)
            return ''
        if layout is RecordLayout:
            if kind == PIPELINE_ERROR_KIND and not self.module_name.starts_with('std.'):
                self.error(node.token, 'E0300', 'A program cannot build a PipelineError',
                           help='Declare a record with a `message`, and return it as an Error')
                return ''
            let enumeration = self.records.owner_of_variant(layout.name)
            if enumeration is EnumLayout:
                if layout.fields.len() == 0:
                    self.error(node.token, 'E0308', `Variant '{layout.source_name}' has no fields`)
                    return ''
                for field in node.children:
                    if field.kind == 'SpreadExpression':
                        self.error(field.token, 'E0300', `Variant '{layout.source_name}' takes no spread: the variant of a value is known only in a match`)
                        return ''
                let placed = self.expected_enum(expected, enumeration)
                let hint = placed == '' ? '' : self.records.apply_type(layout.name, self.records.arguments(placed))
                let built = self.construct_record(node, layout, hint)
                if built == '':
                    return ''
                let parts = layout.source_name.split('.')
                let variant = parts.get(parts.len() - 1)
                let result = self.records.apply_type(enumeration.name, self.records.arguments(built))
                if self.records.arguments(result).contains('Unknown'):
                    self.open_variants.append(OpenVariant { label: layout.source_name, token: node.token })
                self.annotate(node, result, variant=variant)
                return result
            return self.construct_record(node, layout, expected)
        let enumeration = self.records.enum_type(node.value)
        if enumeration is EnumLayout:
            self.error(node.token, 'E0300', `'{node.value}' is an enum: a value needs one of its variants`)
            return ''
        let names = node.value.split('.')
        if names.len() > 1:
            let variant = names.pop() ?? ''
            let owner = self.records.enum_type('.'.join(names))
            if owner is EnumLayout:
                self.error(node.token, 'E0362', `Enum '{owner.source_name}' has no variant '{variant}'`)
                return ''
        # An unresolved name may belong to an unsupported declaration, such as an enum.
        self.skip(node.token)
        return ''

    fn expected_enum(self, expected: string, enumeration: EnumLayout) -> string:
        let placed = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        return self.records.base(placed) == enumeration.name ? placed : ''

    fn enum_access(self, node: Node, expected: string) -> Option[string]:
        let owner = node.value
        let member = node.children.get(0)
        let enumeration = self.records.enum_type(owner)
        loop enumeration is None and member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            owner := `{owner}.{member.value}`
            enumeration := self.records.enum_type(owner)
            member := member.children.get(0)
        if enumeration is EnumLayout:
            let layout = self.records.get(enumeration.records.get(member.value, ''))
            if layout is not RecordLayout:
                self.error(member.token, 'E0362', `Enum '{enumeration.source_name}' has no variant '{member.value}'`)
                return ''
            if member.kind == 'CallExpression':
                if layout.fields.len() == 0:
                    self.error(node.token, 'E0308', `Variant '{layout.source_name}' has no fields`)
                else:
                    self.error(member.token, 'E0302', `Variant '{layout.source_name}' is built with braces`)
                return ''
            if member.children.len() != 0:
                self.skip(member.token)
                return ''
            if layout.fields.len() != 0:
                self.error(node.token, 'E0302', `Variant '{layout.source_name}' has fields`)
                return ''
            let result = self.expected_enum(expected, enumeration)
            let written = node.children.get(node.children.len() - 1)
            if written.kind == 'TypeArguments':
                let arity = enumeration.generics.names.len()
                if written.children.len() != arity:
                    self.error(node.token, 'E0372', `Variant '{layout.source_name}' expects {arity} type argument(s), got {written.children.len()}`)
                    return ''
                let arguments: list[string] = []
                for argument in written.children:
                    let kind = self.annotation(argument)
                    if kind == '':
                        return ''
                    arguments.append(kind)
                result := self.records.apply_type(enumeration.name, arguments)
            else if result == '':
                let arguments: list[string] = []
                for _ in enumeration.generics.names:
                    arguments.append('Unknown')
                result := self.records.apply_type(enumeration.name, arguments)
                if arguments.len() > 0:
                    self.open_variants.append(OpenVariant { label: layout.source_name, token: node.token })
            self.annotate(node, result, variant=member.value)
            return result
        return None

    fn resolve_array_lengths(self, node: Node) -> Node:
        if node.kind == 'ArrayLength':
            let length = self.integer_constant(node.children.get(0))
            return length is None ? node : Node(node.kind, string(length ?? 0), node.token, node.children)
        if node.children.len() == 0 or node.kind not in ['TypeAnnotation', 'TypeNamedArgument', 'TypeRowField']:
            return node
        let parts: list[Node] = []
        let changed = false
        for child in node.children:
            let resolved = self.resolve_array_lengths(child)
            parts.append(resolved)
            changed := changed or resolved is not child
        return changed ? Node(node.kind, node.value, node.token, parts) : node

    fn annotation(self, node: Node, scope: Option[GenericParameters] = None) -> string:
        let generics = scope ?? self.active_generics
        let receiver = self.current_class == '' ? '' : self.self_kind
        let result = self.records.annotation(self.resolve_array_lengths(node), generics.names, generics.aliases, receiver)
        let inferred = match result:
            Ok(kind) => self.static_protocol_value(node, kind) ? '' : self.annotated_type(kind, generics, node.token)
            Err(problem) => self.annotation_issue(problem)
        self.annotate(node, inferred)
        return inferred

    fn static_protocol_value(self, node: Node, kind: string) -> bool:
        let layout = self.records.protocol_layout(kind)
        if layout is RecordLayout:
            for method in layout.methods.values():
                if method.is_static:
                    let name = layout.source_name
                    self.error(node.token, 'E0386', `Protocol '{name}' has a static method, so it can only be a bound`,
                        note='A value does not carry the type that the static method is called on',
                        help=`Use a type parameter: [T: {name}]`)
                    return true
        let parts = self.records.arguments(kind)
        if parts.len() == node.children.len():
            for index in 0..parts.len():
                if self.static_protocol_value(node.children.get(index), parts.get(index)):
                    return true
        return false

    fn annotated_type(self, kind: string, generics: GenericParameters, token: Token) -> string:
        let failure = self.records.type_bound_issue(kind, generics, token)
        if failure is AnalysisIssue:
            return self.annotation_issue(failure)
        if self.records.base(kind) != kind and self.classes.get(self.records.base(kind)) is not None and not kind.contains('$'):
            if self.annotated_classes.get(kind) is None:
                self.annotated_classes.set(kind, token)
        if not is_c_pointer(kind) and self.records.stores_c_pointer(kind):
            self.skip(token)
            return ''
        return self.checked_collection(kind, token)

    fn annotation_issue(self, problem: AnalysisIssue) -> string:
        if problem.code == '':
            self.skip(problem.token)
        else:
            self.error(problem.token, problem.code, problem.message, note=problem.note, help=problem.help)
        return ''

    fn explicit_arguments(self, node: Node, layout: RecordLayout, written: Node) -> string:
        let required = layout.generics.names.len()
        let supplied = written.children.len()
        if required != supplied:
            self.error(node.token, 'E0372', `Record '{layout.name}' expects {required} type argument(s), got {supplied}`)
            return ''
        let arguments: list[string] = []
        for argument in written.children:
            let kind = self.annotation(argument)
            if kind == '':
                return ''
            arguments.append(kind)
        return self.records.apply_type(layout.name, arguments)

    fn construct_record(self, node: Node, layout: RecordLayout, expected: string) -> string:
        let count = node.children.len()
        let generic = layout.generics.names.len() > 0
        let contextual = generic and self.records.base(expected) == layout.name ? expected : layout.name
        let explicit = count > 0 and node.children.get(count - 1).kind == 'TypeArguments'
        if explicit:
            let written = node.children.get(count - 1)
            count -= 1
            contextual := self.explicit_arguments(node, layout, written)
            if contextual == '':
                return ''
        let fixed = self.records.bindings(layout, contextual, not explicit)
        let found = self.records.bindings(layout, contextual, not explicit)
        let spread = false
        for index in 0..count:
            let argument = node.children.get(index)
            if argument.kind == 'SpreadExpression':
                spread := true
            else if argument.kind != 'NamedArgument':
                self.skip(argument.token)
                return ''
        let supplied: set[string] = {}
        let field_types: map[int64, string] = {}
        for index in record_argument_order(node.children, count):
            let argument = node.children.get(index)
            let value = argument.children.get(0)
            if argument.kind == 'SpreadExpression':
                let source = self.expression_type(value)
                if source == '':
                    return ''
                if self.records.base(source) != layout.name:
                    self.error(argument.token, 'E0300', 'Record spread requires the same nominal record type')
                    return ''
                if generic:
                    if not self.merge_spread(layout, source, argument, found):
                        return ''
                    field_types.set(index, source)
                continue
            let name = argument.value
            if not spread and supplied.contains(name):
                self.error(argument.token, 'E0360', `Duplicate field '{name}'`)
                return ''
            supplied.add(name)
            let entry = layout.field(name)
            if entry is None:
                self.error(argument.token, 'E0308', `Unknown field '{name}'`)
                return ''
            if entry is RecordField:
                let hint = generic ? self.records.substitute(entry.kind, found) : entry.kind
                let actual = self.expression_type(value, hint)
                if actual == '':
                    return ''
                let placed = generic ? self.fit_generic_argument(hint, actual, value) : actual
                if placed == '':
                    return ''
                let conflict = generic ? self.records.infer(entry.kind, placed, fixed, found) : ''
                if conflict != '':
                    self.error(argument.token, 'E0373', conflict)
                    return ''
                field_types.set(index, placed)
        if not spread:
            for entry in layout.fields:
                if not entry.has_default and not supplied.contains(entry.name):
                    self.error(node.token, 'E0302', `Missing required field '{entry.name}'`)
                    return ''
        let result = generic ? self.finish_specialization(layout, node, found) : layout.name
        if result == '':
            return ''
        if generic:
            let failure = self.records.validate_bounds(layout.generics, found, self.active_generics, node.token)
            if failure is AnalysisIssue:
                return self.annotation_issue(failure)
        for index in 0..count:
            let argument = node.children.get(index)
            let actual = field_types.get(index, '')
            if actual == '':
                continue
            if argument.kind == 'SpreadExpression':
                if actual != result:
                    self.error(argument.token, 'E0300', 'Record spread requires the same specialized type')
                    return ''
                continue
            let entry = layout.field(argument.value)
            if entry is RecordField:
                let target = generic ? self.records.substitute(entry.kind, found) : entry.kind
                let value = argument.children.get(0)
                if target == 'int8' and not self.fits_narrow_literal(target, value):
                    return ''
                let placed = generic ? self.record_numeric_literal(target, actual, value) : actual
                if not self.can_store(target, placed, value):
                    self.error(argument.token, 'E0303', `Cannot assign {placed} to {target}`)
                    return ''
        return result

    fn finish_specialization(self, layout: RecordLayout, node: Node, found: map[string, string]) -> string:
        let arguments: list[string] = []
        for parameter in layout.generics.names:
            let concrete = found.get(`${parameter}`, '')
            if concrete == '':
                if self.records.owner_of_variant(layout.name) is not None:
                    arguments.append('Unknown')
                    continue
                self.error(node.token, 'E0373', `Could not infer type parameter '{parameter}'`)
                return ''
            if self.records.stores_c_pointer(concrete):
                self.error(node.token, 'E0338', `Type argument {parameter} of '{layout.source_name}' is {concrete}; a C pointer cannot be a type argument`,
                           help='Pass the C pointer to a function that is not generic')
                return ''
            arguments.append(concrete)
        return self.records.apply_type(layout.name, arguments)

    fn merge_spread(self, layout: RecordLayout, source: string, argument: Node, found: map[string, string]) -> bool:
        let arguments = self.records.arguments(source)
        for index in 0..arguments.len():
            let key = `${layout.generics.names.get(index)}`
            let kind = arguments.get(index)
            let previous = found.get(key, '')
            if previous != '' and previous != kind:
                self.error(argument.token, 'E0300', 'Record spread requires the same specialized type')
                return false
            found.set(key, kind)
        return true

    fn record_numeric_literal(self, target: string, actual: string, value: Node) -> string:
        if target == actual or not numeric_type(target) or not numeric_type(actual):
            return actual
        let rank = argument_rank(value)
        if rank >= 2 and (floating_type(target) or target == 'int64'):
            return target
        if floating_type(target) and compatible(target, actual):
            if target == 'float64' and actual == 'float32' and rank == 1:
                let _ = self.adapt_junction_operand(value, actual, target)
            return target
        return actual

    fn literal_field_default(self, node: Node) -> bool:
        let persistent = node.kind == 'CallExpression' and self.records.persistent_collection(self.records.class_types.get(node.value, ''))
        if node.kind == 'CallExpression' and node.value not in ['Ok', 'Err'] and not persistent:
            return false
        if node.kind == 'CastExpression':
            let target = type_name(node.token.kind)
            if target not in ['byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64'] or node.children.len() != 1:
                return false
        if node.kind not in ['IntegerLiteral', 'FloatLiteral', 'StringLiteral', 'BooleanLiteral', 'NoneLiteral',
            'ByteLiteral', 'CharLiteral', 'ListLiteral', 'ArrayLiteral', 'TupleLiteral', 'SetLiteral',
            'MapLiteral', 'MapEntry', 'Parenthesized', 'BinaryExpression', 'LogicalExpression', 'RangeExpression',
            'UnaryExpression', 'CallExpression', 'CastExpression']:
            return false
        if node.kind == 'UnaryExpression' and node.token.kind not in ['-', 'NOT', '~']:
            return false
        for child in node.children:
            if persistent and child.kind == 'TypeArguments':
                continue
            if not self.literal_field_default(child):
                return false
        return true

    fn define_record(self, node: Node, layout: RecordLayout) -> None:
        for member in node.children:
            if member.kind == 'TypeParameters':
                continue
            if member.kind == 'ContractClause' and member.value == 'invariant':
                layout.invariants.append(member)
                continue
            if member.kind != 'RecordField':
                self.skip(member.token)
                return
            if layout.field(member.value) is not None:
                let noun = self.records.owner_of_variant(layout.name) is None ? 'record' : 'variant'
                self.error(member.token, 'E0360', `Duplicate {noun} field '{member.value}'`)
                return
            if member.children.len() == 0:
                self.error(member.token, 'E0373', `Record field '{member.value}' requires a type or default value`)
                return
            let first = member.children.get(0)
            let written = first.kind == 'TypeAnnotation'
            let kind = written ? self.annotation(first, layout.generics) : ''
            if written and kind == '':
                return
            let has_default = not written or member.children.len() == 2
            if has_default:
                let initializer = member.children.get(written ? 1 : 0)
                if not self.literal_field_default(initializer):
                    self.skip(initializer.token)
                    return
                let actual = self.expression_type(initializer, kind)
                if actual == '':
                    return
                if kind.contains('$'):
                    self.error(member.token, 'E0372', `Generic record field default for '{member.value}' cannot depend on a type parameter`)
                    return
                if written and not self.can_store(kind, actual, initializer):
                    self.error(member.token, 'E0303', `Cannot assign {self.records.shown(actual)} to {self.records.shown(kind)}`)
                    return
                kind := written ? kind : actual
            if self.records.base(kind) == 'Result' and self.records.base(self.records.arguments(kind).get(0)) == 'Union':
                self.skip(member.token)
                return
            let unsupported = self.records.unsupported_record_class(kind)
            if unsupported != '':
                let noun = self.records.owner_of_variant(layout.name) is None ? 'Record' : 'Variant'
                self.error(member.token, 'E0381', `{noun} field cannot store '{self.records.shown(unsupported)}'`)
                return
            if not layout.c_layout and self.records.stores_c_pointer(kind):
                self.stored_pointer_error(`Field '{member.value}' of '{layout.source_name}'`, kind, node.token)
                return
            layout.add(RecordField { name: member.value, kind: kind, has_default: has_default })
        if layout.c_layout:
            self.validate_c_record(node, layout)
