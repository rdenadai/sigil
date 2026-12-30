    fn immutable_postfix_field(self, binding: Binding, first: Node) -> bool:
        let receiver = binding.type_name
        let member = first
        let mutable = binding.mutable
        loop member.kind == 'ClassMemberAccess':
            let layout = self.classes.get(self.records.base(receiver))
            let owner = layout is ClassLayout ? self.find_class_owner(layout, member.value, false) : None
            let field = owner is ClassLayout ? owner.fields.get(member.value) : None
            if member.children.len() == 0:
                let interface_layout = self.records.protocol_layout(receiver)
                let required = interface_layout is RecordLayout ? interface_layout.field(member.value) : None
                return (field is ClassField and field.constant or self.records.get(receiver) is RecordLayout or
                        interface_layout is RecordLayout and (not mutable or required is RecordField and not required.mutable))
            if owner is not ClassLayout or field is not ClassField:
                return false
            receiver := self.projected_field(receiver, owner, field)
            mutable := not field.constant
            member := member.children.get(0)
        return false

    fn static_target(self, node: Node) -> Option[StaticTarget]:
        if node.kind != 'ClassMemberAccess' or node.children.len() != 1 or self.lookup(node.value) >= 0:
            return None
        let path = node.value
        let member = node.children.get(0)
        let layout = self.classes.get(self.records.class_types.get(path, ''))
        loop layout is None and member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            path := `{path}.{member.value}`
            layout := self.classes.get(self.records.class_types.get(path, ''))
            member := member.children.get(0)
        return layout is ClassLayout ? StaticTarget(layout, member) : None

    fn static_assignment(self, node: Node, target: Node, access: StaticTarget) -> string:
        let member = access.member
        let owner = self.static_owner(access.layout, member.value)
        if owner is not ClassLayout:
            let _ = self.class_member(target, access.layout, member, -1, on_class=true)
            return ''
        let field = self.resolve_static_field(owner, member)
        if field is not ClassField:
            return ''
        let kind = field.kind
        if member.children.len() != 0:
            let result = self.nested_field_assignment(node, target, -1, kind, first=member.children.get(0))
            self.annotate(member, kind, '@static-storage', owner.name, variant=member.value)
            self.annotate(target, result, '@static-target', owner.name, variant=member.value)
            return result
        self.annotate(target, kind, '@static-field', owner.name, variant=member.value)
        let operator = node.token.kind
        if field.constant:
            let postfix = operator in ['++', '--']
            let detail = postfix ? 'Postfix increment requires mutable target' : `Cannot assign to constant member '{member.value}'`
            self.error(postfix ? node.token : target.token, 'E0366', detail)
            return ''
        if operator == '=':
            self.error(node.token, 'E0367', `Cannot initialize an initialized variable with '='`)
            return ''
        return self.field_update_type(node, kind, on_class=true)

    field_receiver_count: int64 = 0

    fn nested_field_assignment(self, node: Node, left: Node, binding: int64, receiver_kind: string, first: Option[Node] = None) -> string:
        self.field_receiver_count += 1
        let mutable = true
        let receiver = receiver_kind
        let member = first ?? left.children.get(0)
        let own = first is None and self.constructor and left.value == 'self'
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let layout = self.classes.get(self.records.base(receiver))
            if layout is ClassLayout:
                let owner = self.find_class_owner(layout, member.value, false)
                if owner is not ClassLayout:
                    self.skip(member.token)
                    return ''
                let field = owner.fields.get(member.value)
                if field is not ClassField or not self.can_access_class_member(owner, field.public, member, 'attribute'):
                    return ''
                if own and not self.constructor_can_read(left, member):
                    return ''
                mutable := not field.constant
                receiver := self.projected_field(receiver, owner, field)
            else:
                let record_layout = self.records.get(receiver)
                let field = record_layout is RecordLayout ? record_layout.field(member.value) : None
                if field is not RecordField or record_layout is not RecordLayout:
                    self.skip(member.token)
                    return ''
                mutable := false
                receiver := self.records.substitute(field.kind, self.records.bindings(record_layout, receiver))
            self.annotate(member, receiver)
            if self.records.junction(receiver):
                let projection = Node('ProjectedJunction', member.value, member.token, member.children)
                return self.junction_field_assignment(node, projection, receiver, binding)
            member := member.children.get(0)
            own := false
        if member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            self.skip(left.token)
            return ''
        let layout = self.classes.get(self.records.base(receiver))
        if layout is ClassLayout:
            return self.class_assignment(node, left, layout, binding, receiver, projected=member)
        let interface_layout = self.records.protocol_layout(receiver)
        if interface_layout is RecordLayout:
            let field = interface_layout.field(member.value)
            if field is not RecordField:
                self.error(left.token, 'E0362', `Unknown protocol field '{member.value}'`)
                return ''
            if not mutable or not field.mutable:
                if node.token.kind in ['++', '--']:
                    self.error(node.token, 'E0366', 'Postfix increment requires mutable target')
                else if not mutable:
                    self.error(left.token, 'E0366', `Cannot assign through constant variable '.sigil.field.receiver.{self.field_receiver_count}'`)
                else:
                    let category = receiver.starts_with('.row.') ? 'read-only row' : 'constant protocol'
                    self.error(left.token, 'E0366', `Cannot assign to {category} field '{member.value}'`)
                return ''
            let kind = self.records.substitute(field.kind, self.records.bindings(interface_layout, receiver))
            let result = self.field_update_type(node, kind)
            if result != '':
                self.annotate(member, result)
                if binding >= 0:
                    self.annotate(left, result, '@field-target', receiver_kind, binding_index=binding, variant=self.narrowed.get(binding, ''))
            return result
        let record_layout = self.records.get(receiver)
        if record_layout is RecordLayout and record_layout.field(member.value) is RecordField:
            self.error(left.token, 'E0366', `Cannot assign to immutable record field '{member.value}'`)
        else:
            self.skip(left.token)
        return ''

    # An optional operand may initialize fields that later expressions in
    # that operand can read. Its caller can also skip the operand entirely.
    fn branch_fields(self) -> tuple[set[string], set[string]]:
        let initial = self.initialized_fields
        let assigned = self.assigned_fields
        if self.constructor:
            self.initialized_fields := self.copy_fields(initial)
            self.assigned_fields := self.copy_fields(assigned)
        return (initial, assigned)

    fn restore_fields(self, state: tuple[set[string], set[string]]) -> None:
        if not self.constructor:
            return
        # Tuple fields are frozen snapshots. Later statements can still
        # initialize fields, so both working sets must be mutable again.
        let (initial, assigned) = state
        self.initialized_fields := self.copy_fields(initial)
        self.assigned_fields := self.copy_fields(assigned)

    fn class_assignment(self, node: Node, left: Node, layout: ClassLayout, binding: int64, receiver_kind: string,
                        projected: Option[Node] = None) -> string:
        let member = projected ?? left.children.get(0)
        if member.children.len() != 0 and projected is None:
            return self.nested_field_assignment(node, left, binding, receiver_kind)
        let storage = self.static_owner(layout, member.value)
        if storage is ClassLayout:
            self.error(member.token, 'E0368', `Static field '{member.value}' must be used on its class`,
                       help=''.join(['Write `', storage.node.value, '.', member.value, '`']))
            return ''
        let owner = self.find_class_owner(layout, member.value, false)
        if owner is not ClassLayout or member.children.len() != 0:
            self.error(member.token, 'E0362', `Unknown member '{member.value}' on '{layout.node.value}'`)
            return ''
        let field = owner.fields.get(member.value)
        if field is not ClassField:
            return ''
        if not self.can_access_class_member(owner, field.public, member, 'attribute'):
            return ''
        if field.constant:
            let postfix = node.token.kind in ['++', '--']
            let detail = postfix ? 'Postfix increment requires mutable target' : `Cannot assign to constant member '{member.value}'`
            self.error(postfix ? node.token : left.token, 'E0366', detail)
            return ''
        let own = projected is None and self.constructor and left.value == 'self'
        let initialized = not own or self.assigned_fields.contains(member.value)
        if node.token.kind == '=' and initialized:
            self.error(node.token, 'E0367', `Cannot initialize an initialized member with '='`,
                       help=`Use ':=' to replace the value that the field has from its declaration`)
            return ''
        if node.token.kind == ':=' and not initialized:
            self.error(node.token, 'E0367', `Cannot reassign an uninitialized member with ':='`)
            return ''
        let compound = node.token.kind not in ['=', ':=']
        if compound and not initialized:
            self.error(node.token, 'E0367', `Cannot apply '{node.token.kind}' to an uninitialized member`)
            return ''
        let kind = self.field_update_type(node, self.projected_field(receiver_kind, owner, field))
        if kind == '':
            return ''
        if own:
            self.initialized_fields.add(member.value)
            self.assigned_fields.add(member.value)
        self.annotate(member, kind)
        if binding < 0:
            return kind
        let declared = self.bindings.get(binding).type_name
        let narrowed = self.narrowed.get(binding, '')
        if projected is Node:
            self.annotate(left, kind, '@field-target', receiver_kind, binding_index=binding, variant=narrowed)
        else if receiver_kind != declared:
            self.annotate(left, kind, '@field-target', receiver_kind, binding_index=binding, variant=receiver_kind)
        else:
            self.annotate(left, kind, binding_index=binding)
        return kind

    fn field_update_type(self, node: Node, kind: string, on_class: bool = false) -> string:
        if node.token.kind in ['++', '--']:
            if numeric_type(kind) or kind == 'byte':
                return kind
            self.error(node.token, 'E0300', 'Postfix increment requires numeric target')
            return ''
        let value = node.children.get(1)
        let compound = node.token.kind not in ['=', ':=']
        let actual = self.expression_type(value, compound ? '' : kind)
        if actual == '':
            return ''
        if kind == 'int8' and not self.fits_narrow_literal(kind, value):
            return ''
        if compound and self.records.base(kind) in ['Option', 'Matrix']:
            # Use the local arithmetic rules without invalidating a local integer binding.
            return self.compound_assignment(node, -1, kind, actual)
        if compound:
            let operation = node.token.kind.slice(0, node.token.kind.len() - 1)
            let method = arithmetic_method(operation)
            let provided_operation = method != '' and (self.records.record_arithmetic(kind, method) is Signature or
                                     self.records.has_core_method(kind, method, allow_user_effects=true))
            if not provided_operation and not kind.starts_with('$') and (not numeric_type(kind) or not numeric_type(actual)):
                self.skip(node.token)
                return ''
            let token = Token { ...node.token, kind: operation, value: operation }
            let result = self.scalar_binary(Node('BinaryExpression', operation, token, node.children), kind, actual)
            if result == '':
                return ''
            if result == 'complex' and kind != 'complex' or provided_operation and not self.records.accepts(kind, result):
                self.error(node.token, 'E0300', `Cannot assign {result} to {kind}`)
                return ''
        else if not self.can_store(kind, actual, value) and not (floating_type(kind) and signed_integer_literal(value) is not None):
            let wanted = self.records.shown(kind, source_types=true)
            let given = self.records.shown(actual, source_types=true)
            self.error(node.token, 'E0300', `Cannot assign {given} to {wanted}`, help=on_class ? `Provide a value of type {wanted}` : '')
        return kind
