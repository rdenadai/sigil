    fn junction_task_error(self, token: Token) -> string:
        self.error(token, 'E0382', 'The call would start one Task for each member of the junction, and nothing can await them',
                   help='Keep the values in a list, and loop over it with one Task for each value')
        return ''

    fn junction_classes(self, receiver: string, classes: list[string], depth: int64) -> bool:
        if depth >= 32:
            return false
        if not self.records.junction(receiver):
            if self.classes.get(self.records.base(receiver)) is not ClassLayout:
                return false
            if not classes.contains(receiver):
                classes.append(receiver)
            return true
        for kind in self.records.arguments(receiver):
            if not self.junction_classes(kind, classes, depth + 1):
                return false
        return true

    fn junction_receiver_class(self, receiver: string, member: Node, anchor: Token) -> string:
        let classes: list[string] = []
        if not self.junction_classes(receiver, classes, 0) or classes.len() == 0:
            return ''
        if classes.len() == 1:
            return classes.get(0)
        let signatures: list[Signature] = []
        for kind in classes:
            let layout = self.classes.get(self.records.base(kind))
            if layout is not ClassLayout:
                return ''
            let owner = self.find_class_owner(layout, member.value, true)
            if owner is not ClassLayout:
                return ''
            let method = owner.methods.get(member.value)
            if method is not ClassMethod or method.is_static or method.signature.generics.names.len() != 0:
                return ''
            if not self.can_access_class_member(owner, method.public, member, 'method'):
                return ''
            self.depend_on_class(layout)
            let signature = self.member_signature(kind, owner, method)
            if signatures.len() > 0:
                let first = signatures.get(0)
                if (signature.parameter_types != first.parameter_types or signature.return_type != first.return_type or
                    signature.effects != first.effects or signature.asynchronous != first.asynchronous):
                    self.error(anchor, 'E0382', 'Junction methods require compatible signatures')
                    return ''
            signatures.append(signature)
        let first = signatures.get(0)
        let supplied: list[int64] = []
        for argument in member.children:
            if argument.kind == 'SpreadExpression':
                return ''
            let index = argument.kind == 'NamedArgument' ? first.parameter_index(argument.value) : supplied.len()
            if index < 0 or index >= first.parameters.len():
                return ''
            supplied.append(index)
            if argument.kind == 'NamedArgument':
                for signature in signatures:
                    if signature.parameter_index(argument.value) < 0:
                        self.error(member.token, 'E0382', 'Junction methods require compatible parameter names')
                        return ''
        for index in 0..first.parameters.len():
            if supplied.contains(index):
                continue
            let parameter = first.parameters.get(index)
            if parameter.children.len() < 2:
                return ''
            for signature in signatures:
                let slot = signature.parameter_index(parameter.value)
                if slot < 0:
                    self.error(member.token, 'E0382', 'Junction methods require compatible parameter names')
                    return ''
                let current = signature.parameters.get(slot)
                if current.children.len() < 2 or not self.same_junction_default(parameter.children.get(1), current.children.get(1)):
                    self.error(member.token, 'E0382', 'Junction methods require identical defaults for omitted arguments')
                    return ''
        return classes.get(0)

    # A plain receiver combines peers of its own mode. Opposite modes
    # remain one nested operand. A nested receiver distributes over both.
    fn group_junction_arguments(self, receiver: string, routed: list[string]) -> None:
        if receiver == '' or routed.len() < 2:
            return
        for kind in self.records.arguments(receiver):
            if self.records.junction(kind):
                return
        let mode = self.records.base(receiver)
        for index in 1..routed.len():
            let kind = routed.get(index)
            if self.records.base(kind) != mode:
                routed.set(index, self.records.apply_type(mode, [kind]))

    # A request in the callee would suspend each distributed invocation.
    # Omitted arguments run once before the product and may still suspend.
    fn junction_effects_allowed(self, token: Token, requirements: list[string]) -> bool:
        let effects: list[string] = []
        for requirement in requirements:
            if requirement != 'Blocking':
                let catalog = self.exports.effect_catalog.get(requirement)
                effects.append(catalog is EffectOperations ? catalog.name : requirement)
        if effects.len() == 0:
            return true
        effects.sort()
        self.error(token, 'E0431', `A junction cannot call a function with effects for each member: it performs {', '.join(effects)}`,
                   help='Handle the effect inside the function, or keep the values in a list and loop over it')
        return false

    fn junction_method_defaults(self, node: Node, signature: Signature, bound: list[int64], receiver: bool) -> bool:
        if not self.junction_effects_allowed(node.token, signature.effects):
            return false
        let names: list[string] = []
        for parameter in signature.parameters:
            names.append(parameter.value)
        let subject = receiver ? 'Junction methods' : 'Distributed method calls'
        if not signature.class_callable or signature.class_constructor:
            subject := 'Distributed calls'
        for index in 0..bound.len():
            let parameter = signature.parameters.get(index)
            if bound.get(index) >= 0 or parameter.children.len() < 2:
                continue
            let value = parameter.children.get(1)
            if self.dependent_junction_default(value, ['self']):
                self.error(node.token, 'E0382', `{subject} cannot use receiver-dependent defaults`)
                return false
            if self.dependent_junction_default(value, names):
                self.error(node.token, 'E0382', `{subject} cannot use parameter-dependent defaults`)
                return false
        return true

    fn junction_member_type(self, node: Node, receiver: string, member: Node, depth: int64) -> string:
        if depth >= 32:
            self.skip(member.token)
            return ''
        if self.records.junction(receiver):
            let results: list[string] = []
            for child in self.records.arguments(receiver):
                let inferred = self.junction_member_type(node, child, member, depth + 1)
                if inferred == '':
                    return ''
                if self.records.holds_task(inferred):
                    return self.junction_task_error(member.token)
                results.append(inferred)
            return self.records.apply_type(self.records.base(receiver), results)
        let family = self.records.base(receiver)
        if (member.kind == 'CallExpression' and family in ['list', 'array', 'set', 'map', 'Matrix'] and
            mutates_collection(member.value) and (family != 'Matrix' or member.value != 'sort')):
            self.error(node.token, 'E0366', 'Cannot mutate frozen collection members of a junction')
            return ''
        let layout = self.classes.get(family)
        if layout is ClassLayout:
            return self.class_member(node, layout, member, -1, receiver_kind=receiver)
        let missing = self.unsupported
        let before = self.errors.len()
        let result = self.value_member(node, receiver, member, -1)
        if result == '' and self.errors.len() == before and family in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool']:
            self.unsupported := missing
            self.error(member.token, 'E0362', `Type '{family}' has no members`)
        return result

    fn junction_field_type(self, target: Node, receiver: string, member: Node, depth: int64) -> string:
        if depth >= 32:
            self.skip(member.token)
            return ''
        if self.records.junction(receiver):
            let fields: list[string] = []
            for child in self.records.arguments(receiver):
                let kind = self.junction_field_type(target, child, member, depth + 1)
                if kind == '':
                    return ''
                fields.append(kind)
            return self.records.apply_type(self.records.base(receiver), fields)
        if member.kind != 'ClassMemberAccess' or member.children.len() > 1:
            self.error(member.token, 'E0365', 'Junction field writes require field access')
            return ''
        let interface_layout = self.records.protocol_layout(receiver)
        if interface_layout is RecordLayout:
            let field = interface_layout.field(member.value)
            if field is not RecordField:
                let name = self.records.shown(self.records.base(receiver), source_types=true)
                self.error(target.token, 'E0362', `Unknown member '{member.value}' on '{name}'`)
                return ''
            let kind = self.records.substitute(field.kind, self.records.bindings(interface_layout, receiver))
            if member.children.len() == 1:
                return self.junction_field_type(target, kind, member.children.get(0), depth + 1)
            if not field.mutable:
                let category = receiver.starts_with('.row.') ? 'read-only row' : 'constant protocol'
                self.error(target.token, 'E0366', `Cannot assign to {category} field '{member.value}'`)
                return ''
            return kind
        let layout = self.classes.get(self.records.base(receiver))
        if layout is not ClassLayout:
            self.error(target.token, 'E0382', 'Nested junction field writes require class fields')
            return ''
        let owner = self.find_class_owner(layout, member.value, false)
        if owner is not ClassLayout:
            self.error(target.token, 'E0362', `Unknown member '{member.value}' on '{layout.node.value}'`)
            return ''
        let field = owner.fields.get(member.value)
        if field is not ClassField or not self.can_access_class_member(owner, field.public, member, 'attribute'):
            return ''
        self.depend_on_class(layout)
        let kind = self.projected_field(receiver, owner, field)
        if member.children.len() == 1:
            return self.junction_field_type(target, kind, member.children.get(0), depth + 1)
        if field.constant:
            self.error(target.token, 'E0366', `Cannot assign to constant member '{member.value}'`)
            return ''
        return kind

    fn place_junction_members(self, node: Node, source: string, target: string, anchor: Token) -> None:
        if source == target:
            return
        let requirement = self.records.protocol_layout(target)
        if requirement is RecordLayout:
            self.place_protocol(node, source, target, requirement, anchor)
            return
        let family = self.records.base(source)
        let destination_family = self.records.base(target)
        let members = self.records.arguments(source)
        let destinations = self.records.arguments(target)
        if family == 'Union':
            for member in members:
                self.place_junction_members(node, member, target, anchor)
            return
        if destination_family == 'Union':
            let selected = self.records.union_storage_member(source, target)
            if selected != '':
                self.place_junction_members(node, source, selected, anchor)
            return
        if destination_family == 'Option' and family != 'Option':
            if source != 'none':
                self.place_junction_members(node, source, destinations.get(0), anchor)
            return
        if destination_family == 'tuple...' and family in ['tuple', 'tuple...']:
            for member in members:
                self.place_junction_members(node, member, destinations.get(0), anchor)
            return
        if family != destination_family:
            return
        if self.records.junction(source):
            for member in members:
                for destination in destinations:
                    if (member != 'none' or destination == 'none') and self.records.junction_retype(member, destination):
                        self.place_junction_members(node, member, destination, anchor)
                        break
        else if family in ['tuple', 'Option', 'Result', 'map', 'list', 'array', 'set', 'Iterator'] and members.len() == destinations.len():
            for index in 0..members.len():
                self.place_junction_members(node, members.get(index), destinations.get(index), anchor)

    fn junction_write_accepts(self, node: Node, field: string, actual: string, operation: string) -> bool:
        if self.records.junction(field):
            for child in self.records.arguments(field):
                if not self.junction_write_accepts(node, child, actual, operation):
                    return false
            return true
        let value = node.children.get(1)
        if operation == ':=':
            if self.can_store(field, self.refinement_literal(value, field, actual), value):
                return true
        else:
            let payload = self.records.base(field) == 'Option' ? self.records.arguments(field).get(0) : field
            if not numeric_type(payload) or payload == 'complex':
                self.error(node.token, 'E0382', 'Compound assignment requires numeric junction fields')
                return false
            let token = Token { ...node.token, kind: operation, value: operation }
            let expression = Node('BinaryExpression', operation, token, node.children)
            if self.scalar_binary(expression, payload, actual, distributed=true) == '':
                return false
            if self.records.accepts(payload, actual):
                return true
        self.error(node.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(field)}`)
        return false

    fn junction_field_assignment(self, node: Node, target: Node, receiver: string, binding: int64) -> string:
        let member = target.children.get(target.kind == 'ReceiverMember' ? 1 : 0)
        let field = self.junction_field_type(target, receiver, member, 0)
        if field == '':
            return ''
        let value = node.children.get(1)
        let hint = self.homogeneous_number(field, 0)
        let actual = self.expression_type(value, hint)
        if actual != '' and floating_type(hint) and integer_type(actual):
            actual := self.adapt_junction_operand(value, actual, hint)
        if actual == '':
            return ''
        if self.records.junction(actual):
            self.error(node.token, 'E0382', 'Junction-valued assignment is not supported')
            return ''
        let spelling = node.token.kind
        let operation = spelling == ':=' ? spelling : spelling.slice(0, spelling.len() - 1)
        if not self.junction_write_accepts(node, field, actual, operation):
            return ''
        self.annotate(target, field, '@junction-write', receiver, binding_index=binding)
        return spelling == ':=' ? actual : field

    fn junction_callable_members(self, kind: string, members: list[string], depth: int64) -> bool:
        if depth >= 32:
            return false
        if self.records.junction(kind):
            for child in self.records.arguments(kind):
                if not self.junction_callable_members(child, members, depth + 1):
                    return false
            return true
        if not self.records.is_callable_kind(kind):
            return false
        members.append(kind)
        return true

    fn same_junction_default(self, left: Node, right: Node) -> bool:
        if left.kind != right.kind or left.value != right.value or left.children.len() != right.children.len():
            return false
        for index in 0..left.children.len():
            if not self.same_junction_default(left.children.get(index), right.children.get(index)):
                return false
        return true

    fn dependent_junction_default(self, value: Node, names: list[string]) -> bool:
        if value.kind in ['Identifier', 'ClassMemberAccess'] and names.contains(value.value):
            return true
        for child in value.children:
            if self.dependent_junction_default(child, names):
                return true
        return false

    fn junction_signature(self, member: string) -> Option[Signature]:
        let family = self.records.base(member)
        if not family.starts_with('fn:'):
            return None
        let name = family.slice(3, family.len()).split('!').get(0)
        let index = self.functions.get(name, -1)
        return index >= 0 ? self.signatures.get(index) : self.imported_functions.get(name)

    fn junction_callable_order(self, node: Node, members: list[string], arguments: list[Node],
                               count: int64, order: list[int64]) -> bool:
        let named = false
        for argument in arguments:
            if argument.kind == 'NamedArgument':
                named := true
        if not named and arguments.len() == count:
            for index in 0..count:
                order.append(index)
            return true
        let signatures: list[Signature] = []
        let names: list[string] = []
        for member in members:
            let routine = self.junction_signature(member)
            if routine is not Signature or routine.parameters.len() != count:
                if named:
                    if signatures.len() > 0:
                        self.error(node.token, 'E0382', 'Callable junction members require compatible parameter names')
                        return false
                    for child in arguments:
                        if child.kind == 'NamedArgument':
                            self.error(child.token, 'E0363', `Unknown argument '{child.value}'`)
                            return false
                self.error(node.token, 'E0306', `'{node.value}' expects {count} arguments, got {arguments.len()}`,
                           help=`Provide {count} arguments`)
                return false
            let current: list[string] = []
            for parameter in routine.parameters:
                current.append(parameter.value)
            if signatures.len() == 0:
                names := current
            else if named and names != current:
                self.error(node.token, 'E0382', 'Callable junction members require compatible parameter names')
                return false
            signatures.append(routine)
        let first = signatures.get(0)
        if not named:
            let defaults = false
            for parameter in first.parameters:
                if parameter.children.len() > 1:
                    defaults := true
            if not defaults:
                self.arity_error(node, first, arguments.len())
                return false
        let position: int64 = 0
        let named_seen = false
        for argument in arguments:
            let slot = position
            if argument.kind == 'NamedArgument':
                named_seen := true
                slot := -1
                for index in 0..names.len():
                    if names.get(index) == argument.value:
                        slot := index
                        break
                if slot < 0:
                    self.error(argument.token, 'E0363', `Unknown argument '{argument.value}'`)
                    return false
                if order.contains(slot):
                    self.error(argument.token, 'E0363', `Argument '{argument.value}' was provided more than once`)
                    return false
            else:
                if named_seen:
                    self.error(argument.token, 'E0363', 'Positional argument cannot follow named argument')
                    return false
                if slot >= count:
                    self.error(node.token, 'E0306', `Function expects at most {count} arguments`,
                               help=`Provide no more than {count} arguments`)
                    return false
                position += 1
            order.append(slot)
        for index in 0..count:
            if order.contains(index):
                continue
            let parameter = first.parameters.get(index)
            if parameter.children.len() < 2:
                self.error(node.token, 'E0306', `Missing required argument '{parameter.value}'`,
                           help=`Provide argument '{parameter.value}'`)
                return false
            let initializer = parameter.children.get(1)
            for routine in signatures:
                let other = routine.parameters.get(index)
                if other.children.len() < 2 or not self.same_junction_default(initializer, other.children.get(1)):
                    self.error(node.token, 'E0382', 'Callable junction members require identical defaults for omitted arguments')
                    return false
            if self.dependent_junction_default(initializer, names):
                self.error(node.token, 'E0382', 'Callable junctions cannot use parameter-dependent defaults')
                return false
            order.append(index)
        let slots: list[string] = []
        for slot in order:
            slots.append(string(slot))
        self.annotate(Node('JunctionOrder', node.value, node.token, []), members.get(0),
                      first.module_name, first.name, variant=','.join(slots))
        return true

    fn junction_callable(self, node: Node, kind: string, binding: int64) -> string:
        let members: list[string] = []
        if not self.junction_callable_members(kind, members, 0) or members.len() == 0:
            self.error(node.token, 'E0364', `'{node.value}' is not callable`)
            return ''
        for child in node.children:
            if child.kind == 'TypeArguments':
                self.error(node.token, 'E0382', 'Callable junctions do not accept type arguments')
                return ''
        let parameters = self.records.arguments(members.get(0))
        let count = parameters.len() - 1
        let returns = parameters.get(count)
        for member in members:
            if self.records.arguments(member) != parameters:
                self.error(node.token, 'E0382', 'Callable junction members require compatible signatures')
                return ''
            if self.records.base(returns) == 'Task':
                return self.junction_task_error(node.token)
            if not self.junction_effects_allowed(node.token, callable_effects(member)):
                return ''
            if not self.require_call_effects(callable_effects(member), node.token):
                return ''
        let arguments: list[Node] = []
        if not self.callable_operands(node, arguments):
            return ''
        let order: list[int64] = []
        if not self.junction_callable_order(node, members, arguments, count, order):
            return ''
        let distributed = [kind]
        let indices = ['0']
        for index in 0..arguments.len():
            let argument = collection_argument(arguments.get(index))
            if argument.kind in ['SpreadExpression', 'TypeArguments']:
                self.skip(argument.token)
                return ''
            let slot = order.get(index)
            let wanted = parameters.get(slot)
            let actual = self.expression_type(argument, wanted)
            if actual == '':
                return ''
            let distribute = self.records.junction(actual) and not self.records.takes_junction(wanted, actual) and wanted != 'bool'
            let fits = distribute ? self.junction_argument_fits(wanted, actual, argument, 0) : self.can_store(wanted, actual, argument)
            if not fits:
                let first = self.junction_signature(members.get(0))
                let name = first is Signature and first.parameters.len() == count ? first.parameters.get(slot).value : string(slot)
                let shown = self.records.shown(wanted, source_types=true)
                let given = self.records.shown(actual, source_types=true)
                self.error(argument.token, 'E0307', `Argument {slot + 1} expects {shown}, got {given}`,
                           note=`Parameter '{name}' is declared as {shown}`, help=`Pass a value of type {shown}`)
                return ''
            if distribute:
                distributed.append(actual)
                indices.append(string(index + 1))
        let result = self.junction_call_result(distributed, returns, 0)
        if result == '':
            self.skip(node.token)
        self.annotate(node, result, '@junction-callable', kind, binding_index=binding, variant=','.join(indices))
        return result

    fn indexed_value_call(self, node: Node, target: Node, arguments: list[Node]) -> string:
        let kind = self.expression_type(target)
        if kind == '':
            return ''
        let members: list[string] = []
        if not self.records.junction(kind) or not self.junction_callable_members(kind, members, 0):
            self.error(node.token, 'E0364', 'Indexed call requires a callable junction')
            return ''
        return self.junction_callable(Node(node.kind, node.value, node.token, arguments), kind, -1)

    fn indexed_call(self, node: Node, expected: string) -> string:
        let target = node.children.get(node.children.len() - 1)
        if target.kind != 'IndexExpression':
            self.skip(node.token)
            return ''
        let callee = target.children.get(0)
        let index = target.children.get(1)
        let lexical = callee.kind == 'Identifier' ? self.lookup(callee.value) : -1
        let routine = self.local_functions.get(lexical)
        let arguments: list[Node] = []
        for position in 0..(node.children.len() - 1):
            arguments.append(node.children.get(position))
        let written = self.bracket_type(index)
        if (callee.kind != 'Identifier' or written is not Node or
                lexical >= 0 and routine is not Signature):
            return self.indexed_value_call(node, target, arguments)
        let index_in_module = lexical >= 0 ? -1 : self.functions.get(callee.value, -1)
        let signature = routine is Signature ? routine :
            index_in_module < 0 ? self.imported_functions.get(callee.value) : self.signatures.get(index_in_module)
        let pointer = lexical < 0 and callee.value == 'ptr' and self.builtin_pointer_name()
        let class_name = signature is None ? self.records.class_types.get(callee.value, '') : ''
        let layout = self.classes.get(class_name)
        if (not pointer and (signature is not Signature or signature.generics.names.len() == 0) and
            (layout is not ClassLayout or layout.generics.names.len() == 0)):
            return self.indexed_value_call(node, target, arguments)
        # A bare bracket name was kept as an index by the parser. The callee
        # symbol tells us that this name belongs to the type namespace.
        if written is not Node:
            return ''
        arguments.append(Node('TypeArguments', '', callee.token, [written]))
        if pointer:
            return self.pointer_constructor(Node('CallExpression', callee.value, node.token, arguments), origin=node)
        let call = Node('CallExpression', callee.value, callee.token, arguments)
        if layout is ClassLayout:
            return self.construct_class(call, layout, expected, origin=node)
        if signature is Signature:
            self.track_blocking_call(node, signature)
            if index_in_module >= 0:
                self.statics.depend(`function:{signature.name}`)
            let inferred = self.call_signature(call, signature, expected, origin=node)
            if routine is Signature:
                self.annotate(node, inferred, '@local-function', binding_index=lexical, variant=self.local_generic_owner)
            else:
                self.annotate(node, inferred, signature.module_name, signature.name)
            return inferred
        return ''

    fn indexed_junction_field(self, member: Node, kind: string) -> string:
        # The parser keeps receiver.field[index](...) as an apparent generic
        # method call when the subscript is a single identifier.
        if member.children.len() == 0:
            self.skip(member.token)
            return ''
        let last = member.children.len() - 1
        let types = member.children.get(last)
        if types.kind != 'TypeArguments' or types.children.len() != 1:
            self.error(member.token, 'E0382', 'Callable junctions do not accept type arguments')
            return ''
        let index = types.children.get(0)
        if index.kind != 'TypeAnnotation' or index.children.len() != 0 or index.token.kind != 'IDENTIFIER':
            self.error(index.token, 'E0382', 'Callable junctions do not accept type arguments')
            return ''
        let position = self.expression_type(junction_field_index(index))
        if position == '':
            return ''
        if not integer_type(position):
            self.error(index.token, 'E0300', 'Junction index must be an integer')
            return ''
        let arguments: list[Node] = []
        for i in 0..last:
            arguments.append(member.children.get(i))
        return self.junction_callable(Node(member.kind, member.value, member.token, arguments), kind, -1)
