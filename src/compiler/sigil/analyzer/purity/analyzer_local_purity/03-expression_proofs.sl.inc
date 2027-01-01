    fn collection(self, member: Node, receiver: string, module_name: string) -> bool:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return false
        let family = unit.layouts.base(receiver)
        if family not in ['list', 'array', 'map', 'set']:
            return false
        if member.value in ['len', 'clear', 'keys', 'values']:
            return true
        if family in ['list', 'array'] and member.value in ['get', 'set', 'append', 'insert', 'pop', 'remove']:
            return true
        if family == 'list' and member.value in ['reverse', 'pop_first']:
            return true
        if family == 'list' and member.value == 'sort' and member.children.len() == 0:
            return text_scalar(refinement_storage(unit.layouts.arguments(receiver).get(0)))
        if member.value in ['set', 'get', 'add', 'remove', 'contains']:
            # Key hashing and equality must not call user-defined methods.
            return self.structural(unit.layouts.arguments(receiver).get(0), unit, {})
        return false

    fn selector(self, node: Node, module_name: string, owner: string, writing: bool,
                receiver: string = '', owned_collection: bool = false,
                parameter: Option[BorrowedParameter] = None) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if self.borrowed_classes and unit is ModuleExports and node.kind in ['Identifier', 'ClassMemberAccess']:
            let field = self.borrowed_class_field_type(unit, receiver, node.value)
            if field != '':
                if writing:
                    if owned_collection and node.children.len() == 0 and text_scalar(refinement_storage(field)):
                        return None
                    if owner == '' or owner != self.constructor_owner:
                        if self.contract_mode and parameter is BorrowedParameter and parameter.name == 'self':
                            return PurityFailure { token: parameter.token, code: 'E0391', description: 'changes `self`',
                                                   action: `assigns the field '{node.value}'`, reason: 'changes `self`' }
                        if parameter is BorrowedParameter:
                            let description = `changes its parameter '{parameter.name}'`
                            let action = `assigns the field '{node.value}'`
                            return PurityFailure { token: parameter.token, code: 'E0391', description: description,
                                                   reason: description, action: action, note: self.active_defaults.len() == 0 ? `The function {action}` : '' }
                        return impurity_at(node, `changes the field '{node.value}' of a borrowed object`)
                else:
                    if node.children.len() == 0:
                        return None
                    let fresh = owned_collection and self.own_list_field(receiver, node.value)
                    return self.selector(node.children.get(0), module_name, owner, false, field, fresh)
        if unit is ModuleExports and node.kind == 'ClassMemberAccess':
            let layout = unit.layouts.get(receiver)
            if layout is RecordLayout:
                let field = layout.field(node.value)
                if field is RecordField:
                    if node.children.len() == 0:
                        return writing ? PurityFailure { token: node.token } : None
                    let kind = unit.layouts.substitute(field.kind, unit.layouts.bindings(layout, receiver))
                    return self.selector(node.children.get(0), module_name, owner, writing, kind)
        let info = self.info(node, module_name)
        if info is not Annotation:
            return PurityFailure { token: node.token }
        if node.kind == 'CallExpression':
            if writing:
                return PurityFailure { token: node.token }
            let failure = self.sequence(node.children, module_name, owner)
            if failure is PurityFailure:
                return failure
            if (info.reference_module == '@protocol-method' or
                info.reference_module == '@bound-method' and self.checking_pure_body) and unit is ModuleExports:
                let interface_layout = unit.layouts.protocol_layout(self.resolved_type(info.reference_name, module_name))
                if interface_layout is RecordLayout:
                    let method = interface_layout.methods.get(node.value)
                    if method is ClassMethod:
                        if method.signature.pure or info.reference_module == '@bound-method':
                            return self.protocol_defaults(node, method.signature, module_name)
                        if self.core_operation(interface_layout.name, node.value):
                            # Core operations dispatch to all conforming classes.
                            return PurityFailure { token: node.token }
                        let target = interface_layout.source_name
                        let action = `calls '{target}.{node.value}', which the protocol does not declare pure`
                        let tick = '`'
                        let help = `Declare '{node.value}' with {tick}pure fn{tick} in the protocol '{target}'`
                        return PurityFailure { token: node.token, description: action, action: action, reason: action, help: help }
            if info.reference_module in ['@method', '@method-fallback', '@super']:
                return self.dispatch(node, info, module_name, through_self=parameter is BorrowedParameter and parameter.name == 'self')
            if (info.reference_module == '@provided-clone' and node.value == 'clone' and
                unit is ModuleExports and self.structural(receiver, unit, {})):
                return None
            if info.reference_module == '@collection':
                if self.borrowed_inputs and not owned_collection and mutates_collection(node.value):
                    if parameter is BorrowedParameter:
                        let description = `changes its parameter '{parameter.name}'`
                        let action = `calls '{node.value}' on it`
                        return PurityFailure { token: parameter.token, code: 'E0391', description: description,
                                               reason: description, action: action, note: self.active_defaults.len() == 0 ? `The function {action}` : '' }
                    return PurityFailure { token: node.token }
                if self.collection(node, self.resolved_type(info.reference_name, module_name), module_name):
                    return None
            if info.reference_module == '@collection-iterator' and not receiver.starts_with('Iterator['):
                return None
            if info.reference_module == '@text-member':
                return None
            if (self.contract_mode and info.reference_module == '@matrix-member' and
                node.value in ['rank', 'size', 'dtype', 'shape', 'get', 'to_flat_list', 'convert', 'all', 'any']):
                return None
            return PurityFailure { token: node.token }
        if info.reference_module == '@entry-field' and not writing:
            return node.children.len() == 0 ? None : self.selector(node.children.get(0), module_name, owner, false, info.inferred)
        if node.kind != 'ClassMemberAccess' or node.children.len() > 1 or info.reference_module != '':
            return PurityFailure { token: node.token }
        return node.children.len() == 0 ? None : self.selector(node.children.get(0), module_name, owner, writing, info.inferred)

    fn protocol_defaults(self, call: Node, method: Signature, caller: string) -> Option[PurityFailure]:
        # Omitted expressions belong to the requirement, not the concrete
        # implementation. They execute in the caller's purity context.
        let supplied: set[int64] = {}
        for index in 0..self.argument_count(call):
            let argument = call.children.get(index)
            if argument.kind == 'SpreadExpression':
                return PurityFailure { token: call.token }
            supplied.add(argument.kind == 'NamedArgument' ? method.parameter_index(argument.value) : index)
        for index in 0..method.parameters.len():
            let parameter = method.parameters.get(index)
            if supplied.contains(index) or parameter.children.len() < 2:
                continue
            let template = parameter.children.get(1)
            let key = `{method.module_name}:{template.token.line}:{template.token.column}`
            if not self.active_defaults.add(key):
                return PurityFailure { token: call.token }
            let previous = self.owned_parameters
            let owned = self.owned_arguments(call, method, caller)
            if owned.len() > 0:
                self.owned_parameters := previous.clone()
                for position in owned:
                    let slot = self.info(method.parameters.get(position), method.module_name)
                    if slot is Annotation and slot.binding_index >= 0:
                        self.owned_parameters.add(`{method.module_name}:{slot.binding_index}`)
            let failure = self.node(template, method.module_name, '')
            self.owned_parameters := previous
            let _ = self.active_defaults.remove(key)
            if failure is not PurityFailure:
                continue
            if failure.description == '':
                return failure
            let action = `calls '{method.name}' for the default of '{parameter.value}'`
            let step = `'{method.name}' {failure.action} at line {failure.token.line}`
            let note = failure.note == '' ? step : (failure.code == 'E0392' ? ''.join([failure.note, '; ', step]) :
                                                    ''.join([step, '; ', failure.note]))
            let description = failure.code == 'E0391' ? failure.reason : `{action}, which {failure.reason}`
            return PurityFailure { token: call.token, code: failure.code, description: description,
                                   reason: failure.reason, action: action, note: note }
        return None

    fn own_list_field(self, kind: string, name: string) -> bool:
        let layout = self.classes.get(kind)
        if layout is not ClassLayout or layout.bases.len() != 0:
            return false
        let field = layout.fields.get(name)
        if field is not ClassField or not field.initialized:
            return false
        let start = field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
        if field.node.children.get(start).kind != 'ListLiteral':
            return false
        let ctor = layout.methods.get('new')
        if ctor is ClassMethod:
            for statement in ctor.signature.body:
                if statement.kind != 'AssignmentExpression':
                    return false
                let target = statement.children.get(0)
                if (target.kind != 'ClassMemberAccess' or target.value != 'self' or target.children.len() != 1 or
                    target.children.get(0).value == name):
                    return false
        return true

    fn borrowed_class_field_type(self, unit: ModuleExports, receiver: string, name: string) -> string:
        let kind = self.classes.get(unit.layouts.base(receiver))
        if kind is not ClassLayout:
            return ''
        for ancestor in kind.order:
            let source = self.classes.get(ancestor)
            if source is ClassLayout:
                let field = source.fields.get(name)
                if field is ClassField:
                    let projected = unit.layouts.class_as(receiver, ancestor)
                    return unit.layouts.substitute(field.kind, unit.layouts.class_bindings(projected))
        return ''

    fn member(self, node: Node, module_name: string, owner: string, writing: bool = false, assignment: Option[Token] = None) -> Option[PurityFailure]:
        let info = self.info(node, module_name)
        if info is not Annotation:
            return PurityFailure { token: node.token }
        if not writing and info.variant != '' and info.reference_module == '':
            let unit = self.units.get(module_name)
            if unit is ModuleExports:
                let enumeration = unit.layouts.enum_type(info.inferred)
                if enumeration is EnumLayout:
                    let selected = unit.layouts.get(enumeration.records.get(info.variant, ''))
                    if selected is RecordLayout and selected.fields.len() == 0:
                        return None
        if writing and self.method_mode:
            let owns_self = (owner != '' and owner == self.constructor_owner and node.kind == 'ClassMemberAccess'
                and node.value == 'self' and node.children.len() == 1 and node.children.get(0).children.len() == 0)
            if not owns_self:
                return PurityFailure { token: node.token }
        if node.kind == 'ReceiverMember':
            # The receiver of a generic static call is a type, not an
            # evaluated index. Prove the arguments and method as usual.
            if info.reference_module == '@static-receiver' and not writing:
                return self.call(node, node.children.get(1), module_name, owner)
            let receiver = node.children.get(0)
            let failure = self.node(receiver, module_name, owner)
            if failure is PurityFailure:
                return failure
            let source = self.info(receiver, module_name)
            let owned = receiver.kind == 'Identifier' and source is Annotation and self.local_collection(source.binding_index, module_name)
            return self.selector(node.children.get(1), module_name, owner, writing, self.kind(receiver, module_name), owned)
        if info.reference_module != '' and not info.reference_module.starts_with('@') or info.reference_module in ['@new', '@static-receiver', '@primitive-static', '@bound-static', '@alias-cast']:
            let leaf = node.children.get(0)
            loop leaf.kind == 'ClassMemberAccess' and leaf.children.len() == 1:
                leaf := leaf.children.get(0)
            if leaf.kind in ['CallExpression', 'IndexedCall'] and not writing:
                return self.call(node, leaf, module_name, owner)
            return self.imported_value(info, node, writing)
        if node.value == 'super' and (owner != '' or self.contract_mode) and not writing:
            return self.selector(node.children.get(0), module_name, owner, false)
        if info.reference_module == '@static-field' and not writing:
            let layout = self.classes.get(info.reference_name)
            if layout is ClassLayout:
                let field = layout.static_fields.get(info.variant)
                if field is ClassField and field.constant and text_scalar(refinement_storage(field.kind)):
                    return None
        if info.reference_module.starts_with('@static'):
            return PurityFailure { token: node.token }
        let subject = self.binding(info.binding_index, module_name)
        if subject is not Binding:
            return PurityFailure { token: node.token }
        if (subject.scope == 'module' and node.children.len() == 1 and node.children.get(0).kind == 'CallExpression' and
            mutates_collection(node.children.get(0).value)):
            return impurity_at(node, `changes the module variable '{subject.name}'`)
        let failure = self.storage(subject, node, writing)
        if failure is PurityFailure:
            return failure
        let parameter: Option[BorrowedParameter] = None
        let selection = node.children.get(0)
        if writing and assignment is Token and self.contract_mode and node.value == 'self' and owner != '':
            parameter := BorrowedParameter { token: assignment, name: 'self' }
        if writing and assignment is Token and owner == '' and self.borrowed_classes:
            let root = `{module_name}:{info.binding_index}`
            let name = subject.parameter ? subject.name : self.input_names.get(root, '')
            if name != '' and not self.assigned.contains(root):
                parameter := BorrowedParameter { token: assignment, name: name }
        if ((self.contract_mode and self.active.len() == 0 or self.active_defaults.len() != 0) and subject.parameter
            and selection.kind == 'CallExpression' and mutates_collection(selection.value)):
            # Record invariants borrow the enclosing record as a whole.
            let name = subject.scope.starts_with('.record.invariant.') ? '.contract.record' : subject.name
            parameter := BorrowedParameter { token: node.token, name: name }
        if self.contract_mode and owner == '' and node.value == 'self' and selection.kind == 'CallExpression':
            parameter := BorrowedParameter { token: selection.token, name: 'self' }
        let key = `{module_name}:{info.binding_index}`
        let fresh = not self.assigned.contains(key) and self.fresh_instances.get(key, '') == subject.type_name
        if fresh and not writing and selection.kind == 'CallExpression':
            let selected = self.info(selection, module_name)
            let layout = self.classes.get(subject.type_name)
            if (selected is Annotation and selected.reference_module == '@method' and
                selected.reference_name == subject.type_name and layout is ClassLayout):
                let method = layout.methods.get(selection.value)
                if method is ClassMethod and not method.is_static:
                    let failure = self.sequence(selection.children, module_name, owner)
                    if failure is PurityFailure:
                        return failure
                    return self.through_call(method.signature, layout.module_name, layout.name, selection, owned_self=true)
        let owns = self.local_collection(info.binding_index, module_name) or self.owns_receiver and node.value == 'self'
        return self.selector(selection, module_name, owner, writing, self.resolved_type(subject.type_name, module_name),
                             owns, parameter)

    fn identifier(self, node: Node, module_name: string, writing: bool) -> Option[PurityFailure]:
        let info = self.info(node, module_name)
        if info is Annotation:
            let binding = self.binding(info.binding_index, module_name)
            if binding is Binding:
                return self.storage(binding, node, writing)
            if info.reference_module != '' and not info.reference_module.starts_with('@'):
                if self.allowed_effect != '' and not writing and info.inferred.starts_with('fn:'):
                    let unit = self.units.get(info.reference_module)
                    if unit is ModuleExports:
                        let routine = unit.proof_functions.get(info.reference_name)
                        if routine is Signature:
                            return self.through_call(routine, info.reference_module, '', node)
                return self.imported_value(info, node, writing)
        return PurityFailure { token: node.token }

    fn cast_arguments(self, node: Node, module_name: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: node.token }
        for child in node.children:
            if not self.structural(self.kind(child, module_name), unit, {}):
                return PurityFailure { token: node.token }
        return None

    fn comparison(self, node: Node, module_name: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: node.token }
        let token = node.token.kind
        if token in ['IS', 'AND', 'OR']:
            return None
        if token == 'IN' or node.value == 'not in':
            let container = self.kind(node.children.get(1), module_name)
            if container == 'string':
                return None
            let parts = unit.layouts.arguments(container)
            return parts.len() > 0 and self.structural(parts.get(0), unit, {}) ? None : PurityFailure { token: node.token }
        # In a condition, `+` and its like call a method of a class as `==` calls `equals`.
        let operators = {'==': 'equals', '!=': 'equals', '+': 'add', '-': 'subtract', '*': 'multiply', '/': 'divide'}
        let operation = operators.get(node.token.value) ?? ''
        for operand in node.children:
            let kind = self.kind(operand, module_name)
            let routine = self.contract_routine
            if routine is Signature and operation != '' and kind.starts_with('$') and self.active.len() == 0:
                # A generic contract is checked at every substitution,
                # including contracts on functions not declared pure.
                let use = PureMethodUse { receiver: kind, bound: '@contract', name: operation,
                                          subject: routine.name, promised: true, clause: self.contract_clause }
                if not routine.pure_methods.contains(use):
                    routine.pure_methods.append(use)
                continue
            if not self.structural(kind, unit, {}):
                if self.contract_mode and operation != '' and self.classes.get(unit.layouts.base(kind)) is ClassLayout:
                    let failure = prove_operation_purity(kind, operation, node.token, module_name, unit, self.units)
                    if failure is PurityFailure:
                        return failure
                    continue
                return PurityFailure { token: node.token }
        return None

    fn iteration(self, source: Node, module_name: string, name: string, token: Token) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: token }
        let kind = self.kind(source, module_name)
        let base = unit.layouts.base(kind)
        if base in ['range', 'list', 'array', 'map', 'set', 'tuple...', 'string']:
            return None
        if base == 'Iterator':
            # Never advance a borrowed cursor. Only a freshly constructed
            # adapter with a separately verified argument is safe to consume.
            let info = self.info(source, module_name)
            if info is Annotation:
                if (source.kind == 'CallExpression' and source.value in ['iter', 'reversed', 'take', 'skip'] and
                    info.reference_module == '' and info.binding_index < 0 and unit.proof_functions.get(source.value) is None):
                    return None
                if source.kind == 'PipeExpression' and info.reference_module == '@pipe-call':
                    let stage = source.children.get(1)
                    let call = self.info(Node('CallExpression', stage.value, source.token, []), module_name)
                    if (call is Annotation and call.reference_module == '' and call.binding_index < 0 and
                        unit.proof_functions.get(stage.value) is None):
                        return None
                if source.kind in ['ReceiverMember', 'ClassMemberAccess'] and source.children.len() > 0:
                    let method = self.info(source.children.get(source.children.len() - 1), module_name)
                    if method is Annotation and method.reference_module == '@collection-iterator':
                        return None
            return PurityFailure { token: token }
        let layout = self.classes.get(base)
        if layout is ClassLayout:
            let method_name = name
            for ancestor in layout.order:
                let target = self.classes.get(ancestor)
                if target is ClassLayout and target.methods.get(method_name) is ClassMethod:
                    let call = Node('CallExpression', method_name, token, [])
                    let info = Annotation { kind: call.kind, token: token, value: method_name, inferred: '',
                                            reference_module: '@pulled-iterator', reference_name: target.name, variant: kind }
                    return self.dispatch(call, info, module_name)
        return PurityFailure { token: token }

    fn for_loop(self, node: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        let source = node.children.get(1)
        let failure = self.node(source, module_name, owner)
        if failure is PurityFailure:
            return failure
        let reading = self.iteration(source, module_name, 'iter', source.token)
        if reading is PurityFailure:
            return reading
        for index in 2..node.children.len():
            let part = self.node(node.children.get(index), module_name, owner)
            if part is PurityFailure:
                return part
        return None

    fn scalar_closure(self, closure: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        let info = self.info(closure, module_name)
        if (unit is not ModuleExports or info is not Annotation or
            unit.layouts.base(info.inferred) not in ['Callable', 'Lambda', 'PureCallable']):
            return PurityFailure { token: closure.token }
        for kind in unit.layouts.arguments(info.inferred):
            if not text_scalar(kind):
                return PurityFailure { token: closure.token }
        for parameter in closure.children.get(0).children:
            if parameter.children.len() != 1:
                return PurityFailure { token: parameter.token }
        return self.sequence(closure.children.get(2).children, module_name, owner)

    fn pipeline(self, node: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        let source = node.children.get(0)
        let stage = node.children.get(1)
        let invocation = Node('CallExpression', stage.value, node.token, [])
        let target = self.info(invocation, module_name)
        let unit = self.units.get(module_name)
        if (unit is not ModuleExports or target is not Annotation or target.binding_index >= 0 or target.reference_module != '' or
            stage.value not in ['transform', 'filter', 'reduce', 'to_list'] or
            unit.proof_functions.get(stage.value) is Signature):
            return PurityFailure { token: stage.token }
        if source.kind != 'PipeExpression' and unit.layouts.base(self.kind(source, module_name)) not in ['list', 'array']:
            return PurityFailure { token: source.token }
        let count: int64 = stage.value == 'reduce' ? 2 : stage.value == 'to_list' ? 0 : 1
        if stage.children.len() != count or count > 0 and stage.children.get(count - 1).kind != 'LambdaExpression':
            # A callable variable may refer to impure code even when its
            # initializer is pure. Only prove inline lambdas here.
            return PurityFailure { token: stage.token }
        let failure = self.node(source, module_name, owner)
        if failure is PurityFailure:
            return failure
        for argument in stage.children:
            let problem = argument.kind == 'LambdaExpression' ? self.scalar_closure(argument, module_name, owner) :
                          self.node(argument, module_name, owner)
            if problem is PurityFailure:
                return problem
        return None

    fn node(self, node: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        if self.contract_mode and node.kind == 'LambdaExpression':
            # Making a callback does not run its body. Invoking it must
            # satisfy the callee's callable contract at the call site.
            return None
        if node.kind == 'PipeExpression':
            return self.pipeline(node, module_name, owner)
        if (node.kind == 'FunctionDeclaration' or node.kind == 'VariableDeclaration' and node.children.len() > 0 and
            node.children.get(node.children.len() - 1).kind == 'LambdaExpression'):
            let info = self.info(node, module_name)
            if info is not Annotation or info.binding_index < 0:
                return PurityFailure { token: node.token }
            let closure = node.kind == 'FunctionDeclaration' ? node : node.children.get(node.children.len() - 1)
            let failure = self.scalar_closure(closure, module_name, owner)
            if failure is PurityFailure:
                return failure
            self.local_callbacks.add(`{module_name}:{info.binding_index}`)
            return None
        if (node.kind == 'CustomNumericLiteral' or node.kind == 'UnaryExpression' and node.token.kind == '-' and
            node.children.get(0).kind == 'CustomNumericLiteral'):
            let unit = self.units.get(module_name)
            if unit is ModuleExports:
                let expanded = unit.numeric_expansions.get(`{node.token.line}:{node.token.column}`)
                if expanded is Node:
                    return self.node(expanded.children.get(0), module_name, owner)
        if node.kind == 'UnaryExpression' and node.token.kind == '-':
            let argument = node.children.get(0)
            if argument.kind == 'IntegerLiteral' and minimum_integer_magnitude(argument.value):
                return None
        if node.kind == 'HandleExpression' and self.allowed_effect == '' and not self.contract_mode:
            # The analyzer already checked coverage. A closed handler may
            # discharge one effect while proving its subject. All clauses
            # must remain pure in the enclosing context.
            let unit = self.units.get(module_name)
            if unit is not ModuleExports or node.children.len() < 2:
                return PurityFailure { token: node.token }
            let handled = ''
            for index in 1..node.children.len():
                let clause = node.children.get(index)
                let end = clause.children.len() - 2
                let identity = unit.layouts.effect_names.get(clause.children.get(end).value, '')
                if identity == '' or handled != '' and handled != identity:
                    return PurityFailure { token: clause.token }
                handled := identity
                for part in 0..end:
                    let failure = self.node(clause.children.get(part), module_name, owner)
                    if failure is PurityFailure:
                        return failure
            self.allowed_effect := handled
            let failure = self.node(node.children.get(0), module_name, owner)
            self.allowed_effect := ''
            return failure
        if node.kind == 'PerformExpression' and self.allowed_effect != '':
            let operation = self.info(node, module_name)
            if operation is not Annotation or operation.reference_name != self.allowed_effect:
                return impurity_at(node, 'can perform another effect')
            for index in 0..(node.children.len() - 1):
                let failure = self.node(node.children.get(index), module_name, owner)
                if failure is PurityFailure:
                    return failure
            return None
        if node.kind == 'PipeExpression':
            let stage = node.children.get(1)
            let info = self.info(node, module_name)
            if (info is Annotation and info.reference_module == '@pipe-call' and stage.kind == 'CallExpression' and
                stage.value in ['take', 'skip', 'to_list']):
                let arguments = [node.children.get(0)]
                for child in stage.children:
                    arguments.append(child)
                let call = Node('CallExpression', stage.value, node.token, arguments)
                return self.call(call, call, module_name, owner)
            return PurityFailure { token: node.token }
        if node.kind == 'Identifier':
            return self.identifier(node, module_name, false)
        if node.kind in ['ReceiverMember', 'ClassMemberAccess']:
            return self.member(node, module_name, owner)
        if node.kind == 'SafeMemberExpression':
            let receiver = node.children.get(0)
            let failure = self.node(receiver, module_name, owner)
            if failure is PurityFailure:
                return failure
            let unit = self.units.get(module_name)
            let kind = self.kind(receiver, module_name)
            if unit is not ModuleExports or unit.layouts.base(kind) != 'Option':
                return PurityFailure { token: node.token }
            return self.selector(node.children.get(1), module_name, owner, false, unit.layouts.arguments(kind).get(0))
        if node.kind in ['CallExpression', 'IndexedCall']:
            return self.call(node, node, module_name, owner)
        if node.kind in ['TypeAnnotation', 'TypeArguments', 'SourceEnd', 'ForBindings']:
            return None
        if self.contract_mode and node.kind == 'MatrixLiteral':
            for child in node.children:
                if child.kind != 'MatrixShape':
                    let failure = self.node(child, module_name, owner)
                    if failure is PurityFailure:
                        return failure
            return None
        if node.kind == 'ContractClause' and node.value in ['requires', 'ensures', 'invariant', 'decreases']:
            return self.node(node.children.get(0), module_name, owner)
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            let target = node.children.get(0)
            if (self.method_mode and owner != self.constructor_owner and target.kind == 'ClassMemberAccess'
                and target.value == 'self' and target.children.len() == 1 and target.children.get(0).children.len() == 0):
                let field = target.children.get(0).value
                return PurityFailure { token: node.token, description: 'changes `self`', code: 'E0391',
                                       note: `The function assigns the field '{field}'` }
            if (target.kind == 'ClassMemberAccess' and target.children.len() == 1 and target.children.get(0).kind == 'Identifier'
                and node.children.len() == 2 and node.children.get(1).kind == 'ListLiteral' and node.token.kind == ':='):
                let info = self.info(target, module_name)
                if info is Annotation:
                    let key = `{module_name}:{info.binding_index}`
                    if self.fresh_instances.get(key) is string and not self.assigned.contains(key):
                        return self.node(node.children.get(1), module_name, owner)
            let failure = target.kind == 'Identifier' ? self.identifier(target, module_name, true) :
                self.member(target, module_name, owner, true, node.token)
            if failure is PurityFailure or node.children.len() == 1:
                return failure
            return self.node(node.children.get(1), module_name, owner)
        if node.kind == 'DestructuringDeclaration':
            # Binding patterns have no executable fields. The source still needs a proof.
            return self.node(node.children.get(0), module_name, owner)
        if node.kind == 'DestructuringAssignment':
            let failure = self.node(node.children.get(0), module_name, owner)
            if failure is PurityFailure:
                return failure
            let targets = [node.children.get(1)]
            loop targets.len() != 0:
                let target = targets.pop()
                if target is Node:
                    if target.kind in ['IdentifierPattern', 'RestPattern', 'ShorthandPattern'] and target.value != '_':
                        let write = self.identifier(target, module_name, true)
                        if write is PurityFailure:
                            return write
                    else if target.kind in ['StructPattern', 'TuplePattern', 'MapEntry']:
                        for part in target.children:
                            targets.append(part)
                    else if target.kind not in ['WildcardPattern', 'RestPattern']:
                        return PurityFailure { token: target.token }
            return None
        if node.kind == 'VerifiedRefinement':
            return self.node(node.children.get(0), module_name, owner)
        if node.kind == 'ChainedComparisonExpression':
            let unit = self.units.get(module_name)
            if unit is not ModuleExports:
                return PurityFailure { token: node.token }
            let operands = node.children.get(1).children
            for operand in operands:
                if not self.structural(self.kind(operand, module_name), unit, {}):
                    return PurityFailure { token: operand.token }
            return self.sequence(operands, module_name, owner)
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            let annotation = self.info(node, module_name)
            if annotation is Annotation and annotation.reference_module == '@type-test':
                return self.node(node.children.get(0), module_name, owner)
            if annotation is Annotation and annotation.reference_module == '@class-membership':
                let failure = self.sequence(node.children, module_name, owner)
                if failure is PurityFailure:
                    return failure
                let call = Node('CallExpression', 'contains', node.token, [])
                return self.dispatch(call, annotation, module_name)
            if annotation is Annotation and annotation.reference_module == '@bound-membership':
                return self.sequence(node.children, module_name, owner)
            let failure = self.comparison(node, module_name)
            if failure is PurityFailure:
                return failure
        else if node.kind in ['CastExpression', 'UnaryExpression']:
            # Formatting, casts and unary arithmetic can dispatch on the operand's type.
            let failure = self.cast_arguments(node, module_name)
            if failure is PurityFailure:
                return failure
        else if node.kind == 'StringTemplate':
            let unit = self.units.get(module_name)
            if unit is not ModuleExports:
                return PurityFailure { token: node.token }
            for part in node.children:
                if part.kind != 'TemplateText' and not self.structural(self.kind(part, module_name), unit, {}):
                    let info = self.info(part, module_name)
                    let layout = self.classes.get(unit.layouts.base(self.kind(part, module_name)))
                    if info is not Annotation or info.reference_module != '@new' or layout is not ClassLayout:
                        return PurityFailure { token: part.token }
                    let method = layout.methods.get('to_string')
                    if method is not ClassMethod:
                        return PurityFailure { token: part.token }
                    let failure = self.through_call(method.signature, layout.module_name, layout.name, part,
                                                    display=`{layout.node.value}.to_string`)
                    if failure is PurityFailure:
                        return failure
        else if node.kind == 'ForStatement':
            return self.for_loop(node, module_name, owner)
        else if node.kind == 'StructPattern':
            let unit = self.units.get(module_name)
            if unit is not ModuleExports or not self.structural(self.kind(node, module_name), unit, {}):
                return PurityFailure { token: node.token }
        else if node.kind == 'SpreadExpression':
            let source = node.children.get(0)
            let unit = self.units.get(module_name)
            if unit is ModuleExports and (unit.layouts.base(self.kind(source, module_name)) in ['list', 'array', 'tuple', 'tuple...'] or
                                          unit.layouts.get(self.kind(source, module_name)) is RecordLayout):
                return self.node(source, module_name, owner)
            let failure = self.node(source, module_name, owner)
            if failure is PurityFailure:
                return failure
            return self.iteration(source, module_name, 'iter', source.token)
        else if node.kind == 'MapLiteral' or node.kind == 'SetLiteral':
            # An empty collection does not call key equality or hashing.
            if node.children.len() == 0:
                return None
            let unit = self.units.get(module_name)
            if unit is not ModuleExports:
                return PurityFailure { token: node.token }
            let kind = self.kind(node, module_name)
            let key = unit.layouts.arguments(kind).get(0)
            if not self.structural(key, unit, {}):
                return PurityFailure { token: node.token }
        else if node.kind not in [
            'VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement', 'UnaryExpression', 'Parenthesized',
            'TernaryExpression', 'Condition', 'IfStatement', 'ElseIfStatement', 'ElseStatement', 'ConditionalStatement', 'Block',
            'IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral', 'StringLiteral',
            'BooleanLiteral', 'NoneLiteral', 'AssertStatement', 'LoopStatement', 'LoopCondition', 'BreakStatement',
            'ContinueStatement', 'MatchExpression', 'MatchStatement', 'MatchArm', 'ResultPattern', 'IdentifierPattern',
            'WildcardPattern', 'BindingPattern', 'TypePattern', 'BareStructPattern', 'StructPattern', 'ShorthandPattern',
            'OrPattern', 'RangePattern', 'TuplePattern', 'RestPattern', 'TypeTest', 'RecordLiteral',
            'NamedArgument', 'ListLiteral', 'YieldStatement', 'ResumeExpression', 'AbortExpression',
            'JunctionLiteral', 'IndexExpression', 'UnsafeBlock',
            'ArrayLiteral', 'TupleLiteral', 'TemplateText', 'MapEntry', 'RangeExpression', 'TryExpression',
            'CoalesceExpression']:
            return PurityFailure { token: node.token }
        return self.sequence(node.children, module_name, owner)

export fn prove_operation_purity(kind: string, operation: string, token: Token, module_name: string,
                                 unit: ModuleExports, imports: map[string, ModuleExports]) -> Option[PurityFailure]:
    let proof = LocalPurity(module_name, unit, imports)
    return proof.scan_operation(kind, operation, token, module_name)

export fn prove_method_callback(callback: MethodCallback, owner: ClassLayout, method: ClassMethod,
                                types: map[string, string], module_name: string, unit: ModuleExports,
                                imports: map[string, ModuleExports]) -> Option[PurityFailure]:
    let proof = LocalPurity(module_name, unit, imports)
    return proof.scan_method_callback(callback, owner, method, types, module_name)

export fn prove_local_purity(signature: Signature, module_name: string, unit: ModuleExports,
                             imports: map[string, ModuleExports], allowed_effect: string = '', owner: string = '',
                             supplied: int64 = 0, types: map[string, string] = {},
                             checking_override: bool = false) -> Option[PurityFailure]:
    let proof = LocalPurity(module_name, unit, imports)
    proof.allowed_effect := allowed_effect
    proof.checking_override := checking_override
    if allowed_effect == '' and (supplied == 0 or supplied == signature.parameters.len() or types.len() != 0):
        let failure = proof.scan_purity(signature, module_name, owner, types)
        if not proof.flow_failed:
            return failure
        # An unspecialized proof cannot establish a concrete method contract.
        if types.len() != 0:
            return PurityFailure { token: signature.token }
    return proof.prove(signature, module_name, owner, supplied)

export fn contract_write(node: Node, own: set[string] = {}) -> Option[PurityFailure]:
    if node.kind == 'LambdaExpression':
        own := {}
        for parameter in node.children.get(0).children:
            own.add(parameter.value)
    if (node.kind in ['AssignmentExpression', 'DestructuringAssignment'] or
        node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']):
        let name = node.children.get(0).value
        if not own.contains(name):
            let target = name == '' ? 'a variable' : `the variable '{name}'`
            return PurityFailure { token: node.token, code: 'E0392', description: `changes {target}` }
    for child in node.children:
        let found = contract_write(child, own)
        if found is PurityFailure:
            return found
    return None

export fn prove_contract_conditions(conditions: list[Node], module_name: string, unit: ModuleExports,
                                    imports: map[string, ModuleExports],
                                    subjects: list[Option[Signature]] = []) -> list[Option[PurityFailure]]:
    let proof = LocalPurity(module_name, unit, imports)
    proof.borrowed_inputs := true
    proof.borrowed_classes := true
    proof.contract_mode := true
    let failures: list[Option[PurityFailure]] = []
    for index in 0..conditions.len():
        let condition = conditions.get(index)
        if condition.kind == 'ContractClause':
            proof.contract_routine := subjects.get(index)
            proof.contract_clause := condition.value
            condition := condition.children.get(0)
        let written = contract_write(condition)
        failures.append(written is PurityFailure ? written : proof.node(condition, module_name, ''))
    return failures

export fn resolve_module_reads(pending: list[PendingRead], module_name: string, unit: ModuleExports,
                               imports: map[string, ModuleExports]) -> None:
    let proof = LocalPurity(module_name, unit, imports)
    proof.solve_reads(pending, module_name)

# The same alias closure used for pure functions applies to module
# constants reached by compile-time expressions, including indirect writes.
export fn changed_constants(names: list[string], module_name: string, unit: ModuleExports,
                            imports: map[string, ModuleExports]) -> list[string]:
    let proof = LocalPurity(module_name, unit, imports)
    proof.solve_reads([], module_name)
    let changed: list[string] = []
    for name in names:
        if proof.writes_storage(module_name, name):
            changed.append(name)
    return changed
