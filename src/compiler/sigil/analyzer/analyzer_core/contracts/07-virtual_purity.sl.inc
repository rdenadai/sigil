    fn validate_inherited_pure_dispatch(self, layout: ClassLayout) -> None:
        if layout.bases.len() < 2:
            return
        let checked: set[string] = {}
        for ancestor in layout.order:
            if ancestor == layout.name:
                continue
            let base = self.classes.get(ancestor)
            if base is not ClassLayout:
                continue
            for name, required in base.methods:
                if name == 'new' or required.is_static or not required.signature.pure or not checked.add(name):
                    continue
                let selected = self.find_class_owner(layout, name, true)
                if selected is not ClassLayout or selected.name == layout.name:
                    continue
                let method = selected.methods.get(name)
                if method is not ClassMethod or method.is_static or method.signature.pure:
                    continue
                # If another base already imposed the promise on the holder,
                # its own declaration is responsible for this diagnostic.
                let already_required = false
                for source in selected.order:
                    let parent = self.classes.get(source)
                    if parent is ClassLayout:
                        let earlier = parent.methods.get(name)
                        if earlier is ClassMethod and earlier.signature.pure:
                            already_required := true
                            break
                if not already_required:
                    let fields: map[string, string] = {}
                    for field_name, field in selected.fields:
                        fields.set(field_name, field.kind)
                    self.check_pure_override(selected, method, base, name, fields, receiver=layout)
