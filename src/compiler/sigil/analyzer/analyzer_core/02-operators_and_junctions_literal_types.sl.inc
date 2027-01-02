    fn range_type(self, node: Node) -> string:
        let lower = refinement_storage(self.expression_type(node.children.get(0)))
        let upper = refinement_storage(self.expression_type(node.children.get(1)))
        if lower == '' or upper == '':
            return ''
        if not integer_type(lower) or not integer_type(upper):
            self.error(node.token, 'E0300', 'Range bounds must be integer types')
            return ''
        let element = lower == upper ? lower : lower == 'int64' or upper == 'int64' ? 'int64' : 'int32'
        if not self.place_joined_literals([node.children.get(0), node.children.get(1)], [lower, upper], element):
            return ''
        return self.records.apply_type('range', [element])

    fn junction_contains_union(self, kind: string) -> bool:
        let family = self.records.base(kind)
        if family == 'Union':
            return true
        if family in ['any', 'all', 'tuple', 'tuple...', 'Result', 'map', 'Option', 'Iterator', 'array', 'list', 'set']:
            for part in self.records.arguments(kind):
                if self.junction_contains_union(part):
                    return true
        return false

    fn junction_literal(self, node: Node, expected: string) -> string:
        let mode = node.value.lower()
        let searched = expected.starts_with('@search:') ? expected.slice(8, expected.len()) : ''
        let scalar_place = expected.starts_with('@call:') ? expected.slice(6, expected.len()) : ''
        let contextual = self.records.junction(expected) and not expected.contains('$')
        let allowed = contextual ? self.records.arguments(expected) : []
        let payload = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        let preserve_refinement = payload.contains('.refined.') and not contextual and not self.records.junction(payload)
        let wide_real = (payload == 'float64' or scalar_place == 'float64' or expected == '@wide-float' or
                         allowed.contains('float64') and not allowed.contains('float32'))
        if contextual and self.records.base(expected) != mode:
            self.error(node.token, 'E0373', `Cannot initialize {self.records.base(expected)} junction with {mode} constructor`)
            return ''
        if not contextual and node.children.len() == 0:
            self.error(node.token, 'E0373', `Empty {mode} junction requires an expected type`)
            return ''
        let placed: list[string] = []
        for child in node.children:
            let hint = allowed.len() == 1 ? allowed.get(0) : preserve_refinement ? payload : ''
            if hint == '' and child.kind in ['JunctionLiteral', 'ListLiteral', 'ArrayLiteral', 'MapLiteral', 'SetLiteral', 'TupleLiteral']:
                let matching: list[string] = []
                for place in allowed:
                    if (child.kind == 'JunctionLiteral' and self.records.base(place) == child.value.lower() or
                            self.collection_literal_member(child, place)):
                        matching.append(place)
                if matching.len() == 1:
                    hint := matching.get(0)
            if child.kind == 'JunctionLiteral' and scalar_place != '':
                hint := expected
            if searched != '':
                hint := self.searched_collection_hint(child, searched)
            let literal_float = wide_real and (argument_rank(child) == 1 or
                                child.kind == 'IntegerLiteral' and integer_literal(child.value) is None)
            let actual = self.expression_type(child, literal_float ? '@wide-float' : hint)
            if searched != '' and self.records.base(actual) == 'map':
                actual := self.place_searched_map(child, actual, searched)
            if actual == '':
                return ''
            if self.records.holds_task(actual):
                self.error(child.token, 'E0382', `A junction cannot hold '{self.records.shown(actual)}', because nothing can await a Task inside it`,
                           help='Keep the values in a list, and loop over it with one Task for each value')
                return ''
            if self.records.base(actual) == 'Union':
                if allowed.len() == 1 and self.records.protocol_layout(hint) is RecordLayout:
                    if not self.can_store(hint, actual, child):
                        return ''
                    placed.append(hint)
                    continue
                # The junction stores the converted value without the union tag.
                # Keep the source annotation for codegen's per-child conversion.
                let destination = ''
                for allowed_kind in allowed:
                    if (not self.junction_contains_union(allowed_kind) and self.records.accepts(allowed_kind, actual) and
                        self.can_store(allowed_kind, actual, child)):
                        destination := allowed_kind
                        break
                if destination != '':
                    placed.append(destination)
                    continue
                let shown = self.records.shown(actual, source_types=true)
                let note = allowed.len() == 0 ? '' : self.union_conversion_note(allowed.get(allowed.len() - 1), actual)
                self.error(child.token, 'E0382', `{shown} is not supported as a junction member`, note=note)
                return ''
            if self.junction_contains_union(actual):
                let shown = self.records.shown(actual, source_types=true)
                self.error(child.token, 'E0382', `{shown} is not supported as a junction member`)
                return ''
            let chosen = contextual or preserve_refinement ? actual : refinement_storage(actual)
            if numeric_type(scalar_place) and signed_integer_literal(child) is not None:
                if not self.fits_narrow_literal(scalar_place, child):
                    return ''
                if scalar_place != 'byte':
                    chosen := scalar_place
            if contextual and not allowed.contains(actual):
                chosen := ''
                for target in allowed:
                    if self.records.refinements.get(target) is RefinementLayout and refinement_storage(target) == actual:
                        chosen := self.refinement_literal(child, target, actual)
                        if chosen == '':
                            return ''
                        if chosen == target:
                            break
                        chosen := ''
                    let protocol_target = self.records.protocol_layout(target)
                    if protocol_target is RecordLayout:
                        if self.records.value_conformance(actual, target, self.active_generics) == '':
                            self.place_protocol(child, actual, target, protocol_target, child.token)
                            chosen := target
                            break
                        continue
                    if self.records.junction_retype(actual, target):
                        self.place_junction_members(child, actual, target, child.token)
                        chosen := target
                        break
                    let signed = signed_integer_literal(child) is not None
                    if target in ['int8', 'int32'] and signed and not self.fits_narrow_literal(target, child):
                        return ''
                    let literal_number = signed and floating_type(target) and integer_type(actual)
                    if not literal_number and not (target == 'int8' and signed and self.can_store(target, actual, child)):
                        continue
                    chosen := target
                    break
                if chosen == '':
                    self.error(child.token, 'E0382', `Junction member type {self.records.shown(actual, source_types=true)} is not allowed by {self.records.shown(expected, source_types=true)}`)
                    return ''
            placed.append(chosen)
        let result = contextual ? expected : self.records.apply_type(mode, placed)
        self.annotate(node, result, '@junction-tags', self.records.apply_type('tuple', placed))
        return result

    fn collection_placement(self, target: string, actual: string, value: Node, site: Option[Token] = None) -> string:
        if target == '':
            return refinement_storage(actual)
        if self.records.merges_collection_keys(target, actual):
            self.merged_key_error(value.token, target, actual)
            return ''
        if target != actual and self.defer_pure_callback(target, actual, value):
            return target
        # Functions and closures retain their own annotation. Use the
        # declared callable type for the common collection element only.
        if self.records.is_callable_kind(target) and self.records.is_callable_kind(actual) and self.records.accepts(target, actual):
            return target
        if target != actual and numeric_type(target) and self.records.accepts(target, actual):
            return target
        # A narrow element takes a value computed at compile time as a declaration does.
        if target in ['int8', 'int32'] and target != actual and value.kind == 'ComptimeExpression' and self.can_store(target, actual, value):
            return target
        if (target.contains('.refined.') or actual.contains('.refined.')) and self.records.accepts(target, actual):
            return target
        if target == 'Option[int8]' and integer_type(actual):
            let placed = self.fit_generic_argument('int8', actual, value)
            return placed == 'int8' ? target : placed
        if self.records.base(target) == 'Option' and (self.records.accepts(target, actual) or
            self.contains_protocol_element(target) and self.can_store(target, actual, value)):
            return target
        if self.classes.get(self.records.base(target)) is ClassLayout and self.records.accepts(target, actual):
            return target
        if (target == JSON_TYPE or target.starts_with('Union[') or target.starts_with('Option[Union[') or
            self.records.protocol_layout(target) is RecordLayout):
            let placed = self.narrow_choice_operand(target, actual, value)
            if placed == '':
                return ''
            if self.can_store(target, placed, value, site):
                return target
            self.error(value.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(target)}`)
            return ''
        if self.is_numeric_choice(value, target):
            return self.adapt_junction_operand(value, actual, target)
        return self.fit_generic_argument(target, actual, value)

    fn collection_literal_member(self, node: Node, kind: string) -> bool:
        let family = self.records.base(kind)
        return match node.kind:
            'ArrayLiteral' => family == 'array'
            'ListLiteral' => family == 'list'
            'MapLiteral' => family == 'map'
            'SetLiteral' => family == 'set' or (node.children.len() == 0 and family == 'map')
            'TupleLiteral' => family == 'tuple...' or (family in ['tuple', 'Entry'] and self.records.arguments(kind).len() == node.children.len())
            _ => false

    fn collection_literal_hint(self, node: Node, expected: string) -> string:
        let payload = expected
        loop self.records.base(payload) == 'Option':
            payload := self.records.arguments(payload).get(0)
        if self.records.base(payload) != 'Union':
            return payload
        let hint = ''
        for arm in self.records.arguments(payload):
            let member = self.records.base(arm) == 'Option' ? self.records.arguments(arm).get(0) : arm
            if self.collection_literal_member(node, member):
                if hint != '':
                    return self.choose_literal_member(node, payload)
                hint := member
        return hint == '' ? payload : hint

    # With two members of the same shape, keep a directly assignable
    # literal first. Only then try the contextual conversions of its
    # elements. Do not analyze a branch twice or run a predicate here.
    fn choose_literal_member(self, node: Node, payload: string) -> string:
        if node.children.len() == 0:
            return payload
        let first = ''
        for arm in self.records.arguments(payload):
            let member = self.records.base(arm) == 'Option' ? self.records.arguments(arm).get(0) : arm
            if self.collection_literal_member(node, member):
                if self.literal_fits_member(node, member, false):
                    return payload
                if first == '' and self.literal_fits_member(node, member, true):
                    first := member
        return first == '' ? payload : first

    fn literal_fits_member(self, node: Node, member: string, adapt: bool) -> bool:
        let target = member
        loop node.kind != 'NoneLiteral' and self.records.base(target) == 'Option':
            target := self.records.arguments(target).get(0)
        if adapt:
            target := refinement_storage(target)
        if self.records.base(target) == 'Union':
            for part in self.records.arguments(target):
                if self.literal_fits_member(node, part, adapt):
                    return true
            return false
        if self.collection_literal_member(node, target):
            let arguments = self.records.arguments(target)
            let fixed = self.records.base(target) in ['tuple', 'Entry']
            for index in 0..node.children.len():
                let child = node.children.get(index)
                if child.kind == 'MapEntry':
                    if (not self.literal_fits_member(child.children.get(0), arguments.get(0), adapt) or
                       not self.literal_fits_member(child.children.get(1), arguments.get(1), adapt)):
                        return false
                else if child.kind == 'SpreadExpression':
                    if not self.literal_fits_member(child.children.get(0), target, false):
                        return false
                else if not self.literal_fits_member(child, arguments.get(fixed ? index : 0), adapt):
                    return false
            return true
        if node.kind == 'Parenthesized':
            return self.literal_fits_member(node.children.get(0), target, adapt)
        let number = signed_integer_literal(node)
        if number is int64:
            let own = fits_int32(number) ? 'int32' : 'int64'
            return self.records.accepts(target, own) or (adapt and target in ['int8', 'int32', 'int64'] and fits_integer(target, number))
        let source = match node.kind:
            'FloatLiteral' => 'float32'
            'StringLiteral' => 'string'
            'BooleanLiteral' => 'bool'
            'CharLiteral' => 'char'
            'ByteLiteral' => 'byte'
            'ComplexLiteral' => 'complex'
            'NoneLiteral' => 'none'
            _ => ''
        if node.kind == 'Identifier':
            let index = self.lookup(node.value)
            if index >= 0:
                source := self.bindings.get(index).type_name
        return source != '' and self.records.accepts(target, source)

    # A numeric join before union injection is sound only if the
    # destination has one numeric arm. With several, every fresh value
    # first selects its own member, including inside list spreads.
    fn tagged_numbers(self, expected: string) -> string:
        let payload = expected
        loop payload != JSON_TYPE and self.records.base(payload) == 'Option':
            payload := self.records.arguments(payload).get(0)
        if self.records.base(payload) == 'Union' and multiple_numeric_members(self.records.arguments(payload)):
            return payload
        return ''

    fn sequence_type(self, node: Node, expected: string) -> string:
        let family = node.kind == 'ArrayLiteral' ? 'array' : 'list'
        let hint = ''
        let expected_family = self.records.base(expected)
        let contextual_element = ''
        if expected_family == family or (family == 'list' and expected_family == 'array'):
            let element = self.records.arguments(expected).get(0)
            contextual_element := element
            if node.children.len() == 0 or not element.contains('$'):
                hint := element
        let element = node.children.len() == 0 ? hint : ''
        let values: list[Node] = []
        let kinds: list[string] = []
        let spreads = false
        let union_numbers = family == 'list' and hint.starts_with('Union[')
        let open_items: list[Node] = []
        # The reference reports every element that fails, not only the first.
        let failed = false
        for item in node.children:
            let spread = item.kind == 'SpreadExpression' and family == 'list'
            spreads := spreads or spread
            let item_hint = hint == '' and self.contextual_match(item) ? contextual_element : hint
            # Empty inner lists cannot infer their open parameter from a value.
            if item_hint == '' and item.kind == 'ListLiteral' and item.children.len() == 0 and self.records.base(contextual_element) == 'list':
                item_hint := contextual_element
            let actual = spread ? self.list_spread_type(item, hint, node.token) : self.expression_type(item, item_hint)
            if actual == '':
                if self.errors.len() == 0:
                    return ''
                failed := true
                continue
            if spread and hint != '' and self.records.merges_collection_keys(hint, actual):
                self.merged_key_error(item.token, hint, actual)
                return ''
            let placed = hint == '' ? refinement_storage(actual) : actual
            if not spread and hint != '' and not (union_numbers and numeric_type(actual)):
                placed := self.collection_placement(hint, actual, item, node.token)
                let target_family = self.records.base(hint)
                if (placed == actual and actual != hint and target_family in ['list', 'array', 'map', 'set'] and
                    self.records.base(actual) == target_family and self.records.accepts(hint, actual)):
                    placed := hint
            if placed == '':
                return ''
            if family == 'array' and hint != '' and not self.can_store(hint, placed, item):
                self.error(item.token, 'E0300', `Cannot assign {placed} to {hint}`, help=self.place_help(item, placed, hint, ''))
                return ''
            values.append(item)
            kinds.append(placed)
            if self.records.enum_type(placed) is not None and self.records.arguments(placed).contains('Unknown'):
                open_items.append(item)
        if failed:
            return ''
        # Numeric siblings in a fresh list have a common representation
        # before injection. Do not widen an unrelated mixed list or a spread.
        if not spreads and (union_numbers and self.tagged_numbers(hint) == '' or family == 'list' and hint == '' and kinds.len() > 1):
            let candidate = numeric_list_member(kinds)
            if candidate != '' and (hint == '' or self.records.accepts(hint, candidate)):
                if (not self.widen_stored_floats(values, kinds, candidate) or
                    not spreads and not self.place_joined_literals(values, kinds, candidate)):
                    return ''
                return self.checked_collection(self.records.apply_type(family, [candidate]), node.token)
        if union_numbers:
            for index in 0..kinds.len():
                let kind = kinds.get(index)
                let item = values.get(index)
                if numeric_type(kind) and item.kind != 'SpreadExpression':
                    let placed = self.collection_placement(hint, kind, item)
                    if placed == '':
                        return ''
                    kinds.set(index, placed)
        self.close_open_arms(values, kinds)
        # A generic element cannot dictate the type of a nonempty value.
        # Once siblings have supplied their evidence, its shape can still
        # close an empty nested literal, as in list[tuple[string, list[T]]].
        if hint == '' and contextual_element != '':
            for index in 0..kinds.len():
                let kind = kinds.get(index)
                if self.is_open(kind):
                    let closed = self.close_type(kind, contextual_element)
                    self.close_literal(values.get(index), closed)
                    kinds.set(index, closed)
        if family == 'list' and hint == '':
            if expected_family == 'Union' and kinds.contains('none'):
                let fitting: list[string] = []
                for member in self.records.arguments(expected):
                    if self.records.base(member) != 'list':
                        continue
                    let slot = self.records.arguments(member).get(0)
                    let fits = true
                    for kind in kinds:
                        if not self.records.accepts(slot, kind):
                            fits := false
                            break
                    if fits:
                        fitting.append(member)
                if fitting.len() == 1:
                    return fitting.get(0)
                if fitting.len() > 1:
                    let examples = ' and '.join(self.pattern_names(fitting))
                    let destination = self.records.shown(expected, source_types=true)
                    self.error(node.token, 'E0300', `The literal fits {examples}, both in {destination}`,
                               help='Give the literal a type of its own in a variable first')
                    return ''
            # Infer Option[T] from the non-None siblings before attempting
            # a disjoint union, which cannot represent absence.
            if contextual_element.starts_with('Option[$') and kinds.contains('none'):
                for index in 0..kinds.len():
                    let actual = kinds.get(index)
                    if actual != 'none' and self.records.base(actual) != 'Option':
                        kinds.set(index, self.records.apply_type('Option', [actual]))
            self.place_absent_members(kinds)
        for index in 0..kinds.len():
            let item = values.get(index)
            let placed = kinds.get(index)
            if element != '' and element != placed:
                let resolved = self.join_enum_choices(element, placed)
                if resolved != '':
                    element := resolved
                    continue
                if family == 'array' and hint == '' and floating_type(element) and floating_type(placed):
                    element := 'float64'
                    continue
                if family == 'list' and (hint == '' or spreads):
                    element := self.inferred_member(node, family, element, placed, kinds)
                    if element == '':
                        return ''
                    continue
                self.skip(item.token)
                return ''
            element := placed
        if element == '' and node.children.len() == 0:
            element := '@open'
        if element == '':
            self.skip(node.token)
            return ''
        if not self.widen_stored_floats(values, kinds, element):
            return ''
        for item in open_items:
            self.place_sequence_variant(item, element)
        let shape = family == 'array' ? [element, string(node.children.len())] : [element]
        return self.checked_collection(self.records.apply_type(family, shape), node.token)

    # The common storage type is only known after visiting every item.
    # Widen written literals before float32 rounding or range diagnostics.
    # A named float32 keeps its declared precision.
    fn widen_stored_floats(self, entries: list[Node], kinds: list[string], target: string) -> bool:
        if self.floating_literal_target(target) != 'float64':
            return true
        for index in 0..entries.len():
            let item = entries.get(index)
            if kinds.get(index) == 'float32' and self.literal_arithmetic(item):
                if not self.place_numeric_literals('float64', 'float32', item):
                    return false
        return true

    fn place_sequence_variant(self, item: Node, element: string) -> None:
        if item.kind != 'SpreadExpression':
            self.place_enum_choice(item, element)
            return
        let source = item.children.get(0)
        let concrete = self.records.apply_type('list', [element])
        self.place_enum_choice(item, concrete)
        loop source.kind == 'Parenthesized':
            self.place_enum_choice(source, concrete)
            source := source.children.get(0)
        if source.kind == 'ListLiteral':
            self.place_enum_choice(source, concrete)
            for child in source.children:
                self.place_sequence_variant(child, element)

    fn reject_protocol_literal(self, node: Node, family: string, left: string, right: string, kinds: list[string]) -> bool:
        if self.records.protocol_layout(left) is None and self.records.protocol_layout(right) is None:
            return false
        let member = self.records.protocol_layout(left) is RecordLayout ? left : right
        let shown = self.records.shown(member, source_types=true)
        let combined = self.records.union_type(kinds)
        let union_type = self.records.shown(combined, source_types=true)
        let misfit = ''
        for other in self.records.arguments(combined):
            if other != member and self.records.value_conformance(other, member, self.active_generics) != '':
                misfit := self.records.shown(other, source_types=true)
                break
        let row = member.starts_with('.row.')
        let label = row ? 'row type' : 'protocol'
        let hidden = row ? 'row' : 'protocol'
        let advice = misfit == '' ?
            `Annotate the {family} as {family}[{shown}]` :
            `{misfit} does not satisfy {shown}, so leave it out of the {family}`
        self.error(node.token, row ? 'E0312' : 'E0300', `{union_type} has {label} member {shown}`,
                   note=`A union tags each member by its concrete type, and a {hidden} value hides it`,
                   help=`{advice}, or use the record or class types themselves as union members`)
        return true

    # A later Option can hold an earlier None. Decide before constructing
    # intermediate unions, without changing evaluation order or source types.
    fn place_absent_members(self, kinds: list[string]) -> None:
        if not kinds.contains('none'):
            return
        for kind in kinds:
            if kind != 'none' and self.records.accepts(kind, 'none'):
                for index in 0..kinds.len():
                    if kinds.get(index) == 'none':
                        kinds.set(index, kind)
                return

    fn inferred_member(self, node: Node, family: string, left: string, right: string, kinds: list[string]) -> string:
        let joined = self.common_sequence_member(left, right)
        if joined != '':
            return joined
        if self.reject_protocol_literal(node, family, left, right, kinds):
            return ''
        # Remove subsumed members before validating storage. Otherwise a
        # derived class seen before its base makes the union appear invalid.
        return self.join_disjoint_branches([left, right], node.token)

    fn common_sequence_member(self, left: string, right: string) -> string:
        if (self.records.is_callable_kind(left) and self.records.is_callable_kind(right) and
            self.records.base(left) != 'PureCallable' and self.records.base(right) != 'PureCallable' and
            self.records.arguments(left) == self.records.arguments(right)):
            let effects = callable_effects(left)
            if effects == callable_effects(right):
                return self.records.apply_type(callable_effect_family('Callable', effects), self.records.arguments(left))
        if self.classes.get(self.records.base(left)) is ClassLayout and self.classes.get(self.records.base(right)) is ClassLayout:
            if self.records.accepts(left, right):
                return left
            if self.records.accepts(right, left):
                return right
        return self.join_list_members(left, right)

    fn join_list_members(self, left: string, right: string) -> string:
        # Do not let a wildcard match hide an ambiguous empty literal.
        if self.is_open(left) or self.is_open(right):
            return self.records.union_type([left, right])
        if self.branch_accepts(left, right):
            return left
        if self.branch_accepts(right, left):
            return right
        let joined = self.records.union_type([left, right])
        let members = self.records.arguments(joined)
        for member in members:
            if (self.records.enum_type(member) is None and self.records.base(member) not in ['list', 'set', 'map', 'tuple'] and
                member not in ['bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']):
                return ''
            for other in members:
                if other != member and self.records.accepts(other, member):
                    return ''
        return joined

    fn merged_key_error(self, token: Token, target: string, source: string) -> None:
        let given = self.records.shown(source, source_types=true)
        let wanted = self.records.shown(target, source_types=true)
        self.error(token, 'E0300', `Converting {given} to {wanted} can merge different keys`,
                   note='The target cannot hold every source key exactly',
                   help='Convert each key with an explicit cast')

    fn check_key_conversion(self, target: string, source: string, value: Node) -> bool:
        if not self.records.merges_key_values(target, source):
            return true
        if signed_integer_literal(value) is not None:
            return true
        self.merged_key_error(value.token, target, source)
        return false

    fn key_hint(self, hint: string, value: Node) -> string:
        if self.records.base(hint) != 'tuple' or value.kind != 'TupleLiteral':
            return self.expression_type(value, hint)
        let types: list[string] = []
        let fields = self.records.arguments(hint)
        for index in 0..value.children.len():
            let child = value.children.get(index)
            let wanted = index < fields.len() ? fields.get(index) : ''
            let actual = self.key_hint(wanted, child)
            if actual == '' or not self.check_key_conversion(wanted, actual, child):
                return ''
            types.append(self.fit_generic_argument(wanted, actual, child))
        let kind = self.records.apply_type('tuple', types)
        self.annotate(value, kind)
        return kind

    fn tuple_type(self, node: Node, expected: string, assignment: Option[Node] = None) -> string:
        let types: list[string] = []
        let family = self.records.base(expected)
        let hints = family in ['tuple', 'tuple...', 'Entry'] ? self.records.arguments(expected) : []
        let failed = false
        for index in 0..node.children.len():
            let hint = family == 'tuple...' ? hints.get(0) : index < hints.len() ? hints.get(index) : ''
            let value = node.children.get(index)
            if assignment is Node:
                hint := self.assignment_hint(assignment, index)
            let nested = assignment is Node and index < assignment.children.len() ? assignment.children.get(index) : None
            let actual = (nested is Node and nested.kind == 'TuplePattern' ? self.assignment_source(value, nested) :
                          self.expression_type(value, hint))
            if actual == '':
                if self.errors.len() == 0:
                    return ''
                failed := true
                continue
            # Destructuring reports lossy key conversions at the destination leaf.
            if nested is Node and nested.kind == 'IdentifierPattern' and hint != '' and self.records.merges_collection_keys(hint, actual):
                self.merged_key_error(nested.token, hint, actual)
                return ''
            let contextual = (hint.starts_with('Union[') or hint.contains('.refined.') or actual.contains('.refined.') or
                              self.records.base(actual) == 'Union' and self.records.protocol_layout(hint) is RecordLayout or
                              self.records.base(hint) == 'Option' and not hint.contains('$'))
            let kind = contextual ? self.collection_placement(hint, actual, value) : self.fit_generic_argument(hint, actual, value)
            if kind == '':
                return ''
            if (assignment is Node and (hint == 'int8' and kind in ['int32', 'int64'] or hint == 'int32' and kind == 'int64')
                and self.can_store(hint, kind, value)):
                kind := hint
            types.append(kind)
            # A later element may assign to a name used in this one.
            let snapshot = self.unpacked_numbers
            if snapshot is not None and integer_type(kind):
                let number = self.integer_constant(value)
                if number is int64:
                    snapshot.set(constant_site(value), number)
        if failed:
            return ''
        let written = self.records.apply_type('tuple', types)
        let signature = self.current_signature
        if signature is Signature and written.contains('$'):
            let direct = self.unpacked_prefix.get(`{node.token.line}:{node.token.column}`, 0)
            if direct < types.len():
                let copied = written
                if direct != 0:
                    let rest: list[string] = []
                    for index in direct..types.len():
                        rest.append(types.get(index))
                    copied := self.records.apply_type('tuple', rest)
                if not signature.tuple_copies.contains(copied):
                    signature.tuple_copies.append(copied)
        if family == 'tuple...' and self.records.accepts(expected, written):
            return expected
        return written

    fn complete_hash_variants(self, nodes: list[Node], kinds: list[string]) -> None:
        let whole = self.close_enum_choices(nodes, kinds)
        if whole is string:
            for index in 0..kinds.len():
                kinds.set(index, whole)

    fn hash_collection_type(self, node: Node, expected: string) -> string:
        let family = node.kind == 'MapLiteral' ? 'map' : 'set'
        if node.children.len() == 0:
            if self.records.base(expected) in ['map', 'set']:
                return self.checked_collection(expected, node.token)
            if self.open_depth > 0:
                return self.records.apply_type('set', ['@open'])
            self.skip(node.token)
            return ''
        let keys: list[Node] = []
        let values: list[Node] = []
        let key_types: list[string] = []
        let value_types: list[string] = []
        let arguments = self.records.base(expected) == family ? self.records.arguments(expected) : []
        let key_hint = arguments.len() > 0 ? arguments.get(0) : ''
        if family == 'map' and expected.starts_with('@search-key:'):
            key_hint := expected.slice(12, expected.len())
        let value_hint = arguments.len() > 1 ? arguments.get(1) : ''
        let failed = false
        for entry in node.children:
            if family == 'map' and (entry.kind != 'MapEntry' or entry.children.len() != 2):
                self.skip(entry.token)
                return ''
            let first = family == 'map' ? entry.children.get(0) : entry
            let next = self.key_hint(key_hint, first)
            if next == '' and self.errors.len() != 0:
                failed := true
                if family == 'map':
                    let _ = self.expression_type(entry.children.get(1), value_hint)
                continue
            if next == '' or not self.check_key_conversion(key_hint, next, first):
                return ''
            let placed = self.collection_placement(key_hint, next, first)
            if placed == '':
                return ''
            keys.append(first)
            key_types.append(placed)
            if family == 'map':
                let second = entry.children.get(1)
                let actual = self.expression_type(second, value_hint)
                if actual == '':
                    if self.errors.len() == 0:
                        return ''
                    failed := true
                    continue
                let stored = self.collection_placement(value_hint, actual, second)
                if stored == '':
                    return ''
                values.append(second)
                value_types.append(stored)
        if failed:
            return ''
        self.close_open_arms(keys, key_types)
        self.close_open_arms(values, value_types)
        self.complete_hash_variants(keys, key_types)
        self.complete_hash_variants(values, value_types)
        if key_hint == '':
            self.place_absent_members(key_types)
        if value_hint == '':
            self.place_absent_members(value_types)
        # Promote only when the entire key or value column is numeric.
        # A later non-number requires the original tags of earlier items.
        let key_number = key_hint == '' ? numeric_list_member(key_types) : ''
        let value_number = value_hint == '' and family == 'map' ? numeric_list_member(value_types) : ''
        let key = key_number == '' ? key_types.get(0) : key_number
        let value = family == 'map' and value_number == '' ? value_types.get(0) : value_number
        for index in 1..keys.len():
            let placed = key_types.get(index)
            if key_number == '' and placed != key:
                if key_hint != '':
                    self.skip(node.children.get(index).token)
                    return ''
                key := self.inferred_member(node, family, key, placed, key_types)
                if key == '':
                    return ''
            if family == 'map' and value_number == '' and value_types.get(index) != value:
                if value_hint != '':
                    self.skip(node.children.get(index).token)
                    return ''
                value := self.inferred_member(node, family, value, value_types.get(index), value_types)
                if value == '':
                    return ''
        if not self.widen_stored_floats(keys, key_types, key):
            return ''
        if family == 'map' and not self.widen_stored_floats(values, value_types, value):
            return ''
        if key_number != '' and not self.place_joined_literals(keys, key_types, key):
            return ''
        if value_number != '' and not self.place_joined_literals(values, value_types, value):
            return ''
        let kinds = family == 'map' ? [key, value] : [key]
        return self.checked_collection(self.records.apply_type(family, kinds), node.token)

    # Every literal that code generation decodes is checked here, so that `check` and `run` agree.
    fn text_escapes(self, node: Node, double_quote: bool = false) -> bool:
        let problem = string_escape_problem(node.value, double_quote=double_quote)
        if problem == '':
            return true
        self.error(node.token, 'E0380', `string literal has an {problem}`)
        return false

    # The message of a contract or of an assertion is a literal that has no type to infer.
    fn message_escapes(self, messages: list[Node]) -> None:
        for message in messages:
            let _ = self.text_escapes(message)

    fn string_template(self, node: Node) -> string:
        for part in node.children:
            if part.kind == 'TemplateText':
                if not self.text_escapes(part, double_quote=true):
                    return ''
                self.annotate(part, 'string')
                continue
            let kind = self.expression_type(part)
            if kind == '':
                return ''
            self.remember_text_evaluation(part, kind)
            if kind.contains('$'):
                self.defer_text_cast(kind)
                continue
            if kind == 'none' and gives_no_value(part):
                self.error(part.token, 'E0300', 'string interpolation does not support value type none',
                           note='A call that returns None gives no value')
                return ''
            if kind == 'none' or self.records.base(kind) == 'Matrix' or text_scalar(refinement_storage(kind)) or self.class_text_operand(part, kind):
                continue
            if self.records.junction(kind):
                if self.records.junction_printable(kind):
                    continue
                self.error(part.token, 'E0300', `string interpolation does not support value type {self.records.shown(kind)}`)
                return ''
            if (self.composite_text_kind(kind) or self.records.contains_class(kind) or
                    self.records.protocol_layout(kind) is RecordLayout):
                let shown = self.records.shown(kind, source_types=true)
                if not self.check_composite_text(kind, part.token, 'E0300', `string interpolation does not support value type {shown}`, {}):
                    return ''
                continue
            if self.text_container(kind, 0):
                continue
            if self.method_value_reads.get(purity_site(part)) is string:
                let label = self.method_value_label(part, self.records.shown(kind))
                self.error(part.token, 'E0300', `string interpolation does not support value type {label}`,
                           note='A function has no text', help=self.method_call_help(part))
            else if self.records.is_callable_kind(kind) or self.records.holds_task(kind):
                let shown = self.records.shown(kind, source_types=true)
                let note = self.records.base(kind) == 'Task' ? `{shown} values have no text` : ''
                self.error(part.token, 'E0300', `string interpolation does not support value type {shown}`, note=note)
            else:
                self.skip(part.token)
            return ''
        self.annotate(node, 'string', '@template')
        return 'string'

    fn defer_text_cast(self, kind: string, member: bool = false) -> None:
        let signature = self.current_signature
        if signature is Signature:
            let deferred = member ? signature.text_members : signature.text_casts
            if not deferred.contains(kind):
                deferred.append(kind)

    fn text_container(self, kind: string, depth: int64) -> bool:
        if depth >= 32:
            return false
        let family = self.records.base(kind)
        if family not in ['list', 'array', 'set', 'map', 'tuple', 'Option', 'Result', 'Union']:
            return false
        let parts = self.records.arguments(kind)
        let end = family == 'array' ? 1 : parts.len()
        for index in 0..end:
            let part = parts.get(index)
            if part != 'none' and not text_scalar(part) and not self.text_container(part, depth + 1):
                return false
        return true
