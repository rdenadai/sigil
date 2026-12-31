    # A collection literal inside a junction receives the same placement
    # that it would have as an individual comparison operand.
    fn junction_collection_hint(self, node: Node, target: string) -> string:
        if node.children.len() == 0:
            return ''
        for member in node.children:
            if not self.collection_literal_member(member, target):
                return ''
        return self.records.apply_type(node.value.lower(), [target])

    fn searched_collection_hint(self, node: Node, item: string) -> string:
        if node.kind == 'Parenthesized':
            return self.searched_collection_hint(node.children.get(0), item)
        if node.kind == 'JunctionLiteral':
            return `@search:{item}`
        let held = item == JSON_TYPE or self.records.base(item) in ['Option', 'Union']
        if node.kind == 'MapLiteral' and held:
            # Only the key comes from the needle. Values still infer normally.
            return `@search-key:{item}`
        if node.kind == 'TupleLiteral' and held:
            let positions: list[string] = []
            for member in node.children:
                positions.append(item)
            return self.records.apply_type('tuple', positions)
        if node.kind not in ['ListLiteral', 'ArrayLiteral', 'SetLiteral']:
            return ''
        if not held:
            # Narrow needles may already be comparable with the inferred
            # elements. In particular 300 in the container need not fit int8.
            if item not in ['int64', 'float64']:
                return ''
            for value in node.children:
                if not self.is_number_operand(value, item):
                    return ''
        if node.kind == 'ArrayLiteral':
            return self.records.apply_type('array', [item, string(node.children.len())])
        return self.records.apply_type(node.kind == 'ListLiteral' ? 'list' : 'set', [item])

    fn place_searched_map(self, container: Node, held: string, actual: string) -> string:
        if container.kind != 'MapLiteral' or not numeric_type(actual) or actual in ['byte', 'complex']:
            return held
        let parts = self.records.arguments(held)
        let stored = parts.get(0)
        if self.records.accepts(stored, actual):
            return held
        # Only literal keys can adapt. A map in a variable cannot change
        # its key representation at lookup.
        for entry in container.children:
            if entry.kind != 'MapEntry' or not self.can_place_numeric_literals(actual, stored, entry.children.get(0)):
                return held
        for entry in container.children:
            let key = entry.children.get(0)
            if not self.check_key_conversion(actual, stored, key) or not self.place_numeric_literals(actual, stored, key):
                return ''
        let target = self.records.apply_type('map', [actual, parts.get(1)])
        self.annotate(container, target, '@junction-number')
        return target

    fn junction_containers(self, kind: string) -> bool:
        for member in self.records.arguments(kind):
            if self.records.base(member) not in ['list', 'array', 'set', 'map', 'range']:
                return false
        return true

    fn searched_junction(self, node: Node, needle: Node, actual: string, held: string) -> string:
        let takes_type = (needle.kind in ['ListLiteral', 'ArrayLiteral', 'SetLiteral', 'MapLiteral', 'TupleLiteral'] or
                       needle.kind == 'CallExpression' and needle.value in ['Ok', 'Err'])
        let wanted = ''
        let mixed = false
        for member in self.records.arguments(held):
            let element = self.records.arguments(member).get(0)
            if wanted != '' and element != wanted:
                mixed := true
            wanted := element
        if actual == '':
            actual := self.expression_type(needle, takes_type and not mixed ? wanted : '')
        if actual == '' or not self.supports_comparing_tasks(actual, node.token):
            return ''
        for member in self.records.arguments(held):
            if self.records.base(member) == 'range' and integer_type(refinement_storage(actual)):
                continue
            let element = self.records.arguments(member).get(0)
            # A stored list may normally widen by copying its elements.
            # Distinct containers cannot demand different copies of the
            # same fresh literal for a distributed comparison.
            let wraps = self.records.base(element) in ['Option', 'Union'] and self.records.accepts(element, actual)
            if takes_type and mixed and element != actual and not wraps:
                self.error(needle.token, 'E0300', `The members of {self.records.shown(held)} have different element types, so the literal has no single type`,
                           help='Test each collection by itself')
                return ''
            if not self.can_store(element, actual, needle):
                self.error(node.token, 'E0300', `Cannot check membership of {actual} in {member}`)
                return ''
            if not self.require_equality(element, node.token):
                return ''
        return self.junction_call_result([actual, held], 'bool', 0)

    fn membership_type(self, node: Node, needle: Node, container: Node) -> string:
        let actual = ''
        let hint = ''
        if (needle.kind in ['Identifier', 'CallExpression'] and self.lookup(needle.value) < 0 and self.functions.get(needle.value) is None and
            self.imported_values.get(needle.value) is None and self.unresolved_name(needle.value)):
            # An unknown needle is reported before the container, and does not hide its errors.
            let before = self.errors.len()
            let _ = self.expression_type(needle)
            if self.errors.len() != before:
                let _ = self.expression_type(container)
                return ''
        if needle.kind == 'Identifier' and container.kind in ['ListLiteral', 'TupleLiteral', 'ArrayLiteral', 'SetLiteral', 'MapLiteral', 'JunctionLiteral', 'Parenthesized']:
            let binding = self.lookup(needle.value)
            if binding >= 0:
                hint := self.searched_collection_hint(container, self.bindings.get(binding).type_name)
        if container.kind == 'ListLiteral' and hint == '':
            let empty = container.children.len() == 0
            let absent = false
            for item in container.children:
                if item.kind == 'NoneLiteral':
                    absent := true
                    break
            if empty or absent:
                actual := self.expression_type(needle)
                if actual == '':
                    return ''
                # An optional needle can supply a single element type before
                # the fresh list tries to form a union containing None.
                if empty or self.records.base(actual) == 'Option':
                    hint := self.records.apply_type('list', [actual])
        if container.kind == 'RangeExpression' and needle.kind == 'Identifier':
            actual := self.expression_type(needle)
        let held = self.expression_type(container, hint)
        if held == '':
            return ''
        if self.records.junction(held) and self.junction_containers(held):
            return self.searched_junction(node, needle, actual, held)
        let bound = self.records.iteration_bound_element(held, CORE_CONTAINER, self.active_generics)
        if bound != '':
            let found = self.expression_type(needle, bound)
            if found == '':
                return ''
            if not self.can_store(bound, found, needle):
                self.error(node.token, 'E0300', `Cannot check membership of {self.records.shown(found)} in {self.records.shown(held)}`)
                return ''
            self.annotate(node, 'bool', '@bound-membership')
            return 'bool'
        let family = self.records.base(held)
        if family == 'tuple':
            return self.tuple_membership_type(node, needle, container, held)
        let stored = refinement_storage(held) == 'string' ? 'string' : family in ['list', 'set', 'map', 'range', 'array', 'tuple...'] ? self.records.arguments(held).get(0) : ''
        let element = refinement_storage(stored)
        if element == '':
            return self.class_membership_type(node, needle, held)
        if actual == '':
            actual := self.expression_type(needle, element)
            self.mark_float_placement(needle, false)
        if actual == '':
            return ''
        if (family in ['list', 'array', 'map', 'set'] and self.records.junction(actual) and
            not self.records.junction(element) and self.junction_argument_fits(element, actual, needle, 0)):
            if not self.require_equality(element, node.token):
                return ''
            return self.junction_call_result([actual], 'bool', 0)
        if family == 'map' or family == 'set':
            if not self.check_key_conversion(element, actual, needle):
                return ''
        if not self.supports_comparing_tasks(actual, node.token) or not self.supports_comparing_tasks(element, node.token):
            return ''
        if not self.require_equality(actual, node.token) or not self.require_equality(element, node.token):
            return ''
        let integer_range = family == 'range' and integer_type(refinement_storage(actual))
        let requirement = self.records.protocol_layout(element)
        if (requirement is RecordLayout and self.records.value_conformance(actual, element, self.active_generics) != '' and
            (actual.starts_with('$') or self.classes.get(self.records.base(actual)) is None and self.records.get(actual) is None)):
            let first = self.records.shown(actual, source_types=true)
            let second = self.records.shown(held, source_types=true)
            self.error(node.token, 'E0300', `Cannot check membership of {first} in {second}`)
            return ''
        if not integer_range and not self.can_store(element, actual, needle, node.token):
            if family == 'map':
                let placed = self.place_searched_map(container, held, actual)
                if placed != held:
                    return placed == '' ? '' : 'bool'
            if numeric_type(actual) and family in ['list', 'set', 'array'] and actual not in ['byte', 'complex']:
                let shape = family == 'array' ? [actual, self.records.arguments(held).get(1)] : [actual]
                let target = self.records.apply_type(family, shape)
                if self.can_place_numeric_literals(target, held, container):
                    return self.place_numeric_literals(target, held, container) ? 'bool' : ''
            self.error(node.token, 'E0300', `Cannot check membership of {actual} in {held}`)
            return ''
        return 'bool'

    fn tuple_membership_type(self, node: Node, needle: Node, container: Node, held: string) -> string:
        let actual = self.expression_type(needle)
        if actual == '' or not self.supports_comparing_tasks(actual, node.token) or not self.supports_comparing_tasks(held, node.token):
            return ''
        let positions: list[string] = []
        let fields = self.records.arguments(held)
        if container.kind == 'TupleLiteral' and fields.len() != 0:
            let wanted: list[string] = []
            let fits = numeric_type(actual) and actual not in ['byte', 'complex']
            for value in container.children:
                wanted.append(actual)
                if integer_type(actual):
                    let number = signed_integer_literal(value)
                    fits := fits and (number is None or fits_integer(actual, number ?? 0))
            let target = self.records.apply_type('tuple', wanted)
            let contextual = fits and self.can_place_numeric_literals(target, held, container)
            if contextual and not self.place_numeric_literals(target, held, container):
                return ''
            for index in 0..fields.len():
                if contextual or self.records.accepts(refinement_storage(fields.get(index)), actual):
                    positions.append(index.to_string())
        if positions.len() == 0:
            self.error(node.token, 'E0300', `Cannot check membership of {actual} in {held}`)
            return ''
        self.annotate(node, 'bool', '@tuple-membership', ','.join(positions))
        return 'bool'

    # MapPart is a required compile-time selector when supplied. Validate
    # it before checking the argument types, as it determines the signature.
    fn map_selector_mode(self, member: Node, arguments: list[Node]) -> string:
        let selector: Option[Node] = None
        let positional: int64 = 0
        for argument in arguments:
            if argument.kind == 'NamedArgument':
                if argument.value != 'by':
                    continue
                if selector is Node:
                    self.error(argument.token, 'E0363', `Argument 'by' was provided more than once`)
                    return ''
                selector := argument.children.get(0)
            else:
                positional += 1
                if positional == 2:
                    selector := argument
        if selector is not Node:
            return 'key'
        let written = selector
        loop written.kind == 'Parenthesized' and written.children.len() == 1:
            written := written.children.get(0)
        let direct = written.kind == 'ClassMemberAccess' and written.value == 'MapPart' and written.children.len() == 1
        let enumeration = self.records.enum_type('MapPart')
        let hidden = self.lookup('MapPart') >= 0 or self.imported_name('MapPart') or (
            enumeration is EnumLayout and enumeration.name != 'sigil_module_3_std_8_language_4_core___MapPart')
        if not direct or hidden:
            let help = hidden ? 'This module has its own MapPart; give it another name' : ''
            self.error(written.token, 'E0344', `map.contains argument 'by' must be written as MapPart.Key or MapPart.Value`, help=help)
            return ''
        let part = written.children.get(0)
        if part.value not in ['Key', 'Value'] or part.children.len() != 0:
            self.error(written.token, 'E0344', `map.contains argument 'by' must be written as MapPart.Key or MapPart.Value`)
            return ''
        let mode = part.value.lower()
        if arguments.len() == 1:
            self.error(member.token, 'E0306', `Missing required argument '{mode}'`, help=`Provide argument '{mode}'`)
            return ''
        if arguments.len() > 2:
            self.error(member.token, 'E0306', `'contains' expects 2 arguments, got {arguments.len()}`, help='Provide 2 arguments')
            return ''
        return mode
