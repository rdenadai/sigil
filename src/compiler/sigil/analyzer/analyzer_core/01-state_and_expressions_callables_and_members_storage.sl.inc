    fn can_store(self, target: string, actual: string, value: Node, placement: Option[Token] = None) -> bool:
        let concrete = actual != 'none' and self.records.base(actual) != 'Option'
        let needed = concrete and self.records.base(target) == 'Option' ? self.records.arguments(target).get(0) : target
        if needed == 'sigil_module_3_std_8_language_4_core___Error' and actual.starts_with('$'):
            return self.records.covers(actual, needed, self.active_generics)
        let interface_layout = self.records.protocol_layout(needed)
        if interface_layout is RecordLayout and interface_layout.name == self.records.base(needed):
            if needed != actual:
                self.place_protocol(value, actual, needed, interface_layout, placement ?? value.token)
            return true
        if target != actual and self.records.junction(actual) and self.records.junction_parameter(target):
            let payload = target
            loop self.records.base(payload) == 'Option':
                payload := self.records.arguments(payload).get(0)
            if self.records.junction_retype(actual, payload):
                self.place_junction_members(value, actual, payload, placement ?? value.token)
                return true
        if self.place_container_protocols(value, actual, target, placement ?? value.token):
            return true
        if (target != actual and value.kind in ['ListLiteral', 'SetLiteral', 'ArrayLiteral', 'MapLiteral'] and
            self.records.forgets_promise(target, actual)):
            let parts = self.records.arguments(actual).clone()
            let position = self.records.base(target) == 'map' ? 1 : 0
            parts.set(position, self.records.without_promise(parts.get(position)))
            return self.records.accepts(target, self.records.apply_type(self.records.base(actual), parts))
        if self.defer_pure_callback(needed, actual, value):
            return true
        if self.records.accepts(target, actual):
            if target != actual and self.records.base(target) == 'tuple...' and self.records.base(actual) in ['tuple', 'tuple...']:
                self.annotate(value, target, '@storage-conversion', actual)
            return true
        if (target == 'int8' and (actual == 'int32' or actual == 'int64') or target == 'int32' and actual == 'int64') and self.fixed_integer(value):
            let number = self.integer_constant(value)
            return number is not None and fits_integer(target, number ?? 0)
        return false

    fn defer_pure_callback(self, target: string, actual: string, value: Node) -> bool:
        if self.records.base(target) != 'PureCallable':
            return false
        let family = self.records.base(actual)
        if self.records.arguments(target) != self.records.arguments(actual) or callable_effects(actual).len() != 0:
            return false
        let source = value
        loop source.kind == 'Parenthesized':
            source := source.children.get(0)
        if source.kind == 'Identifier':
            let index = self.lookup(source.value)
            if index >= 0 and family == 'Callable' and self.bindings.get(index).parameter:
                let note = 'A pure function is needed because the type that receives it ends with `& {}`'
                let detail = 'its type does not end with `& {}`'
                self.error(source.token, 'E0393', `'{source.value}' is not pure: {detail}`, note=note)
                return true
            if self.request_alias_purity(index, source.token):
                return true
        if family == 'Callable':
            let callback = self.method_callbacks.get(purity_site(source))
            if callback is MethodCallback:
                self.pure_bound_callbacks.append(callback)
                return true
        if not (family.starts_with('fn:') or family == 'Lambda'):
            return false
        # A generic pure function already has a specialized method check
        # at this reference, including promises on the concrete type.
        let named = self.top_level_routine(source)
        if named is Signature and named.pure and named.generics.names.len() > 0:
            return true
        for reference in self.function_references:
            if reference.token == source.token:
                let routine = reference.target
                if routine.module_name != '' and not routine.class_callable and routine.generics.names.len() == 0:
                    self.pure_callbacks.append(reference)
                    return true
        self.skip(source.token)
        return true

    fn place_protocol(self, node: Node, concrete: string, target: string, interface_layout: RecordLayout, anchor: Token, checked: bool = false) -> None:
        if self.records.base(concrete) == 'Union':
            if target.starts_with('.row.'):
                let problem = self.records.row_problem(concrete, interface_layout, anchor)
                if problem is AnalysisIssue:
                    let _ = self.annotation_issue(problem)
                return
            self.place_union_protocol(node, concrete, target, interface_layout, anchor, checked)
            return
        if not self.check_record_boxing(concrete, target, anchor):
            return
        let routine = self.current_signature
        if concrete.contains('$') and routine is Signature:
            let conversion = (concrete, target)
            if not routine.boxed_records.contains(conversion):
                routine.boxed_records.append(conversion)
        # Type parameters have no concrete witness until specialization.
        # Check their declared bounds here and box the specialized argument later.
        if concrete.starts_with('$'):
            let failure = self.records.value_conformance(concrete, target, self.active_generics)
            if failure != '':
                self.error(anchor, 'E0305', failure)
            return
        if concrete.contains('$') or self.records.protocol_layout(concrete) is not None:
            let issue = self.protocol_value_issue(concrete, target, self.active_generics, anchor)
            if issue is AnalysisIssue:
                let _ = self.annotation_issue(issue)
            return
        let pure_witness = false
        for method in interface_layout.methods.values():
            if method.is_static:
                self.skip(node.token)
                return
            if method.signature.pure:
                let implementation = self.classes.get(self.records.base(concrete))
                if implementation is not ClassLayout:
                    self.skip(node.token)
                    return
                pure_witness := true
        if not checked:
            let failure = self.protocol_value_issue(concrete, target, self.active_generics, anchor)
            if failure is AnalysisIssue:
                let _ = self.annotation_issue(failure)
                return
            if target == CORE_STRINGABLE and self.records.get(concrete) is RecordLayout:
                let display = self.records.shown(concrete, source_types=true)
                if not self.check_composite_text(concrete, anchor, 'E0305', `Type '{display}' has no text`, {}):
                    return
            self.protocol_placements.append(ProtocolPlacement(concrete, target, self.active_generics, anchor))
            # The requested interface already contains its inherited
            # methods. A parent witness only supplies dispatch storage.
            if pure_witness:
                self.pure_protocol_placements.append(ProtocolPlacement(concrete, target, self.active_generics, anchor))
        let witness = ProtocolWitness { concrete: concrete, requirement: target }
        if self.protocol_witnesses.contains(witness):
            return
        self.protocol_witnesses.append(witness)
        let bindings = self.records.bindings(interface_layout, target)
        for parent in interface_layout.parents:
            let requirement = self.records.substitute(parent, bindings)
            let layout = self.records.protocol_layout(requirement)
            if layout is RecordLayout:
                self.place_protocol(node, concrete, requirement, layout, anchor, checked=true)

    fn fits_narrow_literal(self, kind: string, node: Node, anchor: Option[Token] = None) -> bool:
        if kind not in ['byte', 'int8', 'int32']:
            return true
        let value = signed_integer_literal(node)
        if value is None or fits_integer(kind, value ?? 0):
            return true
        self.error(anchor ?? self.signed_choice_site(node, node.token), 'E0380', `Value {value ?? 0} out of range for {kind}`)
        return false

    fn unary_type(self, node: Node, expected: string = '') -> string:
        let child = node.children.get(0)
        # The sign belongs to the literal when deciding whether the minimum fits int32.
        if node.token.kind == '-' and child.kind == 'IntegerLiteral' and signed_integer_literal(node) == -2147483648:
            # The positive magnitude still participates in imported purity proofs.
            self.annotate(child, 'int64')
            return 'int32'
        if node.token.kind == '-' and child.kind == 'IntegerLiteral' and minimum_integer_magnitude(child.value):
            return 'int64'
        if node.token.kind in ['++', '--']:
            let operand = node.children.get(0)
            let target = self.static_target(operand)
            if target is StaticTarget:
                return self.static_assignment(node, operand, target)
            if operand.kind == 'ReceiverMember' and operand.children.len() == 2:
                return self.assignment(node)
            if operand.kind == 'Identifier':
                return self.postfix_scalar(node, operand)
            if (operand.kind == 'ClassMemberAccess' and self.lookup(operand.value) < 0 and
                (self.module_paths.get(operand.value) is not None or self.namespace_paths.contains(operand.value))):
                return self.module_member_assignment(node, operand)
        let kind = refinement_storage(self.expression_type(node.children.get(0), expected))
        if kind == '':
            return ''
        if node.token.kind in ['++', '--'] and not self.records.junction(kind):
            if child.kind != 'ClassMemberAccess':
                self.error(node.token, 'E0365', 'Postfix increment requires mutable assignable target')
                return ''
            let index = self.lookup(child.value)
            if index >= 0 and child.children.len() == 1:
                let binding = self.bindings.get(index)
                if self.immutable_postfix_field(binding, child.children.get(0)):
                    self.error(node.token, 'E0366', 'Postfix increment requires mutable target')
                    return ''
            return self.field_update_type(node, kind)
        if node.token.kind in ['++', '--'] and self.records.junction(kind):
            let access = node.children.get(0)
            if access.kind == 'ClassMemberAccess' and access.children.len() == 1:
                let index = self.lookup(access.value)
                if index >= 0:
                    let receiver = self.bindings.get(index).type_name
                    let name = access.children.get(0).value
                    let owner = self.classes.get(self.records.base(receiver))
                    if owner is ClassLayout:
                        let layout = self.find_class_owner(owner, name, false)
                        let field = layout is ClassLayout ? layout.fields.get(name) : None
                        if field is ClassField and field.constant:
                            self.error(node.token, 'E0365', 'Postfix increment requires mutable junction field')
                            return ''
                    let interface_layout = self.records.protocol_layout(receiver)
                    if interface_layout is RecordLayout:
                        let field = interface_layout.field(name)
                        if field is RecordField and not field.mutable:
                            self.error(node.token, 'E0365', 'Postfix increment requires mutable junction field')
                            return ''
        if node.token.kind == '-' and self.records.record_arithmetic(kind, 'negate') is Signature:
            self.annotate(node, kind, '@record-arithmetic', 'negate')
            return kind
        if node.token.kind == '-' and self.records.covers(kind, 'Negatable', self.active_generics):
            self.annotate(node, kind, '@generic-arithmetic', 'negate')
            return kind
        if node.token.kind == '-' and self.records.has_core_method(kind, 'negate', allow_user_effects=true):
            let owner = self.records.root_method(kind, 'negate')
            if owner is ClassLayout:
                let method = owner.methods.get('negate')
                if method is ClassMethod:
                    if not self.require_call_effects(method.signature.effects, node.token):
                        return ''
                    self.track_blocking_call(node, method.signature)
                    if not self.check_derived_use(kind, owner, method, node.token):
                        return ''
                    let returns = self.member_signature(kind, owner, method).return_type
                    self.annotate(node, returns, '@class-arithmetic', 'negate')
                    return returns
        return self.unary_result(node, kind, 0)

    fn postfix_scalar(self, node: Node, operand: Node) -> string:
        let index = self.lookup(operand.value)
        if index < 0:
            let imported = self.imported_values.get(operand.value)
            if imported is Binding:
                return self.imported_assignment(node, operand, imported, imported.module_name, imported.name)
            if self.unresolved_name(operand.value):
                self.error(operand.token, 'E0361', `Undefined variable '{operand.value}'`)
                return ''
            self.skip(operand.token)
            return ''
        if self.captured_local(index):
            self.error(operand.token, 'E0366', `Cannot assign to captured variable '{operand.value}'`)
            return ''
        let binding = self.bindings.get(index)
        let kind = binding.type_name
        if kind.starts_with('.refined.'):
            return self.refinement_assignment_error(kind, node.token)
        if self.records.junction(kind):
            if not binding.mutable:
                self.error(node.token, 'E0365', 'Postfix increment requires mutable junction identifier')
                return ''
            self.annotate(operand, kind, binding_index=index)
            return self.checked_junction_update(node, kind, self.unary_result(node, kind, 0))
        if not binding.mutable:
            self.error(node.token, 'E0366', 'Postfix increment requires mutable target')
            return ''
        if not numeric_type(kind):
            self.skip(node.token)
            return ''
        self.annotate(operand, kind, binding_index=index)
        let old = self.known_integers.get(index)
        if old is not None and fits_int32(old ?? 0):
            let result = (old ?? 0) + (node.token.kind == '++' ? int64(1) : int64(-1))
            self.known_integers.set(index, result)
        else:
            let _ = self.known_integers.remove(index)
        return kind

    fn unary_result(self, node: Node, kind: string, depth: int64) -> string:
        if self.records.junction(kind):
            if depth >= 32 or node.token.kind == '+':
                self.skip(node.token)
                return ''
            let results: list[string] = []
            for member in self.records.arguments(kind):
                let result = self.unary_result(node, member, depth + 1)
                if result == '':
                    return ''
                results.append(result)
            return self.records.apply_type(self.records.base(kind), results)
        if depth > 0 and node.token.kind in ['-', '+', '~', '++', '--'] and refinement_storage(kind) != kind:
            return self.unary_result(node, refinement_storage(kind), depth)
        if depth > 0 and node.token.kind in ['++', '--']:
            if numeric_type(kind) or kind in ['byte', 'complex']:
                return kind
            self.error(node.token, 'E0382', 'Postfix increment requires numeric junction members')
            return ''
        if node.token.kind == 'NOT':
            if kind != 'bool':
                self.error(node.token, 'E0300', `Unary 'not' requires bool`)
                return ''
            return 'bool'
        if node.token.kind == '~':
            if kind == 'byte' or not integer_type(kind):
                self.error(node.token, 'E0300', `Unary '~' requires integer operand`)
                return ''
            return kind
        if node.token.kind == '+' and numeric_type(kind):
            return kind
        if node.token.kind == '-' and kind == 'byte':
            self.error(node.token, 'E0300', `Unary '-' requires signed numeric operand`)
            return ''
        if node.token.kind == '-' and (numeric_type(kind) or self.records.covers(kind, 'Negatable', self.active_generics)):
            return kind
        if depth > 0 and node.token.kind == '-' and (self.records.record_arithmetic(kind, 'negate') is Signature or
                                                      self.records.has_core_method(kind, 'negate')):
            return kind
        if node.token.kind == '-' and self.records.base(kind) == 'Matrix':
            self.error(node.token, 'E0300', `Unary operator requires numeric operand, got {kind}`, help='Use `m.negate()`')
            return ''
        if node.token.kind == '-' and self.classes.get(self.records.base(kind)) is ClassLayout:
            let name = self.records.shown(kind, source_types=true)
            return self.missing_arithmetic(node, kind, 'negate', `Unary operator requires numeric operand, got {name}`)
        if node.token.kind == '-' and kind.slice(0, 1) == '$':
            self.error(node.token, 'E0300', `Unary operator requires numeric operand, got {kind}`)
            return ''
        self.skip(node.token)
        return ''

    fn optional_comparison_hint(self, kind: string, operand: Node) -> string:
        if operand.kind == 'JunctionLiteral' and self.records.base(kind) in ['list', 'tuple', 'map', 'array', 'set']:
            return self.junction_collection_hint(operand, kind)
        if operand.kind in ['ClassMemberAccess', 'RecordLiteral'] and self.records.enum_type(kind) is not None:
            return kind
        let family = self.records.base(kind)
        if operand.kind == 'RecordLiteral':
            let layout = self.records.get(operand.value)
            if layout is RecordLayout and layout.name == family and not self.is_open(kind):
                return kind
        # An aggregate compared with a held value can mix None with a
        # concrete element. Resolve the unique payload before inferring
        # its elements, just as at an ordinary placement.
        if family in ['Option', 'Union'] and operand.kind in ['ListLiteral', 'ArrayLiteral', 'TupleLiteral', 'MapLiteral']:
            let payload = self.collection_literal_hint(operand, kind)
            if self.collection_literal_member(operand, payload):
                return payload
        if family in ['tuple', 'map'] and self.collection_literal_member(operand, kind):
            return kind
        if (family == 'list' and operand.kind == 'ListLiteral' or family == 'array' and operand.kind == 'ArrayLiteral'):
            let element = self.records.arguments(kind).get(0)
            let base = refinement_storage(element)
            if self.records.base(element) in ['Option', 'Union']:
                return kind
            if numeric_type(base) and base != 'complex':
                for value in operand.children:
                    if not self.is_number_operand(value, base):
                        return ''
                # Comparing against a refined list reads its storage. It
                # does not insert the literal elements into the refined list.
                if family == 'list' and element != base:
                    return `list[{base}]`
                return kind
        if family in ['list', 'array', 'set'] and not kind.contains('.refined.') and self.written_numbers(kind, operand):
            return kind
        if family == 'Union' and operand.kind == 'JunctionLiteral':
            let parts = self.records.arguments(kind)
            if parts.contains('float64') and not parts.contains('float32'):
                return '@wide-float'
        if self.records.base(kind) == 'Result' and operand.kind == 'CallExpression' and operand.value in ['Ok', 'Err']:
            return kind
        if self.records.base(kind) != 'Option':
            return ''
        let payload = self.records.arguments(kind).get(0)
        if operand.kind in ['ClassMemberAccess', 'RecordLiteral'] and self.records.enum_type(payload) is not None:
            return payload
        if self.records.base(payload) == 'Matrix' and operand.kind == 'MatrixLiteral':
            return payload
        if payload == 'int8' and operand.kind == 'JunctionLiteral':
            return '@call:int8'
        if self.records.base(payload) == 'Result' and operand.kind == 'CallExpression' and operand.value in ['Ok', 'Err']:
            return payload
        return ''

    # A collection literal, nested or not, whose values are all written
    # numbers that the element type of `kind` can take.
    fn written_numbers(self, kind: string, operand: Node) -> bool:
        if kind in ['byte', 'int8', 'int32', 'int64', 'float32', 'float64']:
            return self.is_number_operand(operand, kind)
        let family = self.records.base(kind)
        if family == 'tuple' and operand.kind == 'TupleLiteral':
            let parts = self.records.arguments(kind)
            if parts.len() != operand.children.len():
                return false
            for index in 0..parts.len():
                if not self.written_numbers(parts.get(index), operand.children.get(index)):
                    return false
            return true
        let wanted = match family:
            'list' => 'ListLiteral'
            'array' => 'ArrayLiteral'
            'set' => 'SetLiteral'
            _ => ''
        if operand.kind != wanted:
            return false
        let element = self.records.arguments(kind).get(0)
        for value in operand.children:
            if not self.written_numbers(element, value):
                return false
        return true

    fn supports_comparing_tasks(self, kind: string, token: Token) -> bool:
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.comparison_uses.contains(kind):
            signature.comparison_uses.append(kind)
        if self.records.holds_task(kind):
            self.error(token, 'E0300', 'Task values have no ==')
            return false
        return true
