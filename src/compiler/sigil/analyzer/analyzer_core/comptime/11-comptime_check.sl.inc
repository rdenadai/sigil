    # SEP-051. A check with no runtime keeps the operand's type but never
    # substitutes an arbitrary integer for a value that a build will compute.
    active_comptime_site: Option[Node] = None
    pub deferred_comptime: bool = false
    pub check_budget: CheckBudget = CheckBudget()
    pending_module_values: set[string] = {}
    constant_initializers: map[int64, Node] = {}
    read_constants: map[string, Token] = {}
    initializer_bindings: map[string, int64] = {}

    fn remember_constant_names(self, node: Node) -> None:
        if node.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression', 'IndexedCall']:
            self.initializer_bindings.set(constant_site(node), self.lookup(node.value))
        for child in node.children:
            self.remember_constant_names(child)

    fn comptime_pattern_names(self, pattern: Node, names: set[string]) -> None:
        if pattern.kind in ['IdentifierPattern', 'BindingPattern', 'ShorthandPattern', 'RestPattern']:
            if pattern.value != '' and pattern.value != '_':
                names.add(pattern.value)
        for child in pattern.children:
            self.comptime_pattern_names(child, names)


    # Before type resolution a bare name can select a variant or bind a
    # value. Capturing a local constant of that name would bake in a guess.
    fn ambiguous_comptime_binding(self, pattern: Node, arm: Node, site: Node) -> bool:
        if pattern.kind == 'IdentifierPattern':
            let name = pattern.value
            let slot = self.lookup(name)
            if slot < 0 or slot == self.module_names.get(name, -1):
                return false
            let binding = self.bindings.get(slot)
            if binding.mutable or binding.parameter or binding.pattern_name:
                return false
            let variant = false
            for layout in self.records.local_enums:
                if layout.records.contains(name):
                    variant := true
                    break
            if not variant:
                for unit in self.modules.values():
                    for layout in unit.layouts.local_enums:
                        if layout.records.contains(name):
                            variant := true
                            break
                    if variant:
                        break
            if variant:
                for index in 1..arm.children.len():
                    if self.comptime_reads_name(arm.children.get(index), name):
                        self.error(site.token, 'E0405', `the value of '{name}' is not known at compile time`,
                                   help='`comptime` can read literals, functions and constants of a module, and a local `const` made of them')
                        return true
        for child in pattern.children:
            if self.ambiguous_comptime_binding(child, arm, site):
                return true
        return false

    fn comptime_reads_name(self, node: Node, name: string, selector: bool = false) -> bool:
        if not selector and node.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression', 'IndexedCall'] and node.value == name:
            return true
        if node.kind == 'LambdaExpression':
            for parameter in node.children.get(0).children:
                if parameter.value == name:
                    return false
        if node.kind == 'MatchArm':
            let names: set[string] = {}
            self.comptime_pattern_names(node.children.get(0), names)
            if names.contains(name):
                return false
        for index in 0..node.children.len():
            # In x.y(arg), x and arg are lexical reads but y is a selector.
            let member = node.kind == 'ClassMemberAccess' or (node.kind in ['ReceiverMember', 'SafeMemberExpression'] and index == 1)
            if self.comptime_reads_name(node.children.get(index), name, selector=member):
                return true
        return false

    fn check_changed_constants(self) -> None:
        if self.read_constants.len() == 0:
            return
        let names: list[string] = []
        for name in self.read_constants.keys():
            names.append(name)
        let tick = '`'
        for name in changed_constants(names, self.module_name, self.exports, self.modules):
            let site = self.read_constants.get(name)
            if site is Token:
                self.error(site, 'E0405', `{tick}comptime{tick} cannot read '{name}', because the program changes a part of it`)

    fn copy_pending(self, source: set[int64]) -> set[int64]:
        let target: set[int64] = {}
        for number in source:
            target.add(number)
        return target

    # A variable retains an unknown integer through a join only when every
    # path supplies a constant and all concrete observations agree.
    fn merge_pending(self, snapshots: list[set[int64]], numbers: list[map[int64, int64]], outer: int64) -> set[int64]:
        let candidates: set[int64] = {}
        for snapshot in snapshots:
            for index in snapshot:
                if index < outer:
                    candidates.add(index)
        let result: set[int64] = {}
        for index in candidates:
            let concrete: Option[int64] = None
            let available = true
            for branch in 0..snapshots.len():
                if snapshots.get(branch).contains(index):
                    continue
                let number = numbers.get(branch).get(index)
                if number is None or concrete is not None and number != concrete:
                    available := false
                    break
                concrete := number
            if available:
                result.add(index)
        return result
    pending_integer_bindings: set[int64] = {}

    fn pending_integer(self, node: Node) -> bool:
        if not self.deferred_comptime:
            return false
        if node.kind == 'ComptimeExpression':
            return true
        if node.kind == 'Identifier':
            if self.signature_phase or self.lookup(node.value) < 0:
                return self.pending_module_values.contains(node.value)
            return self.pending_integer_bindings.contains(self.lookup(node.value))
        if node.kind in ['Parenthesized', 'UnaryExpression', 'BinaryExpression']:
            let missing = false
            for child in node.children:
                if self.pending_integer(child):
                    missing := true
                else if self.integer_constant(child) is None:
                    return false
            return missing
        return false

    fn pending_pattern(self, pattern: Node, source: Node, names: set[string]) -> None:
        if source.kind == 'Parenthesized':
            self.pending_pattern(pattern, source.children.get(0), names)
        else if pattern.kind == 'TuplePattern':
            for i in 0..pattern.children.len():
                if source.kind == 'ComptimeExpression':
                    self.pending_pattern(pattern.children.get(i), source, names)
                else if source.kind == 'TupleLiteral' and i < source.children.len():
                    self.pending_pattern(pattern.children.get(i), source.children.get(i), names)
        else if self.pending_integer(source):
            names.add(pattern.value)

    fn comptime_foreign_call(self, site: Node, name: string) -> None:
        let tick = '`'
        self.error(site.token, 'E0405', `{tick}comptime{tick} cannot call '{name}', because the compiler does not have the C function`)

    fn comptime_effect(self, site: Node, name: string, subject: string, caller: string) -> None:
        let action = `calls '{name}', which performs an effect`
        if name == 'print':
            action := 'prints'
        else if name in ['input', 'read_line']:
            action := `calls '{name}', which reads the keyboard`
        if caller != '' and caller != name:
            action := `calls '{caller}', which {action}`
        let tick = '`'
        self.error(site.token, 'E0406', `{tick}comptime{tick} needs an expression without effects, but {subject} {action}`,
                   help='Move the effect out of the code that runs at compile time')

    # Inspect calls even in unselected branches. Only the operand can refer
    # to local bindings in the surrounding scope. A callee owns its parameters.
    comptime_handlers: set[string] = {}

    fn comptime_handled(self, signature: Signature) -> bool:
        for identity in signature.effects:
            if not self.comptime_handlers.contains(identity):
                return false
        return true

    fn check_constant_reads(self, node: Node, site: Node, at_site: bool, visited: set[string], address: string = '',
                            locals: set[string] = {}, subject: string = 'this expression', caller: string = '') -> bool:
        if node.kind == 'ComptimeExpression' and node is site:
            self.error(site.token, 'E0405', 'the value of this `comptime` expression needs the value itself')
            return false
        if node.kind == 'HandleExpression':
            let outer = self.comptime_handlers
            let covered = self.copy_fields(outer)
            let unit = self.modules.get(address)
            let layouts = unit is ModuleExports ? unit.layouts : self.records
            for index in 1..node.children.len():
                let clause = node.children.get(index)
                let parts = clause.children
                let operation = parts.get(parts.len() - 2)
                covered.add(layouts.effect_names.get(operation.value, operation.value))
                let inner = self.copy_fields(locals)
                for binding in parts.get(parts.len() - 1).children:
                    inner.add(binding.value)
                for position in 0..(parts.len() - 2):
                    if not self.check_constant_reads(parts.get(position), site, at_site, visited, address, inner, subject, caller):
                        return false
            self.comptime_handlers := covered
            let valid = self.check_constant_reads(node.children.get(0), site, at_site, self.copy_fields(visited),
                                                 address, locals, subject, caller)
            self.comptime_handlers := outer
            return valid
        if node.kind == 'MatchArm':
            # Only the guard and result see names introduced by this pattern.
            if not self.check_constant_reads(node.children.get(0), site, at_site, visited, address, locals, subject, caller):
                return false
            let inner = self.copy_fields(locals)
            self.comptime_pattern_names(node.children.get(0), inner)
            for index in 1..node.children.len():
                if not self.check_constant_reads(node.children.get(index), site, at_site, visited, address, inner, subject, caller):
                    return false
            return true
        if node.kind == 'ReceiverMember' and node.children.len() == 2:
            if not self.check_constant_reads(node.children.get(0), site, at_site, visited, address, locals, subject, caller):
                return false
            # The selector belongs to the receiver. Its arguments still read lexical names.
            for argument in node.children.get(1).children:
                if not self.check_constant_reads(argument, site, at_site, visited, address, locals, subject, caller):
                    return false
            return true
        let owner = self.modules.get(address)
        let bound_here = locals.contains(node.value)
        if not bound_here and node.kind == 'Identifier':
            let imported = owner is ModuleExports ? owner.comptime_values.get(node.value) : self.imported_values.get(node.value)
            if imported is Binding and imported.mutable and (not at_site or self.lookup(node.value) < 0):
                let tick = '`'
                self.error(site.token, 'E0405', `{tick}comptime{tick} cannot read '{node.value}', because a {tick}let{tick} of a module can change`)
                return false
        if not bound_here and node.kind in ['Identifier', 'ClassMemberAccess'] and address in ['', self.module_name]:
            let index = at_site ? self.initializer_bindings.get(constant_site(node), self.lookup(node.value)) :
                                  self.module_names.get(node.value, -1)
            if index >= 0 and (self.bindings.get(index).mutable or self.bindings.get(index).parameter or
                               self.bindings.get(index).pattern_name or node.value == 'self'):
                let name = node.value
                if self.module_names.get(name, -1) == index:
                    let tick = '`'
                    self.error(site.token, 'E0405', `{tick}comptime{tick} cannot read '{name}', because a {tick}let{tick} of a module can change`,
                               help=`Make '{name}' a {tick}const{tick}, or pass its value as an argument`)
                else:
                    self.error(site.token, 'E0405', `the value of '{name}' is not known at compile time`,
                               help='`comptime` can read literals, functions and constants of a module, and a local `const` made of them')
                return false
            if index >= 0 and self.bindings.get(index).type_name.contains('$'):
                for generic in self.active_generics.names:
                    let variable = `${generic}`
                    if self.bindings.get(index).type_name.contains(variable):
                        self.error(site.token, 'E0405', `the value of '{generic}' is not known at compile time`,
                                   help='`comptime` can read literals, functions and constants of a module, and a local `const` made of them')
                        return false
            if index >= 0 and self.module_names.get(node.value, -1) == index:
                let kind = self.bindings.get(index).type_name
                if not text_scalar(kind) and not self.read_constants.contains(node.value):
                    self.read_constants.set(node.value, site.token)
            let source = self.constant_initializers.get(index)
            if source is Node and visited.add(`binding:{index}`):
                let origin = `'{node.value}', which this expression reads,`
                if not self.check_constant_reads(source, site, at_site, visited, address, subject=origin):
                    return false
        if node.kind == 'ClassMemberAccess' and node.children.len() > 0:
            let paths = owner is ModuleExports ? owner.comptime_paths : self.module_paths
            let path_name = node.value
            let member = node.children.get(0)
            loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
                path_name := `{path_name}.{member.value}`
                member := member.children.get(0)
            let imported = paths.get(path_name, '')
            if imported != '':
                return self.check_constant_reads(member, site, at_site, visited, imported, subject=subject, caller=caller)
        if not bound_here and node.kind in ['CallExpression', 'IndexedCall']:
            let name = node.value
            if at_site and address == '' and self.initializer_bindings.get(constant_site(node), self.lookup(name)) >= 0:
                self.error(site.token, 'E0405', `the value of '{name}' is not known at compile time`,
                           help='`comptime` can read literals, functions and constants of a module, and a local `const` made of them')
                return false
            let index = self.functions.get(name, -1)
            let signature: Option[Signature] = index >= 0 ? self.signatures.get(index) : self.imported_functions.get(name)
            if owner is ModuleExports:
                signature := owner.proof_functions.get(name)
                if signature is None:
                    signature := owner.comptime_imports.get(name)
            let forbidden = name in ['print', 'input', 'read_line'] and signature is None
            if signature is Signature and visited.add(`{address}:{name}`):
                if signature.c_import_name != '':
                    self.comptime_foreign_call(site, signature.c_import_name)
                    return false
                if signature.asynchronous:
                    self.error(site.token, 'E0406', 'async code cannot run at compile time')
                    return false
                forbidden := signature.blocking or not self.comptime_handled(signature) or signature.generator_element != ''
                let target = signature.module_name == '' ? address : signature.module_name
                if not forbidden or not target.starts_with('std.'):
                    let first_call = caller == '' ? name : caller
                    let shadowed: set[string] = {}
                    for parameter in signature.parameters:
                        shadowed.add(parameter.value)
                    for statement in signature.body:
                        if not self.check_constant_reads(statement, site, false, visited, target, shadowed, subject, first_call):
                            return false
                        if statement.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                            shadowed.add(statement.value)
            if forbidden:
                self.comptime_effect(site, name, subject, caller)
                return false
        for child in node.children:
            if not self.check_constant_reads(child, site, at_site, visited, at_site ? '' : address, locals, subject, caller):
                return false
        return true

    fn comptime_length_help(self, node: Node) -> string:
        let call = node
        let owner = ''
        if node.kind == 'Identifier':
            let source = self.constant_initializers.get(self.module_names.get(node.value, -1))
            if source is Node:
                call := source
                owner := ` as the value of '{node.value}'`
        if call.kind != 'CallExpression':
            return ''
        let arguments: list[string] = []
        for item in call.children:
            arguments.append(item.kind in ['IntegerLiteral', 'Identifier'] ? item.value : '...')
        let tick = '`'
        return `Write {tick}comptime {call.value}({', '.join(arguments)}){tick}{owner} to compute it at compile time`

    # A bad dimension in one signature can stop registration before the
    # other bodies are visited. Report independent evaluator failures too.
    pub fn check_other_constants(self, nodes: list[Node]) -> None:
        if not self.check_budget.warm or self.errors.len() == 0 or self.check_budget.expired():
            return
        let reported: set[string] = {}
        let invalid_length = false
        for issue in self.errors:
            if issue.code == 'E0380':
                invalid_length := true
            reported.add(`{issue.token.line}:{issue.token.column}`)
        if not invalid_length:
            return
        let pending: list[Node] = []
        for node in nodes:
            pending.append(node)
        loop pending.len() > 0:
            let site = pending.remove(pending.len() - 1)
            if site.kind != 'ComptimeExpression':
                for child in site.children:
                    pending.append(child)
                continue
            let key = constant_site(site)
            if reported.contains(key) or self.comptime_values.contains(key) or self.check_budget.cached.contains(key):
                continue
            if self.check_budget.expired():
                return
            let evaluator = self.comptime_evaluator()
            let issue = match evaluator.expression(site.children.get(0), self.signature_constants):
                Err(problem) => problem
                Ok(_) => None
            if issue is ConstantProblem and issue.code == 'E0408':
                self.error(site.token, issue.code, issue.message, note=issue.note)
