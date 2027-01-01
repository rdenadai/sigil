    fn match_value(self, node: Node, expected: string) -> string:
        let operand = node.children.get(0)
        let plan = match_tuple_plan(node)
        self.mark_direct_tuple(plan)
        let before_subject = self.errors.len()
        let subject = self.match_reads_option(node) ? self.option_storage_type(operand) : self.expression_type(operand)
        if subject == '' and self.errors.len() > before_subject and node.kind == 'MatchExpression':
            return self.unknown_subject_match(node)
        if subject == '' and self.errors.len() > before_subject and node.children.len() > 1:
            self.unknown_subject_pattern(node.children.get(1).children.get(0))
        if subject == '' or node.children.len() < 2:
            return ''
        if self.open_result_issue(node.children.get(0), subject) is AnalysisIssue:
            return ''
        let results: list[string] = []
        let blocked: list[tuple[string, string, string]] = []
        let values: list[Node] = []
        let place = self.collection_context(expected)
        let absent = false
        let irrefutable_arm = false
        let patterns: list[Node] = []
        let family = self.records.base(subject)
        let union_subject = family == 'Union' or (family == 'Option' and self.records.base(self.records.arguments(subject).get(0)) == 'Union')
        if family == 'tuple':
            if not self.fixed_tuple_matchable(subject):
                self.skip(node.token)
                return ''
            let fields = self.records.arguments(subject)
            let direct = plan is Node ? plan.children.len() : 0
            for index in direct..fields.len():
                let cycle = self.records.frozen_class_cycle(fields.get(index), frozen=true)
                if cycle != '':
                    let anchor = operand.token
                    for position in 1..node.children.len():
                        let pattern = node.children.get(position).children.get(0)
                        if pattern.kind == 'BindingPattern':
                            anchor := pattern.token
                            break
                    self.error(anchor, 'E0379', `Recursive class field involving '{cycle}'`)
                    return ''
        let optional_class = family == 'Option' and (self.records.junction_parameter(subject) or
            self.classes.get(self.records.base(self.records.arguments(subject).get(0))) is ClassLayout)
        let class_subject = self.classes.get(family) is ClassLayout
        if (family not in ['Result', 'tuple', 'list'] and not optional_class and not union_subject and not class_subject and
                self.records.contains_class(subject)):
            self.skip(node.token)
            return ''
        let enumeration = self.records.enum_type(subject)
        let enum_union = false
        if union_subject:
            for member in self.union_members(subject):
                if self.records.enum_type(member) is not None:
                    enum_union := true
        let before = self.copy_narrowing(self.narrowed)
        let outcomes: list[map[int64, string]] = []
        let outer = self.bindings.len()
        let incoming = self.known_integers
        let finished: list[map[int64, int64]] = []
        let initializing = self.constructor
        let initial = self.initialized_fields
        let initial_assigned = self.assigned_fields
        let initialized: list[set[string]] = []
        let assigned: list[set[string]] = []
        let prior_bindings: list[PatternBinding] = []
        let invalid_arm = false
        let indexed_match = false
        let option_arms: list[Node] = []
        let refined_arms: list[Node] = []
        let ordinary: list[tuple[int64, string]] = []
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let pattern = arm.children.get(0)
            if irrefutable_arm and family != 'Option' and enumeration is None:
                let message = union_subject ? 'Match arm can never match: earlier arms cover every member it selects' : 'Match arm is unreachable after an irrefutable pattern'
                let help = union_subject ? 'Remove the arm, or move it before the arms that cover its members' : ''
                self.error(pattern.token, 'E0321', message, help=self.variant_spelling(prior_bindings, help))
                return ''
            let value = arm.children.get(arm.children.len() - 1)
            let empty = node.kind == 'MatchExpression' and self.needs_collection_context(value, direct=true)
            self.narrowed := self.copy_narrowing(before)
            let prior_errors = self.errors.len()
            if initializing:
                self.initialized_fields := self.copy_fields(initial)
                self.assigned_fields := self.copy_fields(initial_assigned)
            self.known_integers := incoming
            self.known_integers := self.copy_integers()
            let missed: list[map[int64, int64]] = []
            let arm_names = PatternBindings()
            let kind = self.match_variant_arm(arm, subject, operand, empty and place != '' ? place : expected, blocked, missed, arm_names)
            if arm_names.refines_subject:
                indexed_match := true
            else if expected.contains('$') and node.kind == 'MatchExpression' and kind != '':
                ordinary.append((index, kind))
            finished.append(self.known_integers)
            if missed.len() != 0:
                # A failed guard has already evaluated its assignments.
                # A failed pattern, in contrast, skips the guard entirely.
                if not bare_wildcard(pattern) and not (family == 'tuple' and covers_fixed_tuple(pattern)):
                    missed.append(incoming)
                incoming := self.common_integers(missed, outer)
            if initializing:
                initialized.append(self.initialized_fields)
                assigned.append(self.assigned_fields)
            outcomes.append(self.narrowed)
            self.narrowed := before
            if arm.children.len() == 3:
                self.end_repeated_narrowing([], [arm.children.get(1)])
            if kind == '':
                if subject.contains('$') and self.errors.len() > prior_errors:
                    invalid_arm := true
                    continue
                return ''
            if family == 'Option':
                let payload = self.records.arguments(subject).get(0)
                let owner = self.records.enum_type(payload)
                let catch_all = pattern.kind in ['WildcardPattern', 'IdentifierPattern']
                # A typed GADT arm selects the refined member (Num[int32]),
                # not the original Num[T]. Keep both for exhaustiveness, but
                # compare reachability only within the same set of members.
                let refined = owner is EnumLayout and pattern.kind == 'TypePattern' and arm_names.refines_subject
                let earlier = refined ? refined_arms : option_arms
                if owner is EnumLayout:
                    # Bare variant names are identifiers too. Count each
                    # variant separately before considering the whole Option.
                    let inner = pattern.kind == 'TypePattern' ? pattern.children.get(0) : pattern
                    if owner.records.get(variant_name(inner)) is not None:
                        catch_all := false
                        let prior_variants: list[Node] = []
                        for prior in earlier:
                            if prior.kind != 'NoneLiteral':
                                prior_variants.append(prior.kind == 'TypePattern' ? prior.children.get(0) : prior)
                        if unreachable_variant(inner, payload, owner, prior_variants, self.records):
                            let unit = refined ? 'member' : 'variant'
                            self.error(pattern.token, 'E0321', `Match arm can never match: earlier arms cover every {unit} it selects`,
                                       help=self.variant_spelling(prior_bindings, `Remove the arm, or move it before the arms that cover its {unit}s`))
                            return ''
                if catch_all and self.optional_arms_complete(subject, option_arms):
                    self.error(pattern.token, 'E0321', 'Match arm can never match: earlier arms cover every member it selects',
                               help=self.variant_spelling(prior_bindings, 'Remove the arm, or move it before the arms that cover its members'))
                    return ''
                if arm.children.len() == 2:
                    if refined:
                        refined_arms.append(pattern)
                    else:
                        option_arms.append(pattern)
            if union_subject and self.covered_union_arm(subject, pattern, patterns):
                self.error(pattern.token, 'E0321', 'Match arm can never match: earlier arms cover every member it selects',
                           help=self.variant_spelling(prior_bindings, 'Remove the arm, or move it before the arms that cover its members'))
                return ''
            if enumeration is EnumLayout and unreachable_variant(pattern, subject, enumeration, patterns, self.records):
                self.error(pattern.token, 'E0321', 'Match arm can never match: earlier arms cover every variant it selects',
                           help=self.variant_spelling(prior_bindings, 'Remove the arm, or move it before the arms that cover its variants'))
                return ''
            if arm.children.len() == 2:
                for binding in arm_names.ordered:
                    prior_bindings.append(binding)
                patterns.append(pattern)
                irrefutable_arm := family == 'tuple' ? self.covers_tuple_pattern(pattern, subject) : irrefutable(pattern)
                if enum_union and self.selected_pattern_types.contains(constant_site(pattern)):
                    irrefutable_arm := false
            if node.kind == 'MatchStatement':
                self.check_discarded_value(value, kind, match_arm=true)
                continue
            if node.kind == 'HandlerTailMatch':
                continue
            if value.kind == 'NoneLiteral' and kind == 'none':
                absent := true
            else:
                kind := self.narrow_choice_operand(expected, kind, value)
                if kind == '':
                    return ''
                values.append(value)
                results.append(kind)
        # The presence of an indexed variant does not by itself establish
        # an equality. If no arm refined a parameter, join normally.
        if indexed_match:
            for (at, kind) in ordinary:
                let arm = node.children.get(at)
                let value = arm.children.get(arm.children.len() - 1)
                if not self.can_store(expected, kind, value):
                    let actual = self.records.shown(kind, source_types=true)
                    let wanted = self.records.shown(expected, source_types=true)
                    self.error(value.token, 'E0300', `This arm gives {actual}, and the match has the type {wanted} here`)
                    invalid_arm := true
        if invalid_arm:
            return ''
        let last = node.children.get(node.children.len() - 1)
        let final = last.children.get(0)
        let covered = union_subject ? self.covers_union(subject, patterns) : covers_match(subject, patterns, self.records)
        if not covered and family == 'Option' and self.records.enum_type(self.records.arguments(subject).get(0)) is None:
            covered := self.covers_union(subject, patterns)
        let product = family in ['tuple', 'tuple...'] or class_subject or self.records.contains(subject) and enumeration is None
        if not covered and (not union_subject or enum_union) and (enum_union or product or enumeration is EnumLayout or names_missing_cases(subject, self.records) or family == 'Option'):
            let missing = missing_patterns(subject, patterns, self.records, node.token, self.selected_pattern_types)
            if missing.len() == 0:
                covered := true
            else if missing.get(0) != '@limit' and missing.get(0) != '_':
                let category = enumeration is EnumLayout ? 'variant' : (family in ['Option', 'Union'] ? 'member' : 'case')
                let shown = self.pattern_subject(subject)
                let plural = missing.len() == 1 ? category : `{category}s`
                let detail = `missing {plural}: {', '.join(missing)}`
                let example = enumeration is EnumLayout ? self.missing_variant_example(enumeration, missing.get(0)) : missing.get(0)
                if family in ['Option', 'Union'] and example.contains('.'):
                    for member in self.records.arguments(subject):
                        let owner = self.records.enum_type(member)
                        if owner is EnumLayout and example.starts_with(`{owner.source_name}.`):
                            let variant = example.slice(owner.source_name.len() + 1, example.len())
                            example := `{owner.source_name}.{self.missing_variant_example(owner, variant)}`
                            break
                let hint = ''.join(['Add an arm such as `', example, ' => ...`, or a final `_` arm'])
                self.error(node.token, 'E0320', `match does not cover every {category} of {shown}`, note=detail, help=hint)
                return ''
        if union_subject and not covered:
            self.reject_missing_members(node.token, subject, patterns)
            return ''
        if not covered and enumeration is EnumLayout:
            self.error(node.token, 'E0320', `match does not cover every variant of {self.records.shown(subject, source_types=true)}`)
            return ''
        if not covered and (names_missing_cases(subject, self.records) or family == 'Option'):
            let category = family == 'Option' ? 'member' : 'case'
            self.error(node.token, 'E0320', `match does not cover every {category} of {self.records.shown(subject, source_types=true)}`)
            return ''
        if (not covered or final.kind == 'IdentifierPattern') and family != 'Option' and not union_subject and enumeration is None and final.value != '$object':
            let wildcard = bare_wildcard(final)
            let ending = final
            loop ending.kind == 'BindingPattern':
                ending := ending.children.get(0)
            let shown = self.records.shown(subject, source_types=true)
            let reason = `Literals, ranges and lists of a fixed length do not cover every {shown}`
            if self.records.protocol_layout(subject) is RecordLayout:
                reason := `A value of protocol {shown} can hold other types`
            if covered:
                reason := ''
            if ending.kind == 'TuplePattern' and not covered:
                self.error(ending.token, 'E0376', 'Final tuple pattern must be irrefutable', note=reason)
                return ''
            if not wildcard and not rest_only(ending):
                self.error(node.token, 'E0376', `Match block must end with a bare '_' wildcard arm`, note=reason)
                return ''
            if last.children.len() == 3:
                self.error(node.token, 'E0376', `Match wildcard '_' must be unguarded to act as the catch-all arm`, note=reason)
                return ''
        if not covered:
            if initializing:
                initialized.append(initial)
                assigned.append(initial_assigned)
            outcomes.append(before)
            finished.append(incoming)
        self.known_integers := self.common_integers(finished, outer)
        self.narrowed := self.common_narrowing(outcomes)
        if initializing:
            self.initialized_fields := self.common_fields(initialized)
            self.assigned_fields := self.common_fields(assigned)
        if node.kind in ['MatchStatement', 'HandlerTailMatch']:
            return subject
        if absent and results.len() == 0 and expected == '':
            self.error(node.token, 'E0373', 'Every arm of the match is None')
            return ''
        if self.reject_class_equations(node, results, blocked):
            return ''
        self.close_open_arms(values, results)
        let result = numeric_list_member(results)
        if not self.place_joined_literals(values, results, result):
            return ''
        if result == '':
            result := (self.protocol_choice(expected, values, results) or self.joins_junction_arms(expected, results) ? expected :
                       self.close_result_choices(values, results, node.token) ?? self.join_match_types(results))
        if result == '' and self.errors.len() == 0 and self.unsupported is None:
            let owner = self.records.enum_type(subject)
            if expected == '' and subject.contains('$') and owner is EnumLayout and owner.variant_results.len() != 0:
                let distinct: list[string] = []
                for kind in results:
                    let shown = self.records.shown(kind, source_types=true)
                    if not distinct.contains(shown):
                        distinct.append(shown)
                self.error(node.token, 'E0373', `The arms of this match have different types: {', '.join(distinct)}`,
                           note='Each arm knows more about the type parameters than the match does, so the arms are not joined',
                           help='Give the match a type, as in `let value: T = match ...`, or return it')
                return ''
            result := self.join_disjoint_branches(results, node.token)
        if result == '':
            return ''
        if not self.check_arm_parts_do_not_escape(result, node.token):
            return ''
        if absent and not self.records.accepts(result, 'none'):
            return self.records.apply_type('Option', [result])
        return result

    fn join_match_types(self, kinds: list[string]) -> string:
        if kinds.len() == 0:
            return 'none'
        for candidate in kinds:
            let fits = true
            for kind in kinds:
                if not self.branch_accepts(candidate, kind):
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
        if layout is RecordLayout and member.kind == 'CallExpression':
            let entry = layout.field(member.value)
            if entry is RecordField:
                let kind = self.records.substitute(entry.kind, self.records.bindings(layout, receiver))
                if self.records.junction(kind):
                    return self.indexed_junction_field(member, kind)
        if layout is RecordLayout and member.kind == 'ClassMemberAccess':
            let entry = layout.field(member.value)
            if entry is None:
                self.unknown_record_field(layout, member, `Unknown member '{member.value}' on '{layout.source_name}'`)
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
        if layout is RecordLayout:
            self.unknown_record_field(layout, member, `Unknown member '{member.value}' on '{layout.source_name}'`)
            return ''
        if member.kind != 'CallExpression' and member.value in ['to_string', 'equals', 'hash', 'compare', 'clone']:
            self.skip(member.token)
            return ''
        let shown = self.records.shown(receiver, source_types=true)
        let help = self.records.enum_type(receiver) is EnumLayout ? 'Use `match` to read the fields of a variant' : ''
        self.error(anchor, 'E0362', `Type '{shown}' has no members`, help=help)
        return ''

    fn bound_method_signature(self, layout: RecordLayout, bound: string, method: ClassMethod, receiver: string) -> Signature:
        let bindings = self.records.protocol_bindings(layout, bound, receiver)
        if receiver.starts_with('$'):
            for slot in layout.associated_types:
                if bindings.get(`${slot}`, '') == '.associated':
                    bindings.set(`${slot}`, self.records.associated_member_type(receiver, bound, slot))
        let declared = method.signature
        let parameters: list[string] = []
        for kind in declared.parameter_types:
            parameters.append(self.records.substitute(kind, bindings))
        let returns = self.records.substitute(declared.return_type, bindings)
        let signature = Signature(declared.name, declared.token, declared.parameters, parameters, returns, [], self.empty_generics)
        signature.default_effects := declared.default_effects
        signature.blocking := declared.blocking
        signature.asynchronous := declared.asynchronous
        signature.effects := declared.effects
        return signature

    # A joined bound keeps the strongest purity promise for duplicate methods.
    fn method_bounds(self, bounds: list[string], name: string) -> list[string]:
        if bounds.len() < 2:
            return bounds
        for bound in bounds:
            let layout = self.records.protocol_layout(bound)
            if layout is RecordLayout:
                let method = layout.methods.get(name)
                if method is ClassMethod and method.signature.pure:
                    return [bound]
        return bounds

    fn generic_static_member(self, node: Node, expected: string) -> string:
        let member = node.children.get(0)
        let receiver = `${node.value}`
        for bound in self.method_bounds(self.active_generics.bounds.get(node.value, []), member.value):
            let layout = self.records.protocol_layout(bound)
            if layout is not RecordLayout:
                continue
            let method = layout.methods.get(member.value)
            if method is not ClassMethod:
                continue
            if not method.is_static:
                if member.kind != 'CallExpression':
                    continue
                self.error(member.token, 'E0368', `Method '{member.value}' must be called on a value of type '{node.value}'`)
                return ''
            if not self.associated_member_available(layout, bound, member):
                return ''
            let signature = self.bound_method_signature(layout, bound, method, receiver)
            if member.kind != 'CallExpression':
                # A static requirement has no captured receiver. Keep the bound
                # for dispatch and specialize Self when the caller supplies T.
                let kind = self.method_value_type(node, member, method.signature, signature, expected)
                self.annotate(member, kind, '@bound-static', bound, variant=receiver)
                self.annotate(node, kind, '@static-method-value', receiver, variant=receiver)
                return kind
            let caller = self.current_signature
            if caller is Signature and caller.pure:
                let use = PureMethodUse { receiver: receiver, bound: bound, name: member.value, subject: self.scope,
                                          promised: method.signature.pure, is_static: true }
                if not caller.pure_methods.contains(use):
                    caller.pure_methods.append(use)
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
            if member.value == 'to_string' and (self.records.covers(receiver, 'Stringable', self.active_generics) or
                self.records.covers(receiver, CORE_STRINGABLE, self.active_generics)):
                return self.provided_text_member(None, receiver, member, -1)
            let bounds = self.active_generics.bounds.get(receiver.slice(1, receiver.len()), [])
            for bound in self.method_bounds(bounds, member.value):
                let layout = self.records.protocol_layout(bound)
                if layout is not RecordLayout:
                    continue
                let required = layout.methods.get(member.value)
                if required is not ClassMethod:
                    continue
                let caller = self.current_signature
                if caller is Signature and caller.pure:
                    # Protocol values dispatch dynamically. A type parameter
                    # instead has a concrete method at every specialization.
                    let use = PureMethodUse { receiver: receiver, bound: bound, name: member.value,
                                              subject: self.scope, promised: required.signature.pure, site: member.token }
                    if not caller.pure_methods.contains(use):
                        caller.pure_methods.append(use)
                if required.is_static:
                    let tick = '`'
                    let name = self.records.shown(receiver)
                    self.error(member.token, 'E0368', `Static method '{member.value}' must be called on its type`,
                               help=`Write {tick}{name}.{member.value}(...){tick}`)
                    return ''
                if not receiver.starts_with('$') and not self.associated_member_available(layout, bound, member):
                    return ''
                let signature = self.bound_method_signature(layout, bound, required, receiver)
                self.track_blocking_call(member, signature)
                let checked = self.call_signature(member, signature, '')
                let dispatch = self.records.is_equality_requirement(required) ? '@bound-equality' : '@bound-method'
                self.annotate(member, checked, dispatch, bound, variant=self.records.apply_type('tuple', signature.parameter_types))
                return checked
            if member.value == 'compare' and bounds.contains('Comparable'):
                return self.provided_compare(member, receiver)
            if member.value == 'equals' and self.records.covers(receiver, CORE_EQUATABLE, self.active_generics):
                return self.equality_member(member, receiver)
            if member.value == 'hash' and self.records.covers(receiver, CORE_HASHABLE, self.active_generics):
                return self.equality_member(member, receiver)
            for bound in bounds:
                let layout = self.records.protocol_layout(bound)
                if layout is RecordLayout and layout.field(member.value) is RecordField:
                    let kind = self.records.bounded_field(receiver, member.value, self.active_generics)
                    return self.field_called_as_method(member, layout.source_name, kind)
        if member.kind == 'ClassMemberAccess':
            let field = self.records.bounded_field(receiver, member.value, self.active_generics)
            if field != '':
                return member.children.len() == 0 ? field : self.record_member(field, member.children.get(0), member.token)
        let bounds = self.active_generics.bounds.get(receiver.slice(1, receiver.len()), [])
        if bounds.len() == 0 and self.failed_bounds.contains(receiver.slice(1, receiver.len())):
            return ''
        if bounds.len() == 0:
            self.error(anchor, 'E0362', `Type '{self.records.shown(receiver)}' has no members`)
        else if member.kind in ['CallExpression', 'ClassMemberAccess']:
            let names: list[string] = []
            for bound in bounds:
                let layout = self.records.protocol_layout(bound)
                if layout is not RecordLayout:
                    self.skip(member.token)
                    return ''
                names.append(bounds.len() == 1 ? layout.source_name : self.records.shown(bound, source_types=true))
            # Static requirements belong to T, not a value of T. As in
            # Python, an uncalled read follows ordinary field lookup.
            let code = member.kind == 'CallExpression' ? 'E0362' : 'semantic'
            self.error(member.token, code, `Unknown member '{member.value}' on '{' & '.join(names)}'`)
        else:
            self.skip(member.token)
        return ''
