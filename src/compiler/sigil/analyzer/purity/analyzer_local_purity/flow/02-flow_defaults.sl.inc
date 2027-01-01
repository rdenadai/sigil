    # Field expressions run in their own unit. An explicitly supplied value
    # suppresses that initializer, as does spreading a complete record.
    fn declared_defaults(self, frame: Frame, node: Node, module_name: string, kind: string,
                         layout: RecordLayout, result: int64, supplied: set[string], description: string = '') -> None:
        let arena = self.flow.arena
        for name, initializer in layout.defaults:
            if supplied.contains(name):
                continue
            let key = `{kind}.{name}`
            if not self.active_defaults.add(key):
                self.flow_failed := true
                return
            let routine = layout.default_routines.get(name)
            let target = routine is Signature and routine.module_name != '' ? routine.module_name : module_name
            let default_frame = self.flow.create(layout.source_name)
            let previous = self.repeat()
            self.give(default_frame, self.scan_value(default_frame, initializer, target))
            default_frame.done := true
            self.flow.step := previous
            let _ = self.active_defaults.remove(key)
            let why = description == '' ? `calls '{layout.source_name}' for the default of '{name}'` : description
            let site = self.reason(node, module_name, why, `{default_frame.index}`)
            let call = LocalCall(default_frame.index, {}, site)
            call.result := arena.field(result, name)
            frame.local_calls.append(call)
            self.connect_result(default_frame, call)

    # Default constructs every fixed aggregate component. Empty containers
    # and absent options, in contrast, never construct an element.
    fn scan_default(self, frame: Frame, site: Node, module_name: string, kind: string, description: string = '') -> int64:
        let arena = self.flow.arena
        let result = arena.make(fresh=self.flow.step)
        let unit = self.units.get(module_name)
        if unit is not ModuleExports or kind == '':
            self.flow_failed := true
            return result
        let layouts = unit.layouts
        let family = layouts.base(kind)
        if family in ['list', 'set', 'map', 'Option'] or not self.can_change(kind):
            return result
        if kind.starts_with('$'):
            frame.facts.add(Fact { kind: 'bound', subject: kind, method: 'default' },
                            self.reason(site, module_name, `calls '{kind}.default'`))
            return result
        let shown = layouts.shown(kind, source_types=true)
        let action = description == '' ? `calls '{shown}.default'` : description
        if family in ['tuple', 'array']:
            let parts = layouts.arguments(kind)
            let count: int64 = family == 'tuple' ? parts.len() : 1
            for index in 0..count:
                let field = family == 'tuple' ? `{index}` : '*'
                let part = parts.get(index)
                let detail = `{action} with {layouts.shown(part, source_types=true)}`
                let value = self.scan_default(frame, site, module_name, part, detail)
                let _ = arena.join(arena.field(result, field), value)
            return result
        let owner = self.classes.get(family)
        if owner is ClassLayout:
            let method = owner.methods.get('default')
            if method is ClassMethod and method.derived == '':
                return self.core_call(frame, site, module_name, owner, method, [], receiver_kind=kind, description=action)
        if not self.active_defaults.add(kind):
            self.flow_failed := true
            return result
        let storage = layouts.get(kind)
        if storage is RecordLayout:
            self.declared_defaults(frame, site, module_name, kind, storage, result, {}, action)
            let bindings = layouts.bindings(storage, kind)
            for field in storage.fields:
                if not field.has_default:
                    let part = layouts.substitute(field.kind, bindings)
                    let value = self.scan_default(frame, site, module_name, part)
                    let _ = arena.join(arena.field(result, field.name), value)
        else if owner is ClassLayout:
            # A generated default invokes the defaults of missing fields, then
            # constructs the instance. Keep both calls in purity explanations.
            let method = owner.methods.get('default')
            if method is not ClassMethod:
                self.flow_failed := true
                return result
            let default_frame = self.flow.create(`{owner.node.value}.default`)
            let constructor = self.flow.create(owner.node.value)
            let previous = self.repeat()
            for name in owner.order:
                let part = self.classes.get(name)
                if part is not ClassLayout:
                    self.flow_failed := true
                    continue
                let bindings = layouts.class_bindings(layouts.class_as(kind, part.name))
                for field_name, field in part.fields:
                    let value: int64 = -1
                    if field.initialized:
                        let index = field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                        value := self.scan_value(constructor, field.node.children.get(index), part.module_name)
                    else:
                        let field_kind = layouts.substitute(field.kind, bindings)
                        let label = layouts.shown(field_kind, source_types=true)
                        let detail = `calls '{label}.default' with {label}`
                        value := self.scan_default(default_frame, method.node, module_name, field_kind, detail)
                    let _ = arena.join(arena.field(result, field_name), value)
            self.flow.step := previous
            constructor.done := true
            let creation = self.reason(method.node, owner.module_name, `calls '{owner.node.value}'`, `{constructor.index}`)
            self.link_call(default_frame, constructor, LocalCall(constructor.index, {}, creation))
            default_frame.done := true
            let why = self.reason(site, module_name, action, `{default_frame.index}`)
            self.link_call(frame, default_frame, LocalCall(default_frame.index, {}, why))
        let _ = self.active_defaults.remove(kind)
        return result
