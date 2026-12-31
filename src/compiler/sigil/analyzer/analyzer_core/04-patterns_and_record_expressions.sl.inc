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
                                       'BooleanLiteral', 'UnaryExpression']:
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
        if pattern.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral', 'StringLiteral', 'StringTemplate', 'BooleanLiteral', 'NoneLiteral', 'UnaryExpression']:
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
            if not (bare_wildcard(pattern) or pattern.kind in ['IntegerLiteral', 'UnaryExpression', 'StringLiteral', 'BooleanLiteral']):
                self.unknown_subject_pattern(pattern)
                return ''
            kind := self.expression_type(arm.children.get(arm.children.len() - 1))
        return kind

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
