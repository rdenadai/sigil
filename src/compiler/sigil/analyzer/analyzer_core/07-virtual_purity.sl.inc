    fn validate_inherited_pure_dispatch(self, layout: ClassLayout) -> None:
        if layout.bases.len() < 2:
            return
        for ancestor in layout.order:
            if ancestor == layout.name:
                continue
            let base = self.classes.get(ancestor)
            if base is not ClassLayout:
                continue
            for name, required in base.methods:
                if name == 'new' or required.is_static or not required.signature.pure:
                    continue
                let selected = self.find_class_owner(layout, name, true)
                if selected is ClassLayout:
                    let method = selected.methods.get(name)
                    if method is ClassMethod and (method.is_static or not method.signature.pure):
                        self.skip(layout.node.token)
                        return
