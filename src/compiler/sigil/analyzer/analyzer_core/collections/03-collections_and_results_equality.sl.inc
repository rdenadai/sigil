    fn require_equality(self, kind: string, token: Token) -> bool:
        if text_scalar(kind) or kind == 'none' or kind.starts_with('$'):
            return true
        let message = `Cannot compare values of type {self.records.shown(kind, source_types=true)}`
        return self.check_equality_parts(kind, token, message, {})

    fn check_equality_parts(self, kind: string, token: Token, message: string, seen: set[string]) -> bool:
        if not seen.add(kind) or self.records.specialization_grows(kind):
            return true
        let owner = self.records.root_method(kind, 'equals')
        if owner is ClassLayout:
            let display = self.records.shown(kind, source_types=true)
            let help = 'Declare it as `fn equals(self, other: Self) -> bool`, or give the method another name'
            let method = owner.methods.get('equals')
            if not self.records.has_core_method(kind, 'equals'):
                let note = `'{display}.equals' does not have the signature that the built-in operation calls`
                if method is ClassMethod and method.signature.effects.len() != 0:
                    let names: list[string] = []
                    for identity in method.signature.effects:
                        let parts = identity.split('.')
                        names.append(parts.get(parts.len() - 1))
                    note := `'{display}.equals' performs {', '.join(names)}, and the runtime calls it where no handler can run`
                self.error(token, 'E0300', message, note=note, help=help)
                return false
            if method is ClassMethod:
                let note = `'{display}.equals' performs Blocking, and the runtime calls it where no handler can run`
                self.checked_methods.append(CheckedMethodUse(method.signature, token, 'E0300', message, note, help))
            return true
        let layout = self.records.get(kind)
        if layout is RecordLayout:
            let bindings = self.records.bindings(layout, kind)
            for field in layout.fields:
                if not self.check_equality_parts(self.records.substitute(field.kind, bindings), token, message, seen):
                    return false
        else if self.records.base(kind) in ['list', 'set', 'map', 'tuple', 'tuple...', 'array', 'Option', 'Result', 'Union']:
            for argument in self.records.arguments(kind):
                if not self.check_equality_parts(argument, token, message, seen):
                    return false
        return true

    fn checked_collection(self, kind: string, token: Token) -> string:
        let ambiguity = self.records.contained_union_issue(kind, token)
        if ambiguity is AnalysisIssue:
            return self.annotation_issue(ambiguity)
        let issue = self.records.collection_key_issue(kind, token)
        if issue is AnalysisIssue:
            return self.annotation_issue(issue)
        if self.records.has_complex_list(kind):
            self.error(token, 'E0381', 'Complex values are not supported as collection elements')
            return ''
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.type_uses.contains(kind):
            if self.gadt_equalities.len() == 0:
                signature.type_uses.append(kind)
            else:
                let constraints: list[tuple[string, string]] = []
                for parameter, required in self.gadt_equalities:
                    constraints.append((parameter, required))
                let use = (kind, constraints)
                if not signature.arm_collections.contains(use):
                    signature.arm_collections.append(use)
        return kind

    fn coalesce_expression(self, node: Node, expected: string) -> string:
        # Only the first left operand runs unconditionally.
        let first = self.option_storage_type(node.children.get(0))
        let fields = self.branch_fields()
        self.conditional_value_depth += 1
        let result = self.coalesce_chain(node, expected, first)
        self.conditional_value_depth -= 1
        self.restore_fields(fields)
        return result

    fn coalesce_chain(self, node: Node, expected: string, first: string) -> string:
        let sites: list[Node] = []
        let payloads: list[string] = []
        let places: list[string] = []
        let kinds: list[string] = []
        let current = node
        let left = first
        # Every left operand can end the chain. Intersect those exits as
        # we go so a later write cannot restore a fact lost on an earlier exit.
        let exits = self.copy_integers()
        let place = expected
        loop current.kind == 'CoalesceExpression':
            if left == '':
                return ''
            if self.records.base(left) != 'Option':
                self.error(current.token, 'E0300', 'Left operand of ?? must be Option')
                return ''
            let payload = self.records.arguments(left).get(0)
            loop self.records.base(place) == 'Option':
                place := self.records.arguments(place).get(0)
            let kind = (place.starts_with('.refined.') and self.records.accepts(place, payload) ? place : refinement_storage(payload))
            sites.append(current)
            payloads.append(payload)
            places.append(place)
            kinds.append(kind)
            place := self.is_open(kind) ? place : kind
            current := current.children.get(1)
            if current.kind == 'CoalesceExpression':
                left := self.option_storage_type(current.children.get(0))
                exits := self.common_integers([exits, self.known_integers], self.bindings.len())
        let actual = self.expression_type(current, place)
        self.known_integers := self.common_integers([exits, self.known_integers], self.bindings.len())
        let index = sites.len()
        loop index > 0 and actual != '':
            index -= 1
            let site = sites.get(index)
            actual := self.coalesce_result(site, payloads.get(index), places.get(index), kinds.get(index), actual)
            if index != 0 and actual != '':
                if self.is_open(actual):
                    self.open_literals.set(self.open_literal_site(site), actual)
                self.annotate(site, actual)
        return actual

    fn coalesce_result(self, node: Node, payload: string, place: string, kind: string, actual: string) -> string:
        let fallback = node.children.get(1)
        if self.is_open(kind):
            let target = place != '' ? place : actual
            kind := self.close_type(kind, target)
            self.close_literal(node.children.get(0), self.records.apply_type('Option', [kind]))
        if self.is_open(actual):
            actual := self.close_type(actual, kind)
            self.close_literal(fallback, actual)
        if payload == 'Unknown':
            return payload
        if not self.fits_narrow_literal(kind, fallback):
            return ''
        if not self.can_store(kind, actual, fallback):
            self.error(fallback.token, 'E0300', 'Fallback type of ?? must match Option payload',
                       note=`The Option payload is {self.records.shown(kind, source_types=true)}`)
            return ''
        return kind

    fn generator_type(self) -> string:
        let signature = self.current_signature
        return signature is Signature and self.lambda_depth == 0 ? signature.generator_element : ''

    fn iterator_element(self, source: string) -> string:
        return self.records.builtin_iteration_member(source)

    # A choice between freshly constructed lists can build a single
    # element representation. A variable may alias a list and cannot.
    fn collect_written_lists(self, node: Node, sites: list[Node]) -> bool:
        sites.append(node)
        if node.kind == 'ListLiteral':
            return true
        if node.kind == 'Parenthesized':
            return self.collect_written_lists(node.children.get(0), sites)
        if node.kind not in ['MatchExpression', 'TernaryExpression']:
            return false
        for index in 1..node.children.len():
            let child = node.children.get(index)
            let arm = node.kind == 'MatchExpression' ? child.children.get(child.children.len() - 1) : child
            if not self.collect_written_lists(arm, sites):
                return false
        return true

    fn spread_list_choice(self, item: Node, source: string) -> string:
        let sites: list[Node] = []
        if not self.collect_written_lists(item.children.get(0), sites):
            self.error(item.token, 'E0300', 'List spread requires a list source')
            return ''
        let elements: list[string] = []
        for member in self.records.arguments(source):
            if self.records.base(member) != 'list':
                self.error(item.token, 'E0300', 'List spread requires a list source')
                return ''
            elements.append(self.records.arguments(member).get(0))
        let element = self.join_match_types(elements)
        if element == '':
            element := self.join_disjoint_branches(elements, item.token)
        if element == '':
            return ''
        let target = self.records.apply_type('list', [element])
        for site in sites:
            self.place_enum_choice(site, target)
        self.annotate(item, target)
        return element

    fn list_spread_type(self, item: Node, expected_element: string, anchor: Token) -> string:
        let expected = expected_element == '' ? '' : self.records.apply_type('list', [expected_element])
        let expression = item.children.get(0)
        let source = self.expression_type(expression, expected)
        if source == '':
            return ''
        let layout = self.classes.get(self.records.base(source))
        if layout is ClassLayout:
            source := self.class_iterator(expression, source, layout, 'iter', 'List spread requires a list or an iterable source')
            if source == '':
                return ''
        let bound = self.records.iteration_bound_element(source, CORE_ITERABLE, self.active_generics)
        if bound != '':
            source := self.records.apply_type('Iterator', [bound])
        let family = self.records.base(source)
        if refinement_storage(source) == 'string' or family in ['list', 'set', 'array', 'range', 'tuple...', 'Iterator']:
            let element = self.iterator_element(source)
            if (self.records.base(expected_element) == 'PureCallable' and self.records.base(element) == 'Callable' and
                self.records.arguments(expected_element) == self.records.arguments(element)):
                self.error(anchor, 'E0393', 'This function is not pure: its type does not end with `& {}`',
                           note='A pure function is needed because the type that receives it ends with `& {}`')
                return ''
            let storage = refinement_storage(element)
            let selected = element
            if storage != element:
                if expected_element == '':
                    selected := storage
                else if self.records.accepts(expected_element, element) and storage == refinement_storage(expected_element):
                    selected := expected_element
            if not self.check_iteration_element(element, anchor):
                return ''
            if family == 'Iterator':
                if not self.accepts_pipeline_failure():
                    self.error(item.token, 'E0369', 'A spread of an iterator requires a return type Result[..., PipelineError] or Result[..., Error]')
                    return ''
                if self.finally_depth != 0:
                    self.error(item.token, 'E0300', 'try in finally requires an exhaustive catch')
                    return ''
            self.annotate(item, self.records.apply_type('list', [selected]))
            return selected
        if family == 'map':
            self.error(item.token, 'E0300', 'List spread requires a list source',
                       help='Spread `iter(values)` for its entries, or `values.keys()`')
        else if family == 'Union':
            return self.spread_list_choice(item, source)
        else if family == 'Matrix':
            self.error(item.token, 'E0300', 'List spread requires a list source',
                       help='Spread `m.to_flat_list()` for the elements of a matrix, or `m.to_rows()` for its rows')
        else if source.starts_with('$'):
            self.skip(item.token)
        else:
            self.error(item.token, 'E0300', 'List spread requires a list source')
        return ''

    fn class_membership_type(self, node: Node, needle: Node, held: string) -> string:
        if held.starts_with('$'):
            let actual = self.expression_type(needle)
            if actual != '':
                let name = self.records.shown(held)
                let item = self.records.shown(actual, source_types=true)
                self.error(node.token, 'E0300', `Cannot check membership of {item} in {name}`,
                           help=`Give '{name}' a bound such as [{name}: Container[{item}]]`)
            return ''
        let original = held
        let member = Node('CallExpression', 'contains', node.token, [needle])
        if self.records.junction(held):
            held := self.junction_receiver_class(held, member, node.token)
            if held == '':
                self.skip(node.token)
                return ''
        let layout = self.classes.get(self.records.base(held))
        if layout is not ClassLayout:
            self.skip(node.token)
            return ''
        let owner = self.find_class_owner(layout, 'contains', true)
        let method = owner is ClassLayout ? owner.methods.get('contains') : None
        let has_shape = (method is ClassMethod and not method.is_static and
                         method.signature.parameter_types.len() == 1 and method.signature.return_type == 'bool')
        let shown = self.records.shown(held, source_types=true)
        if not has_shape:
            let actual = self.expression_type(needle)
            if actual == '':
                return ''
            let message = `Cannot check membership of {self.records.shown(actual)} in {shown}`
            let note = method is ClassMethod ? `'{shown}.contains' does not have the signature that the built-in operation calls` : ''
            let declaration = '`fn contains(self, value: T) -> bool`'
            let help = method is ClassMethod ? `Declare it as {declaration}, or give the method another name` :
                `Declare {declaration} in '{layout.node.value}'`
            self.error(node.token, 'E0300', message, note=note, help=help)
            return ''
        if method is not ClassMethod or owner is not ClassLayout:
            return ''
        if not self.can_access_class_member(owner, method.public, member, 'method'):
            return ''
        let signature = self.member_signature(held, owner, method)
        let wanted = signature.parameter_types.get(0)
        if signature.generics.names.len() != 0 or self.records.holds_task(wanted):
            self.skip(node.token)
            return ''
        let actual = self.expression_type(needle, wanted)
        if actual == '' or not self.fits_narrow_literal(wanted, needle):
            return ''
        let placed = self.record_numeric_literal(wanted, actual, needle)
        if placed == '':
            return ''
        let distributed = (self.records.junction(actual) and not self.records.junction(wanted) and
                           self.junction_argument_fits(wanted, actual, needle, 0))
        if not distributed and not self.can_store(wanted, placed, needle):
            self.error(needle.token, 'E0307', `Argument 1 expects {self.records.shown(wanted)}, got {self.records.shown(actual)}`)
            return ''
        let message = `Cannot check membership of {self.records.shown(actual)} in {shown}`
        let operation = '`in`'
        if signature.effects.len() != 0:
            self.error(node.token, 'E0300', message, note=`'{shown}.contains' performs {self.displayed_text_effects(signature)}, and {operation} cannot`,
                       help='Call the method: `values.contains(x)`')
            return ''
        let note = `'{shown}.contains' performs Blocking, and {operation} cannot`
        self.checked_methods.append(CheckedMethodUse(method.signature, node.token, 'E0300', message,
            note=note, help='Call the method: `values.contains(x)`'))
        let operands = distributed ? [actual, original] : [original]
        let result = self.junction_call_result(operands, 'bool', 0)
        self.annotate(node, result, '@class-membership', owner.name, variant=original)
        return result

    fn check_iteration_element(self, kind: string, token: Token) -> bool:
        if self.records.contains_complex(kind):
            self.error(token, 'E0381', 'Complex values are not supported as collection elements')
            return false
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.iteration_uses.contains(kind):
            signature.iteration_uses.append(kind)
        return true

    fn common_text_receiver(self, receiver: string, depth: int64) -> string:
        if depth >= 32:
            return ''
        if not self.records.junction(receiver):
            let raw = refinement_storage(receiver)
            return text_scalar(raw) ? raw : ''
        let common = ''
        for part in self.records.arguments(receiver):
            let scalar = self.common_text_receiver(part, depth + 1)
            if scalar == '' or common != '' and common != scalar:
                return ''
            common := scalar
        return common
