    fn validate_virtual_preconditions(self, layout: ClassLayout) -> None:
        let roots: map[string, string] = {}
        for class_name in layout.order:
            let owner = self.classes.get(class_name)
            if owner is not ClassLayout:
                continue
            for name, method in owner.methods:
                if name == 'new' or method.is_static:
                    continue
                let clause = first_method_precondition(method.signature)
                if self.find_class_owner(owner, name, true, inherited=true) is not None:
                    if owner.name == layout.name and clause is Node:
                        let tick = '`'
                        self.error(clause.token, 'E0400',
                                   `An override cannot add a {tick}requires{tick}: code that calls '{name}' through a base does not know it`,
                                   help='Write it in the method of the base, or return a Result')
                        return
                    continue
                let existing = roots.get(name)
                if existing is string:
                    let first = self.classes.get(existing)
                    if first is ClassLayout and (clause is Node or layout.precondition_owners.get(name) is not None):
                        let own = layout.methods.get(name)
                        let token = own is ClassMethod ? own.node.token : layout.node.token
                        self.error(token, 'E0400', `The bases '{first.node.value}' and '{owner.node.value}' of '{layout.node.value}' require different things for '{name}'`,
                                   help='Code that calls the method through one base does not know what the other requires')
                        return
                else:
                    roots.set(name, owner.name)
                if clause is Node:
                    layout.precondition_owners.set(name, owner.name)

    fn method_precondition_signature(self, receiver: string, owner: ClassLayout, name: string) -> Option[Signature]:
        let required = self.classes.get(owner.precondition_owners.get(name, ''))
        if required is not ClassLayout or required.name == owner.name:
            return None
        let method = required.methods.get(name)
        return method is ClassMethod ? self.member_signature(receiver, required, method) : None

    fn analyze_abstract_contracts(self, layout: ClassLayout, method: ClassMethod) -> None:
        let declared = method.signature
        let clauses: list[Node] = []
        for part in declared.body:
            if part.kind != 'ContractClause':
                break
            clauses.append(part)
        if clauses.len() == 0:
            return
        let check = Signature(declared.name, declared.token, declared.parameters, declared.parameter_types, declared.return_type, clauses, declared.generics)
        check.class_callable := true
        check.module_name := declared.module_name
        check.asynchronous := declared.asynchronous
        self.function_body(check, `{layout.node.value}.{declared.name}`, not method.is_static, clauses_only=true)
