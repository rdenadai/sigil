    fn purity_annotations_needed(self, nodes: list[Node]) -> bool:
        if self.module_name != '$entry':
            return self.module_name != ''
        for unit in self.modules.values():
            if unit.pending_purity:
                return true
            for signature in unit.functions.values():
                for parameter in signature.parameter_types:
                    if parameter.contains('PureCallable['):
                        return true
            for layout in unit.layouts.protocols.values():
                for method in layout.methods.values():
                    if method.signature.pure:
                        return true
        for parsed in nodes:
            let node = self.unwrap_derived(parsed)
            let declaration = node.kind == 'ExportDeclaration' and node.value == 'declaration' ? node.children.get(0) : node
            if declaration.kind == 'RefinementDeclaration':
                return true
            if declaration.kind == 'TestDeclaration' and declaration.children.len() > 1:
                return true
            if self.needs_proof_annotations(declaration):
                return true
        return false

    fn has_pure_signature(self, node: Node) -> bool:
        if node.kind != 'FunctionDeclaration' or node.children.len() < 5 or node.children.get(0).kind != 'Parameters':
            return false
        if node.children.get(0).value in ['+pure+', '+pure+lemma', 'async+pure+']:
            return true
        let effects = node.children.get(4)
        return effects.value == 'explicit' and effects.children.len() == 0

    fn publish_purity(self, nodes: list[Node]) -> None:
        if not self.capture_purity and not self.capture_types:
            return
        for signature in self.signatures:
            self.exports.proof_functions.set(signature.name, signature)
        self.exports.comptime_imports := self.imported_functions
        self.exports.comptime_values := self.imported_values
        self.exports.comptime_paths := self.module_paths
        for node in nodes:
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration', 'DestructuringDeclaration', 'TestDeclaration']:
                self.exports.proof_initializers.append(node)
        self.exports.proof_bindings := self.bindings
        self.exports.proof_annotations := self.annotations
        self.exports.proof_specializations := self.specialized_calls

    fn initial_purity(self, signature: Signature, scope: string, fields: map[string, string]) -> Option[PurityFailure]:
        return prove_pure(signature, scope, fields, self.signatures, self.functions, self.bindings,
                          self.records, self.module_name, self.text_evaluations)

    pub fn can_mark_pure(self, signature: Signature, scope: string, fields: map[string, string]) -> bool:
        if (signature.pure or signature.asynchronous or signature.blocking or signature.effects.len() != 0 or
            signature.generator_element != '' or signature.native_intrinsic != '' or signature.finish_parameter != ''):
            return false
        let proof = self.initial_purity(signature, scope, fields)
        if proof is not PurityFailure:
            return true
        return proof.description == '' and prove_local_purity(signature, self.module_name, self.exports, self.modules) is None

    fn check_purity(self, signature: Signature, scope: string, fields: map[string, string], owner: string = '') -> None:
        let original = self.initial_purity(signature, scope, fields)
        if original is not PurityFailure:
            return
        let failure = original.description == '' ? prove_local_purity(signature, self.module_name, self.exports, self.modules, owner=owner) : original
        if failure is PurityFailure and failure.code == 'E0392' and not signature.proof_only:
            self.pending_reads.append(PendingRead(signature, owner, failure))
            self.exports.pending_purity := true
            return
        self.report_purity(signature, failure, original.token)

    pub fn report_module_reads(self) -> None:
        if self.pending_reads.len() > 0:
            resolve_module_reads(self.pending_reads, self.module_name, self.exports, self.modules)
            for read in self.pending_reads:
                let callback = read.callback
                if callback is Token:
                    let reason = read.result
                    if reason is PurityFailure:
                        let name = read.callback_name
                        let why = 'A pure function is needed because the type that receives it ends with `& {}`'
                        let note = `See line {reason.token.line}. {why}`
                        self.error(callback, 'E0393', `{name} is not pure: it {reason.description}`, note=note)
                else:
                    self.report_purity(read.signature, read.result, read.previous.token)

    fn report_purity(self, signature: Signature, failure: Option[PurityFailure], at: Token) -> None:
        if failure is PurityFailure:
            let subject = signature.proof_only ? `The lemma '{signature.name}' is only a proof, but it` : `'{signature.name}' is declared pure but`
            if signature.name.starts_with('<lambda:'):
                subject := 'The lambda is declared pure but'
            if failure.description == '':
                self.skip(at)
            else if signature.proof_only:
                self.error(failure.token, failure.code == '' ? 'E0390' : failure.code, `{subject} {failure.description}`,
                           note=failure.note, help='Remove the statement: no program runs a lemma')
            else if failure.code == 'E0392':
                self.error(failure.token, failure.code, `{subject} {failure.description}`, note=failure.note,
                           help=failure.copied ? 'Pass the value as an argument, or change a copy of it where it changes' :
                           'Pass the value as an argument, or make the variable a `const`')
            else if failure.code == 'E0391':
                let change = (failure.help != '' ? failure.help :
                             'Change a copy that has a name of its own, or finish the changes of a new object before you store it')
                self.error(failure.token, failure.code, `{subject} {failure.description}`,
                           note=failure.note, help=''.join([change, ', or drop `pure`']))
            else:
                let help = failure.help == '' ? 'Remove the statement' : failure.help
                self.error(failure.token, 'E0390', `{subject} {failure.description}`,
                           note=failure.note, help=''.join([help, ', or drop `pure`']))

    fn check_purity_promises(self) -> None:
        for signature in self.local_functions.values():
            if signature.pure:
                self.check_purity(signature, signature.name, {})
        for signature in self.signatures:
            if signature.pure and signature.native_intrinsic == '':
                self.check_purity(signature, signature.name, {})
        for layout in self.class_order:
            let fields: map[string, string] = {}
            for name in layout.fields.keys():
                let field = layout.fields.get(name)
                if field is ClassField:
                    fields.set(name, field.kind)
            self.validate_inherited_pure_dispatch(layout)
            for name in layout.methods.keys():
                let method = layout.methods.get(name)
                if method is not ClassMethod:
                    continue
                if name != 'new' and not method.signature.pure:
                    # The nearest override may itself omit the modifier. The
                    # promise still applies to every concrete implementation.
                    for index in 1..layout.order.len():
                        let inherited = self.classes.get(layout.order.get(index))
                        if inherited is not ClassLayout:
                            continue
                        let base = inherited.methods.get(name)
                        if base is ClassMethod and base.signature.pure:
                            self.check_pure_override(layout, method, inherited, name, fields)
                            break
                if method.signature.pure and not method.is_abstract:
                    self.check_purity(method.signature, `{layout.node.value}.{name}`, fields, owner=layout.name)

    fn check_pure_override(self, layout: ClassLayout, method: ClassMethod, inherited: ClassLayout,
                           name: string, fields: map[string, string], receiver: Option[ClassLayout] = None) -> None:
        let routine = method.signature
        let at = receiver is ClassLayout ? receiver.node.token : method.node.token
        if method.is_static:
            return
        let home = layout.module_name == self.module_name ? self.exports : self.modules.get(layout.module_name)
        if (home is not ModuleExports or method.is_abstract or routine.asynchronous or routine.blocking or
            routine.effects.len() != 0 or routine.generator_element != ''):
            self.skip(at)
            return
        let subject = `{layout.node.value}.{name}`
        let quick = (layout.module_name == self.module_name and routine.generics.names.len() == 0 ?
                     self.initial_purity(routine, subject, fields) : PurityFailure { token: routine.token })
        let failure = (quick is PurityFailure and quick.description == '' ?
                       prove_local_purity(routine, layout.module_name, home, self.modules, owner=layout.name,
                                          checking_override=true) : quick)
        if failure is PurityFailure:
            if failure.description == '':
                self.skip(at)
                return
            let reason = `A pure function is needed because '{inherited.node.value}.{name}' is declared pure`
            let note = layout.module_name == self.module_name ? `See line {failure.token.line}. {reason}` : reason
            let start = (receiver is ClassLayout ? `'{receiver.node.value}' takes '{name}' from '{layout.node.value}', which is not pure` :
                         `'{subject}' overrides a pure method but is not pure`)
            let help = ''
            if failure.code == 'E0393':
                help := ''.join([`Declare '{subject}' with `, '`pure fn`', `, so that the type of '{failure.reason}' is checked where the program gives it`])
            self.error(at, 'E0393', `{start}: it {failure.description}`, note=note, help=help)

    fn check_pure_callbacks(self) -> None:
        for callback in self.pure_bound_callbacks:
            self.check_bound_callback(callback)
        # Include all named functions reachable through a write. A later
        # assignment can reach this call on the next pass through a loop.
        for index, token in self.pure_aliases:
            if self.unresolved_writes.contains(index):
                self.skip(token)
            let name = self.bindings.get(index).name
            self.callback_labels.set(`{token.line}:{token.column}`, name)
            for written in self.callable_writes.get(index, []):
                self.pure_callbacks.append(FunctionReference(written, token))
        for reference in self.pure_callbacks:
            let routine = reference.target
            if routine.pure and routine.name.starts_with('<lambda:'):
                self.check_purity(routine, routine.name, {})
                continue
            let name = routine.name.starts_with('<lambda:') ? 'This function' : `'{routine.name}'`
            if routine.name.starts_with('.decorator.') and routine.name.ends_with('.original'):
                let parts = routine.name.split('.')
                if parts.len() == 6:
                    let original = parts.get(4)
                    name := `'{original}'`
            let label = self.callback_labels.get(`{reference.token.line}:{reference.token.column}`)
            if label is string:
                name := `'{label}'`
            let note = 'A pure function is needed because the type that receives it ends with `& {}`'
            if routine.blocking:
                self.error(reference.token, 'E0393', `{name} is not pure: it can block`, note=note)
                continue
            if (routine.asynchronous or routine.effects.len() != 0 or routine.generator_element != '' or
                routine.finish_parameter != '' or routine.c_import_name != ''):
                self.skip(reference.token)
                continue
            if routine.pure:
                continue
            let address = routine.module_name
            let home = address == self.module_name ? self.exports : self.modules.get(address)
            if home is not ModuleExports or routine.native_intrinsic != '':
                self.skip(reference.token)
                continue
            let quick = address == self.module_name ? self.initial_purity(routine, routine.name, {}) : PurityFailure { token: routine.token }
            let failure = quick is PurityFailure and quick.description == '' ? prove_local_purity(routine, address, home, self.modules) : quick
            if failure is PurityFailure:
                if failure.code == 'E0392' and address == self.module_name:
                    let read = PendingRead(routine, '', failure)
                    read.callback := reference.token
                    read.callback_name := name
                    self.pending_reads.append(read)
                    self.exports.pending_purity := true
                else if failure.description == '':
                    self.skip(reference.token)
                else:
                    let where = address == self.module_name ? `See line {failure.token.line}. ` : ''
                    self.error(reference.token, 'E0393', `{name} is not pure: it {failure.description}`, note=`{where}{note}`)

    # A compiler-provided witness visits every object inside the value.
    # For equality of sets and maps that includes hashing their keys again.
    fn check_provided_purity(self, placement: ProtocolPlacement, required: RecordLayout) -> None:
        for name, method in required.methods:
            if not method.signature.pure:
                continue
            let label = match name:
                'to_string' => 'text'
                'equals' => `'=='`
                'hash' => 'hash'
                'compare' => 'order'
                'clone' => 'copy'
                _ => ''
            if label == '':
                self.skip(placement.token)
                return
            let failure = prove_operation_purity(placement.concrete, name, placement.token,
                                                 self.module_name, self.exports, self.modules)
            if failure is not PurityFailure:
                continue
            if failure.description == '':
                self.skip(placement.token)
                return
            let actual = self.records.shown(placement.concrete, source_types=true)
            let subject = `'{actual}' does not fit '{required.source_name}': its {label} is not pure`
            let note = `A pure function is needed because the protocol declares '{name}' pure`
            self.error(placement.token, 'E0393', `{subject}: {failure.action}`, note=note)

    fn check_pure_protocol_dispatch(self) -> None:
        for use in self.bound_checks:
            for parameter, bounds in use.generics.bounds:
                let kind = use.bindings.get(`${parameter}`, '')
                if kind == '' or kind.starts_with('$'):
                    continue
                let names: list[string] = []
                for bound in bounds:
                    names.append(self.records.shown(bound, source_types=true))
                for bound in bounds:
                    let required = self.records.protocol_layout(bound)
                    if required is not RecordLayout:
                        continue
                    for method in required.methods.values():
                        if method.signature.pure:
                            let placement = ProtocolPlacement(kind, bound, use.active, use.token)
                            placement.display := ' & '.join(names)
                            self.pure_protocol_placements.append(placement)
                            break
        for placement in self.pure_protocol_placements:
            let required = self.records.protocol_layout(placement.requirement)
            let base = self.classes.get(self.records.base(placement.concrete))
            if required is not RecordLayout:
                self.skip(placement.token)
                continue
            if base is not ClassLayout:
                self.check_provided_purity(placement, required)
                continue
            let checked: set[string] = {}
            for instance in self.pure_dispatch_targets(base):
                if instance.is_abstract:
                    continue
                if instance.generics.names.len() != 0 and instance.name != base.name:
                    self.skip(placement.token)
                    break
                for name, requirement in required.methods:
                    if not requirement.signature.pure:
                        continue
                    if requirement.is_static and instance.name != base.name:
                        continue
                    let owner = self.find_class_owner(instance, name, method=true)
                    if owner is not ClassLayout:
                        self.skip(placement.token)
                        break
                    let home = owner.module_name == self.module_name ? self.exports : self.modules.get(owner.module_name)
                    let implementation = owner.methods.get(name)
                    if implementation is not ClassMethod or home is not ModuleExports:
                        self.skip(placement.token)
                        break
                    if not checked.add(`{owner.name}.{name}`):
                        continue
                    let projected = self.records.class_as(placement.concrete, owner.name)
                    let types = self.records.class_bindings(projected)
                    if owner.generics.names.len() != types.len():
                        self.skip(placement.token)
                        break
                    let failure = prove_local_purity(implementation.signature, owner.module_name, home,
                                                       self.modules, owner=owner.name, supplied=implementation.signature.parameters.len(),
                                                       types=types)
                    if failure is not PurityFailure:
                        continue
                    if failure.description == '':
                        self.skip(placement.token)
                    else:
                        let display = placement.display == '' ? required.source_name : placement.display
                        let subject = `'{base.node.value}' does not fit '{display}': '{owner.node.value}.{name}' is not pure`
                        let note = self.witness_note(owner, home, name, failure)
                        self.error(placement.token, 'E0393', `{subject}: it {failure.description}`, note=note)
                    break

    fn strip_finishes(self, node: Node) -> Node:
        if node.kind == 'ClassDeclaration':
            let contents: list[Node] = []
            for item in node.children:
                if item.kind == 'FinishingMethod':
                    let member = item.children.get(0)
                    let modifiers = member.children.get(0)
                    let function_node = member.children.get(1)
                    contents.append(Node(member.kind, member.value, member.token,
                                         [modifiers, function_node, Node('FinishingReceiver', '', item.token, [])]))
                else:
                    contents.append(item)
            return Node(node.kind, node.value, node.token, contents)
        if node.kind != 'FinishesAttribute':
            return node
        let subject = node.children.get(1)
        if subject.kind == 'ExportDeclaration':
            self.skip(node.token)
            return node
        self.finish_parameters.set(subject.value, node.children.get(0).children.get(0).value)
        return subject

    fn check_owned_body(self, signature: Signature, scope: string) -> None:
        let result = analyze_owned_body(signature, self.bindings, self.signatures, self.records, scope,
                                        not self.imported_name('clone') and self.lookup('clone') < 0, self.member_receivers,
                                        self.ownership_iterators, self.effect_catalog, self.distributed_calls,
                                        self.imported_functions, self.module_paths, self.modules)
        let issue = result.issue
        let unsupported = result.unsupported
        if issue is AnalysisIssue:
            self.errors.append(issue)
        else if unsupported is Token:
            self.skip(unsupported)
        for issue in result.additional:
            self.errors.append(issue)

    fn check_owned_bodies(self) -> None:
        for signature in self.signatures:
            self.check_owned_body(signature, signature.name)
        for layout in self.class_order:
            for name in layout.methods.keys():
                let method = layout.methods.get(name)
                if method is ClassMethod:
                    self.check_owned_body(method.signature, `{layout.node.value}.{name}`)

    fn check_class_collection_fields(self, layout: ClassLayout) -> None:
        for member in layout.node.children:
            if member.kind == 'ClassAttribute' and member.children.get(0).kind == 'TypeAnnotation':
                let field = layout.fields.get(member.value)
                if field is ClassField:
                    let _ = self.checked_collection(field.kind, member.children.get(0).token)

    fn check_hash_method(self, layout: ClassLayout) -> None:
        let hash_owner = self.records.root_method(layout.self_kind, 'hash')
        if hash_owner is not ClassLayout or hash_owner.name != layout.name or not self.records.has_core_method(layout.self_kind, 'hash'):
            return
        let hash_method = layout.methods.get('hash')
        if hash_method is not ClassMethod:
            return
        let equality = self.records.root_method(layout.self_kind, 'equals')
        if equality is ClassLayout and self.records.has_core_method(layout.self_kind, 'equals'):
            if equality.name == layout.name:
                return
            let base = equality.node.value
            let name = layout.node.value
            self.error(hash_method.node.token, 'E0377', `Class '{name}' declares 'hash', and '{base}', which declares 'equals', has none`,
                note=`A set of '{base}' would hash an object of '{name}' without this method`,
                help=''.join(['Declare `fn hash(self) -> int64` in ', `'{base}', beside 'equals'`]))
            return
        let name = layout.node.value
        let note = equality is ClassLayout ? `'{equality.node.value}.equals' does not have the signature that the built-in operation calls` : ''
        self.error(hash_method.node.token, 'E0377', `Class '{name}' has 'hash' and no 'equals'`, note=note,
            help='Declare `fn equals(self, other: Self) -> bool` too, or give \'hash\' another name')

    fn check_finish_overrides(self, layout: ClassLayout) -> None:
        for name in layout.methods.keys():
            let method = layout.methods.get(name)
            if method is not ClassMethod or method.signature.finish_parameter == '':
                continue
            let has_parent = false
            let inherited_finisher = false
            for index in 1..layout.order.len():
                let ancestor = self.classes.get(layout.order.get(index))
                if ancestor is ClassLayout:
                    let previous = ancestor.methods.get(name)
                    if previous is ClassMethod:
                        has_parent := true
                        inherited_finisher := inherited_finisher or previous.signature.finish_parameter != ''
            if has_parent and not inherited_finisher:
                self.error(method.node.token, 'E0377', `Override '{name}' has @finishes, and the method that it replaces does not`,
                           help=`Mark '{name}' in the base class; every override then ends the object`)

    fn assert_comparison(self, node: Node) -> string:
        let name = node.value
        let operands: list[Node] = []
        for part in node.children:
            if part.kind != 'SourceEnd':
                operands.append(part)
        if (operands.len() != 2 or operands.get(0).kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or
            operands.get(1).kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']):
            self.error(node.token, 'E0306', `{name} expects two positional arguments: actual and expected`)
            return ''
        let operator = name == 'assert_eq' ? '==' : '!='
        let token = Token { ...node.token, kind: operator, value: operator }
        let comparison = Node('LogicalExpression', operator, token, operands)
        let result = self.binary_type(comparison)
        if result == '':
            return ''
        if result != 'bool':
            self.error(node.token, 'E0300', `{name} requires operands that compare to bool, got {self.records.shown(result)}`)
            return ''
        self.annotate(node, 'none', '@assert-comparison', operator)
        return 'none'

    fn assertion_pattern(self, node: Node) -> string:
        if self.lookup(node.value) >= 0 or self.functions.contains(node.value) or self.imported_functions.contains(node.value):
            self.error(node.token, 'E0360', 'assert_matches is a builtin that takes a pattern; rename the program\'s function')
            return ''
        let kind = self.expression_type(node.children.get(0))
        if kind == '':
            return ''
        let old = self.asserting_pattern
        self.asserting_pattern := node.token
        let valid = self.check_pattern(node.children.get(1), kind, PatternBindings())
        self.asserting_pattern := old
        return valid ? 'none' : ''

    fn missing_test_generator(self, kind: string) -> string:
        if kind.starts_with('.refined.'):
            return self.missing_test_generator(refinement_storage(kind)) == '' ? '' : kind
        if kind == JSON_TYPE:
            return ''
        if kind in ['none', 'bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']:
            return ''
        let family = self.records.base(kind)
        if family not in ['array', 'list', 'map', 'set', 'tuple', 'tuple...', 'Option', 'Result', 'Union']:
            return kind
        let parts = self.records.arguments(kind)
        for index in 0..(family == 'array' ? 1 : parts.len()):
            let missing = self.missing_test_generator(parts.get(index))
            if missing != '':
                return missing
        return ''

    fn test_awaits(self, body: list[Node]) -> bool:
        let builtin_spawn = self.functions.get('spawn') is None and self.imported_functions.get('spawn') is None and self.module_names.get('spawn') is None
        let pending: list[Node] = []
        for child in body:
            pending.append(child)
        loop pending.len() > 0:
            let node = pending.pop()
            if node is not Node or node.kind in ['FunctionDeclaration', 'LambdaExpression']:
                continue
            if node.kind == 'AwaitExpression' or builtin_spawn and node.kind == 'CallExpression' and node.value == 'spawn':
                return true
            let children = node.children
            if node.kind == 'ReceiverMember':
                pending.append(children.get(0))
                let selector = children.get(1)
                children := selector.kind == 'CallExpression' ? selector.children : [selector]
            else if node.kind == 'ClassMemberAccess' and children.len() != 0:
                let selector = children.get(0)
                if selector.kind == 'CallExpression':
                    children := selector.children
            for child in children:
                pending.append(child)
        return false

    fn analyze_test(self, declaration: Node) -> None:
        let routine = declaration.children.get(0)
        if self.tests.get(routine.value) is not None:
            self.error(declaration.token, 'E0360', `Duplicate test name '{declaration.value}'`)
            return
        let parameters = routine.children.get(0).children
        let kinds: list[string] = []
        let generators: map[string, Node] = {}
        for index in 1..declaration.children.len():
            let written = declaration.children.get(index)
            generators.set(written.value, written.children.get(0))
        for parameter in parameters:
            let kind = self.annotation(parameter.children.get(0))
            if kind == '':
                return
            let missing = generators.get(parameter.value) is None ? self.missing_test_generator(kind) : ''
            if missing != '':
                let name = parameter.value
                self.error(declaration.token, 'E0396', `Test parameter '{name}' has no builtin generator for '{self.records.shown(missing)}'`,
                    help=''.join([`Name a generator, as in `, '`', `{name}: {self.records.shown(kind)} from values()`, '`',
                        ', where `values` draws with std.language.testing.Draw']))
                return
            kinds.append(kind)
        let body = routine.children.get(2).children
        let asynchronous = self.test_awaits(body)
        let returns = asynchronous ? self.records.apply_type('Task', ['none']) : 'none'
        let signature = Signature(routine.value, declaration.token, parameters, kinds, returns, body, self.empty_generics)
        signature.asynchronous := asynchronous
        self.tests.set(routine.value, self.tests.len())
        self.signatures.append(signature)
        self.function_body(signature)
        if generators.len() > 0:
            self.attach_property_generators(signature, generators)

    # module_compiler._validate_open_options runs after all assignments.
    pub fn validate_open_options(self) -> None:
        if self.errors.len() > 0 or self.unsupported is not None:
            return
        for index in self.inferred_options:
            let binding = self.bindings.get(index)
            if binding.type_name == 'Option[Unknown]':
                let name = binding.name
                let site = Token { ...binding.token, end_column: 0 }
                let advice = ''.join(['Declare it, as in `', name, ': Option[int32] = None`, or assign it a value later'])
                self.error(site, 'E0300', `Cannot infer the type of '{name}' from None`, help=advice)

    pub fn analyze(self, source: list[Node]) -> None:
        self.capture_purity := not self.capture_types and self.purity_annotations_needed(source)
        self.install_standard_intrinsics(source)
        if self.module_name != '':
            self.exports.layouts := self.records
            self.exports.class_catalog := self.classes
            self.exports.numeric_expansions := self.numeric_expansions
        let nodes: list[Node] = []
        let exported: list[Node] = []
        for node in source:
            if self.module_name != '' and node.kind == 'ImportStatement':
                self.import_module(node)
            else if self.module_name == '' or node.kind != 'ModuleDeclaration':
                let declaration = self.unwrap_derived(node)
                if self.module_name != '' and declaration.kind == 'ExportDeclaration' and declaration.value == 'declaration':
                    let subject = self.strip_finishes(declaration.children.get(0))
                    nodes.append(subject)
                    exported.append(subject)
                else:
                    nodes.append(self.strip_finishes(declaration))
        self.records.collect_value_names(nodes)
        self.install_refinement_error(nodes)
        for node in nodes:
            if node.kind in ['TypeAliasDeclaration', 'RefinementDeclaration']:
                if self.records.named_type(node.value) or self.imported_name(node.value):
                    self.error(node.token, 'E0360', `Type '{node.value}' already declared`)
                    return
                self.records.declare_alias(node)
                if node.kind == 'RefinementDeclaration':
                    self.records.declare_refinement(node, self.record_identity(node.value))
        let final_numbers = self.resolve_declaration_lengths(nodes)
        self.register_effect_names(nodes)
        self.declare_classes(nodes)
        if self.deferred_comptime:
            for item in nodes:
                if item.kind == 'ConstantDeclaration' and item.children.len() != 0:
                    if item.children.get(item.children.len() - 1).kind == 'ComptimeExpression':
                        self.pending_module_values.add(item.value)
                else if item.kind == 'DestructuringDeclaration' and item.value == 'const':
                    self.pending_pattern(item.children.get(1), item.children.get(0), self.pending_module_values)
        self.register_layouts(nodes)
        if self.errors.len() != 0 or self.unsupported is not None:
            return
        for node in nodes:
            if node.kind in ['TypeAliasDeclaration', 'RefinementDeclaration']:
                let resolved = self.records.alias_type(node.value)
                let valid = match resolved:
                    Ok(_) => true
                    Err(issue) => self.annotation_issue(issue) != ''
                if not valid:
                    return
        for node in nodes:
            if node.kind == 'EffectDeclaration':
                self.declare_effect(node)
        for layout in self.class_order:
            self.set_generic_bounds(layout.node.children.get(0), layout.node.token, layout.generics)
        for layout in self.class_order:
            self.resolve_class_order(layout)
        self.declare_members_in_order(nodes)
        let derived: set[string] = {}
        for layout in self.class_order:
            self.install_class_derives(layout, derived)
        for layout in self.class_order:
            self.check_derived_methods(layout)
        for layout in self.class_order:
            self.validate_class(layout)
            self.validate_abstract_methods(layout)
            self.check_inherited_clone(layout)
            self.check_hash_method(layout)
            self.check_class_collection_fields(layout)
            self.check_finish_overrides(layout)
            if self.errors.len() == 0:
                self.validate_abstract_super(layout)
        if self.errors.len() == 0 and self.unsupported is None:
            for layout in self.class_order:
                self.inherit_constructor(layout)
        for generated in self.refinement_functions(nodes):
            self.generated_functions.append(generated)
        # Comparable conformance participates in checking user signatures.
        for generated in self.add_record_derives(nodes):
            self.generated_functions.append(generated)
        let invoked: set[string] = {}
        let scanned = false
        # An invalidated length is a known module name, not an unknown type.
        for node in nodes:
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                self.module_number_names.add(node.value)
            if node.kind == 'DestructuringDeclaration':
                let _ = self.collect_initializer_writes(node.children.get(1), self.module_number_names, {}, target_pattern=true)
        self.signature_phase := true
        for node in nodes:
            if node.kind in ['MainDeclaration', 'FunctionDeclaration', 'ExternWrapper']:
                self.register_with_lengths(node, final_numbers)
            else if self.record_needs_lengths(node):
                let layout = self.records.get(node.value)
                if layout is RecordLayout:
                    self.define_record(node, layout)
            else if node.kind == 'Decorator':
                let subject = node
                loop subject.kind == 'Decorator':
                    subject := subject.children.get(1)
                if subject.kind == 'ExternWrapper':
                    let routine = subject.children.get(subject.children.len() - 1)
                    let category = routine.kind == 'ExternDeclaration' ? 'extern' : 'C export'
                    self.error(routine.token, 'E0332', `{category} '{routine.value}' cannot be decorated`)
            else:
                scanned := self.track_module_numbers(node, nodes, invoked, scanned)
        # A field whose length depends on comptime can add an initializer
        # during registration. Derive and register helpers after all fields exist.
        for generated in self.add_record_derives(nodes, delayed=true):
            self.generated_functions.append(generated)
        for generated in self.generated_functions:
            nodes.append(generated)
            self.register_with_lengths(generated, final_numbers)
        self.signature_phase := false
        # Numeric suffix templates can call the generated refinement cast.
        self.bind_refinement_functions(nodes)
        if not self.check_numeric_dependencies(nodes):
            return
        for node in nodes:
            if node.kind == 'LiteralDeclaration' and not self.numeric_needs_values(node.children.get(1)):
                self.declare_numeric_literal(node)
        self.bind_record_derives(nodes)
        # A field default can depend on a generated refinement predicate.
        for layout in self.class_order:
            self.check_derived_methods(layout, defaults=true)
        self.bind_record_initializers()
        self.check_derived_ordering(nodes)
        if self.errors.len() != 0 or self.unsupported is not None:
            return
        self.enable_recursion_checks()
        for layout in self.class_order:
            for field in layout.static_fields.values():
                if field.eager:
                    if field.node.children.get(0).kind != 'TypeAnnotation':
                        self.static_initializer(layout, field)
                    self.report_static_binding(field)
        for item in nodes:
            let node = item.kind == 'ExternWrapper' ? item.children.get(item.children.len() - 1) : item
            if node.kind == 'MainDeclaration' or node.kind == 'FunctionDeclaration':
                self.statics.context := `function:{node.value}`
                self.function_body(self.signatures.get(self.functions.get(node.value, 0)))
                self.statics.context := ''
            else if node.kind == 'ClassDeclaration':
                let layout = self.classes.get(self.records.class_types.get(node.value, ''))
                if layout is ClassLayout:
                    self.class_body(layout)
                else:
                    self.skip(node.token)
            else if self.module_name != '' and node.kind == 'ExportDeclaration' and node.value == 'names':
                for item in node.children:
                    self.publish(item.value, item.token)
            else if node.kind == 'LiteralDeclaration' and self.numeric_needs_values(node.children.get(1)):
                self.declare_numeric_literal(node)
            else if node.kind == 'TestDeclaration':
                self.analyze_test(node)
            else if node.kind == 'RecordDeclaration':
                self.check_refined_defaults(node)
                # Check invariants in declaration order, just like function
                # contracts, so earlier module constants are in scope.
                let layout = self.records.get(node.value)
                if layout is RecordLayout and layout.invariants.len() > 0:
                    self.analyze_record_invariants(layout)
            else if node.kind == 'ProtocolDeclaration':
                self.protocol_defaults(node)
            else if node.kind == 'ClassDeclaration':
                let layout = self.classes.get(self.records.class_types.get(node.value, ''))
                if layout is ClassLayout:
                    self.class_body(layout)
                else:
                    self.skip(node.token)
            else if self.module_name != '' and node.kind == 'ExportDeclaration' and node.value == 'names':
                for item in node.children:
                    self.publish(item.value, item.token)
            else if node.kind == 'EnumDeclaration':
                if self.records.enum_type(node.value) is None:
                    self.skip(node.token)
                else:
                    for index in 1..node.children.len():
                        self.check_refined_defaults(node.children.get(index))
            else if node.kind != 'RecordDeclaration' and node.kind != 'RefinementDeclaration' and node.kind != 'ProtocolDeclaration' and node.kind != 'EnumDeclaration' and node.kind != 'LiteralDeclaration' and node.kind != 'ExternDeclaration' and node.kind != 'EffectDeclaration':
                let name = `statement:{node.token.line}:{node.token.column}`
                self.statics.roots.append(StaticRoot { name: name, token: node.token })
                self.statics.context := name
                let _ = self.statement(node)
                self.statics.context := ''
        if self.module_name != '':
            for declaration in exported:
                if declaration.kind == 'DestructuringDeclaration':
                    self.publish_pattern(declaration.children.get(1))
                else if declaration.kind == 'ExternWrapper':
                    let subject = declaration.children.get(declaration.children.len() - 1)
                    self.publish(subject.value, subject.token)
                else:
                    self.publish(declaration.value, declaration.token)
        if self.errors.len() == 0 and self.unsupported is None:
            self.validate_constructor_dispatches()
            self.check_measured_cycles()
        if self.errors.len() == 0 and self.unsupported is None:
            for check in self.collection_checks:
                # A generic conversion may be analyzed after its first call.
                # Check every erased record with the concrete bindings at that site.
                for (source, target) in check.signature.boxed_records:
                    let concrete = self.records.substitute(source, check.bindings)
                    let interface_kind = self.records.substitute(target, check.bindings)
                    if not self.check_record_boxing(concrete, interface_kind, check.token):
                        break
                for index in check.checked..check.signature.type_uses.len():
                    let kind = self.records.substitute(check.signature.type_uses.get(index), check.bindings)
                    if self.checked_collection(kind, check.token) == '':
                        break
                let _ = self.check_matrix_sources(check.signature, check.bindings, check.token, check.checked_matrix_sources)
                let _ = self.check_order_uses(check.signature, check.bindings, check.token, check.checked_orders)
                for index in check.checked_comparisons..check.signature.comparison_uses.len():
                    let compared = self.records.substitute(check.signature.comparison_uses.get(index), check.bindings)
                    if not self.supports_comparing_tasks(compared, check.token) or not self.require_equality(compared, check.token):
                        break
                for index in check.checked_hashes..check.signature.hash_uses.len():
                    let kind = self.records.substitute(check.signature.hash_uses.get(index), check.bindings)
                    if not self.check_hashed_value(kind, check.token):
                        break
            self.check_initializer_cycles()
            self.check_omitted_effects()
            self.validate_blocking_calls()
            for callback in self.c_callback_references:
                if callback.target.blocking:
                    self.error(callback.token, 'E0351', 'A C callback must be effect-pure, but it has Blocking')
            for signature in self.exports.c_exports.values():
                if signature.blocking:
                    let token = Token { ...signature.token, end_column: 0 }
                    self.error(token, 'E0336', `C export '{signature.name}' must be effect-pure, but it has Blocking`)
            self.validate_annotated_class_prints()
            self.check_owned_bodies()
            if self.module_name != '':
                self.publish_readonly_lists(nodes)
                self.publish_purity(nodes)
                self.check_changed_constants()
                self.check_pure_callbacks()
                self.check_pure_protocol_dispatch()
                self.check_purity_promises()
                self.check_contract_proofs()
                self.check_lemma_arguments()
                self.check_property_generators()
            self.validate_static_initialization()
            for layout in self.records.ordered:
                let path: set[string] = {}
                let recursive = self.records.cycle(layout.name, path)
                if recursive != '':
                    self.error(layout.token, 'E0379', `Recursive record field involving '{recursive}'`)
                    break
        # Range checks for independent literals survive errors elsewhere in the body.
        self.report_large_floats()
        if self.errors.len() == 0:
            self.check_type_flows()
        if self.errors.len() == 0:
            self.check_specialized_copies()
        self.report_stale_callable_defaults()
        if self.errors.len() == 0:
            for issue in self.open_results:
                self.errors.append(issue)
