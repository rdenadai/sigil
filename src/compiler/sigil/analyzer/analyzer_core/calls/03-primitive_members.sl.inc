    fn default_help(self, reason: string) -> string:
        if reason.ends_with('without an end'):
            return 'Give one of the fields a default, or make it an `Option`'
        if reason.ends_with('has no static method \'default\''):
            return 'Add `@derive(Default)` to the class, or declare `static fn default() -> Self`'
        return ''

    fn aggregate_static_member(self, node: Node, expected: string, origin: Option[Node] = None) -> string:
        let member = node.children.get(0)
        let type_name = node.token.kind in ['ARRAY', 'LIST', 'TUPLE', 'SET', 'MAP'] ? node.token.kind : node.value
        let declared = Node('TypeAnnotation', type_name, node.token, node.children.get(1).children)
        let kind = self.annotation(declared)
        if kind == '':
            return ''
        if member.value != 'default':
            self.error(member.token, 'E0362', `The type '{self.records.shown(kind, source_types=true)}' has no static method '{member.value}'`)
            return ''
        if member.kind != 'CallExpression':
            self.skip(member.token)
            return ''
        let layout = self.records.get(kind)
        if layout is RecordLayout and layout.static_methods.get('default') is None:
            return self.missing_record_default(member, layout)
        let problem = self.derived_default_problem(kind, {})
        if problem != '':
            let help = self.records.base(kind) == 'Matrix' ? 'Use `matrix.zeros([rows, columns])`' : self.default_help(problem)
            self.error(member.token, 'E0362', `The type '{self.records.shown(kind, source_types=true)}' has no 'default'`, note=problem, help=help)
            return ''
        let signature = Signature('default', member.token, [], [], kind, [], self.empty_generics)
        let actual = self.call_signature(member, signature, expected)
        self.annotate(origin ?? node, actual, '@aggregate-default')
        return actual

    fn missing_record_default(self, member: Node, layout: RecordLayout) -> string:
        let name = layout.source_name
        self.error(member.token, 'E0362', `The type '{name}' has no 'default'`,
                   note=`The record '{name}' does not derive it`, help=''.join(['Add `@derive(Default)` to ', `'{name}'`]))
        return ''

    fn provided_arithmetic_member(self, node: Node, member: Node, kind: string, binding: int64, expected: string) -> string:
        let unary = member.value == 'negate'
        if unary and kind == 'byte' or member.value == 'divide' and integer_type(kind):
            self.error(member.token, 'E0362', `Type '{kind}' has no member '{member.value}'`)
            return ''
        let parameter = Node('Parameter', 'other', member.token, [Node('TypeAnnotation', kind, member.token, [])])
        let signature = Signature(member.value, member.token, unary ? [] : [parameter], unary ? [] : [kind],
                                  kind, [], self.empty_generics)
        let actual = self.call_signature(member, signature, expected)
        self.annotate(member, actual, '@provided-arithmetic')
        self.annotate(node, actual, binding_index=binding)
        return actual

    fn primitive_static_member(self, node: Node, kind: string, expected: string) -> string:
        let member = node.children.get(0)
        let name = member.value
        if name == 'from_json':
            let library = self.modules.get(JSON_MODULE)
            if library is ModuleExports:
                let reader = library.proof_functions.get(self.records.builtin_json_reader(kind))
                if reader is Signature:
                    self.import_signature_types(reader, library.layouts)
                    if member.kind == 'CallExpression':
                        let result = self.call_signature(member, reader, expected)
                        self.annotate(member, result, JSON_MODULE, reader.name)
                        self.annotate(node, result, JSON_MODULE, reader.name)
                        return result
                    if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
                        return self.named_function_value(node, reader)
        if name not in ['default', 'parse', 'lowest', 'highest']:
            self.error(member.token, 'E0362', `The type '{kind}' has no static method '{name}'`)
            return ''
        if kind == 'complex' and name not in ['default', 'parse'] or name in ['lowest', 'highest'] and kind in ['bool', 'string']:
            self.error(member.token, 'E0362', `The type '{kind}' has no '{name}'`)
            return ''
        let parsing = name == 'parse'
        let parameter = Node('Parameter', 'text', member.token, [Node('TypeAnnotation', 'STRING', member.token, [])])
        let parameters = parsing ? [parameter] : []
        let kinds = parsing ? ['string'] : []
        let result = parsing ? self.records.apply_type('Result', [kind, 'string']) : kind
        if member.kind != 'CallExpression':
            if member.kind != 'ClassMemberAccess' or member.children.len() != 0:
                self.skip(member.token)
                return ''
            let callable_kind = self.records.apply_type('Callable', [...kinds, result])
            self.method_value_reads.set(purity_site(node), member.value)
            self.annotate(node, callable_kind, '@primitive-method-value', kind)
            return callable_kind
        let signature = Signature(name, member.token, parameters, kinds, result, [], self.empty_generics)
        let actual = self.call_signature(member, signature, expected)
        self.annotate(member, actual, '@primitive-static', kind)
        self.annotate(node, actual, '@primitive-static', kind)
        return actual

    # A generic body may use the base representation of a refinement.
    # Constructing a value there must not silently skip its predicate.
    fn static_value_bounds(self, signature: Signature, bindings: map[string, string], token: Token) -> bool:
        for name in signature.generics.names:
            let actual = bindings.get(`${name}`, '')
            if actual == '' or actual.contains('$'):
                continue
            for bound in signature.generics.bounds.get(name, []):
                let requirement = self.records.protocol_layout(self.records.substitute(bound, bindings))
                if requirement is not RecordLayout:
                    continue
                let refined = self.records.refinements.get(actual)
                let shown = self.records.shown(actual, source_types=true)
                let message = `Type '{shown}' does not conform to protocol '{requirement.source_name}'`
                if refined is RefinementLayout:
                    let raw = refinement_storage(actual)
                    for method in requirement.methods.values():
                        let operation = method.signature.name
                        if not method.is_static:
                            continue
                        if operation in ['parse', 'lowest', 'highest']:
                            let help = operation == 'parse' ? ''.join(['Call `', shown, '.parse(text)` where the type is known']) : `Use {raw}`
                            self.error(token, 'E0304', message, note=`Generic code for '{shown}' is that of {raw}, which does not check the condition`, help=help)
                            return false
                        if operation == 'default' and not refined.has_default:
                            self.error(token, 'E0304', message, note=refined.default_reason)
                            return false
                if requirement.name != CORE_DEFAULT:
                    continue
                let layout = self.records.get(actual)
                if layout is RecordLayout and layout.static_methods.get('default') is None:
                    self.error(token, 'E0304', `Record '{layout.source_name}' cannot conform to protocol 'Default' with methods`,
                               note=`The record '{layout.source_name}' does not derive it`,
                               help=''.join(['Add `@derive(Default)` to \'', layout.source_name, '\'']))
                    return false
                let owner = self.classes.get(self.records.base(actual))
                if owner is ClassLayout and self.find_class_owner(owner, 'default', true) is None:
                    self.error(token, 'E0304', 'Protocol \'Default\' requires method \'default\'',
                               help=''.join(['Declare `static fn default() -> Self` in \'', owner.node.value, '\'']))
                    return false
                if owner is ClassLayout and owner.methods.get('default') is ClassMethod:
                    let problem = self.derived_default_problem(actual, {})
                    if problem != '':
                        let advice = problem.ends_with('has no static method \'default\'') ?
                            'Add `@derive(Default)` to the class, or declare `static fn default() -> Self`' : ''
                        self.error(token, 'E0304', `'{shown}' has no 'default'`, note=problem, help=advice)
                        return false
        return true
