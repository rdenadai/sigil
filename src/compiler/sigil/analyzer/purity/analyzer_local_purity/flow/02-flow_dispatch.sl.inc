    # Explicit calls, membership and spreads dispatch over the same hierarchy.
    # For super the candidate is the first implementation *after* the caller
    # in each concrete receiver's order, including cooperative inheritance.
    fn virtual_call(self, frame: Frame, site: Node, module_name: string, kind: string,
                    operation: string, arguments: list[int64], declared: string = '', after: bool = false) -> int64:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports or self.flow_failed:
            self.flow_failed := true
            return -1
        let base = unit.layouts.base(kind)
        let seen: set[string] = {}
        let result = self.flow.arena.make()
        # E0393 enforces the inherited promise independently. Only mutable
        # returns still need a walk through the overrides to recover aliases.
        let contract = self.classes.get(declared)
        if contract is ClassLayout:
            let requirement = contract.methods.get(operation)
            if requirement is ClassMethod and requirement.signature.pure and not self.can_change(requirement.signature.return_type):
                return result
        for concrete in self.classes.values():
            if concrete.is_abstract or not concrete.order.contains(base):
                continue
            let eligible = not after
            for name in concrete.order:
                if not eligible:
                    eligible := name == base
                    continue
                let owner = self.classes.get(name)
                if owner is not ClassLayout:
                    self.flow_failed := true
                    return -1
                let method = owner.methods.get(operation)
                if method is ClassMethod:
                    if seen.add(name):
                        # A pure method promises no effects. Its return value
                        # can still alias a field or one of the arguments.
                        if not method.signature.pure or self.can_change(method.signature.return_type):
                            let overrides = declared != '' and name != declared
                            let held = self.core_call(frame, site, module_name, owner, method, arguments,
                                                      overriding=overrides, receiver_kind=kind)
                            let _ = self.flow.arena.join(result, held)
                    break
        if seen.len() == 0:
            self.flow_failed := true
        return result

    # A protocol's purity guarantee does not imply a fresh return value.
    # A witness can return any argument or an object stored outside the call.
    fn requirement_result(self, frame: Frame, site: Node, module_name: string, arguments: list[int64],
                          is_static: bool = false) -> int64:
        let cause = self.reason(site, module_name, `calls '{site.value}'`)
        let result = self.unfollowed(frame, arguments, cause, true)
        for layout in self.classes.values():
            let method = layout.methods.get(site.value)
            if method is not ClassMethod or method.is_abstract or method.is_static != is_static:
                continue
            let callee = self.scan_body(method.signature, layout.module_name, layout.name)
            if not callee.done or self.flow_failed:
                self.flow_failed := true
                return -1
            let _ = self.flow.settle(callee)
            let summary = self.flow.summary(callee)
            for pair in summary.result:
                if pair.root.kind != 'parameter':
                    let _ = self.flow.arena.join(result, self.flow.outside(pair.root))
        return result
