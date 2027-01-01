    fn validate_inherited_postconditions(self, layout: ClassLayout) -> None:
        if layout.bases.len() < 2:
            return
        for ancestor in layout.order:
            if ancestor == layout.name:
                continue
            let owner = self.classes.get(ancestor)
            if owner is not ClassLayout:
                continue
            for name, method in owner.methods:
                if method.is_static or layout.methods.get(name) is not None or not has_method_postcondition(method.signature):
                    continue
                let selected = self.find_class_owner(layout, name, true, inherited=true)
                if selected is ClassLayout and not selected.order.contains(ancestor):
                    self.error(layout.node.token, 'E0400',
                               `'{layout.node.value}' takes '{name}' from '{selected.node.value}', which does not keep the contract of '{owner.node.value}.{name}'`,
                               help=`Override '{name}' in '{layout.node.value}'`)
                    return
