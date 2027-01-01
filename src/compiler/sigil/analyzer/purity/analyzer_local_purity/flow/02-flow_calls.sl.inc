    fn arguments(self, frame: Frame, node: Node, module_name: string) -> list[int64]:
        let values: list[int64] = []
        for index in 0..self.argument_count(node):
            let argument = node.children.get(index)
            if argument.kind == 'SourceEnd':
                continue
            if argument.kind in ['SpreadExpression', 'TypeArguments']:
                self.flow_failed := true
            values.append(self.scan_value(frame, argument, module_name))
        return values

    # Resolve the supplied arguments before evaluating defaults. A default
    # runs in its declaration module, with only earlier parameters visible.
    fn bind_arguments(self, frame: Frame, node: Node, module_name: string, signature: Signature,
                      values: list[int64], types: map[string, string], around: int64 = -1,
                      supplied: map[string, int64] = {}) -> map[string, int64]:
        let given = supplied.clone()
        for index in 0..values.len():
            let child = node.children.get(index)
            if index >= signature.parameters.len():
                self.flow_failed := true
                return given
            let name = child.kind == 'NamedArgument' ? child.value : signature.parameters.get(index).value
            given.set(name, values.get(index))
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            if given.get(parameter.value) is int64:
                continue
            if parameter.children.len() < 2:
                self.flow_failed := true
                break
            # Local defaults have their own unit named for the parameter.
            let name = around >= 0 ? parameter.value : signature.name
            let display = around >= 0 ? name : `{name}' for the default of '{parameter.value}`
            let key = `{module_name}:{parameter.token.line}:{parameter.token.column}`
            if not self.active_defaults.add(key):
                self.flow_failed := true
                return given
            let callee = self.flow.create(name)
            callee.around := around
            self.names.set(callee.index, name)
            let outer = self.type_arguments
            self.type_arguments := types
            for previous in 0..index:
                let prior = signature.parameters.get(previous)
                let kind = self.resolved_type(signature.parameter_types.get(previous), module_name)
                self.parameter(callee, prior, kind, module_name)
            let last = parameter.children.get(parameter.children.len() - 1)
            let previous_step = self.repeat()
            self.give(callee, self.scan_value(callee, last, module_name))
            self.flow.step := previous_step
            self.type_arguments := outer
            let _ = self.active_defaults.remove(key)
            callee.done := true
            let site = self.reason(node, module_name, `calls '{display}'`, `{callee.index}`)
            let call = LocalCall(callee.index, given.clone(), site)
            call.result := self.flow.arena.make(opaque=true)
            frame.local_calls.append(call)
            given.set(parameter.value, call.result)
        return given

    fn scan_call(self, frame: Frame, node: Node, module_name: string, site: Option[Node] = None) -> int64:
        let values = self.arguments(frame, node, module_name)
        let info = self.info(site ?? node, module_name)
        if info is Annotation and info.reference_module == '@refinement-cast' and values.len() == 1:
            # The `where` clause is proven pure where it is declared, and the cast returns the value that it checks.
            return values.get(0)
        if info is Annotation and info.reference_module == '@task-builtin' and node.value == 'spawn' and values.len() == 1:
            # The task is the same one whose body was scanned as the
            # argument. Its delayed writes still belong to this frame.
            return values.get(0)
        if info is Annotation and info.reference_module == '@new':
            let layout = self.classes.get(info.reference_name)
            if layout is ClassLayout:
                let kind = self.resolved_type(info.variant == '' ? info.inferred : info.variant, module_name)
                return self.construct(frame, node, module_name, layout, kind, values)
            self.flow_failed := true
            return -1
        if node.value == 'super' and self.constructor_owners.contains(frame.index):
            let owner = self.classes.get(self.constructor_owners.get(frame.index, ''))
            if owner is ClassLayout:
                let kind = self.resolved_type(owner.self_kind, module_name)
                self.call_parents(frame, node, module_name, owner, kind, frame.scope.get('self', -1), values, {})
            else:
                self.flow_failed := true
            return -1
        if info is Annotation and info.reference_module == '@local-function':
            return self.call_value(frame, node, info, values, module_name)
        # An unwritten local alias can preserve its declaration's defaults
        # and parameter names. Resolve its call at that declaration.
        let alias = info is Annotation and info.reference_module == '@callable-signature'
        for child in node.children:
            if child.kind == 'NamedArgument' and not alias and (info is not Annotation or info.reference_module == '' or info.reference_module.starts_with('@')):
                self.flow_failed := true
                return -1
        let target = module_name
        let name = node.value
        if info is Annotation and (alias or info.reference_module != '' and not info.reference_module.starts_with('@')):
            target := alias ? info.variant : info.reference_module
            name := info.reference_name
        let unit = self.units.get(target)
        if info is Annotation and info.reference_module == '@blocking-input':
            frame.facts.add(Fact { kind: 'Blocking' }, self.reason(node, module_name, `calls 'input', which reads the keyboard`))
            return -1
        if info is Annotation and info.reference_module == '@assert-comparison' and values.len() >= 2:
            # A failed comparison formats both operands before printing them.
            for index in 0..2:
                let operand = node.children.get(index)
                let kind = self.kind(operand, module_name)
                let _ = self.operate(frame, operand, module_name, kind, 'to_string', [values.get(index)])
            self.compare(frame, node, module_name, self.kind(node.children.get(0), module_name), values.get(0), values.get(1))
            return -1
        if info is Annotation and info.reference_module == '@provided-clone' and values.len() == 1:
            let kind = self.kind(node.children.get(0), module_name)
            return self.operate(frame, node, module_name, kind, 'clone', values)
        if info is Annotation and info.reference_module == '@provided-hash' and values.len() == 1:
            let kind = self.resolved_type(info.reference_name, module_name)
            let _ = self.operate(frame, node, module_name, kind, 'hash', values)
            return -1
        if info is Annotation and info.reference_module in ['@bound-static', '@static-receiver'] and unit is ModuleExports:
            let kind = self.resolved_type(info.variant, module_name)
            let member = self.info(node, module_name)
            if info.reference_module == '@static-receiver' and member is Annotation:
                kind := member.reference_name
            if node.value == 'default' and values.len() == 0:
                let location = self.classes.get(unit.layouts.base(kind)) is ClassLayout ? node : (site ?? node)
                let description = ''
                if info.variant.starts_with('$') and not kind.starts_with('$'):
                    let parameter = info.variant.slice(1, info.variant.len())
                    let actual = unit.layouts.shown(kind, source_types=true)
                    description := `calls '{parameter}.default' with {actual}`
                return self.scan_default(frame, location, module_name, kind, description)
            if info.reference_module == '@bound-static' and kind.starts_with('$') and frame.declared_pure:
                # Omitted parameters evaluate protocol defaults at the
                # call site. Let protocol_defaults prove those expressions.
                if member is not Annotation:
                    self.flow_failed := true
                    return -1
                let bound = unit.layouts.protocol_layout(member.reference_name)
                if bound is not RecordLayout:
                    self.flow_failed := true
                    return -1
                let requirement = bound.methods.get(node.value)
                if requirement is not ClassMethod or values.len() != requirement.signature.parameters.len():
                    self.flow_failed := true
                    return -1
                # The open static method has a PureMethodUse at the caller.
                # Its specialization checks effects, while its result can
                # still alias any argument passed to it.
                if not self.mutable_part(info.inferred, unit, {}):
                    return -1
                return self.requirement_result(frame, node, module_name, values, is_static=true)
            let layout = self.classes.get(unit.layouts.base(kind))
            if layout is ClassLayout:
                for owner_name in layout.order:
                    let owner = self.classes.get(owner_name)
                    if owner is ClassLayout:
                        let method = owner.methods.get(node.value)
                        if method is ClassMethod and method.is_static:
                            let bound = info.reference_module == '@bound-static' ? kind : ''
                            return self.core_call(frame, node, module_name, owner, method, values, receiver_kind=kind, bound_type=bound)
            self.flow_failed := true
            return -1
        if info is Annotation and info.reference_module == '' and info.binding_index >= 0:
            return self.call_value(frame, node, info, values, module_name)
        if (info is not Annotation or unit is not ModuleExports or
            not alias and (info.reference_module.starts_with('@') or info.binding_index >= 0 and target == module_name)):
            self.flow_failed := true
            return -1
        let signature = unit.proof_functions.get(name)
        if signature is Signature:
            if (signature.c_import_name != '' or signature.native_intrinsic != '' and signature.native_intrinsic not in
                ['sigil_value_hash', 'sigil_value_secret_hash', 'sigil_values_equal', 'sigil_value_clone']):
                return self.scan_native(frame, node, module_name, target, signature, values)
            if signature.pure and signature.generics.names.len() > 0 and not self.can_change(info.inferred):
                # Concrete instantiations are checked after every body has
                # collected its operations. Structural results need aliases.
                if signature.parameters.len() != values.len():
                    self.flow_failed := true
                return -1
            let types: map[string, string] = {}
            let source = self.units.get(module_name)
            if signature.generics.names.len() > 0 and source is ModuleExports:
                let anchor = site ?? node
                for specialization in source.proof_specializations:
                    if ((specialization.token == anchor.token and specialization.kind == anchor.kind and
                         specialization.value == anchor.value) or
                        (specialization.token == node.token and specialization.kind == node.kind and specialization.value == node.value)):
                        let bindings = specialization.bindings
                        for index in 0..(bindings.len() // 2):
                            let key = bindings.get(index * 2)
                            let actual = self.resolved_type(bindings.get(index * 2 + 1), module_name)
                            unit.layouts.import_type(actual, source.layouts)
                            types.set(`${key}`, actual)
                        break
            # These generic intrinsics invoke user code just as the equivalent
            # operators do, even within a standard collection method.
            let intrinsic = signature.native_intrinsic
            if intrinsic in ['sigil_value_hash', 'sigil_value_secret_hash', 'sigil_value_clone'] and values.len() == 1:
                let operation = intrinsic == 'sigil_value_clone' ? 'clone' : 'hash'
                return self.operate(frame, node, module_name, types.get('$T', ''), operation, values)
            if intrinsic == 'sigil_values_equal' and values.len() == 2:
                self.compare(frame, node, module_name, types.get('$T', ''), values.get(0), values.get(1))
                return -1
            let arguments = self.bind_arguments(frame, node, target, signature, values, types)
            let callee = self.scan_body(signature, target, '', types)
            # Expansion names and offset tokens are private to the
            # analyzer. A source diagnostic belongs to the literal.
            let expanded = node.value.starts_with('.literal.')
            let origin = expanded ? self.literal_site ?? node : node
            let label = expanded or node.kind == 'IndexedCall' ? signature.name : node.value
            let cause = self.reason(origin, module_name, `calls '{label}'`, `{callee.index}`)
            let call = LocalCall(callee.index, arguments, cause)
            call.result := self.flow.arena.make(opaque=true, fresh=callee.done ? self.flow.step : -1)
            self.link_call(frame, callee, call)
            return call.result
        if node.value in ['transform', 'filter', 'each', 'reduce']:
            return self.scan_stage(frame, node, node, node.children.get(0), module_name, values)
        if node.value in ['iter', 'reversed', 'to_list', 'next', 'take', 'skip'] and values.len() > 0:
            let kind = self.kind(node.children.get(0), module_name)
            let family = unit.layouts.base(kind)
            if family not in ['list', 'array', 'set', 'map', 'range', 'string', 'tuple...', 'Iterator']:
                self.flow_failed := true
                return -1
            let source = values.get(0)
            if family == 'Iterator' and source >= 0 and node.value != 'iter':
                self.consume(frame, node, source, module_name)
            if node.value == 'next':
                return source < 0 ? -1 : self.flow.arena.field(source, '*')
            return self.iterator_cell(source, family == 'map')
        if node.value in ['assert_eq', 'assert_ne'] and values.len() >= 2:
            self.compare(frame, node, module_name, self.kind(node.children.get(0), module_name), values.get(0), values.get(1))
        else if node.value == 'hash' and values.len() == 1:
            let kind = self.kind(node.children.get(0), module_name)
            let _ = self.operate(frame, node, module_name, kind, 'hash', values)
        else if node.value == 'print':
            frame.facts.add(Fact { kind: 'Console' }, self.reason(node, module_name, 'prints'))
            for index in 0..values.len():
                let child = node.children.get(index)
                let _ = self.operate(frame, child, module_name, self.kind(child, module_name), 'to_string', [values.get(index)])
        else if node.value == 'input':
            frame.facts.add(Fact { kind: 'Blocking' }, self.reason(node, module_name, `calls 'input', which reads the keyboard`))
        else if node.value in ['Ok', 'Err', 'abs', 'min', 'max']:
            let same: int64 = -1
            for value in values:
                same := self.flow.arena.join(same, value)
            if node.value in ['min', 'max'] and values.len() > 0:
                let kind = self.kind(node.children.get(0), module_name)
                let _ = self.operate(frame, node, module_name, kind, 'compare', [same, same])
            return same
        else if node.value not in ['len', 'range', 'assert_matches']:
            self.flow_failed := true
        return -1

    fn scan_member(self, frame: Frame, node: Node, receiver: int64, module_name: string, site: Node) -> int64:
        let arena = self.flow.arena
        if node.kind in ['Identifier', 'ClassMemberAccess'] and receiver >= 0:
            let value = arena.field(receiver, node.value)
            if node.children.len() == 0:
                return value
            return self.scan_member(frame, node.children.get(0), value, module_name, site)
        # A field of a value that nothing can change runs no code.
        if node.kind in ['Identifier', 'ClassMemberAccess'] and node.children.len() == 0:
            return -1
        if node.kind != 'CallExpression':
            self.flow_failed := true
            return -1
        let info = self.info(node, module_name)
        # MapPart is a checked selector, never a value expression. Only the
        # needle is evaluated, and a value search omits key hashing.
        if (info is Annotation and info.reference_module == '@collection' and
            info.variant in ['contains-key', 'contains-value'] and receiver >= 0):
            let source = self.units.get(module_name)
            if source is not ModuleExports:
                self.flow_failed := true
                return -1
            let types = source.layouts.arguments(self.resolved_type(info.reference_name, module_name))
            let element = arena.field(receiver, '*')
            let argument = node.children.get(map_needle_index(node.children))
            let needle = self.scan_value(frame, collection_argument(argument), module_name)
            if info.variant == 'contains-value':
                self.compare(frame, node, module_name, types.get(1), element, needle)
            else:
                self.look_up(frame, node, module_name, types.get(0), element, needle)
            return -1
        let arguments = self.arguments(frame, node, module_name)
        if info is Annotation and info.reference_module == '@text-member':
            return arena.make()
        for part in node.children:
            if part.kind == 'NamedArgument' and not (info is Annotation and info.reference_module == '@collection' and info.variant == 'sort'):
                self.flow_failed := true
                return -1
        if info is Annotation and info.reference_module == '@matrix-member':
            if node.value == 'set':
                let at = site.kind == 'SafeMemberExpression' ? node : site
                self.flow.write(frame, receiver, self.reason(at, module_name, `calls 'set' on it`))
            # sort, transpose and arithmetic all produce new storage.
            return arena.make(fresh=self.flow.step)
        if info is Annotation and info.reference_module == '@collection-iterator':
            let binding = self.info(site, module_name)
            let source = binding is Annotation ? self.binding(binding.binding_index, module_name) : None
            let entries = source is Binding and source.type_name.starts_with('map[')
            return self.iterator_cell(receiver, entries)
        if info is Annotation and info.reference_module == '@provided-text':
            let kind = self.resolved_type(info.reference_name, module_name)
            let _ = self.operate(frame, node, module_name, kind, 'to_string', [receiver])
            return -1
        if info is Annotation and info.reference_module == '@provided-arithmetic':
            let kind = self.resolved_type(info.inferred, module_name)
            return self.operate(frame, node, module_name, kind, node.value, [receiver, ...arguments])
        if info is Annotation and info.reference_module in ['@provided-equals', '@provided-hash', '@provided-compare', '@provided-clone']:
            if node.value == 'equals' and arguments.len() == 1:
                self.compare(frame, node, module_name, self.resolved_type(info.reference_name, module_name), receiver, arguments.get(0))
                return -1
            return self.operate(frame, node, module_name, self.resolved_type(info.reference_name, module_name), node.value, [receiver, ...arguments])
        let unit = self.units.get(module_name)
        if info is Annotation and info.reference_module in ['@bound-method', '@protocol-method'] and unit is ModuleExports:
            let protocol_type = unit.layouts.protocol_layout(info.reference_name)
            if protocol_type is RecordLayout:
                let method = protocol_type.methods.get(node.value)
                if self.core_operation(protocol_type.name, node.value) and info.reference_module == '@protocol-method':
                    return self.operate(frame, node, module_name, info.reference_name, node.value, [receiver, ...arguments])
                if (method is ClassMethod and method.signature.finish_parameter == '' and frame.declared_pure and
                    info.reference_module == '@bound-method' and method.signature.effects.len() == 0 and
                    method.signature.parameters.len() == arguments.len() and not self.can_change(info.inferred)):
                    # A generic receiver records the method obligation for
                    # every concrete use, including calls with callbacks.
                    return -1
                if (method is ClassMethod and method.signature.finish_parameter == '' and frame.declared_pure and
                    info.reference_module == '@bound-method' and info.inferred.starts_with('$projection[')):
                    # The method is checked against its concrete implementation
                    # separately. Keep possible result aliases until then.
                    let held = arena.make(opaque=true)
                    let _ = arena.join(held, receiver)
                    for argument in arguments:
                        let _ = arena.join(held, argument)
                    return held
                if (method is ClassMethod and method.signature.pure and method.signature.finish_parameter == '' and
                    method.signature.parameters.len() == arguments.len() and method.signature.effects.len() == 0):
                    if not self.can_change(info.inferred):
                        return -1
                    return self.requirement_result(frame, node, module_name, [receiver, ...arguments])
                if method is ClassMethod and method.signature.finish_parameter == 'self':
                    let label = protocol_type.source_name
                    let target = self.info(site, module_name)
                    if target is Annotation:
                        let binding = self.binding(target.binding_index, module_name)
                        if binding is Binding:
                            label := unit.layouts.shown(binding.type_name, source_types=true)
                    let why = `calls '{label}.{node.value}', which finishes it`
                    self.flow.write(frame, receiver, self.reason(node, module_name, why))
                    return -1
                if self.collecting_writers and method is ClassMethod:
                    # A protocol receiver can give any reachable part to an
                    # implementation that changes it after this call.
                    let held = [receiver, ...arguments]
                    let why = self.reason(node, module_name, `calls '{protocol_type.source_name}.{node.value}'`)
                    self.flow.leak(frame, held, why)
                    return self.can_change(info.inferred) ? self.unfollowed(frame, held, why, false) : -1
            self.flow_failed := true
            return -1
        if info is Annotation and info.reference_module in ['@method', '@method-fallback', '@super'] and receiver >= 0:
            let operation = info.reference_module == '@method-fallback' ? 'get_or' : node.value
            let kind = self.resolved_type(info.variant, module_name)
            return self.virtual_call(frame, node, module_name, kind, operation, [receiver, ...arguments],
                                     declared=info.reference_name, after=info.reference_module == '@super')
        if info is not Annotation or info.reference_module != '@collection' or receiver < 0 or unit is not ModuleExports:
            self.flow_failed := true
            return -1
        let element = arena.field(receiver, '*')
        let key = self.key_type(self.resolved_type(info.reference_name, module_name), unit)
        let family = unit.layouts.base(info.reference_name)
        let parts = unit.layouts.arguments(self.resolved_type(info.reference_name, module_name))
        if key != '' and node.value in ['add', 'contains', 'get', 'remove', 'set'] and arguments.len() > 0:
            self.look_up(frame, node, module_name, key, element, arguments.get(0))
        else if node.value == 'contains' and family in ['array', 'list'] and arguments.len() > 0:
            self.compare(frame, node, module_name, parts.get(0), element, arguments.get(0))
        else if family == 'list' and node.value == 'sort':
            let order = parts.get(0)
            let found = element
            for index in 0..arguments.len():
                let argument = node.children.get(index)
                if argument.kind == 'NamedArgument' ? argument.value == 'by' : index == 0:
                    let kind = self.kind(collection_argument(argument), module_name)
                    let types = unit.layouts.arguments(kind)
                    if types.len() != 2:
                        self.flow_failed := true
                        return -1
                    order := types.get(1)
                    found := self.invoke_callback(frame, node, module_name, kind, arguments.get(index), [element],
                                                  'the callback', order, false)
            let _ = self.operate(frame, node, module_name, order, 'compare', [found, found])
        else if family == 'list' and node.value == 'search' and arguments.len() == 1:
            let _ = self.operate(frame, node, module_name, parts.get(0), 'compare', [element, arguments.get(0)])
        else if not self.collection(node, info.reference_name, module_name):
            self.flow_failed := true
            return -1
        if mutates_collection(node.value):
            self.flow.write(frame, receiver, self.reason(site, module_name, `calls '{node.value}' on it`))
            if node.value != 'sort':
                for value in arguments:
                    let _ = arena.join(element, value)
        else if node.value in ['keys', 'values']:
            let result = arena.make()
            let _ = arena.join(arena.field(result, '*'), element)
            return result
        else if node.value == 'get' and arguments.len() > 1:
            let _ = arena.join(element, arguments.get(1))
        return element
