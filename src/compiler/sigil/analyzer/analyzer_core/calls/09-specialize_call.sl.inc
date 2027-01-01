    fn specialize_call(self, node: Node, signature: Signature, arguments: list[Node], positions: list[int64], type_arguments: list[Node], expected: string, exact_arity: bool, origin: Node, inherited_precondition: Option[Signature]) -> string:
        let prior_errors = self.errors.len()
        for kind in signature.parameter_types:
            if self.records.contains_junction(kind) and not self.records.junction_parameter(kind):
                self.skip(node.token)
                return ''
        let bindings: map[string, string] = {}
        let fixed: map[string, string] = {}
        for index in 0..type_arguments.len():
            let kind = self.annotation(type_arguments.get(index))
            if kind == '':
                return ''
            let key = `${signature.generics.names.get(index)}`
            fixed.set(key, kind)
            bindings.set(key, kind)
        # Class parameters were bound when choosing the receiver. Inferring
        # a method's own parameters must not replace them with a junction.
        for key in signature.class_bindings.keys():
            if signature.class_bindings.get(key, '') == key:
                fixed.set(key, key)
        let matrix = self.matrix_public(signature)
        if matrix and signature.name in ['stack', 'concatenate'] and positions.get(0) >= 0:
            let items = collection_argument(arguments.get(positions.get(0)))
            if items.kind == 'ListLiteral' and items.children.len() > 0 and not bindings.contains('$T'):
                let element = ''
                for item in items.children:
                    let known = matrix_context(self.matrix_known_argument(item), self.records)
                    if known == '':
                        continue
                    if element != '' and element != known:
                        self.error(node.token, 'E0373', `Could not infer type parameter 'T'`)
                        return ''
                    element := known
                if element == '':
                    element := matrix_context(expected, self.records)
                if element != '':
                    bindings.set('$T', element)
                    fixed.set('$T', element)
        if matrix:
            self.matrix_call_context(signature, arguments, positions, expected, bindings, fixed)
        if signature.class_constructor and type_arguments.len() == 0 and expected != '' and not matrix:
            let chosen = self.expected_class_arguments(signature.return_type, expected)
            for name, kind in chosen:
                if not self.is_open(kind) and kind != 'Unknown' and not kind.contains('$'):
                    fixed.set(name, kind)
                    bindings.set(name, kind)
        let infer_remaining = bindings.len() < signature.generics.names.len()
        let actual_types: list[string] = []
        let dependent: list[int64] = []
        let numeric_hints: map[string, string] = {}
        let numeric_ranks: map[string, int32] = {}
        let contextual: map[string, string] = {}
        if infer_remaining and expected != '':
            let _ = self.records.infer(signature.return_type, expected, fixed, contextual)
        for index in 0..positions.len():
            let position = positions.get(index)
            let actual = ''
            if position >= 0:
                let written = signature.parameter_types.get(index)
                let argument = arguments.get(position)
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                let resolved = self.records.substitute(written, bindings)
                # Contextualize a collection of JSON literals before generic inference visits its mixed elements.
                let json = (written == resolved and written.starts_with('$') and
                            (value.kind in ['ListLiteral', 'MapLiteral', 'TernaryExpression'] or self.is_number_operand(value, 'float64')) and
                            self.records.covers(written, TO_JSON, signature.generics) and
                            self.json_literal_tree(value))
                if infer_remaining and self.unplaced_variant(value) and written.contains('$'):
                    actual := self.expression_type(value)
                    if actual == '':
                        return ''
                    if actual.contains('Unknown'):
                        dependent.append(index)
                        actual_types.append(actual)
                        continue
                    actual_types.append(actual)
                    continue
                # Integer match arms contribute width before we commit to a
                # sibling's default literal type. Context-dependent arms wait.
                let defer_match = self.contextual_match(value) and argument_rank(value) < 2
                # Sibling arguments may provide the missing Result variant or
                # the element type of an empty success payload.
                let variant = (resolved.starts_with('Result[') and resolved.contains('$') and
                    (value.kind == 'CallExpression' and value.value in ['Ok', 'Err'] or value.kind == 'TernaryExpression'))
                let results = (value.kind == 'ListLiteral' and resolved.starts_with('list[Result[') and resolved.contains('$'))
                if infer_remaining and (variant or results or value.kind == 'LambdaExpression' or
                    value.kind == 'JunctionLiteral' and value.children.len() == 0 and self.records.junction(written) or
                    not json and written.contains('$') and (self.needs_collection_context(value) or defer_match or self.needs_variant_context(value))):
                    dependent.append(index)
                    actual_types.append('')
                    continue
                let hint = json ? JSON_TYPE :
                    (value.kind == 'MatrixLiteral' and matrix_context(resolved, self.records).starts_with('$') ? '' : resolved)
                let collect = infer_remaining and written.contains('$') and value.kind in ['TupleLiteral', 'RecordLiteral', 'ListLiteral', 'MapLiteral', 'SetLiteral', 'ArrayLiteral',
                    'CoalesceExpression', 'Parenthesized', 'TernaryExpression', 'MatchExpression']
                if collect:
                    if hint.contains('$') and value.kind == 'CoalesceExpression':
                        hint := ''
                    self.open_depth += 1
                actual := self.expression_type(value, hint)
                if collect:
                    self.open_depth -= 1
                    if self.is_open(actual):
                        dependent.append(index)
                        actual_types.append(actual)
                        continue
                if actual == '':
                    return ''
                # A Sender establishes the channel element type. The
                # following messages are checked against it, including
                # literals placed inside a union or option.
                if (index == 0 and self.records.base(written) == 'sigil_module_3_std_10_concurrent_6_worker___Sender' and
                    self.records.base(actual) == self.records.base(written)):
                    let parameter = self.records.arguments(written).get(0)
                    if signature.generics.names.contains(parameter.replace('$', '')) and not fixed.contains(parameter):
                        let payload = self.records.arguments(actual).get(0)
                        bindings.set(parameter, payload)
                        fixed.set(parameter, payload)
                if json:
                    bindings.set(written, JSON_TYPE)
                    fixed.set(written, JSON_TYPE)
                else if infer_remaining:
                    self.collect_numeric_hints(written, actual, value, numeric_hints, numeric_ranks)
            actual_types.append(actual)
        if infer_remaining:
            for index in 0..positions.len():
                let actual = actual_types.get(index)
                if actual == '' or dependent.contains(index):
                    continue
                let written = signature.parameter_types.get(index)
                let argument = arguments.get(positions.get(index))
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                let inferred_hint = self.records.substitute(written, numeric_hints)
                let dominant = inferred_hint.contains('$') ? '' : inferred_hint
                let suggested = contextual.get(written, '')
                let numeric_hint = compatible(suggested, dominant) ? suggested : dominant
                let placed = self.fit_generic_argument(numeric_hint, actual, value)
                if placed == '':
                    return ''
                actual_types.set(index, placed)
                if written.contains('$') and self.records.protocol_layout(written) is RecordLayout:
                    self.records.infer_protocol_application(written, placed, signature.generics, bindings, self.active_generics)
                let conflict = self.infer_call_argument(written, placed, fixed, bindings)
                if conflict != '':
                    self.error(node.token, 'E0373', conflict)
                    return ''
            # A concrete argument can constrain a deferred lambda through
            # a protocol member even when it does not name its type directly.
            if dependent.len() != 0:
                self.records.infer_protocol_arguments(signature.generics, bindings, self.active_generics)
                # A bare payload can give an empty sibling or a deferred
                # lambda its context before the missing-parameter pass.
                for position in 0..actual_types.len():
                    let written = signature.parameter_types.get(position)
                    let actual = actual_types.get(position)
                    if self.records.base(written) != 'Option' or actual in ['', 'none'] or self.is_open(actual) or self.records.base(actual) == 'Option':
                        continue
                    let payload = self.records.arguments(written).get(0)
                    if payload.starts_with('$') and bindings.get(payload) is None and contextual.get(payload) is None:
                        contextual.set(payload, actual)
            for index in dependent:
                let argument = arguments.get(positions.get(index))
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                let template = signature.parameter_types.get(index)
                let inferred = self.records.substitute(template, bindings)
                let wanted = self.records.substitute(inferred, contextual)
                if self.records.base(wanted) == 'Option' and value.kind in ['ListLiteral', 'MapLiteral', 'SetLiteral', 'TupleLiteral', 'ArrayLiteral']:
                    wanted := self.records.arguments(wanted).get(0)
                let actual = actual_types.get(index)
                if self.is_open(actual):
                    # Two arguments of the same parameter type may each
                    # supply the slot the other leaves open.
                    let siblings: list[string] = []
                    for sibling in dependent:
                        if signature.parameter_types.get(sibling) == template and self.is_open(actual_types.get(sibling)):
                            siblings.append(actual_types.get(sibling))
                    if siblings.len() > 1:
                        let choices = self.fitting_open_types(actual, self.common_open_types(siblings, []))
                        if choices.len() == 1:
                            actual := self.close_type(actual, choices.get(0))
                    let closed = self.close_type(actual, wanted)
                    if self.is_open(closed) or closed.contains('$') and wanted.contains('$') and self.active_generics.names.len() == 0:
                        if not self.reject_open_literal(value, '', []):
                            self.skip(value.token)
                        return ''
                    self.close_literal(value, closed)
                    actual := closed
                else if actual != '':
                    let resolved = self.join_enum_choices(actual, wanted)
                    if resolved != '' and not resolved.contains('Unknown') and not resolved.contains('$'):
                        actual := resolved
                        self.place_enum_choice(value, actual)
                    else:
                        self.error(value.token, 'E0373', `Cannot infer the type of '{value.value}.{value.children.get(0).value}'`)
                        return ''
                else if value.kind == 'JunctionLiteral' and value.children.len() == 0 and wanted.contains('$') and self.records.junction(wanted):
                    # An empty junction contributes no constraints. Leave the
                    # unresolved parameter for the call-site diagnostic.
                    continue
                else:
                    actual := self.expression_type(value, wanted)
                if actual == '':
                    return ''
                actual_types.set(index, actual)
                let conflict = self.infer_call_argument(template, actual, fixed, bindings)
                if conflict != '':
                    # The delayed operand may precede the argument which
                    # supplied its context. Diagnose in parameter order as
                    # the reference does, without reanalyzing expressions.
                    let ordered: map[string, string] = {}
                    for position in 0..actual_types.len():
                        let kind = actual_types.get(position)
                        if kind != '' and not self.is_open(kind) and not kind.contains('Unknown'):
                            let parameter = signature.parameter_types.get(position)
                            let reason = self.infer_call_argument(parameter, kind, fixed, ordered)
                            if reason != '':
                                conflict := reason
                                break
                    self.error(node.token, 'E0373', conflict)
                    return ''
            # A receiving refinement can tighten an inferred base type.
            # Explicit type arguments and a different inferred type win.
            for key, hint in contextual:
                if (hint.starts_with('.refined.') and fixed.get(key) is None and
                    bindings.get(key, '') == refinement_storage(hint)):
                    bindings.set(key, hint)
            self.records.infer_protocol_arguments(signature.generics, bindings, self.active_generics)
            if matrix and signature.name == 'divide' and bindings.get('$T', '') != '':
                bindings.set('$Q', matrix_reduction_element('mean', bindings.get('$T', '')))
            if matrix and signature.name == 'matmul' and bindings.get('$T', '') != '':
                bindings.set('$Q', matrix_product_element(bindings.get('$T', '')))
            let missing: set[string] = {}
            for name in signature.generics.names:
                let key = `${name}`
                if bindings.get(key, '') == '':
                    let hint = contextual.get(key, '')
                    if hint != '' and (signature.class_callable or not hint.contains('$')):
                        bindings.set(key, hint)
                    else:
                        missing.add(key)
            for index in 0..positions.len():
                let actual = actual_types.get(index)
                if actual == '' or actual == 'none' or self.records.base(actual) == 'Option':
                    continue
                let written = signature.parameter_types.get(index)
                if self.records.base(written) != 'Option':
                    continue
                let payload = self.records.arguments(written).get(0)
                if missing.contains(payload):
                    let conflict = self.records.infer(payload, actual, fixed, bindings)
                    if conflict != '':
                        self.error(node.token, 'E0373', conflict)
                        return ''
        for name in signature.generics.names:
            if bindings.get(`${name}`, '') == '':
                let note = ''
                for owner in signature.generics.names:
                    let actual = bindings.get(`${owner}`, '')
                    if actual != '':
                        let requirements: list[string] = []
                        let mentions = false
                        for bound in signature.generics.bounds.get(owner, []):
                            requirements.append(self.records.shown(bound, source_types=true))
                            if self.records.arguments(bound).contains(`${name}`):
                                mentions := true
                        if mentions:
                            let tick = '`'
                            let given = self.records.shown(actual, source_types=true)
                            let text = ' & '.join(requirements)
                            note := `'{name}' comes from the bound {tick}{text}{tick} of '{owner}', and {given} does not satisfy it`
                            break
                self.error(node.token, 'E0373', `Could not infer type parameter '{name}'`, note=note)
                return ''
        if matrix and self.matrix_source_call(signature.name) and positions.get(0) >= 0:
            let source = collection_argument(arguments.get(positions.get(0)))
            if not self.matrix_source_valid(signature.name, bindings.get('$T', ''), bindings.get('$V', ''), source.token):
                return ''
        if matrix:
            let first = positions.len() == 0 ? int64(-1) : positions.get(0)
            let anchor = first < 0 or not self.matrix_operation(signature.name) ? node.token : collection_argument(arguments.get(first)).token
            if not self.matrix_elements_valid(signature.name, bindings.get('$T', ''), self.matrix_operation_requirement(signature.name), anchor):
                return ''
        if signature.native_intrinsic == 'sigil_worker_channel' and not self.worker_sendable(bindings.get('$T', ''), node.token):
            return ''
        if signature.native_intrinsic != '' and not signature.class_callable and signature.native_intrinsic not in [
            'sigil_list_held_once', 'sigil_item_held_once', 'sigil_object_held_once',
            'sigil_value_hash', 'sigil_value_secret_hash', 'sigil_values_equal', 'sigil_value_clone',
            'sigil_typed_encoding', 'sigil_typed_text', 'sigil_task_drain', 'sigil_task_interrupted'
        ]:
            for key in bindings.keys():
                let kind = bindings.get(key, '')
                if self.records.contains_class(kind):
                    let supported = signature.hash_uses.contains(key)
                    for bound in signature.generics.bounds.get(key.slice(1, key.len()), []):
                        let interface_layout = self.records.protocol_layout(bound)
                        if bound in ['Cloneable', 'Comparable', 'Equatable', 'Hashable'] or interface_layout is RecordLayout and interface_layout.methods.len() > 0:
                            supported := true
                    if not supported:
                        self.skip(node.token)
                        return ''
        for name in signature.generics.names:
            let argument = bindings.get(`${name}`, '')
            if refinement_storage(argument) != argument and fixed.get(`${name}`) is None:
                for bound in signature.generics.bounds.get(name, []):
                    if bound in ['Addable', 'Subtractable', 'Multipliable', 'Divisible', 'Negatable']:
                        bindings.set(`${name}`, refinement_storage(argument))
                        break
            if self.records.stores_c_pointer(argument):
                self.error(node.token, 'E0338', `Type argument {name} of '{signature.name}' is {argument}; a C pointer cannot be a type argument`,
                           help='Pass the C pointer to a function that is not generic')
                return ''
        if not self.static_value_bounds(signature, bindings, node.token):
            return ''
        let failure = self.records.validate_bounds(signature.generics, bindings, self.active_generics, node.token)
        if failure is AnalysisIssue:
            return self.annotation_issue(failure)
        if signature.generics.bounds.len() > 0:
            self.bound_checks.append(BoundUse(signature.generics, bindings, self.active_generics, node.token))
        let current = self.current_signature
        let same_declaration = (current is Signature and
                               current.token == signature.token and current.module_name == signature.module_name)
        let recursive = (same_declaration or signature.module_name == self.module_name and signature.name == self.scope or
                        (signature.class_constructor and self.records.base(signature.return_type) == self.current_class))
        # A concrete recursive call can make the arm containing it
        # impossible. Its expanding argument then never feeds back.
        let repeats = true
        if same_declaration:
            for variable, required in self.gadt_equalities:
                let actual = bindings.get(variable, variable)
                if not self.records.solve_variant_equations(actual, self.records.substitute(required, bindings), {}):
                    repeats := false
                    break
        if repeats:
            self.track_type_arguments(node.token, signature, bindings)
        if recursive and repeats and self.records.grows_recursively(signature.generics.names, bindings):
            self.error(node.token, 'E0379', `Generic specialization of '{signature.name}' recursively expands type arguments`)
            return ''
        for kind in signature.type_uses:
            if self.checked_collection(self.records.substitute(kind, bindings), node.token) == '':
                return ''
        for kind in signature.hash_uses:
            if not self.check_hashed_value(self.records.substitute(kind, bindings), node.token):
                return ''
        let site = origin.kind == 'IndexedCall' ? origin.token : node.token
        self.copy_calls.append(CopyCall(self.current_signature, signature, bindings, site))
        self.collection_checks.append(CollectionCheck(signature, bindings, signature.type_uses.len(),
                                                       signature.hash_uses.len(), node.token))
        for kind in signature.comparison_uses:
            let compared = self.records.substitute(kind, bindings)
            if not self.supports_comparing_tasks(compared, node.token) or not self.require_equality(compared, node.token):
                return ''
        if not self.check_matrix_sources(signature, bindings, node.token) or not self.check_order_uses(signature, bindings, node.token):
            return ''
        for kind in signature.iteration_uses:
            if not self.check_iteration_element(self.records.substitute(kind, bindings), node.token):
                return ''
        if not self.validate_print_uses(signature, bindings, node.token):
            return ''
        let specialized = self.records.substitute(signature.return_type, bindings)
        if self.records.base(specialized) == 'Union':
            for member in self.records.arguments(specialized):
                if self.records.protocol_layout(member) is not None:
                    let problem = self.records.union_issue(specialized, node.token)
                    if problem is AnalysisIssue:
                        return self.annotation_issue(problem)
        let result = self.checked_collection(specialized, node.token)
        if result == '':
            return ''
        if exact_arity and arguments.len() != positions.len():
            self.arity_error(node, signature, arguments.len())
            return result
        let routed: list[string] = []
        for index in 0..positions.len():
            let position = positions.get(index)
            if position < 0:
                let parameter = signature.parameters.get(index)
                if parameter.children.len() == 1:
                    self.error(node.token, 'E0306', `Missing required argument '{parameter.value}'`)
                    return ''
                continue
            let wanted = self.records.substitute(signature.parameter_types.get(index), bindings)
            let argument = arguments.get(position)
            let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
            let actual = actual_types.get(index)
            if actual.contains('Unknown') and wanted.contains('Result[') and self.close_result_argument(value, actual, wanted):
                actual := wanted
                actual_types.set(index, wanted)
            if (matrix and self.matrix_operation(signature.name) and signature.name != 'matmul' and
                (signature.name != 'where' or index != 0) and self.records.base(wanted) == 'Matrix' and matrix_element(actual)):
                if not self.matrix_argument_scalar(value, actual, wanted):
                    return ''
                continue
            if (signature.native_intrinsic == '' and
                self.records.junction(actual) and not self.records.takes_junction(wanted, actual) and wanted != 'bool' and
                self.junction_argument_fits(wanted, actual, value, 0)):
                if self.records.holds_task(result):
                    return self.junction_task_error(node.token)
                routed.append(actual)
                continue
            if wanted == 'int8' and not self.fits_narrow_literal(wanted, value):
                return ''
            let adapted = self.record_numeric_literal(wanted, actual, value)
            let placed = self.refinement_literal(value, wanted, adapted)
            if placed == '':
                return ''
            if not self.can_store(wanted, placed, value):
                if matrix and signature.parameter_types.get(index) == '$T' and matrix_element(wanted):
                    let reason = matrix_conversion(actual, wanted)
                    if reason != '':
                        self.error(value.token, 'E0300', `Cannot use {self.records.shown(actual, source_types=true)} as an element of Matrix[{wanted}]`, help=reason)
                        return ''
                self.argument_type_error(value, signature, index, wanted, actual)
                return ''
        if matrix and self.matrix_operation(signature.name):
            if not self.matrix_call_shapes(node, signature.name, arguments, positions, actual_types):
                return ''
            let shape = self.matrix_shapes.get(purity_site(node))
            if shape is list[int64]:
                self.matrix_shapes.set(purity_site(origin), shape)
        if self.capture_types or self.capture_purity or origin.kind in ['WorkerEntryCall', 'DecoratorValue']:
            let resolved: list[string] = []
            let types: list[string] = []
            for name in signature.generics.names:
                resolved.append(bindings.get(`${name}`, ''))
            for kind in signature.parameter_types:
                types.append(self.records.substitute(kind, bindings))
            for key in signature.class_bindings.keys():
                if bindings.get(key) is None:
                    bindings.set(key, signature.class_bindings.get(key, ''))
            self.capture_specialized_call(origin, positions, resolved, types, bindings)
        if routed.len() != 0:
            self.distributed_calls.add(purity_site(node))
            self.distributed_calls.add(purity_site(origin))
            if not self.junction_method_defaults(node, signature, positions, false):
                return ''
            return self.junction_call_result(routed, result, 0)
        if self.errors.len() == prior_errors:
            self.check_known_preconditions(origin, signature, arguments, positions, bindings, inherited=inherited_precondition)
        return result

    # src/analyzer/generics.py::_expected_class_arguments. Only a unique
    # compatible class among the possible destinations selects arguments.
    fn expected_class_arguments(self, constructed: string, expected: string) -> map[string, string]:
        let place = expected
        loop self.records.base(place) == 'Option':
            place := self.records.arguments(place).get(0)
        let members = self.records.base(place) == 'Union' ? self.records.arguments(place) : [place]
        let chosen: map[string, string] = {}
        for member in members:
            let base = self.records.base(member)
            if not self.records.class_layouts.contains(base):
                continue
            let projected = self.records.class_as(constructed, base)
            let slots = self.records.arguments(projected)
            let actual = self.records.arguments(member)
            if slots.len() == 0 or slots.len() != actual.len():
                continue
            let selected: map[string, string] = {}
            for index in 0..slots.len():
                let slot = slots.get(index)
                if slot.starts_with('$'):
                    selected.set(slot, actual.get(index))
            if selected.len() > 0:
                if chosen.len() > 0:
                    return {}
                chosen := selected
        return chosen
