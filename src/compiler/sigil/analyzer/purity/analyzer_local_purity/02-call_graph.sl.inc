    fn routine(self, signature: Signature, module_name: string, owner: string,
               types: map[string, string] = {}, owned: list[int64] = [], supplied: int64 = 0,
               owned_self: bool = false, pulled: bool = false) -> Option[PurityFailure]:
        let previous = self.type_arguments
        let caller_storage = self.owned_parameters
        self.type_arguments := types
        self.owned_parameters := {}
        for index in owned:
            let parameter = self.info(signature.parameters.get(index), module_name)
            if parameter is Annotation and parameter.binding_index >= 0:
                self.owned_parameters.add(`{module_name}:{parameter.binding_index}`)
        let previous_pure = self.checking_pure_body
        self.checking_pure_body := signature.pure
        let previous_receiver = self.owns_receiver
        self.owns_receiver := owned_self
        let result = self.check_routine(signature, module_name, owner, owned, supplied, pulled)
        self.owns_receiver := previous_receiver
        self.checking_pure_body := previous_pure
        self.owned_parameters := caller_storage
        self.type_arguments := previous
        return result

    fn check_routine(self, signature: Signature, module_name: string, owner: string, owned: list[int64], supplied: int64, pulled: bool) -> Option[PurityFailure]:
        if signature.native_intrinsic != '':
            let unit = self.units.get(module_name)
            if signature.pure and unit is ModuleExports and (signature.native_intrinsic == 'sigil_file_memory' or
                                                            self.structural(signature.return_type, unit, {})):
                return None
            return PurityFailure { token: signature.token }
        # A pure declaration still has to prove the body of the task or
        # generator. Calls to deferred work keep the stricter nested rule.
        let deferred = signature.asynchronous or not pulled and signature.generator_element != ''
        if (deferred and (self.active.len() > 0 or not signature.pure) or signature.blocking or
            signature.c_import_name != '' and (not signature.pure or signature.finish_parameter != '')):
            return PurityFailure { token: signature.token }
        for requested in signature.effects:
            if requested != self.allowed_effect:
                if self.allowed_effect == '':
                    return PurityFailure { token: signature.token }
                return impurity_at(Node('FunctionDeclaration', signature.name, signature.token, []), 'can perform another effect')
        let key = `{module_name}:{owner}:{signature.name}:{supplied}:{self.owns_receiver}`
        for index in owned:
            key := `{key}:owned={index}`
        if self.type_arguments.len() != 0:
            let names = self.type_arguments.keys()
            names.sort()
            for name in names:
                let resolved = self.type_arguments.get(name, '')
                key := `{key}:{name}={resolved}`
        if self.checked.contains(key) or not self.active.add(key):
            return None
        for index in 0..signature.body.len():
            let statement = signature.body.get(index)
            # An unconditional empty-list rebind before any alias can
            # escape owns its new storage. Later writes cancel that proof.
            if (index == 0 and statement.kind == 'AssignmentExpression' and statement.token.kind == ':=' and
                statement.children.get(0).kind == 'Identifier' and statement.children.get(1).kind == 'ListLiteral' and
                statement.children.get(1).children.len() == 0):
                let target = self.info(statement.children.get(0), module_name)
                if target is Annotation and target.binding_index >= 0:
                    self.fresh_literals.add(`{module_name}:{target.binding_index}`)
                    continue
            self.collect_local_storage(statement, module_name)
        let previous_constructor = self.constructor_owner
        self.constructor_owner := signature.name == 'new' ? owner : ''
        # Check defaults in the callee's scope too, including calls that omit an argument.
        for index in supplied..signature.parameters.len():
            let param = signature.parameters.get(index)
            if param.children.len() > 1:
                let failure = self.node(param.children.get(1), module_name, owner)
                if failure is PurityFailure:
                    let _ = self.active.remove(key)
                    self.constructor_owner := previous_constructor
                    return failure
        let failure = self.sequence(signature.body, module_name, owner)
        self.constructor_owner := previous_constructor
        let _ = self.active.remove(key)
        if failure is None:
            self.checked.add(key)
        return failure

    fn sequence(self, nodes: list[Node], module_name: string, owner: string) -> Option[PurityFailure]:
        for node in nodes:
            let failure = self.node(node, module_name, owner)
            if failure is PurityFailure:
                return failure
        return None

    fn through_call(self, signature: Signature, module_name: string, owner: string, site: Node,
                    types: map[string, string] = {}, owned: list[int64] = [], display: string = '',
                    overriding: bool = false, supplied: int64 = 0, owned_self: bool = false, pulled: bool = false,
                    through_self: bool = false) -> Option[PurityFailure]:
        let failure = self.routine(signature, module_name, owner, types, owned, supplied, owned_self, pulled)
        if failure is not PurityFailure:
            return None
        if failure.description == '':
            return failure
        let target = display == '' ? signature.name : display
        let action = overriding ? `can call the override '{target}'` : `calls '{target}'`
        let note = `'{target}' {failure.action} at line {failure.token.line}`
        let steps = failure.note == '' ? note : ''.join([note, '; ', failure.note])
        if through_self and failure.code == 'E0391' and failure.description == 'changes `self`':
            return PurityFailure { ...failure, token: site.token, action: action, note: steps }
        return PurityFailure { token: site.token, code: self.active_defaults.len() != 0 ? failure.code : '',
                               description: `{action}, which {failure.reason}`,
                               action: action, reason: failure.reason, note: steps }

    fn constructor(self, layout: ClassLayout, site: Node, module_name: string, kind: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: site.token }
        let previous = self.type_arguments
        self.allocated.add(layout.name)
        let invocation: Option[Node] = site
        for ancestor in layout.order:
            let part = self.classes.get(ancestor)
            if part is not ClassLayout:
                self.type_arguments := previous
                return PurityFailure { token: site.token }
            let projected = unit.layouts.class_as(kind, ancestor)
            let types = unit.layouts.class_bindings(projected)
            self.type_arguments := types
            for field in part.fields.values():
                if field.initialized:
                    let start = field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                    let failure = self.node(field.node.children.get(start), part.module_name, part.name)
                    if failure is PurityFailure:
                        self.type_arguments := previous
                        return failure
            let method = part.methods.get('new')
            if method is ClassMethod:
                # A single parent receives the actual arguments of super,
                # not the defaults of an unrelated constructor invocation.
                let supplied: int64 = 0
                if invocation is Node and invocation.kind == 'CallExpression':
                    for argument in invocation.children:
                        if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or supplied >= method.signature.parameters.len():
                            break
                        supplied += 1
                let failure = self.through_call(method.signature, part.module_name, part.name, site, types, supplied=supplied)
                invocation := None
                if part.bases.len() == 1 and method.signature.body.len() > 0:
                    let first = method.signature.body.get(0)
                    if first.kind == 'CallExpression' and first.value == 'super':
                        invocation := first
                if failure is PurityFailure:
                    self.type_arguments := previous
                    return failure
        self.type_arguments := previous
        return None

    fn contract_receiver_open(self, base: string) -> bool:
        # An importing module is checked later and may add overrides.
        for unit in self.units.values():
            for exported in unit.class_names.values():
                let layout = self.classes.get(exported)
                if layout is ClassLayout and layout.order.contains(base):
                    return true
            for exported in unit.named_types.values():
                let layout = self.classes.get(unit.layouts.base(exported))
                if layout is ClassLayout and layout.order.contains(base):
                    return true
        return false

    fn dispatch(self, site: Node, info: Annotation, module_name: string, through_self: bool = false) -> Option[PurityFailure]:
        # Implicit protocol calls on borrowed values must account for every
        # available override, including classes not constructed by this function.
        let pulled = info.reference_module == '@pulled-iterator'
        let exhaustive = self.contract_mode or pulled or info.reference_module == '@class-membership'
        let declared = self.classes.get(info.reference_name)
        let method_name = info.reference_module == '@method-fallback' ? 'get_or' : site.value
        if declared is not ClassLayout:
            return PurityFailure { token: site.token }
        if (self.method_mode or self.contract_mode or self.borrowed_classes) and info.reference_module != '@super':
            let method = declared.methods.get(method_name)
            if method is ClassMethod and method.signature.pure:
                # Every override must keep the base's promise of purity.
                return None
            if not exhaustive:
                return PurityFailure { token: site.token }
        if info.reference_module == '@super':
            let method = declared.methods.get(site.value)
            if method is ClassMethod:
                return self.through_call(method.signature, declared.module_name, declared.name, site)
            return PurityFailure { token: site.token }
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: site.token }
        let receiver = self.resolved_type(info.variant, module_name)
        let base = unit.layouts.base(receiver)
        if self.classes.get(base) is None or exhaustive and self.contract_receiver_open(base):
            return PurityFailure { token: site.token }
        let targets: set[string] = {}
        let rejected: Option[PurityFailure] = None
        for concrete in self.classes.values():
            if not concrete.order.contains(base) or not exhaustive and not self.allocated.contains(concrete.name):
                continue
            for name in concrete.order:
                let target = self.classes.get(name)
                if target is not ClassLayout:
                    return PurityFailure { token: site.token }
                let method = target.methods.get(method_name)
                if method is not ClassMethod:
                    continue
                if method.is_static or method.is_abstract or method.derived != '':
                    return PurityFailure { token: site.token }
                if targets.add(target.name):
                    let source = concrete.name == base ? receiver : concrete.self_kind
                    let target_kind = unit.layouts.class_as(source, target.name)
                    let types = unit.layouts.class_bindings(target_kind)
                    let display = exhaustive ? `{target.node.value}.{method_name}` : ''
                    let failure = self.through_call(method.signature, target.module_name, target.name, site, types,
                                                    display=display, overriding=exhaustive and target.name != declared.name,
                                                    pulled=pulled, through_self=through_self)
                    if failure is PurityFailure and rejected is None:
                        rejected := failure
                    if pulled and failure is None and method.signature.generator_element == '':
                        # A cursor returned by a method may alias a field.
                        return PurityFailure { token: site.token }
                break
        if exhaustive and targets.len() == 0:
            return PurityFailure { token: site.token }
        # Contract diagnostics can name the override. Other proof callers retain a
        # conservative result for calls with several possible implementations.
        return rejected is not None and not exhaustive and targets.len() > 1 ? PurityFailure { token: site.token } : rejected

    fn owned_arguments(self, invocation: Node, signature: Signature, module_name: string) -> list[int64]:
        let owned: list[int64] = []
        let unit = self.units.get(module_name)
        if not self.borrowed_inputs or unit is not ModuleExports:
            return owned
        let count = self.argument_count(invocation)
        for offset in 0..count:
            let argument = invocation.children.get(offset)
            let position = offset
            if argument.kind == 'NamedArgument':
                position := -1
                for index in 0..signature.parameters.len():
                    if signature.parameters.get(index).value == argument.value:
                        position := index
                        break
                argument := argument.children.get(0)
            let kind = self.kind(argument, module_name)
            if position < 0 or position >= signature.parameters.len() or unit.layouts.base(kind) != 'list':
                continue
            let source = self.info(argument, module_name)
            let from_local = argument.kind == 'Identifier' and source is Annotation and self.local_collection(source.binding_index, module_name)
            if (from_local or argument.kind == 'ListLiteral') and text_scalar(unit.layouts.arguments(kind).get(0)):
                owned.append(position)
        owned.sort()
        return owned

    fn argument_count(self, invocation: Node) -> int64:
        let count = invocation.children.len()
        if count == 0:
            return 0
        let written = invocation.children.get(count - 1)
        return count - (invocation.kind == 'IndexedCall' or written.kind == 'TypeArguments' ? 1 : 0)

    fn function_call(self, site: Node, invocation: Node, signature: Signature, caller: string, target: string) -> Option[PurityFailure]:
        let types: map[string, string] = {}
        if signature.generics.names.len() != 0:
            let source = self.units.get(caller)
            let destination = self.units.get(target)
            if source is not ModuleExports or destination is not ModuleExports:
                return PurityFailure { token: site.token }
            for specialization in source.proof_specializations:
                let at_site = specialization.kind == site.kind and specialization.token == site.token and specialization.value == site.value
                let at_call = (specialization.kind == invocation.kind and specialization.token == invocation.token and
                               specialization.value == invocation.value)
                if not at_site and not at_call:
                    continue
                let bindings = specialization.bindings
                for index in 0..(bindings.len() // 2):
                    let key = bindings.get(2 * index)
                    let kind = self.resolved_type(bindings.get(2 * index + 1), caller)
                    destination.layouts.import_type(kind, source.layouts)
                    types.set(`${key}`, kind)
                break
            if types.len() == 0:
                return PurityFailure { token: site.token }
        return self.through_call(signature, target, '', site, types, owned=self.owned_arguments(invocation, signature, caller))

    fn bound_static(self, site: Node, invocation: Node, info: Annotation, module_name: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: site.token }
        let kind = self.resolved_type(info.variant, module_name)
        let leaf = self.info(invocation, module_name)
        if leaf is Annotation and self.checking_pure_body and kind.starts_with('$'):
            let protocol_type = unit.layouts.protocol_layout(leaf.reference_name)
            if protocol_type is RecordLayout:
                let method = protocol_type.methods.get(invocation.value)
                if method is ClassMethod and method.is_static:
                    return self.protocol_defaults(invocation, method.signature, module_name)
        if leaf is Annotation and leaf.reference_name == FROM_JSON:
            let reader = unit.layouts.builtin_json_reader(kind)
            let library = self.units.get(JSON_MODULE)
            if reader != '' and library is ModuleExports:
                let routine = library.proof_functions.get(reader)
                if routine is Signature:
                    let types: map[string, string] = {}
                    if routine.generics.names.len() != 0:
                        let family = unit.layouts.base(kind)
                        let element = family in ['list', 'map', 'Option'] ? unit.layouts.arguments(kind).get(family == 'map' ? 1 : 0) : kind
                        library.layouts.import_type(element, unit.layouts)
                        types.set(`${routine.generics.names.get(0)}`, element)
                    return self.through_call(routine, JSON_MODULE, '', site, types)
        let record_layout = unit.layouts.get(kind)
        if record_layout is RecordLayout:
            let callee = record_layout.static_methods.get(invocation.value)
            if callee is Signature:
                let types = unit.layouts.bindings(record_layout, kind)
                return self.through_call(callee, callee.module_name, '', site, types)
        return PurityFailure { token: site.token }

    fn refinement_check(self, site: Node, kind: string, module_name: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: site.token }
        let refinement = unit.layouts.refinements.get(kind)
        if refinement is not RefinementLayout:
            return PurityFailure { token: site.token }
        let current: Option[RefinementLayout] = refinement
        loop current is RefinementLayout:
            let predicate = current.predicate
            if predicate is not Signature:
                return PurityFailure { token: site.token }
            let failure = self.through_call(predicate, predicate.module_name, '', site)
            if failure is PurityFailure:
                return failure
            current := unit.layouts.refinements.get(current.parent)
        return None

    # The operands were proved with the call. What is left is to read the source, and to call a named predicate.
    fn reduction_proof(self, site: Node, invocation: Node, module_name: string) -> Option[PurityFailure]:
        if invocation.children.len() == 0:
            return PurityFailure { token: site.token }
        let failure = self.iteration(invocation.children.get(0), module_name, 'iter', site.token)
        if failure is PurityFailure or invocation.children.len() != 2:
            return failure
        let predicate = invocation.children.get(1)
        if predicate.kind == 'LambdaExpression':
            return None
        let unit = self.units.get(module_name)
        if unit is ModuleExports:
            let callee = unit.proof_functions.get(predicate.value)
            if predicate.kind == 'Identifier' and callee is Signature:
                return self.through_call(callee, module_name, '', site)
        return PurityFailure { token: site.token }

    fn call(self, site: Node, invocation: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        let count = self.argument_count(invocation)
        for index in 0..count:
            let failure = self.node(invocation.children.get(index), module_name, owner)
            if failure is PurityFailure:
                return failure
        let info = self.info(site, module_name)
        if info is not Annotation:
            return PurityFailure { token: site.token }
        let address = info.reference_module
        if address == '@bound-static':
            return self.bound_static(site, invocation, info, module_name)
        if address == '@new':
            let layout = self.classes.get(info.reference_name)
            if layout is ClassLayout:
                return self.constructor(layout, site, module_name, self.resolved_type(info.inferred, module_name))
            return PurityFailure { token: site.token }
        if address == '@static-receiver':
            let member = self.info(invocation, module_name)
            if member is Annotation and member.reference_module == '@method':
                let layout = self.classes.get(member.reference_name)
                if layout is ClassLayout:
                    let method = layout.methods.get(invocation.value)
                    if method is ClassMethod and method.is_static:
                        return self.through_call(method.signature, layout.module_name, layout.name, site)
            return PurityFailure { token: site.token }
        if address != '' and not address.starts_with('@'):
            if (self.allowed_effect == 'std.language.testing.Draw' and address == 'std.language.testing' and
                info.reference_name in ['list_of', 'one_of', 'frequency']):
                # The predefined combinators only draw and call the generator arguments proved above.
                return None
            let unit = self.units.get(address)
            if unit is ModuleExports:
                let callee = unit.proof_functions.get(info.reference_name)
                if callee is Signature:
                    return self.function_call(site, invocation, callee, module_name, address)
            return PurityFailure { token: site.token }
        if address == '@primitive-static':
            return None
        if address == '@reduction':
            return self.reduction_proof(site, invocation, module_name)
        if address == '@refinement-cast':
            return self.refinement_check(site, self.resolved_type(info.inferred, module_name), module_name)
        if address == '@alias-cast':
            return self.cast_arguments(invocation, module_name)
        if address in ['', '@local-function'] and info.binding_index >= 0:
            let key = `{module_name}:{info.binding_index}`
            if self.local_callbacks.contains(key) and not self.assigned.contains(key):
                return None
        if address == '' and info.binding_index >= 0:
            let binding = self.binding(info.binding_index, module_name)
            let unit = self.units.get(module_name)
            if (binding is Binding and unit is ModuleExports and
                unit.layouts.base(self.resolved_type(binding.type_name, module_name)) == 'PureCallable'):
                if binding.scope == 'module' and not binding.mutable and binding.name.starts_with('.decorator.') and binding.name.ends_with('.slot'):
                    return None
                return self.storage(binding, site, writing=false)
        if address != '' and address != '@builtin-spread' or info.binding_index >= 0:
            return PurityFailure { token: site.token }
        if invocation.value == 'super' and owner != '':
            # The enclosing constructor proves all initializers and constructors in the MRO.
            return None
        let unit = self.units.get(module_name)
        if unit is ModuleExports:
            let callee = unit.proof_functions.get(invocation.value)
            if callee is Signature:
                return self.function_call(site, invocation, callee, module_name, module_name)
        if invocation.value in ['iter', 'reversed', 'take', 'skip', 'to_list'] and invocation.children.len() > 0:
            let name = invocation.value == 'reversed' ? 'reversed' : 'iter'
            let source = invocation.children.get(0)
            return self.iteration(source, module_name, name, invocation.value == 'reversed' ? invocation.token : source.token)
        if invocation.value == 'print':
            return impurity_at(invocation, 'prints')
        if invocation.value in ['Ok', 'Err', 'len', 'range', 'abs', 'min', 'max']:
            return None
        return PurityFailure { token: site.token }
