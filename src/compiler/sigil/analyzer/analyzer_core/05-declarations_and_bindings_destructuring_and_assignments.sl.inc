    fn assignment_source(self, value: Node, pattern: Node) -> string:
        # Supply hints only for literal tuples. An expression producing a tuple
        # still has its own independent type and is evaluated exactly once.
        if pattern.kind == 'TuplePattern' and value.kind in ['Parenthesized', 'TupleLiteral']:
            let kind = (value.kind == 'Parenthesized' ? self.assignment_source(value.children.get(0), pattern) :
                        self.tuple_type(value, '', pattern))
            self.annotate(value, kind)
            return kind
        return self.expression_type(value)

    fn assignment_hint(self, pattern: Node, index: int64) -> string:
        let count = pattern.children.len()
        if count == 0:
            return ''
        let slot = index < count ? index : count - 1
        let target = pattern.children.get(slot)
        let rest = target.kind == 'RestPattern'
        if (not rest and (target.kind != 'IdentifierPattern' or index != slot)) or target.value == '_':
            return ''
        let found = self.lookup(target.value)
        let binding = found < 0 ? self.imported_values.get(target.value) : self.bindings.get(found)
        if binding is not Binding:
            return ''
        let kind = binding.type_name
        if not rest:
            return kind
        let base = self.records.base(kind)
        let fields = self.records.arguments(kind)
        if base == 'tuple...':
            return fields.get(0)
        return base == 'tuple' and index - slot < fields.len() ? fields.get(index - slot) : ''

    # Only the literal itself lacks an inferred Option element. A call
    # returning None has an explicit type and is safe to bind.
    fn invalid_none_binding(self, pattern: Node, value: Node, kind: string) -> bool:
        if pattern.kind == 'IdentifierPattern' and pattern.value != '_' and value.kind == 'NoneLiteral' and kind == 'none':
            let name = pattern.value
            let hint = ''.join(['Declare it on its own, as in `let ', name, ': Option[int32] = None`, or write `_` for this part'])
            self.error(value.token, 'E0300', `Cannot infer the type of '{name}' from None`, help=hint)
            return true
        if pattern.kind == 'TuplePattern' and value.kind == 'TupleLiteral':
            let parts = self.records.arguments(kind)
            for i in 0..pattern.children.len():
                if i < parts.len() and i < value.children.len():
                    if self.invalid_none_binding(pattern.children.get(i), value.children.get(i), parts.get(i)):
                        return true
        return false

    # Match original operands before introducing any of the new names.
    # A rest binding retains a tuple, so it is never a direct receiver alias.
    fn unpacked_receivers(self, pattern: Node, source: Node, receivers: set[string]) -> None:
        let value = source
        loop value.kind == 'Parenthesized':
            value := value.children.get(0)
        if pattern.kind == 'IdentifierPattern':
            if self.may_be_receiver(value, {}):
                receivers.add(pattern.value)
        else if pattern.kind == 'TuplePattern' and value.kind == 'TupleLiteral':
            for i in 0..pattern.children.len():
                if i < value.children.len():
                    self.unpacked_receivers(pattern.children.get(i), value.children.get(i), receivers)

    # An invalid declaration still introduces its names. Do not infer
    # extra unknown-name errors from a failed initializer or unpack.
    fn recover_destructured_names(self, node: Node, pattern: Node) -> None:
        if node.kind == 'DestructuringAssignment' or self.errors.len() == 0:
            return
        let names: set[string] = {}
        self.comptime_pattern_names(pattern, names)
        for name in names:
            if self.lookup(name) < 0:
                self.bind_declaration(pattern, '', None, binding_name=name)

    fn destructure(self, node: Node) -> None:
        let value = node.children.get(0)
        let pattern = node.children.get(1)
        let receivers: set[string] = {}
        if self.current_class != '':
            self.unpacked_receivers(pattern, value, receivers)
        # An unpacked prefix is passed directly to the bindings. Only a
        # retained rest tuple takes a frozen snapshot of its elements.
        let tuple_source = value
        loop tuple_source.kind == 'Parenthesized':
            tuple_source := tuple_source.children.get(0)
        self.mark_direct_tuple(direct_tuple_plan(tuple_source, [pattern]))
        let outer = self.unpacked_numbers
        let captured: map[string, int64] = {}
        self.unpacked_numbers := captured
        let kind = node.kind == 'DestructuringAssignment' ? self.assignment_source(value, pattern) : self.expression_type(value)
        self.unpacked_numbers := outer
        if kind == '':
            self.recover_destructured_names(node, pattern)
            return
        if kind == 'none':
            self.error(node.token, 'E0373', 'Destructuring None requires a concrete type')
            return
        let leaves: list[DestructuredLeaf] = []
        let names: set[string] = {}
        if not self.destructured_leaves(pattern, kind, leaves, names):
            self.recover_destructured_names(node, pattern)
            return
        if self.constructor and not self.constructor_pattern_reads(pattern, value):
            return
        let replacing = node.kind == 'DestructuringAssignment'
        let signatures: map[string, Signature] = {}
        if node.value == 'const' and not replacing and pattern.kind == 'TuplePattern' and self.records.contains_callable(kind):
            let parameters = self.tuple_callable_names(tuple_source)
            for index, target in parameters:
                if index < pattern.children.len() and pattern.children.get(index).kind == 'IdentifierPattern':
                    signatures.set(pattern.children.get(index).value, target)
        if not replacing and self.invalid_none_binding(pattern, value, kind):
            return
        if replacing:
            let written: set[string] = {}
            for leaf in leaves:
                let target = leaf.pattern
                if self.lookup(target.value) < 0:
                    let imported = self.imported_values.get(target.value)
                    if imported is Binding:
                        let key = `{imported.module_name}:{imported.name}`
                        if written.contains(key):
                            self.error(target.token, 'E0360', `Assignment target '{target.value}' refers to the same binding twice`)
                            return
                        written.add(key)
                        if not imported.mutable:
                            self.error(target.token, 'E0366', `Cannot assign to constant variable '{target.value}'`)
                            return
        let waiting: set[string] = {}
        if self.deferred_comptime:
            self.pending_pattern(pattern, value, waiting)
        let integers: map[string, int64] = {}
        if value.kind in ['ComptimeExpression', 'TupleLiteral']:
            let computed = self.literal_binding_value(value, kind)
            if computed is ConstantValue:
                self.comptime_pattern_integers(pattern, computed, integers)
        if pattern.kind == 'TuplePattern':
            self.unpacked_integers(pattern, tuple_source, captured, integers)
        else if integer_type(kind):
            let number = self.integer_constant(value)
            if number is int64:
                integers.set(pattern.value, number)
        let scoped = self.scope != '' or self.parent_scopes.len() > 0
        let occupied = scoped ? self.local_names : self.module_names
        for leaf in leaves:
            let target = leaf.pattern
            let cycle = self.records.frozen_class_cycle(leaf.kind)
            if cycle != '':
                let token = target.kind == 'RestPattern' ? pattern.token : target.token
                self.error(token, 'E0379', `Recursive class field involving '{cycle}'`)
                return
            if replacing:
                let index = self.lookup(target.value)
                let binding = index < 0 ? self.imported_values.get(target.value) : self.bindings.get(index)
                if binding is not Binding:
                    self.error(target.token, 'E0361', `Cannot assign to unresolved variable '{target.value}'`)
                    return
                if index >= 0 and self.captured_local(index):
                    self.error(target.token, 'E0366', `Cannot assign to captured variable '{target.value}'`)
                    return
                if not binding.mutable:
                    self.error(target.token, 'E0366', `Cannot assign to constant variable '{target.value}'`)
                    return
                let assigned = integers.get(target.value)
                if assigned is int64 and integer_type(binding.type_name) and not fits_integer(binding.type_name, assigned):
                    self.error(node.token, 'E0380', `Value {assigned} out of range for {binding.type_name}`)
                    return
                if (not self.records.accepts(binding.type_name, leaf.kind) and
                    not self.place_container_protocols(target, leaf.kind, binding.type_name, target.token)):
                    self.error(target.token, 'E0300', `Cannot assign {self.records.shown(leaf.kind)} to {self.records.shown(binding.type_name)}`)
                    return
                if self.records.merges_collection_keys(binding.type_name, leaf.kind):
                    self.merged_key_error(target.token, binding.type_name, leaf.kind)
                    return
                if index < 0:
                    self.annotate(target, leaf.kind, binding.module_name, binding.name)
                    continue
                self.note_local_write(index)
                if self.constructor and self.local_names.get(target.value, -1) == index:
                    let _ = self.receiver_aliases.remove(index)
                if receivers.contains(target.value):
                    self.receiver_aliases.add(index)
                    self.receiver_values.add(index)
                let _ = self.known_integers.remove(index)
                if assigned is int64 and integer_type(binding.type_name):
                    self.known_integers.set(index, assigned)
                let _ = self.narrowed.remove(index)
                self.annotate(target, leaf.kind, binding_index=index)
            else:
                if occupied.get(target.value) is not None:
                    self.error(target.token, 'E0360', `Variable '{target.value}' already declared in this scope`)
                    return
                if not scoped and (self.functions.get(target.value) is not None or self.imported_name(target.value) or
                                  self.records.contains(target.value)):
                    self.skip(target.token)
                    return
                let number = integers.get(target.value)
                if number is int64 and integer_type(leaf.kind) and not fits_integer(leaf.kind, number):
                    self.error(pattern.token, 'E0380', `Value {number} out of range for {leaf.kind}`)
                    number := None
                self.bind_declaration(target, leaf.kind, number, immutable_pattern=node.value == 'const')
                let signature = signatures.get(target.value)
                if signature is Signature:
                    self.snapshot_signatures.set(self.bindings.len() - 1, signature)
                if waiting.contains(target.value):
                    self.pending_integer_bindings.add(self.bindings.len() - 1)
                if receivers.contains(target.value):
                    self.receiver_aliases.add(self.bindings.len() - 1)
                    self.receiver_values.add(self.bindings.len() - 1)
                else if target is pattern:
                    self.track_receiver_alias(self.bindings.len() - 1, leaf.kind, tuple_source)

    fn unpacked_integers(self, pattern: Node, value: Node, captured: map[string, int64], integers: map[string, int64]) -> None:
        if pattern.kind == 'IdentifierPattern':
            let number = captured.get(constant_site(value))
            if number is int64:
                integers.set(pattern.value, number)
        else if pattern.kind == 'TuplePattern' and value.kind == 'TupleLiteral':
            for index in 0..pattern.children.len():
                if index < value.children.len():
                    self.unpacked_integers(pattern.children.get(index), value.children.get(index), captured, integers)

    fn comptime_pattern_integers(self, pattern: Node, value: ConstantValue, integers: map[string, int64]) -> None:
        if pattern.kind in ['IdentifierPattern', 'ShorthandPattern'] and integer_type(value.kind):
            integers.set(pattern.value, value.number)
        else if pattern.kind == 'TuplePattern' and self.records.base(value.kind) == 'tuple':
            for index in 0..pattern.children.len():
                if index < value.items.len():
                    self.comptime_pattern_integers(pattern.children.get(index), value.items.get(index), integers)
        else if pattern.kind == 'StructPattern':
            for field in pattern.children:
                for index in 0..value.fields.len():
                    if value.fields.get(index) == field.value:
                        self.comptime_pattern_integers(field.children.get(0), value.items.get(index), integers)

    fn destructured_leaves(self, pattern: Node, kind: string, leaves: list[DestructuredLeaf], names: set[string]) -> bool:
        if pattern.kind == 'WildcardPattern' or pattern.value == '_':
            self.annotate(pattern, kind)
            return true
        if pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'RestPattern']:
            if names.contains(pattern.value):
                self.error(pattern.token, 'E0360', `Pattern name '{pattern.value}' is bound more than once`)
                return false
            names.add(pattern.value)
            leaves.append(DestructuredLeaf(pattern, kind))
            return true
        self.annotate(pattern, kind)
        if pattern.kind == 'TuplePattern':
            return self.destructured_tuple(pattern, kind, leaves, names)
        if pattern.kind == 'StructPattern':
            return self.destructured_record(pattern, kind, leaves, names)
        self.skip(pattern.token)
        return false

    fn destructured_tuple(self, pattern: Node, kind: string, leaves: list[DestructuredLeaf], names: set[string]) -> bool:
        let children = pattern.children
        let count = children.len()
        let rest = count > 0 and children.get(count - 1).kind == 'RestPattern'
        let prefix = rest ? count - 1 : count
        let types = self.records.arguments(kind)
        if self.records.base(kind) == 'tuple...':
            if rest and prefix == 0:
                return self.destructured_leaves(children.get(0), refinement_storage(kind), leaves, names)
            if rest and prefix == 1:
                if not self.destructured_leaves(children.get(0), types.get(0), leaves, names):
                    return false
                let tail = self.records.apply_type('Option', [refinement_storage(kind)])
                return self.destructured_leaves(children.get(1), tail, leaves, names)
            self.error(pattern.token, 'E0376', 'Tuple pattern does not match subject tuple')
            return false
        if self.records.base(kind) not in ['tuple', 'Entry'] or prefix > types.len() or not rest and prefix != types.len():
            self.error(pattern.token, 'E0376', 'Tuple pattern does not match subject tuple')
            return false
        for index in 0..prefix:
            if not self.destructured_leaves(children.get(index), types.get(index), leaves, names):
                return false
        if not rest:
            return true
        let tail: list[string] = []
        for index in prefix..types.len():
            tail.append(types.get(index))
        return self.destructured_leaves(children.get(prefix), self.records.apply_type('tuple', tail), leaves, names)

    fn destructured_record(self, pattern: Node, kind: string, leaves: list[DestructuredLeaf], names: set[string]) -> bool:
        let symbol = self.records.get(kind)
        let written = self.records.get(pattern.value)
        let class_name = self.records.class_types.get(pattern.value, '')
        let class_layout = self.classes.get(class_name)
        if class_layout is ClassLayout and self.classes.get(self.records.base(kind)) is ClassLayout:
            return self.destructured_class(pattern, kind, class_layout, leaves, names)
        if symbol is not RecordLayout or written is not RecordLayout or symbol.name != written.name:
            let advice = self.records.enum_type(kind) is EnumLayout ? 'Use `match`: the value may hold another variant' : ''
            self.error(pattern.token, 'E0376', 'Record pattern does not match subject', help=advice)
            return false
        let seen: set[string] = {}
        let arguments = self.records.bindings(symbol, kind)
        for field in pattern.children:
            if field.kind == 'RestPattern':
                if field.value == '_':
                    continue
                let target = self.record_rest_type(field, symbol, arguments, seen)
                if target == '' or not self.destructured_leaves(field, target, leaves, names):
                    return false
                continue
            let name = field.value
            if seen.contains(name):
                self.error(field.token, 'E0360', `Record field '{name}' appears more than once`)
                return false
            seen.add(name)
            let member = symbol.field(name)
            if member is not RecordField:
                self.unknown_record_field(symbol, field, `Unknown record field '{name}'`)
                return false
            if not self.destructured_leaves(field.children.get(0), self.records.substitute(member.kind, arguments), leaves, names):
                return false
        return true

    fn destructured_class(self, pattern: Node, kind: string, layout: ClassLayout,
                         leaves: list[DestructuredLeaf], names: set[string], matching: Option[PatternBindings] = None) -> bool:
        if self.records.class_as(kind, layout.name) == '':
            self.error(pattern.token, 'E0376', 'Class pattern does not match subject')
            return false
        let seen: set[string] = {}
        for field in pattern.children:
            if field.kind == 'RestPattern':
                self.error(field.token, 'E0376', 'Record rest requires a record subject')
                return false
            if not seen.add(field.value):
                let category = matching is PatternBindings ? 'Struct' : 'Class'
                self.error(field.token, 'E0360', `{category} field '{field.value}' appears more than once`)
                return false
            let owner = self.find_class_owner(layout, field.value, false)
            if owner is not ClassLayout:
                self.error(field.token, 'E0362', `Unknown class field '{field.value}'`)
                return false
            let member = owner.fields.get(field.value)
            if member is not ClassField or not self.can_access_class_member(owner, member.public, field, 'attribute'):
                return false
            let projected = self.projected_field(kind, owner, member)
            if matching is PatternBindings:
                if not self.check_pattern(field.children.get(0), projected, matching):
                    return false
            else if not self.destructured_leaves(field.children.get(0), projected, leaves, names):
                return false
        return true

    fn compound_assignment(self, node: Node, index: int64, target: string, actual: string, destination: string = '') -> string:
        if target.starts_with('.refined.'):
            return self.refinement_assignment_error(target, node.token)
        if self.records.base(target) == 'Option':
            let inner = self.records.arguments(target).get(0)
            if numeric_type(inner) or self.records.base(inner) == 'Matrix':
                return self.compound_assignment(node, index, inner, actual, target) == '' ? '' : target
        let spelling = node.token.kind
        let matrix = self.records.base(target) == 'Matrix' or self.records.base(actual) == 'Matrix'
        let operation = spelling.slice(0, spelling.len() - 1)
        let token = Token { ...node.token, kind: operation, value: operation }
        let expression = Node('BinaryExpression', operation, token, node.children)
        let result = matrix ? self.matrix_binary(expression, target, actual) : self.scalar_binary(expression, target, actual)
        if result == '':
            return ''
        let truncates = operation == '/' and integer_type(target) and floating_type(result)
        let source = refinement_storage(actual)
        let byte_update = integer_type(result) and ((target == 'byte' and integer_type(source)) or
                                                   (target == 'int8' and source == 'byte'))
        if not truncates and not byte_update and not self.records.accepts(target, result):
            let receiver = destination == '' ? target : destination
            self.error(node.token, 'E0300', `Cannot assign {self.records.shown(result, source_types=true)} to {self.records.shown(receiver, source_types=true)}`)
            return ''
        let _ = self.known_integers.remove(index)
        return target

    fn protocol_assignment(self, node: Node, left: Node, receiver: string, layout: RecordLayout, binding: int64) -> string:
        let member = left.children.get(0)
        if member.children.len() != 0:
            self.skip(left.token)
            return ''
        if not self.bindings.get(binding).mutable:
            self.error(left.token, 'E0366', `Cannot assign through constant variable '{left.value}'`)
            return ''
        let field = layout.field(member.value)
        if field is not RecordField:
            self.error(left.token, 'E0362', `Unknown protocol field '{member.value}'`)
            return ''
        if not field.mutable:
            let category = receiver.starts_with('.row.') ? 'read-only row' : 'constant protocol'
            self.error(left.token, 'E0366', `Cannot assign to {category} field '{member.value}'`)
            return ''
        let target = self.records.substitute(field.kind, self.records.bindings(layout, receiver))
        let value = node.children.get(1)
        let actual = self.expression_type(value, target)
        if actual == '':
            return ''
        if node.token.kind not in ['=', ':=']:
            if self.compound_assignment(node, binding, target, actual) == '':
                return ''
        else if not self.can_store(target, actual, value):
            self.error(node.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(target)}`)
            return ''
        self.annotate(member, target)
        self.annotate(left, target, binding_index=binding)
        return target

    fn unknown_target(self, node: Node, target: Node) -> string:
        # The reference reads the value first, so an error there hides the unknown target.
        let before = self.errors.len()
        if node.children.len() > 1 and not self.needs_collection_context(node.children.get(1), direct=true):
            let _ = self.expression_type(node.children.get(1))
        # A collection or a match reports its own parts and goes on to the target.
        let recovered = node.children.len() > 1 and node.children.get(1).kind in ['ListLiteral', 'ArrayLiteral', 'TupleLiteral', 'SetLiteral', 'MapLiteral', 'MatchExpression']
        if self.errors.len() == before or recovered:
            self.error(target.token, 'E0361', `Undefined variable '{target.value}'`)
        return ''

    fn assignment(self, node: Node) -> string:
        let left = node.children.get(0)
        if left.kind != 'Identifier':
            let target = self.static_target(left)
            if target is StaticTarget:
                return self.static_assignment(node, left, target)
            if left.kind == 'ReceiverMember' and left.children.len() == 2:
                let receiver = self.expression_type(left.children.get(0))
                if receiver == '':
                    return ''
                if self.records.junction(receiver):
                    return self.junction_field_assignment(node, left, receiver, -1)
                let result = self.nested_field_assignment(node, left, -1, receiver, first=left.children.get(1))
                if result != '':
                    self.annotate(left, result, '@field-target', receiver)
                return result
            if left.kind == 'ClassMemberAccess' and left.children.len() == 1:
                let origin = self.lookup(left.value)
                if origin >= 0:
                    let receiver = self.narrowed.get(origin, self.bindings.get(origin).type_name)
                    if self.records.junction(receiver):
                        return self.junction_field_assignment(node, left, receiver, origin)
                    if self.records.base(receiver) == 'Entry':
                        # The entry itself has immutable slots. A value it
                        # holds may still be a mutable class instance.
                        let selector = left.children.get(0)
                        if selector.kind == 'ClassMemberAccess' and selector.children.len() == 1 and selector.value in ['key', 'value']:
                            let kind = self.records.arguments(receiver).get(selector.value == 'key' ? 0 : 1)
                            self.annotate(selector, kind, '@entry-field', selector.value)
                            return self.nested_field_assignment(node, left, origin, kind, first=selector.children.get(0))
                        self.error(left.token, 'E0365', 'Invalid assignment target')
                        return ''
                    let selected = left.children.get(0)
                    if selected.children.len() == 0 and self.bound_row_field(receiver, selected.value) is RecordField:
                        self.error(left.token, 'E0366', `Cannot assign to read-only row field '{selected.value}'`)
                        return ''
                    let interface_layout = self.records.protocol_layout(receiver)
                    if interface_layout is RecordLayout:
                        return self.protocol_assignment(node, left, receiver, interface_layout, origin)
                    let layout = self.classes.get(self.records.base(receiver))
                    if layout is ClassLayout:
                        return self.class_assignment(node, left, layout, origin, receiver)
                let imported = self.imported_values.get(left.value)
                if origin < 0 and imported is Binding and self.records.junction(imported.type_name):
                    self.annotate(Node('ImportedReceiver', left.value, left.token, []), imported.type_name, imported.module_name, imported.name)
                    return self.junction_field_assignment(node, left, imported.type_name, -1)
                if origin < 0 and (self.module_paths.get(left.value) is not None or self.namespace_paths.contains(left.value)):
                    return self.module_member_assignment(node, left)
                if origin >= 0 and self.records.contains(self.bindings.get(origin).type_name):
                    let member = left.children.get(0)
                    if member.children.len() == 0:
                        let actual = self.expression_type(node.children.get(1))
                        if actual != '':
                            let layout = self.records.get(self.bindings.get(origin).type_name)
                            if layout is RecordLayout and layout.field(member.value) is not None:
                                self.error(left.token, 'E0366', `Cannot assign to immutable record field '{member.value}'`)
                            else:
                                let _ = self.record_member(self.bindings.get(origin).type_name, member, left.token)
                        return ''
            if (left.kind == 'ClassMemberAccess' and self.lookup(left.value) < 0 and self.functions.get(left.value) is None and
                self.imported_values.get(left.value) is None and self.unresolved_name(left.value)):
                return self.unknown_target(node, left)
            self.skip(node.token)
            return ''
        let index = self.lookup(left.value)
        if index == FAILED_BINDING:
            return ''
        if index < 0:
            let imported = self.imported_values.get(left.value)
            if imported is Binding:
                return self.imported_assignment(node, left, imported, imported.module_name, imported.name)
            if (self.functions.get(left.value, -1) >= 0 or self.records.named_type(left.value) or
                self.records.class_types.get(left.value) is not None or self.records.contains(left.value) or
                self.records.enum_type(left.value) is not None or self.imported_name(left.value)):
                self.error(left.token, 'E0365', `Cannot assign to non-variable '{left.value}'`)
            else:
                return self.unknown_target(node, left)
            return ''
        if self.captured_local(index):
            self.error(left.token, 'E0366', `Cannot assign to captured variable '{left.value}'`)
            return ''
        let declared = self.bindings.get(index)
        # A GADT arm refines the type of reads and writes alike. Keep the
        # enclosing binding unchanged when leaving the arm.
        let target = self.gadt_equalities.len() == 0 ? declared : Binding { ...declared, type_name: self.gadt_kind(declared.type_name) }
        self.annotate(left, target.type_name, binding_index=index)
        let value = node.children.get(1)
        let actual = self.expression_type(value, target.type_name)
        if node.token.kind == ':=' and actual != '':
            self.track_receiver_alias(index, target.type_name, value)
        let _ = self.narrowed.remove(index)
        if actual == '':
            return ''
        if not target.mutable:
            self.error(left.token, 'E0366', `Cannot assign to constant variable '{left.value}'`)
            return ''
        self.note_local_write(index, value)
        if self.callable_written(target.type_name) and actual != '':
            let required: int64 = -1
            let target_signature = self.written_callable_target(value)
            if target_signature is Signature:
                required := self.required_arguments(target_signature.parameters)
                if self.records.base(target.type_name) == 'Callable' and not callable_effects(target.type_name).contains('Blocking'):
                    self.callback_reassignments.append(FunctionReference(target_signature, node.token))
            let stored = self.bindings.get(index)
            self.bindings.set(index, Binding { ...stored, callable_kind: actual, callable_required: required })
        if left.value == 'self':
            let owner = self.classes.get(self.current_class)
            let active = self.current_signature
            if owner is ClassLayout and active is Signature:
                let method = owner.methods.get(active.name)
                if method is ClassMethod and not method.explicit_self:
                    self.error(left.token, 'E0366', `Cannot assign to captured variable 'self'`)
                    return ''
        if node.token.kind == '=':
            self.error(node.token, 'E0367', `Cannot initialize an initialized variable with '='`)
            return ''
        if node.token.kind != ':=':
            return self.compound_assignment(node, index, target.type_name, actual)
        if target.type_name == 'int8' and not self.fits_narrow_literal(target.type_name, value, node.token):
            return ''
        if self.records.base(target.type_name) == 'Option' and self.records.arguments(target.type_name).get(0) == 'Unknown':
            if actual == 'none':
                return target.type_name
            if actual.contains('$__variant_'):
                let closed = self.records.base(actual) == 'Option' ? actual : self.records.apply_type('Option', [actual])
                let parts: set[string] = {}
                self.collect_arm_parts(actual, parts)
                for part in parts:
                    self.escaping_arm_part(node.token, `'{left.value}'`, closed, part)
                    break
                return ''
            if self.parent_scopes.len() > 0:
                self.skip(node.token)
                return ''
            let closed = self.records.base(actual) == 'Option' ? actual : self.records.apply_type('Option', [actual])
            self.bindings.set(index, Binding { ...target, type_name: closed })
            return closed
        if self.records.merges_collection_keys(target.type_name, actual):
            self.merged_key_error(value.token, target.type_name, actual)
            return ''
        if not self.can_store(target.type_name, actual, value, node.token):
            self.error(node.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(target.type_name)}`,
                       note=self.union_conversion_note(target.type_name, actual),
                       help=self.place_help(value, actual, target.type_name, ''))
            return ''
        if self.deferred_comptime and integer_type(target.type_name):
            if self.pending_integer(value):
                self.pending_integer_bindings.add(index)
            else if self.conditional_value_depth == 0:
                let _ = self.pending_integer_bindings.remove(index)
        let number = integer_type(target.type_name) ? self.integer_constant(value) : None
        let _ = self.known_integers.remove(index)
        if number is not None:
            self.known_integers.set(index, number ?? 0)
        return target.type_name

    fn statements(self, nodes: list[Node]) -> bool:
        let exits = false
        for node in nodes:
            let returns = self.statement(node)
            exits := exits or returns
        return exits

    fn enter_scope(self, inherit_numbers: bool = false) -> None:
        if not inherit_numbers:
            self.known_integers := {}
        self.parent_scopes.append(LexicalScope(self.local_names))
        self.local_names := {}

    fn leave_scope(self) -> None:
        self.known_integers := {}
        let left = self.parent_scopes.pop()
        match left:
            enclosing: LexicalScope => self.restore_scope(enclosing)
            None => None

    fn scoped_statements(self, body: list[Node]) -> bool:
        self.enter_scope()
        let exits = self.statements(body)
        self.leave_scope()
        return exits

    fn restore_scope(self, enclosing: LexicalScope) -> None:
        self.local_names := enclosing.names

    fn copy_narrowing(self, source: map[int64, string]) -> map[int64, string]:
        let copied: map[int64, string] = {}
        for index in source.keys():
            copied.set(index, source.get(index, ''))
        return copied

    fn common_narrowing(self, outcomes: list[map[int64, string]]) -> map[int64, string]:
        let common: map[int64, string] = {}
        if outcomes.len() == 0:
            return common
        let first = outcomes.get(0)
        for index in first.keys():
            let kind = first.get(index, '')
            let same = true
            for state in outcomes:
                if state.get(index, '') != kind:
                    same := false
                    break
            if same:
                common.set(index, kind)
        return common

    fn apply_condition_facts(self, condition: Node, truth: bool) -> None:
        if condition.kind == 'Parenthesized':
            self.apply_condition_facts(condition.children.get(0), truth)
            return
        if condition.kind == 'UnaryExpression' and condition.token.kind == 'NOT':
            self.apply_condition_facts(condition.children.get(0), not truth)
            return
        if condition.kind == 'LogicalExpression' and ((condition.token.kind == 'AND' and truth) or
                                                      (condition.token.kind == 'OR' and not truth)):
            for part in condition.children:
                self.apply_condition_facts(part, truth)
            return
        let subject = condition
        let selected = ''
        let keep = truth
        if condition.kind == 'TypeTest':
            subject := condition.children.get(0)
            selected := self.annotation(condition.children.get(1))
            keep := truth != (condition.value == 'is not')
        else if condition.token.kind in ['==', '!=', 'IS'] and condition.children.len() == 2:
            let left = condition.children.get(0)
            let right = condition.children.get(1)
            if left.kind == 'NoneLiteral' or right.kind == 'NoneLiteral':
                subject := left.kind == 'NoneLiteral' ? right : left
                selected := 'none'
                keep := truth != (condition.token.kind == '!=' or condition.value == 'is not')
            else if condition.token.kind == 'IS':
                let target = self.named_type_test(right)
                if target is Node:
                    subject := left
                    selected := self.annotation(target)
                    keep := truth != (condition.value == 'is not')
        if subject.kind != 'Identifier' or selected == '':
            return
        let index = self.lookup(subject.value)
        if index < 0:
            return
        let symbol = self.bindings.get(index)
        if symbol.scope == 'module':
            return
        let held = self.gadt_kind(self.narrowed.get(index, symbol.type_name))
        let family = self.records.base(held)
        if self.testable_protocol(held) and keep and selected != 'none':
            self.narrowed.set(index, selected)
            return
        if family not in ['Union', 'Option']:
            return
        if held == JSON_TYPE and selected == 'none' or family == 'Option' and selected == 'none' and keep:
            return
        let wanted = self.records.base(selected) == 'Union' ? self.records.arguments(selected) : [selected]
        let members: list[string] = []
        for member in self.union_members(held):
            if wanted.contains(member) == keep:
                members.append(member)
        let absent = family == 'Option' and wanted.contains('none') == keep
        let narrowed_kind = members.len() == 0 ? absent ? 'none' : '' : members.len() == 1 ? members.get(0) : self.records.union_type(members)
        if absent and members.len() > 0:
            narrowed_kind := self.records.apply_type('Option', [narrowed_kind])
        if narrowed_kind != '':
            self.narrowed.set(index, narrowed_kind)

    # Destructuring keeps the callable's parameter names for diagnostics,
    # but a mutable source cannot supply a stable set of default values.
    tuple_signatures: map[int64, map[int64, Signature]] = {}
    snapshot_signatures: map[int64, Signature] = {}

    fn tuple_callable_names(self, source: Node) -> map[int64, Signature]:
        let item = source
        loop item.kind == 'Parenthesized':
            item := item.children.get(0)
        if item.kind == 'Identifier':
            let index = self.lookup(item.value)
            if not self.written_locals.contains(index):
                return self.tuple_signatures.get(index, {})
        let result: map[int64, Signature] = {}
        if item.kind == 'TupleLiteral':
            for index in 0..item.children.len():
                let entry = item.children.get(index)
                if entry.kind != 'Identifier':
                    continue
                let binding = self.lookup(entry.value)
                let signature = self.callable_initializers.get(binding)
                if signature is Signature:
                    result.set(index, signature)
        return result
