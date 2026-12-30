    fn statement(self, node: Node, signature: Signature) -> bool:
        if node.kind in ['OwnedDeclaration', 'VariableDeclaration', 'ConstantDeclaration']:
            let owned = node.kind == 'OwnedDeclaration'
            let decl = owned ? node.children.get(0) : node
            if self.places.get(decl.value) is not None:
                self.unknown(decl.token)
                return false
            for child in decl.children:
                self.expression(child, 'alias')
            self.local_names.add(decl.value)
            if owned:
                let kind = self.binding_kind(decl)
                self.places.set(decl.value, OwnedPlace(decl.value, kind, node.value, decl.token))
        else if node.kind == 'UnsafeBlock':
            return self.body(node.children, signature)
        else if node.kind == 'TryStatement':
            return self.try_statement(node, signature)
        else if node.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
            let pattern = node.children.get(1)
            self.taken_apart(node.children.get(0), pattern)
            for part in self.bound_names(pattern):
                if node.kind == 'DestructuringAssignment':
                    self.assign_name(part, node)
                else:
                    self.local_names.add(part.value)
        else if node.kind == 'ConditionalStatement':
            return self.conditional(node, signature)
        else if node.kind == 'MatchStatement':
            return self.match_paths(node, signature)
        else if node.kind in ['LoopStatement', 'ForStatement']:
            return self.repeat_loop(node, signature)
        else if node.kind in ['BreakStatement', 'ContinueStatement']:
            return self.exit_inner_loop(node)
        else if node.kind in ['YieldStatement', 'YieldFromStatement', 'AbortExpression']:
            for value in node.children:
                self.expression(value, 'alias')
            if node.kind == 'AbortExpression':
                let path = OwnershipPath(self.snapshot(self.places), node.token, 'when this `abort` leaves the handler')
                self.travel(path, -1, false, false)
                return false
            # A consumer may stop after any yielded value.
            for place in self.places.values():
                if place.ended is None or place.held:
                    self.report_unfinished(place, node.token, 'at this `yield`, which can be the last one')
        else if node.kind == 'ReturnStatement':
            for value in node.children:
                self.expression(value, 'return')
            let path = OwnershipPath(self.snapshot(self.places), node.token, 'when this `return` leaves the function')
            self.travel(path, -1, false, false)
            return false
        else if node.kind == 'AssertStatement':
            let condition = node.children.get(0)
            for child in node.children:
                self.expression(child, 'read')
            if condition.kind == 'BooleanLiteral' and condition.value == 'false':
                return false
        else if node.kind == 'AssignmentExpression':
            let target = node.children.get(0)
            let role = target.kind == 'Identifier' ? 'alias' : 'store'
            for index in 1..node.children.len():
                self.expression(node.children.get(index), node.token.kind in [':=', '='] ? role : 'read')
            if target.kind == 'Identifier':
                self.assign_name(target, node)
            else:
                self.expression(target, 'read')
        else:
            self.expression(node, 'read')
        return self.result.unsupported is None

    pub fn run(self, signature: Signature) -> OwnershipResult:
        self.active_generics := signature.generics
        for parameter in signature.parameters:
            if parameter.children.len() == 2:
                self.expression(parameter.children.get(1), 'read')
            self.local_names.add(parameter.value)
        if self.body(signature.body, signature):
            self.check_exit(signature.token, signature.name, false)
        return OwnershipResult { issue: self.result.issue, unsupported: self.result.unsupported, additional: self.additional }

export fn analyze_owned_body(signature: Signature, bindings: list[Binding], known: list[Signature],
                            records: RecordLayouts, scope: string, builtin_clone: bool,
                            member_receivers: map[string, string], iterator_sites: set[string],
                            catalog: map[string, EffectOperations], distributed_calls: set[string],
                            imported: map[string, Signature], paths: map[string, string],
                            modules: map[string, ModuleExports]) -> OwnershipResult:
    let has_ownership = false
    let pending: list[Node] = []
    for node in signature.body:
        pending.append(node)
    loop pending.len() > 0:
        let node = pending.pop()
        if node is Node:
            if node.kind == 'OwnedDeclaration':
                has_ownership := true
                break
            for child in node.children:
                pending.append(child)
    if not has_ownership:
        return OwnershipResult {}
    let finishers: map[string, Signature] = {}
    for alias in imported.keys():
        let routine = imported.get(alias)
        if routine is Signature:
            finishers.set(alias, routine)
    for namespace in paths.keys():
        let owner = modules.get(paths.get(namespace, ''))
        if owner is ModuleExports:
            for name in owner.functions.keys():
                let routine = owner.functions.get(name)
                if routine is Signature:
                    finishers.set(`{namespace}.{name}`, routine)
    for callee in known:
        finishers.set(callee.name, callee)
    return OwnershipWalker(finishers, bindings, scope, records, builtin_clone, member_receivers, iterator_sites, catalog, distributed_calls).run(signature)
