    # Dispatch to the concrete implementation, but use argument names and
    # default expressions from the requirement visible at the call site.
    fn method_arguments(self, invocation: Node, signature: Signature, scope: string, callee: string,
                        receiver: Operand, bindings: map[string, string], distributed: set[int64]) -> Result[list[Operand], CodegenError]:
        let info = self.kinds.get(key(invocation.kind, invocation.token, invocation.value))
        if info is Annotation and info.reference_module in ['@bound-method', '@bound-static']:
            let bound = self.layouts.protocol_layout(self.resolve_kind(info.reference_name))
            if bound is LoweredProtocol:
                let required = bound.source.methods.get(invocation.value)
                if required is ClassMethod:
                    let written = required.signature
                    let arguments = Signature(written.name, written.token, written.parameters, signature.parameter_types,
                                              signature.return_type, [], written.generics)
                    arguments.default_effects := written.default_effects
                    let label = class_symbol(callee, `bound.{bound.name}.{invocation.value}`)
                    return self.call_arguments(invocation, arguments, written.module_name, label, receiver,
                                               bindings=written.class_bindings, distributed=distributed)
        return self.call_arguments(invocation, signature, scope, callee, receiver, bindings=bindings, distributed=distributed)

    fn object_field(self, receiver: Operand, layout: LoweredClass, index: int64) -> StorageSlot:
        if self.layouts.has_multiple_inheritance:
            let field = layout.fields.get(index)
            let entry = self.layouts.field_entries.get(field.node.value, -1)
            if entry >= 0:
                let address = self.dispatched_field(receiver.value, layout.source.name, entry, index)
                return StorageSlot { kind: field.kind, address: address }
        let address = self.output(`getelementptr inbounds {class_type(layout.source.name)}, ptr {receiver.value}, i32 0, i32 {index + 3}`)
        return StorageSlot { kind: layout.fields.get(index).kind, address: address }

    fn object_member(self, receiver: Operand, member: Node, token: Token, layout: LoweredClass) -> Result[Operand, CodegenError]:
        if member.kind == 'CallExpression':
            let info = self.kinds.get(key(member.kind, member.token, member.value))
            if info is Annotation and info.reference_module == '@callable-field':
                let index = layout.field_index(member.value)
                if index < 0:
                    return Err(unsupported(member))
                let start = self.managed_slots.len()
                let held = self.hold_argument(receiver)
                let slot = self.object_field(held, layout, index)
                let result = try self.call_value(member, slot, slot.kind)
                self.release_temporaries(start)
                return Ok(result)
            let invocation = info is Annotation and info.reference_module == '@method-fallback' ? collection_get_fallback(member) : member
            let method = layout.method(invocation.value)
            if method is not ClassMethod:
                return Err(unsupported(member))
            let start = self.managed_slots.len()
            let held = self.hold_argument(receiver)
            let owner = layout.methods.get(invocation.value)
            if owner is not ClassLayout:
                return Err(unsupported(member))
            let signature = method.signature
            let callee_name = class_symbol(owner.name, `method.{invocation.value}`)
            let bindings = signature.class_bindings
            let target = ''
            if signature.generics.names.len() != 0:
                let specialization = try self.method_request(owner, method, invocation)
                signature := specialization.signature
                callee_name := specialization.label
                bindings := specialization.bindings
                target := self.method_dispatch_label(layout.source.name, signature, specialization.arguments, from_super=false)
            let instance = junction_kind(held.kind) ? held : Operand { ...held, kind: owner.name }
            let result_kind = self.node_kind(member)
            let distributed: set[int64] = junction_kind(result_kind) ? self.junction_parameters(invocation, signature) : {}
            let values = try self.method_arguments(invocation, signature, owner.module_name, callee_name, instance,
                                                   bindings, distributed)
            if distributed.len() != 0 or junction_kind(held.kind):
                if (user_effects(signature) or signature.asynchronous or
                    layout.source.precondition_owners.get(invocation.value) is not None):
                    return Err(unsupported(member))
                return self.distribute_method(member, result_kind, signature, held, values, distributed, start, target)
            if target == '':
                target := (user_effects(signature) ? self.method_dispatch_label(layout.source.name, signature, [], from_super=false) :
                           self.object_dispatch(held.value, layout.method_slot(invocation.value), invocation.value))
            if layout.source.precondition_owners.get(invocation.value) is not None:
                self.mark_contract_call(member)
            target := self.persistent_dispatch(layout, member, held.value, target)
            return self.invoke_method(target, signature, values, start, member, held.value)
        let index = layout.field_index(member.value)
        if member.kind != 'ClassMemberAccess' or index < 0:
            return Err(unsupported(member))
        let slot = self.object_field(receiver, layout, index)
        let value = self.load_slot(slot, slot.kind)
        let field = receiver.owned ? Operand { ...value, value: self.retain(value), owned: self.needs_storage(value.kind) } : value
        self.release(receiver)
        return member.children.len() == 0 ? Ok(field) : self.member_access(field, member.children.get(0), token)

    fn object_invoke(self, callee: string, kind: string, values: list[Operand], receiver: string = '',
                     effectful: bool = false) -> Operand:
        let arguments: list[string] = []
        if receiver != '':
            arguments.append(`ptr {receiver}`)
        if effectful:
            arguments.append(`ptr {self.effect_handlers}`)
            arguments.append(`ptr {self.effect_signal}`)
        for value in values:
            arguments.append(`{self.layouts.payload_type(value.kind)} {value.value}`)
        let call = `call {self.layouts.llvm_type(kind)} {callee}({', '.join(arguments)})`
        if kind == 'none':
            self.lines.append(`    {call}`)
            return Operand { kind: kind, value: '' }
        return Operand { kind: kind, value: self.output(call), owned: self.needs_storage(kind) }

    fn invoke_method(self, callee: string, signature: Signature, values: list[Operand], start: int64, node: Node,
                     receiver: string = '', result_kind: string = '', field_effects: bool = false) -> Result[Operand, CodegenError]:
        let effectful = field_effects or user_effects(signature)
        if effectful and self.effect_signal == 'null':
            return Err(unsupported(node))
        let kind = result_kind == '' ? signature.return_type : result_kind
        let result = self.object_invoke(callee, kind, values, receiver, effectful)
        self.release_temporaries(start)
        if effectful:
            try self.check_effect_abort()
        return Ok(result)

    fn object_call(self, node: Node, annotation: Annotation) -> Result[Operand, CodegenError]:
        let creating = annotation.reference_module == '@new'
        let kind = self.resolve_kind(creating and annotation.variant == '' ? annotation.inferred : annotation.variant)
        if creating:
            loop junction_kind(kind):
                let members = junction_parts(kind)
                if members.len() == 0:
                    kind := annotation.reference_name
                    break
                kind := members.get(0)
        if annotation.reference_module == '@bound-static':
            let selector = node.children.get(0)
            let reference = self.kinds.get(key(selector.kind, selector.token, selector.value))
            let reader = self.json_reader_name(kind)
            if reference is Annotation:
                let requirement = reference.reference_name
                if requirement == FROM_JSON and reader != '':
                    return self.lower_builtin_json_reader(selector, kind, reader)
                if (selector.value in ['parse', 'default', 'lowest', 'highest'] and
                    self.unit.analysis.records.has_primitive_static(kind)):
                    return self.primitive_static_value(node, kind, self.node_kind(node))
                if selector.value == 'default' and (kind in ['none', 'complex'] or option_part(kind) != '' or
                        refinement_storage(kind) != kind or
                        tuple_parts(kind).len() != 0 or array_parts(kind).len() != 0 or self.layouts.record_layout(kind) is LoweredRecord or
                        self.layouts.reference_family(kind) in ['list', 'set', 'map']):
                    return self.default_operand(kind, selector)
                if requirement == CORE_PARSABLE:
                    let refined = self.unit.analysis.records.refinements.get(kind)
                    let parse = refined is RefinementLayout ? refined.parsing : None
                    if parse is Signature:
                        let start = self.managed_slots.len()
                        let callee = symbol(parse.module_name, parse.name)
                        let values = try self.call_arguments(selector, parse, parse.module_name, callee)
                        let result = self.object_invoke(callee, parse.return_type, values)
                        self.release_temporaries(start)
                        return Ok(result)
            let template = self.layouts.record_layout(kind)
            if template is LoweredRecord:
                return self.lower_record_static(node, template)
        let layout = self.layouts.object_layout(kind == '' ? annotation.reference_name : kind)
        if layout is not LoweredClass:
            return Err(unsupported(node))
        let invocation = node.kind == 'ReceiverMember' ? node.children.get(1) : node
        loop invocation.kind == 'ClassMemberAccess' and invocation.children.len() > 0:
            invocation := invocation.children.get(0)
        if invocation.kind not in ['CallExpression', 'IndexedCall']:
            return Err(unsupported(node))
        if annotation.reference_module == '@priority-queue':
            invocation := priority_queue_ranked(invocation)
        let info = self.kinds.get(key(invocation.kind, invocation.token, invocation.value))
        let owner = layout
        if not creating and info is Annotation and info.reference_module == '@method':
            let projected = self.layouts.object_layout(layout.projections.get(info.reference_name, layout.source.name))
            if projected is not LoweredClass:
                return Err(unsupported(node))
            owner := projected
        else if annotation.reference_module == '@bound-static':
            for class_kind in layout.source.order:
                let candidate = self.layouts.object_layout(class_kind)
                if candidate is LoweredClass and candidate.source.methods.get(invocation.value) is ClassMethod:
                    owner := candidate
                    break
        let method = owner.source.methods.get(creating ? 'new' : invocation.value)
        let callee = class_symbol(owner.source.name, creating ? 'factory' : `method.{invocation.value}`)
        if method is not ClassMethod:
            let effectful = self.effectful_fields(layout)
            if not creating or effectful and self.effect_signal == 'null':
                return Err(unsupported(node))
            # An implicit constructor has no parameters, but its empty
            # tuple spreads must still run before any field initializer.
            let base = self.managed_slots.len()
            let supplied = try self.builtin_operands(invocation)
            if supplied.len() != 0:
                return Err(unsupported(invocation))
            self.release_temporaries(base)
            let created = self.object_invoke(callee, layout.source.name, [], effectful=effectful)
            if effectful:
                try self.check_effect_abort()
            return Ok(created)
        if not method.available or not creating and not method.is_static:
            return Err(unsupported(invocation))
        let start = self.managed_slots.len()
        let signature = method.signature
        let bindings = signature.class_bindings
        if not creating and signature.generics.names.len() != 0:
            let specialization = try self.method_request(owner.source, method, invocation)
            self.layouts.register_specialization(specialization)
            signature := specialization.signature
            bindings := specialization.bindings
            callee := specialization.label
        let returned = self.node_kind(node)
        let distributed: set[int64] = junction_kind(returned) ? self.junction_parameters(invocation, signature) : {}
        let values = try self.method_arguments(invocation, signature, owner.source.module_name, callee,
                                               Operand { kind: '', value: '' }, bindings, distributed)
        if distributed.len() != 0:
            if user_effects(signature) or signature.asynchronous or self.has_precondition(signature):
                return Err(unsupported(invocation))
            if creating:
                let constructor = Signature(signature.name, signature.token, signature.parameters, signature.parameter_types,
                                            layout.source.name, signature.body, signature.generics)
                signature := constructor
            let output = try self.distribute_direct(invocation, returned, signature, callee, values, distributed)
            self.release_temporaries(start)
            return Ok(output)
        if self.has_precondition(signature):
            self.mark_contract_call(creating ? node : invocation)
        return self.invoke_method(callee, signature, values, start, node, result_kind=creating ? layout.source.name : '',
                                  field_effects=creating and self.effectful_fields(layout))

    fn assign_object_field(self, node: Node) -> Result[Operand, CodegenError]:
        let target = node.children.get(0)
        if target.kind not in ['ClassMemberAccess', 'ReceiverMember']:
            return Err(unsupported(node))
        let receiver_expression = target.kind == 'ReceiverMember'
        let binding = self.receiver_slot(target)
        let receiver = Operand { kind: '', value: '' }
        let member = target.children.get(receiver_expression ? 1 : 0)
        let info = self.kinds.get(key(target.kind, target.token, target.value))
        if receiver_expression:
            receiver := try self.expression(target.children.get(0))
        else if info is Annotation and (info.reference_module == '@static-target' or info.variant == '@module-target'):
            let storage = self.referenced_global(target)
            let selector = self.static_selector(target)
            if storage is not StorageSlot or selector is not Node:
                return Err(unsupported(target))
            receiver := self.load_slot(storage, storage.kind)
            member := selector
        else if binding is StorageSlot:
            let narrowed = info is Annotation and info.reference_module == '@field-target' and info.variant != '' ? self.resolve_kind(info.variant) : binding.kind
            receiver := self.load_slot(binding, narrowed)
        else:
            return Err(unsupported(node))
        if info is Annotation and info.reference_module == '@junction-write':
            return self.assign_junction_field(node, member, receiver, self.resolve_kind(info.inferred))
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let field = Node(member.kind, member.value, member.token, [])
            receiver := try self.member_access(receiver, field, member.token)
            if junction_kind(receiver.kind):
                let projection = self.kinds.get(key('ProjectedJunction', member.token, member.value))
                if projection is Annotation and projection.reference_module == '@junction-write':
                    return self.assign_junction_field(node, member.children.get(0), receiver, self.resolve_kind(projection.inferred))
            member := member.children.get(0)
        let protocol_layout = self.layouts.protocol_layout(receiver.kind)
        if protocol_layout is LoweredProtocol:
            return self.assign_protocol_field(receiver, protocol_layout, member, node)
        let layout = self.layouts.object_layout(receiver.kind)
        if layout is not LoweredClass or member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            return Err(unsupported(target))
        let index = layout.field_index(member.value)
        if index < 0:
            return Err(unsupported(target))
        let start = self.managed_slots.len()
        let held = Operand { kind: receiver.kind, value: self.retain(receiver), owned: true }
        self.hold_temporary(held)
        let slot = self.object_field(held, layout, index)
        self.check_object_writable(held, node.token)
        if node.token.kind in ['++', '--'] and junction_kind(slot.kind):
            let previous = try self.update_slot(node, slot)
            self.release_temporaries(start)
            return Ok(previous)
        let before = node.token.kind in ['=', ':='] ? '' : self.load_slot(slot, slot.kind).value
        let value = try self.replacement_value(node, slot, before)
        self.store_object_field(slot, value)
        # Expressions returning the new value must hold it across release of the receiver.
        let result = (node.token.kind in ['++', '--'] ? Operand { kind: slot.kind, value: before } :
            Operand { kind: slot.kind, value: self.retain(Operand { ...value, owned: false }), owned: self.needs_storage(slot.kind) })
        self.release_temporaries(start)
        return Ok(result)

    fn check_object_writable(self, holder: Operand, token: Token, adapter: bool = false) -> None:
        let count = self.output(`load i64, ptr {holder.value}`)
        let frozen = self.output(`icmp slt i64 {count}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {frozen}, label %frozen{label}, label %writable{label}`)
        self.lines.append(`frozen{label}:`)
        self.release_function_values()
        # An adapter is not a user source location.
        let place = adapter ? 0 : (token.line << 32) | token.column
        let filename = adapter ? 'null' : `@{self.source_label}`
        self.lines.append(`    call void @sigil_class_refuse_frozen(ptr {filename}, i64 {place})`)
        self.lines.append('    unreachable')
        self.lines.append(`writable{label}:`)

    fn store_object_field(self, slot: StorageSlot, operand: Operand) -> None:
        # A None expression can be a void call. Store its unit payload only
        # after evaluating that expression and checking the receiver.
        let value = slot.kind == 'none' ? '0' : self.retain(operand)
        if self.needs_storage(slot.kind):
            self.release_slot(slot)
        self.lines.append(`    store {self.layouts.payload_type(slot.kind)} {value}, ptr {slot.address}`)

    fn lower_method(self, layout: LoweredClass, method: ClassMethod,
                    specialization: Option[FunctionSpecialization] = None) -> Result[list[string], CodegenError]:
        if method.derived != '' or not method.available:
            return self.lower_derived_method(layout, method)
        let signature = specialization is FunctionSpecialization ? specialization.signature : method.signature
        self.substitutions := specialization is FunctionSpecialization ? specialization.bindings : layout.bindings
        let name = specialization is FunctionSpecialization ? specialization.label : class_symbol(layout.source.name, `method.{signature.name}`)
        let receiver = method.is_static ? '' : layout.source.name
        if signature.asynchronous:
            self.specialized_label := name
            return self.lower_async(signature, false, [], receiver=receiver)
        if signature.generator_element != '':
            return self.lower_generator(signature, name, receiver)
        self.constructing := signature.name == 'new'
        if self.constructing and layout.named_dispatch:
            self.constructor_chain := ConstructorChain(layout.source.order)
        self.returns := self.constructing ? 'none' : signature.return_type
        let parameters: list[string] = []
        if self.constructing:
            # The factory's owned slot carries an explicit reassignment of self back to its caller.
            parameters.append('ptr %self.slot')
            self.values.set('self', StorageSlot { kind: layout.source.name, address: '%self.slot' })
        else if not method.is_static:
            parameters.append('ptr %self')
            self.bind('self', Operand { kind: layout.source.name, value: '%self' })
        if user_effects(signature):
            self.effect_handlers := '%handlers'
            self.effect_signal := '%signal'
            self.effect_returns := true
            parameters.append('ptr %handlers')
            parameters.append('ptr %signal')
        let declared_parameters = self.bind_parameters(signature)
        for parameter in declared_parameters:
            parameters.append(parameter)
        if not self.constructing:
            if not method.is_static:
                self.prepare_inherited_postconditions(layout, signature)
            self.prepare_postconditions(signature, instance=not method.is_static)
        let statements = signature.body
        let first: int64 = 0
        if self.constructing and self.has_precondition(signature):
            self.contract_caller := self.take_contract_caller()
            loop first < statements.len() and statements.get(first).kind == 'ContractClause':
                try self.precondition(statements.get(first))
                first += 1
        else if method.is_static and self.has_precondition(signature):
            self.contract_caller := self.take_contract_caller()
        else if not self.constructing and not method.is_static:
            let required = layout.source.precondition_owners.get(signature.name)
            if required is string:
                # The pure checker takes only the receiver and source
                # arguments. Effect handlers belong to the method ABI.
                let checked = ['ptr %self', ...declared_parameters]
                try self.run_virtual_preconditions(layout, signature, checked, required, specialization)
                loop first < statements.len() and statements.get(first).kind == 'ContractClause':
                    first += 1
        if self.constructing and layout.parent_constructor != '':
            let head = first == statements.len() ? None : statements.get(first)
            if head is not Node or head.kind != 'CallExpression' or head.value != 'super':
                let invocation = Node('CallExpression', 'super', signature.token, [])
                try self.super_constructor_call(invocation, implicit=true, forward_parameters=method.synthetic)
        let body = statements
        if first > 0:
            body := []
            for index in first..statements.len():
                body.append(statements.get(index))
        let returned = try self.block(body, scoped=false)
        if not returned:
            if self.returns == 'none':
                try self.emit_return_value(Operand { kind: 'none', value: '0' })
            else:
                return Err(unsupported(method.node))
        return Ok(self.defined_function(`{self.layouts.llvm_type(self.returns)} {name}({', '.join(parameters)})`, self.lines))

    fn allocate_instance(self, layout: LoweredClass, copied_identity: string = '', freeze: string = 'true') -> Operand:
        let name = layout.source.name
        let ty = class_type(name)
        let table = class_symbol(name, 'vtable')
        let instance = self.heap_storage(ty)
        let header = (copied_identity == '' ? '1' :
                      self.output(`select i1 {freeze}, i64 -9223372036854775807, i64 1`))
        self.lines.append(`    store i64 {header}, ptr {instance}`)
        let location = self.output(`getelementptr inbounds {ty}, ptr {instance}, i32 0, i32 1`)
        self.lines.append(`    store ptr {table}, ptr {location}`)
        let identity = copied_identity == '' ? self.output('call i64 @sigil_class_new_id()') : copied_identity
        let id_slot = self.output(`getelementptr inbounds {ty}, ptr {instance}, i32 0, i32 2`)
        self.lines.append(`    store i64 {identity}, ptr {id_slot}`)
        if self.layouts.testing and layout.source.node.value != 'Weak':
            let label = `.class.name.{encoding.hex(encoding.utf8(name))}`
            self.lines.append(`    call void @sigil_test_object_begins(ptr {instance}, ptr @{label})`)
        return Operand { kind: name, value: instance, owned: true }

    fn effectful_fields(self, layout: LoweredClass) -> bool:
        for field in layout.fields:
            if suspending_default(field.initializer_effects):
                return true
        return false

    fn initialize_fields(self, holder: Operand, layout: LoweredClass, pause_at_request: bool = false) -> Result[None, CodegenError]:
        let instance = holder.value
        for index in 0..layout.fields.len():
            let field = layout.fields.get(index)
            if field.initialized:
                let callee = class_symbol(layout.field_owners.get(index), `default.{field.node.value}`)
                let suspends = suspending_default(field.initializer_effects)
                if pause_at_request and suspends:
                    return Ok(None)
                let value = self.object_invoke(callee, field.kind, [], instance, suspends)
                if suspends:
                    try self.check_effect_abort()
                self.store_object_field(self.object_field(holder, layout, index), value)
        return Ok(None)

    fn lower_factory(self, layout: LoweredClass) -> Result[list[string], CodegenError]:
        let name = layout.source.name
        let constructor = layout.source.methods.get('new')
        let parameters: list[string] = []
        let effectful = constructor is ClassMethod and user_effects(constructor.signature)
        if effectful or self.effectful_fields(layout):
            self.returns := name
            self.effect_handlers := '%handlers'
            self.effect_signal := '%signal'
            self.effect_returns := true
            parameters.append('ptr %handlers')
            parameters.append('ptr %signal')
        # Field initializers can call other functions with contracts during allocation.
        let caller = constructor is ClassMethod and self.has_precondition(constructor.signature) ? self.take_contract_caller() : ''
        let holder = self.allocate_instance(layout)
        let instance = holder.value
        let owned = self.hold_temporary(holder)
        try self.initialize_fields(holder, layout)
        let result = instance
        if constructor is ClassMethod:
            let arguments: list[Operand] = []
            let signature = constructor.signature
            for index in 0..signature.parameter_types.len():
                let kind = signature.parameter_types.get(index)
                parameters.append(`{self.layouts.payload_type(kind)} %p{index}`)
                arguments.append(Operand { kind: kind, value: `%p{index}` })
            if caller != '':
                self.pass_contract_caller(caller)
            self.object_invoke(class_symbol(name, 'method.new'), 'none', arguments, owned, effectful)
            if effectful:
                # The owned slot can hold a replacement written by the constructor.
                try self.check_effect_abort()
            result := self.output(`load ptr, ptr {owned}`)
        let _ = self.managed_slots.pop()
        self.lines.append(`    ret ptr {result}`)
        return Ok(self.defined_function(`ptr {class_symbol(name, 'factory')}({', '.join(parameters)})`, self.lines))

    fn lower_class_copy(self, layout: LoweredClass) -> list[string]:
        let name = layout.source.name
        # Consult the concrete vtable's copy function, since a mutable
        # subclass may be held through an immutable persistent base type.
        if name.starts_with(`{WEAK_TYPE}[`) or self.unit.analysis.records.immutable_collection_contents(name):
            self.lines.append('    call void @sigil_class_retain(ptr %source)')
            self.lines.append('    ret ptr %source')
            return self.defined_function(`ptr {class_symbol(name, 'copy')}(ptr %source, i1 %freeze)`, self.lines)
        let missing = self.output('icmp eq ptr %source, null')
        self.lines.append(`    br i1 {missing}, label %absent, label %present`)
        self.lines.append('absent:')
        self.lines.append('    ret ptr null')
        self.lines.append('present:')
        let count = self.output('load i64, ptr %source')
        let already_frozen = self.output(`icmp slt i64 {count}, 0`)
        self.lines.append(`    br i1 {already_frozen}, label %share, label %copy`)
        self.lines.append('share:')
        self.lines.append('    call void @sigil_class_retain(ptr %source)')
        self.lines.append('    ret ptr %source')
        self.lines.append('copy:')
        let visit = self.output('call ptr @sigil_snapshot_enter(ptr %source)')
        let before = Operand { kind: name, value: '%source' }
        let id_slot = self.output(`getelementptr inbounds {class_type(name)}, ptr %source, i32 0, i32 2`)
        let identity = self.output(`load i64, ptr {id_slot}`)
        let instance = self.allocate_instance(layout, identity, '%freeze')
        for index in 0..layout.fields.len():
            let old_slot = self.object_field(before, layout, index)
            let copied = self.snapshot(self.load_slot(old_slot, old_slot.kind), '%freeze')
            let new_slot = self.object_field(instance, layout, index)
            self.lines.append(`    store {self.layouts.payload_type(new_slot.kind)} {copied}, ptr {new_slot.address}`)
        self.lines.append(`    call void @sigil_snapshot_leave(ptr {visit})`)
        self.lines.append(`    ret ptr {instance.value}`)
        return self.defined_function(`ptr {class_symbol(name, 'copy')}(ptr %source, i1 %freeze)`, self.lines)

    fn lower_destroy(self, layout: LoweredClass) -> list[string]:
        let name = layout.source.name
        if self.layouts.testing and layout.source.node.value != 'Weak':
            self.lines.append('    call void @sigil_test_object_ends(ptr %self)')
        let instance = Operand { kind: name, value: '%self' }
        for index in 0..layout.fields.len():
            let field = layout.fields.get(index)
            if self.needs_storage(field.kind):
                self.release_slot(self.object_field(instance, layout, index))
        self.lines.append('    ret void')
        return self.defined_function(`void {class_symbol(name, 'destroy')}(ptr %self)`, self.lines)

    fn lower_vtable(self, layout: LoweredClass) -> list[string]:
        let name = layout.source.name
        let text = layout.text_method()
        let writer = text is ClassLayout ? class_symbol(text.name, 'method.to_string') : 'null'
        let label = `.class.name.{encoding.hex(encoding.utf8(name))}`
        self.constants.set(label, layout.source.node.value)
        let table = [`ptr {class_symbol(name, 'destroy')}`, `ptr {class_symbol(name, 'copy')}`, `ptr @{label}`, `ptr {writer}`]
        let root = layout.equality_root == '' ? 'null' : class_symbol(layout.equality_root, 'equality_root')
        let equal_owner = layout.methods.get('equals')
        let equality = root != 'null' and equal_owner is ClassLayout ? class_symbol(equal_owner.name, 'method.equals') : 'null'
        let hash_owner = layout.methods.get('hash')
        let hasher = layout.has_core_hash and hash_owner is ClassLayout ? class_symbol(hash_owner.name, 'method.hash') : 'null'
        table.append(`ptr {root}`)
        table.append(`ptr {equality}`)
        table.append(`ptr {hasher}`)
        if layout.named_dispatch:
            return self.lower_named_vtable(layout, table)
        for method in layout.method_order:
            let owner = layout.methods.get(method)
            if owner is ClassLayout:
                let method_entry = `method.{method}`
                table.append(`ptr {class_symbol(owner.name, method_entry)}`)
        if self.layouts.has_multiple_inheritance:
            loop table.len() <= CLASS_HASH_SLOT + 2:
                table.append('ptr null')
        let ty = `[{table.len()} x ptr]`
        return [`{class_symbol(name, 'vtable')} = private constant {ty} [{', '.join(table)}]`]

    fn equal_enums(self, left: string, right: string) -> string:
        return self.output(`call i1 @.sigil.enum.equals(ptr {left}, ptr {right})`)
