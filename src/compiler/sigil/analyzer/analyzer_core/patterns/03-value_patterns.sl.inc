    fn bind_pattern(self, node: Node, subject: string, names: PatternBindings) -> bool:
        if not names.add(PatternBinding { name: node.value, kind: subject, token: node.token }):
            self.error(node.token, 'E0360', `Pattern name '{node.value}' is bound more than once`)
            return false
        self.annotate(node, subject)
        return true

    fn pattern_literal(self, node: Node, subject: string) -> string:
        # The sign and its operand need the same width. Retyping only
        # the outer value can emit a double operation on a float operand.
        let actual = self.infer_expression(node, subject == 'float64' ? subject : '')
        if actual == '':
            return ''
        # A suffixed literal is compared by value with what its conversion gives.
        let suffixed = node.kind == 'UnaryExpression' ? node.children.get(0) : node
        let storage = refinement_storage(actual)
        if (suffixed.kind == 'CustomNumericLiteral' and storage not in ['bool', 'byte', 'char', 'complex', 'string'] and
                not integer_type(storage) and not floating_type(storage)):
            let shown = self.records.shown(actual, source_types=true)
            self.error(suffixed.token, 'E0383', `A suffixed literal in a pattern must give a number, bool, char, byte or string, not {shown}`,
                       help='Bind the value with a name and compare it in a guard')
            return ''
        let integer = signed_integer_literal(node)
        let rank = argument_rank(node)
        let type_name = actual
        if integer is not None and subject in ['byte', 'int8', 'int32', 'int64', 'float32', 'float64']:
            if not self.fits_narrow_literal(subject, node):
                return ''
            type_name := self.adapt_junction_operand(node, actual, subject)
        else if rank == 1 and floating_type(actual) and floating_type(subject):
            type_name := self.adapt_junction_operand(node, actual, subject)
        self.annotate(node, type_name)
        return type_name

    fn range_pattern(self, pattern: Node, subject: string) -> bool:
        if not (subject in ['int8', 'int32', 'int64']):
            self.error(pattern.token, 'E0300', 'Range pattern requires an integer subject')
            return false
        let lower = pattern.children.get(0)
        let upper = pattern.children.get(1)
        let lower_type = self.pattern_literal(lower, subject)
        let upper_type = self.pattern_literal(upper, subject)
        if lower_type == '' or upper_type == '':
            return false
        if lower_type != subject or upper_type != subject:
            self.error(pattern.token, 'E0300', 'Match range endpoints must match the integer subject type')
            return false
        let start = signed_integer_literal(lower)
        let stop = signed_integer_literal(upper)
        if start is None or stop is None:
            self.error(pattern.token, 'E0376', 'Match range endpoints must be integer constants')
            return false
        if (start ?? 0) > (stop ?? 0):
            self.error(pattern.token, 'E0376', 'Match range start must not exceed its end')
            return false
        return true

    fn alternative_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let common = PatternBindings()
        if not self.check_alternative(pattern.children.get(0), subject, common):
            return false
        for index in 1..pattern.children.len():
            let alternative = PatternBindings()
            if not self.check_alternative(pattern.children.get(index), subject, alternative):
                return false
            if not common.agrees(alternative):
                let hint = self.variant_spelling(common.ordered, self.variant_spelling(alternative.ordered, ''))
                self.error(pattern.token, 'E0376', 'OR pattern alternatives must define the same bindings', help=hint)
                return false
        for binding in common.ordered:
            if not names.add(binding):
                self.error(pattern.token, 'E0360', `Pattern name '{binding.name}' is bound more than once`)
                return false
        return true

    fn record_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let layout = self.records.get(subject)
        let nominal = self.pattern_nominal_kind(pattern)
        let requested = self.classes.get(self.records.base(nominal))
        if requested is ClassLayout:
            if not self.destructured_class(pattern, subject, requested, [], {}, matching=names):
                return false
            self.annotate(pattern, subject)
            return true
        let written = self.records.get(nominal)
        if layout is RecordLayout and written is RecordLayout and layout.name == written.name:
            self.annotate(pattern, subject)
            return self.record_pattern_fields(pattern, subject, layout, names)
        if layout is RecordLayout and written is RecordLayout:
            self.error(pattern.token, 'E0300', 'Struct pattern requires a class subject')
            return false
        self.skip(pattern.token)
        return false

    fn record_pattern_fields(self, pattern: Node, subject: string, layout: RecordLayout, names: PatternBindings) -> bool:
        let fields: set[string] = {}
        let arguments = self.records.bindings(layout, subject)
        for field in pattern.children:
            if field.kind == 'RestPattern':
                if field.value != '_':
                    if self.records.owner_of_variant(layout.name) is not None:
                        self.error(field.token, 'E0376', 'A variant pattern cannot name the rest of the fields')
                        return false
                    let target = self.record_rest_type(field, layout, arguments, fields)
                    if target == '' or not self.bind_pattern(field, target, names):
                        return false
                continue
            if fields.contains(field.value):
                self.error(field.token, 'E0360', `Record field '{field.value}' appears more than once`)
                return false
            fields.add(field.value)
            let entry = layout.field(field.value)
            if entry is RecordField:
                let kind = self.records.substitute(entry.kind, arguments)
                if not self.check_pattern(field.children.get(0), kind, names):
                    return false
            else if self.records.owner_of_variant(layout.name) is not None:
                self.unknown_variant_field(field.token, layout, field.value, `Unknown variant field '{field.value}'`)
                return false
            else:
                self.unknown_record_field(layout, field, `Unknown record field '{field.value}'`)
                return false
        return true

    fn record_rest_type(self, tail: Node, source: RecordLayout, arguments: map[string, string], used: set[string]) -> string:
        let kind = self.annotation(tail.children.get(0))
        if kind == '':
            return ''
        let target = self.records.get(kind)
        if target is not RecordLayout or self.records.refinements.get(kind) is not None or self.records.owner_of_variant(kind) is not None:
            self.error(tail.token, 'E0376', 'Record rest requires a nominal record destination')
            # The type was written explicitly. Keep the binding to avoid
            # reporting a second, unrelated undefined name on its uses.
            return kind
        if target.invariants.len() != 0:
            self.skip(tail.token)
            return ''
        let bindings = self.records.bindings(target, kind)
        let matches = target.fields.len() == source.fields.len() - used.len()
        for field in target.fields:
            let original = source.field(field.name)
            if used.contains(field.name) or original is not RecordField:
                matches := false
                break
            if self.records.substitute(original.kind, arguments) != self.records.substitute(field.kind, bindings):
                matches := false
                break
        if not matches:
            self.error(tail.token, 'E0376', 'Record rest destination must have exactly the remaining fields and types')
            return ''
        self.annotate(tail, kind, '@record-rest')
        return kind

    fn enum_pattern(self, pattern: Node, subject: string, enumeration: EnumLayout, names: PatternBindings, selects_member: bool) -> Option[bool]:
        if not (pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'BareStructPattern', 'StructPattern']):
            return None
        let variant = variant_name(pattern)
        let layout = self.records.get(enumeration.records.get(variant, ''))
        if pattern.value.contains('.'):
            let written = self.records.get(pattern.value)
            if written is RecordLayout:
                let owner = self.records.owner_of_variant(written.name)
                if owner is EnumLayout and owner.name != enumeration.name:
                    self.error(pattern.token, 'E0300', `'{pattern.value}' is a variant of {owner.source_name}, and the subject is {enumeration.source_name}`)
                    return false
                if owner is None:
                    self.error(pattern.token, 'E0376', `'{pattern.value}' is a type, not a variant`)
                    return false
            else:
                let parts = pattern.value.split('.')
                let _ = parts.pop()
                let owner = self.records.enum_type('.'.join(parts))
                if owner is EnumLayout:
                    self.error(pattern.token, 'E0362', `Enum '{owner.source_name}' has no variant '{variant}'`,
                               help=self.variant_names(owner))
                else:
                    self.error(pattern.token, 'E0361', `Unknown variant '{pattern.value}'`)
                return false
        if layout is RecordLayout:
            if pattern.kind == 'ShorthandPattern':
                let owner = enumeration.source_name
                let advice = ''.join(['Write `', variant, ': other` to bind the field, or `', variant, ': ', owner, '.', variant, '` to match the variant'])
                self.error(pattern.token, 'E0324', `'{variant}' names the field and a variant of {owner}`, help=advice)
                return false
            if pattern.kind == 'StructPattern' and layout.fields.len() == 0:
                self.error(pattern.token, 'E0308', `Variant '{layout.source_name}' has no fields`,
                           help=self.variant_construction(layout))
                return false
            let arguments = self.records.variant_arguments(enumeration, variant, subject)
            if arguments is not list[string]:
                if self.records.variant_viable(enumeration, variant, subject):
                    self.skip(pattern.token)
                    return false
                let template = enumeration.variant_results.get(variant, '')
                let result = self.records.shown(template, source_types=true)
                let given = self.records.shown(subject, source_types=true)
                self.error(pattern.token, 'E0321', `{variant} builds {result}, so it never matches a value of {given}`,
                           help='Remove the pattern: the match needs no arm for this variant')
                return false
            self.annotate(pattern, subject, variant=variant, selects_member=selects_member)
            let record_type = self.records.apply_type(layout.name, arguments)
            return self.record_pattern_fields(pattern, record_type, layout, names)
        if pattern.kind == 'StructPattern':
            self.error(pattern.token, 'E0362', `Enum '{enumeration.source_name}' has no variant '{variant}'`,
                       help=self.variant_names(enumeration))
            return false
        return None

    fn union_members(self, held: string) -> list[string]:
        let members = self.records.arguments(held)
        if self.records.base(held) == 'Option' and self.records.base(members.get(0)) == 'Union':
            return self.records.arguments(members.get(0))
        return members

    fn named_type_test(self, target: Node) -> Option[Node]:
        if target.kind == 'IndexExpression' and target.children.len() == 2:
            let base = self.named_type_test(target.children.get(0))
            let part = self.bracket_type(target.children.get(1))
            if base is Node and base.children.len() == 0 and part is Node:
                return Node('TypeAnnotation', base.value, base.token, [part])
            return None
        if target.kind not in ['Identifier', 'ClassMemberAccess'] or self.lookup(target.value) >= 0:
            return None
        let name = target.value
        let part = target
        loop part.children.len() == 1 and part.children.get(0).kind == 'ClassMemberAccess':
            part := part.children.get(0)
            name := `{name}.{part.value}`
        let arguments: list[Node] = []
        if part.children.len() == 1 and part.children.get(0).kind == 'TypeArguments':
            arguments := part.children.get(0).children
        else if part.children.len() != 0:
            return None
        let parameter = self.active_generics.aliases.get(name, name)
        let known = (name == 'Error' or self.active_generics.names.contains(parameter) or self.records.named_type(name) or
                    (name == 'PipelineError' and self.records.contains(PIPELINE_ERROR_KIND)) or
                    self.records.contains(name) or self.records.enum_type(name) is not None or
                    self.records.class_types.get(name) is not None or self.records.protocol_layout(name) is not None)
        return known ? Node('TypeAnnotation', name, target.token, arguments) : None

    fn testable_protocol(self, kind: string) -> bool:
        if kind.starts_with('.row.'):
            return false
        return kind == 'sigil_module_3_std_8_language_4_core___Error' or self.records.protocol_layout(kind) is not None

    fn protocol_display(self, kind: string) -> string:
        return kind == 'sigil_module_3_std_8_language_4_core___Error' ? 'Error' : self.records.shown(kind, source_types=true)

    fn protocol_test_advice(self, kind: string, selected: string, subject: string) -> string:
        if self.records.enum_type(kind) is EnumLayout:
            return `Keep the {selected} in a field of a record, and test for the record`
        let expected = self.testable_protocol(kind) ? self.protocol_display(kind) : subject
        return `Test for a class or a record that conforms to {expected}`

    fn protocol_test_arguments(self, written: Node) -> bool:
        if written.kind != 'TypeAnnotation' or written.children.len() != 0 or self.records.named_type(written.value):
            return true
        let record_layout = self.records.get(written.value)
        let class_name = self.records.class_types.get(written.value, written.value)
        let class_layout = self.classes.get(class_name)
        let count = record_layout is RecordLayout ? record_layout.generics.names.len() :
            (class_layout is ClassLayout ? class_layout.generics.names.len() : 0)
        if count == 0:
            return true
        let arguments: list[string] = []
        for _ in 0..count:
            arguments.append('int32')
        let backtick = '`'
        let name = written.value
        self.error(written.token, 'E0322', `The test for '{name}' needs its type arguments`,
            note='A protocol value does not say which ones to use',
            help=`Write them, such as {backtick}{name}[{', '.join(arguments)}]{backtick}, or {backtick}{name} \{ ... \}: {name}[...]{backtick} in a pattern`)
        return false

    fn held_type_display(self, written: Node, kind: string) -> string:
        if written.children.len() != 0:
            return type_source(written)
        let record_layout = self.records.get(kind)
        if record_layout is RecordLayout:
            return record_layout.source_name
        let class_layout = self.classes.get(self.records.base(kind))
        if class_layout is ClassLayout:
            return class_layout.node.value
        let enumeration = self.records.enum_type(kind)
        return enumeration is EnumLayout ? enumeration.source_name : self.protocol_display(kind)

    fn protocol_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let named = pattern.kind == 'TypePattern'
        let written = named ? pattern.children.get(1) : Node('TypeAnnotation', pattern.value, pattern.token, [])
        if not named and not self.protocol_test_arguments(written):
            return false
        let before = self.errors.len()
        let concrete = self.annotation(written)
        if concrete == '':
            if not named and self.errors.len() > before and self.errors.get(before).code == 'E0361':
                let issue = self.errors.get(before)
                self.errors.set(before, AnalysisIssue { ...issue, message: `Unknown record or class '{pattern.value}'` })
            return false
        let layout = self.records.get(concrete)
        let known_class = self.classes.get(self.records.base(concrete)) is ClassLayout
        let subject_name = self.protocol_display(subject)
        let concrete_name = self.held_type_display(written, concrete)
        if layout is not RecordLayout and not known_class:
            self.error(written.token, 'E0322', `A value of protocol {subject_name} cannot be tested for {concrete_name}`,
                note='A protocol value holds an object of a class, or a record',
                help=self.protocol_test_advice(concrete, concrete_name, subject_name))
            return false
        let failure = self.records.value_conformance(concrete, subject, self.active_generics)
        if failure != '':
            self.error(written.token, 'E0322', `A value of protocol {subject_name} never holds {concrete_name}`,
                note=failure, help=`Test for a type that conforms to {subject_name}`)
            return false
        self.annotate(pattern, concrete, '@protocol-pattern', concrete, selects_member=true)
        if named:
            return self.check_pattern(pattern.children.get(0), concrete, names)
        if layout is RecordLayout:
            return self.record_pattern_fields(pattern, concrete, layout, names)
        let object_layout = self.classes.get(self.records.base(concrete))
        if object_layout is ClassLayout:
            return self.destructured_class(pattern, concrete, object_layout, [], {}, matching=names)
        self.skip(pattern.token)
        return false

    fn type_test(self, node: Node, type_node: Node) -> string:
        let subject = node.children.get(0)
        let narrowed = subject.kind == 'Identifier' ? self.narrowed.get(self.lookup(subject.value), '') : ''
        let inner_test = self.testable_protocol(narrowed) and self.annotation(type_node) != narrowed
        let held = inner_test ? self.expression_type(subject) : self.option_storage_type(subject)
        if held == '':
            return ''
        let family = self.records.base(held)
        let protocol_value = self.testable_protocol(held)
        if family not in ['Union', 'Option'] and not protocol_value:
            self.reject_member_subject(held, node.token)
            return ''
        let requested = self.annotation(type_node)
        if requested == '':
            return ''
        if protocol_value:
            let actual_name = self.protocol_display(held)
            let requested_name = self.held_type_display(type_node, requested)
            if self.records.get(requested) is None and self.classes.get(self.records.base(requested)) is None:
                self.error(type_node.token, 'E0322', `A value of protocol {actual_name} cannot be tested for {requested_name}`,
                           note='A protocol value holds an object of a class, or a record',
                           help=self.protocol_test_advice(requested, requested_name, actual_name))
                return ''
            let failure = self.records.value_conformance(requested, held, self.active_generics)
            if failure != '':
                self.error(type_node.token, 'E0322', `A value of protocol {actual_name} never holds {requested_name}`,
                           note=failure, help=`Test for a type that conforms to {actual_name}`)
                return ''
            self.annotate(node, 'bool', '@type-test', requested)
            return 'bool'
        let variants = self.union_members(held)
        let selected = self.records.base(requested) == 'Union' ? self.records.arguments(requested) : [requested]
        for member in selected:
            if not variants.contains(member):
                self.reject_member_type(type_node.token, requested, held)
                return ''
        self.annotate(node, 'bool', '@type-test', requested)
        return 'bool'

    fn pattern_nominal_kind(self, pattern: Node) -> string:
        let alias = self.records.alias_type(pattern.value)
        let kind = match alias:
            Ok(value) => value
            Err(_) => ''
        if kind != '':
            return kind
        let layout = self.records.get(pattern.value)
        if layout is RecordLayout:
            return layout.name
        return self.records.class_types.get(pattern.value, '')

    fn union_enum_choice(self, pattern: Node, subject: string) -> string:
        let choice = ''
        let variant = variant_name(pattern)
        for member in self.records.arguments(subject):
            let owner = self.records.enum_type(member)
            if owner is not EnumLayout or not owner.records.contains(variant):
                continue
            if pattern.value.contains('.'):
                let named = self.records.get(pattern.value)
                if named is not RecordLayout or named.name != owner.records.get(variant, ''):
                    continue
            if choice != '':
                self.error(pattern.token, 'E0322', `Ambiguous variant '{variant}' in {self.records.shown(subject)}`)
                return ''
            choice := member
        return choice

    fn union_shape_members(self, pattern: Node, variants: list[string]) -> list[string]:
        let matches: list[string] = []
        if pattern.kind == 'StructPattern':
            let nominal = self.records.base(self.pattern_nominal_kind(pattern))
            for kind in variants:
                if self.records.base(kind) == nominal:
                    matches.append(kind)
        else if pattern.kind == 'ListPattern':
            for kind in variants:
                if self.records.base(kind) == 'list':
                    matches.append(kind)
        else if pattern.kind == 'ResultPattern':
            for kind in variants:
                if self.records.base(kind) == 'Result':
                    matches.append(kind)
        else if pattern.kind == 'TuplePattern':
            let count = pattern.children.len()
            let rest = count > 0 and pattern.children.get(count - 1).kind == 'RestPattern'
            let prefix = rest ? count - 1 : count
            for kind in variants:
                let arguments = self.records.arguments(kind)
                let family = self.records.base(kind)
                if family == 'tuple...' and rest and prefix <= 1:
                    matches.append(kind)
                else if family in ['tuple', 'Entry'] and (rest and arguments.len() >= prefix or not rest and arguments.len() == prefix):
                    matches.append(kind)
        return matches

    fn union_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let variants = self.union_members(subject)
        if pattern.kind == 'TypePattern':
            let annotation = pattern.children.get(1)
            let selected = self.annotation(annotation)
            if selected == '':
                return false
            let cases = self.records.base(selected) == 'Union' ? self.records.arguments(selected) : [selected]
            for kind in cases:
                if not variants.contains(kind):
                    self.reject_member_type(annotation.token, selected, subject)
                    return false
            self.selected_pattern_types.set(constant_site(pattern), selected)
            self.annotate(pattern, selected, selects_member=true)
            return self.check_pattern(pattern.children.get(0), selected, names)
        if pattern.kind in ['StructPattern', 'ListPattern', 'TuplePattern', 'ResultPattern']:
            if pattern.kind == 'StructPattern' and self.pattern_nominal_kind(pattern) == '':
                self.error(pattern.token, 'E0361', `Unknown record or class '{pattern.value}'`)
                return false
            let choices = self.union_shape_members(pattern, variants)
            let shape = match pattern.kind:
                'StructPattern' => pattern.value
                'ListPattern' => 'a list pattern'
                'TuplePattern' => 'a tuple pattern'
                _ => 'a Result pattern'
            let shown = self.pattern_subject(subject)
            if choices.len() == 0:
                self.error(pattern.token, 'E0322', `{shape} matches no member of {shown}`,
                           note=self.pattern_member_note(subject), help='Match one of the members')
                return false
            if choices.len() > 1:
                let candidates = self.pattern_names(choices)
                let advice = ''.join(['Annotate the pattern with the member, such as `...: ', candidates.get(0), '`'])
                self.error(pattern.token, 'E0324', `{shape} could match more than one member of {shown}`,
                           note=`candidates are {', '.join(candidates)}`, help=advice)
                return false
            let selected = choices.get(0)
            if not self.check_pattern(pattern, selected, names):
                return false
            self.selected_pattern_types.set(constant_site(pattern), selected)
            self.annotate(pattern, selected, selects_member=true)
            return true
        if pattern.kind == 'NoneLiteral':
            if self.records.base(subject) == 'Option':
                self.annotate(pattern, subject)
                return true
            let _ = self.reject_union_absence(pattern.token, subject)
            return false
        if pattern.kind == 'RangePattern':
            let signed = signed_integer_literal(pattern.children.get(0))
            let upper = signed_integer_literal(pattern.children.get(1))
            if signed is None or upper is None:
                self.error(pattern.token, 'E0376', 'Match range endpoints must be integer constants')
                return false
            # Both endpoints must fit the same integer member. A floating
            # member may accept a literal, but cannot select a range.
            let selected = ''
            for candidate in ['int32', 'int64', 'int8']:
                if variants.contains(candidate) and fits_integer(candidate, signed) and fits_integer(candidate, upper):
                    selected := candidate
                    break
            if selected == '':
                self.error(pattern.token, 'E0322', `No integer member of {self.pattern_subject(subject)} holds this range`,
                           help='Match a range on an integer member')
                return false
            self.selected_pattern_types.set(constant_site(pattern), selected)
            self.annotate(pattern, selected, selects_member=true)
            return self.range_pattern(pattern, selected)
        if pattern.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral',
                            'StringLiteral', 'BooleanLiteral', 'CustomNumericLiteral', 'UnaryExpression']:
            let actual = self.infer_expression(pattern, '')
            if actual == '':
                return false
            let selected = self.pattern_union_member(variants, actual, pattern)
            if selected == '':
                self.reject_union_literal(pattern.token, subject, actual)
                return false
            if self.pattern_literal(pattern, selected) == '':
                return false
            self.selected_pattern_types.set(constant_site(pattern), selected)
            self.annotate(pattern, selected, selects_member=true)
            return true
        self.skip(pattern.token)
        return false

    fn pattern_union_member(self, variants: list[string], actual: string, pattern: Node) -> string:
        if variants.contains(actual):
            return actual
        for candidate in ['int32', 'int64', 'float32', 'float64', 'complex']:
            if variants.contains(candidate) and self.records.accepts(candidate, actual):
                return candidate
        if variants.contains('int8') and self.can_store('int8', actual, pattern):
            return 'int8'
        for kind in variants:
            if self.records.accepts(kind, actual):
                return kind
        return ''

    fn whole_member_pattern(self, pattern: Node) -> bool:
        if irrefutable(pattern):
            return true
        if pattern.kind in ['StructPattern', 'TuplePattern']:
            for child in pattern.children:
                if child.kind == 'RestPattern':
                    continue
                let nested = child.kind == 'MapEntry' ? child.children.get(0) : child
                if not self.whole_member_pattern(nested):
                    return false
            return true
        return false

    fn covered_member(self, candidate: string, patterns: list[Node], literal_coverage: bool = true) -> bool:
        let positive = false
        let negative = false
        for pattern in patterns:
            if pattern.kind in ['BindingPattern', 'OrPattern']:
                if self.covered_member(candidate, pattern.children, literal_coverage):
                    return true
                continue
            let selected = self.selected_pattern_types.get(constant_site(pattern), '')
            if pattern.kind != 'TypePattern' and self.records.enum_type(selected) is not None:
                continue
            if irrefutable(pattern):
                return true
            if pattern.kind == 'TypePattern' and self.whole_member_pattern(pattern.children.get(0)):
                let kind = self.annotation(pattern.children.get(1))
                let owner = self.records.enum_type(kind)
                if owner is EnumLayout and owner.records.get(variant_name(pattern.children.get(0))) is not None:
                    continue
                if kind == candidate or (self.records.base(kind) == 'Union' and self.records.arguments(kind).contains(candidate)):
                    return true
            if self.whole_member_pattern(pattern) and self.union_shape_members(pattern, [candidate]).contains(candidate):
                return true
            if candidate == 'bool' and pattern.kind == 'BooleanLiteral':
                positive := positive or pattern.value == 'true'
                negative := negative or pattern.value == 'false'
        return literal_coverage and positive and negative

    fn covers_union(self, subject: string, patterns: list[Node]) -> bool:
        if self.records.base(subject) == 'Option':
            let absent = false
            for pattern in patterns:
                if irrefutable(pattern):
                    return true
                absent := absent or pattern.kind == 'NoneLiteral'
            if not absent:
                return false
        for candidate in self.union_members(subject):
            if not self.covered_member(candidate, patterns):
                return false
        return true

    fn ambiguous_variant_pattern(self, pattern: Node, subject: string, union_kind: string, owner: EnumLayout) -> bool:
        if pattern.kind != 'StructPattern' or pattern.value.contains('.'):
            return false
        let nominal = self.pattern_nominal_kind(pattern)
        if nominal == '':
            return false
        for candidate in self.records.arguments(union_kind):
            if self.records.base(candidate) != nominal:
                continue
            let fields: list[string] = []
            for field in pattern.children:
                fields.append(field.kind == 'RestPattern' ? '..._' : field.value)
            let contents = fields.len() == 0 ? '{}' : ''.join(['{ ', ', '.join(fields), ' }'])
            let name = pattern.value
            let written = `{name} {contents}`
            let member = self.records.shown(candidate, source_types=true)
            let shown = self.records.shown(subject, source_types=true)
            let variant = self.records.get(owner.records.get(name, ''))
            let prefix = variant is RecordLayout and variant.fields.len() != 0 ?
                ''.join(['`', owner.source_name, '.', written, '` for the variant, or ']) : ''
            let advice = ''.join(['Write ', prefix, '`', written, ': ', member, '`'])
            self.error(pattern.token, 'E0324', `{name} could match more than one member of {shown}`,
                       note=`candidates are the variant {owner.source_name}.{name} and {member}`, help=advice)
            return true
        return false
