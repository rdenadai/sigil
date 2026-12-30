    fn arguments(self, frame: Frame, node: Node, module_name: string) -> list[int64]:
        let values: list[int64] = []
        for index in 0..self.argument_count(node):
            let argument = node.children.get(index)
            if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
                self.flow_failed := true
            values.append(self.scan_value(frame, argument, module_name))
        return values

    fn scan_call(self, frame: Frame, node: Node, module_name: string, site: Option[Node] = None) -> int64:
        let values = self.arguments(frame, node, module_name)
        let info = self.info(site ?? node, module_name)
        let target = module_name
        let name = node.value
        if info is Annotation and info.reference_module != '' and not info.reference_module.starts_with('@'):
            target := info.reference_module
            name := info.reference_name
        let unit = self.units.get(target)
        if info is Annotation and info.reference_module == '@provided-hash' and values.len() == 1:
            let kind = self.resolved_type(info.reference_name, module_name)
            let _ = self.operate(frame, node, module_name, kind, 'hash', values)
            return -1
        if info is Annotation and info.reference_module in ['@bound-static', '@static-receiver'] and unit is ModuleExports:
            let kind = self.resolved_type(info.variant, module_name)
            let member = self.info(node, module_name)
            if info.reference_module == '@static-receiver' and member is Annotation:
                kind := member.reference_name
            let layout = self.classes.get(unit.layouts.base(kind))
            if layout is ClassLayout:
                for owner_name in layout.order:
                    let owner = self.classes.get(owner_name)
                    if owner is ClassLayout:
                        let method = owner.methods.get(node.value)
                        if method is ClassMethod and method.is_static:
                            return self.core_call(frame, site ?? node, module_name, owner, method, values, receiver_kind=kind)
            self.flow_failed := true
            return -1
        if info is Annotation and info.reference_module == '@new':
            let layout = self.classes.get(info.reference_name)
            if layout is ClassLayout and layout.bases.len() == 0 and layout.generics.names.len() == 0:
                let made = self.flow.arena.make(fresh=self.flow.step)
                for name, field in layout.fields:
                    if field.initialized:
                        let index = field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                        let value = self.scan_value(frame, field.node.children.get(index), layout.module_name)
                        let _ = self.flow.arena.join(self.flow.arena.field(made, name), value)
                let constructor = layout.methods.get('new')
                if constructor is ClassMethod:
                    let _ = self.core_call(frame, node, module_name, layout, constructor, [made, ...values])
                return made
        if info is Annotation and info.reference_module in ['', '@local-function'] and info.binding_index >= 0:
            return self.call_value(frame, node, info, values, module_name)
        if (info is not Annotation or unit is not ModuleExports or info.reference_module.starts_with('@') or
            info.binding_index >= 0 and target == module_name):
            self.flow_failed := true
            return -1
        let signature = unit.proof_functions.get(name)
        if signature is Signature:
            if signature.pure and signature.native_intrinsic != '':
                return self.flow.arena.make(fresh=self.flow.step)
            if signature.pure and signature.generics.names.len() > 0:
                # Concrete instantiations are checked after every body has
                # collected its operations. Structural results need aliases.
                if self.can_change(info.inferred) or signature.parameters.len() != values.len():
                    self.flow_failed := true
                return -1
            if signature.parameters.len() != values.len():
                self.flow_failed := true
                return -1
            let arguments: map[string, int64] = {}
            for index in 0..values.len():
                arguments.set(signature.parameters.get(index).value, values.get(index))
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
            let callee = self.scan_body(signature, target, '', types)
            let cause = self.reason(node, module_name, `calls '{node.value}'`, `{callee.index}`)
            let call = LocalCall(callee.index, arguments, cause)
            call.result := self.flow.arena.make(opaque=true)
            call.recursive := not callee.done
            if call.recursive:
                self.flow_failed := true
            frame.local_calls.append(call)
            return call.result
        if node.value in ['assert_eq', 'assert_ne'] and values.len() >= 2:
            self.compare(frame, node, module_name, self.kind(node.children.get(0), module_name), values.get(0), values.get(1))
        else if node.value == 'hash' and values.len() == 1:
            let kind = self.kind(node.children.get(0), module_name)
            let _ = self.operate(frame, node, module_name, kind, 'hash', values)
        else if node.value == 'print':
            frame.facts.add(Fact { kind: 'Console' }, self.reason(node, module_name, 'prints'))
        else if node.value in ['Ok', 'Err']:
            return values.len() == 1 ? values.get(0) : -1
        else if node.value not in ['len', 'range', 'abs', 'min', 'max']:
            self.flow_failed := true
        return -1

    fn scan_member(self, frame: Frame, node: Node, receiver: int64, module_name: string, site: Node) -> int64:
        let arena = self.flow.arena
        if node.kind in ['Identifier', 'ClassMemberAccess'] and receiver >= 0:
            let value = arena.field(receiver, node.value)
            if node.children.len() == 0:
                return value
            return self.scan_member(frame, node.children.get(0), value, module_name, site)
        if node.kind != 'CallExpression':
            self.flow_failed := true
            return -1
        let arguments = self.arguments(frame, node, module_name)
        let info = self.info(node, module_name)
        if info is Annotation and info.reference_module == '@matrix-member':
            if node.value == 'set':
                self.flow.write(frame, receiver, self.reason(site, module_name, `calls 'set' on it`))
            # sort, transpose and arithmetic all produce new storage.
            return arena.make(fresh=self.flow.step)
        if info is Annotation and info.reference_module in ['@provided-equals', '@provided-hash', '@provided-compare', '@provided-clone']:
            if node.value == 'equals' and arguments.len() == 1:
                self.compare(frame, node, module_name, self.resolved_type(info.reference_name, module_name), receiver, arguments.get(0))
                return -1
            return self.operate(frame, node, module_name, self.resolved_type(info.reference_name, module_name), node.value, [receiver, ...arguments])
        if info is Annotation and info.reference_module == '@text-member':
            return arena.make()
        let unit = self.units.get(module_name)
        if info is Annotation and info.reference_module == '@method' and unit is ModuleExports and receiver >= 0:
            let layout = self.classes.get(info.reference_name)
            if layout is ClassLayout:
                let declared = layout.methods.get(node.value)
                if declared is ClassMethod and declared.signature.pure:
                    if self.can_change(info.inferred):
                        self.flow_failed := true
                    return -1
                let result = arena.make()
                let seen: set[string] = {}
                let base = unit.layouts.base(info.variant)
                if self.classes.get(base) is None:
                    self.flow_failed := true
                    return -1
                for concrete in self.classes.values():
                    if concrete.is_abstract or not concrete.order.contains(base):
                        continue
                    for name in concrete.order:
                        let owner = self.classes.get(name)
                        if owner is not ClassLayout:
                            self.flow_failed := true
                            return -1
                        let method = owner.methods.get(node.value)
                        if method is ClassMethod:
                            if seen.add(name):
                                let held = self.core_call(frame, node, module_name, owner, method, [receiver, ...arguments], overriding=name != layout.name, receiver_kind=self.resolved_type(info.variant, module_name))
                                let _ = arena.join(result, held)
                            break
                if seen.len() > 0:
                    return result
        if info is not Annotation or info.reference_module != '@collection' or receiver < 0 or unit is not ModuleExports:
            self.flow_failed := true
            return -1
        let element = arena.field(receiver, '*')
        let key = self.key_type(info.reference_name, unit)
        let family = unit.layouts.base(info.reference_name)
        let parts = unit.layouts.arguments(info.reference_name)
        if key != '' and node.value in ['add', 'contains', 'get', 'remove', 'set'] and arguments.len() > 0:
            self.look_up(frame, node, module_name, key, element, arguments.get(0))
        else if node.value == 'contains' and family in ['array', 'list'] and arguments.len() > 0:
            self.compare(frame, node, module_name, parts.get(0), element, arguments.get(0))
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
