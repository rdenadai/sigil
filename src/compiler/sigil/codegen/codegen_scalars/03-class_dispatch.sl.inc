    fn dispatch_key(self, name: string) -> string:
        let constant = `.sigil.dispatch.{encoding.hex(encoding.utf8(name))}`
        self.constants.set(constant, name)
        return `@{constant}`

    fn super_dispatch_key(self, owner: string, name: string) -> string:
        return self.dispatch_key(`super {owner}::{name}`)

    fn lower_named_vtable(self, layout: LoweredClass, table: list[string]) -> list[string]:
        let name = layout.source.name
        let offsets = class_symbol(name, 'field_offsets')
        let entries: list[string] = []
        for field in self.layouts.field_names:
            let index = layout.field_index(field)
            let offset = index < 0 ? '0' : self.field_offset(name, index)
            entries.append(`i64 {offset}`)
        let offsets_type = `[{entries.len()} x i64]`
        self.native_declarations.set('sigil_vtable_marker', '@sigil_vtable_marker = external constant i8')
        # The runtime lookup interprets the tail independently of the common class metadata.
        table.append('ptr null')
        table.append('ptr @sigil_vtable_marker')
        table.append(`ptr {offsets}`)
        for method in layout.method_order:
            let owner = layout.methods.get(method)
            if owner is ClassLayout and layout.method(method) is ClassMethod:
                table.append(`ptr {self.dispatch_key(method)}`)
                let entry = `method.{method}`
                table.append(`ptr {class_symbol(owner.name, entry)}`)
        let order = layout.source.order
        for index in 0..order.len():
            let seen: set[string] = {}
            for after in (index + 1)..order.len():
                let owner = self.layouts.object_layout(order.get(after))
                if owner is not LoweredClass:
                    continue
                for method_name, method in owner.source.methods:
                    if (method_name != 'new' and not method.is_static and not method.is_abstract and
                        method.signature.generics.names.len() == 0 and
                        method.available and seen.add(method_name)):
                        table.append(`ptr {self.super_dispatch_key(order.get(index), method_name)}`)
                        let entry = `method.{method_name}`
                        table.append(`ptr {class_symbol(owner.source.name, entry)}`)
        table.append('ptr null')
        return [`{offsets} = private constant {offsets_type} [{', '.join(entries)}]`,
                `{class_symbol(name, 'vtable')} = private constant [{table.len()} x ptr] [{', '.join(table)}]`]

    fn field_offset(self, name: string, index: int64) -> string:
        return `ptrtoint (ptr getelementptr ({class_type(name)}, ptr null, i32 0, i32 {index + 3}) to i64)`

    fn dispatched_field(self, receiver: string, name: string, entry: int64, index: int64) -> string:
        self.native_declarations.set('sigil_vtable_marker', '@sigil_vtable_marker = external constant i8')
        self.native_declarations.set('.sigil.field_lookup',
            '\n'.join(['define internal i64 @.sigil.field_lookup(ptr %table, i64 %field_index, i64 %fallback) {',
                        'entry:',
                        `    %address = getelementptr inbounds ptr, ptr %table, i64 {CLASS_HASH_SLOT + 2}`,
                        '    %marker = load ptr, ptr %address',
                        '    %named = icmp eq ptr %marker, @sigil_vtable_marker',
                        '    br i1 %named, label %named_table, label %legacy',
                        'legacy:',
                        '    ret i64 %fallback',
                        'named_table:',
                        `    %slot = getelementptr inbounds ptr, ptr %table, i64 {CLASS_HASH_SLOT + 3}`,
                        '    %offsets = load ptr, ptr %slot',
                        '    %field = getelementptr inbounds i64, ptr %offsets, i64 %field_index',
                        '    %offset = load i64, ptr %field',
                        '    ret i64 %offset',
                        '}']))
        let table = self.object_vtable(receiver)
        let offset = self.output(`call i64 @.sigil.field_lookup(ptr {table}, i64 {entry}, i64 {self.field_offset(name, index)})`)
        return self.output(`getelementptr inbounds i8, ptr {receiver}, i64 {offset}`)

    fn super_dispatch(self, receiver: string, owner: string, name: string, fallback: string) -> string:
        self.native_declarations.set('sigil_vtable_marker', '@sigil_vtable_marker = external constant i8')
        self.native_declarations.set('sigil_vtable_lookup', 'declare ptr @sigil_vtable_lookup(ptr, ptr, i64)')
        self.native_declarations.set('.sigil.super_lookup',
            '\n'.join(['define internal ptr @.sigil.super_lookup(ptr %table, ptr %key, ptr %fallback) {',
                        'entry:',
                        `    %address = getelementptr inbounds ptr, ptr %table, i64 {CLASS_HASH_SLOT + 2}`,
                        '    %marker = load ptr, ptr %address',
                        '    %named = icmp eq ptr %marker, @sigil_vtable_marker',
                        '    br i1 %named, label %named_table, label %legacy',
                        'legacy:',
                        '    ret ptr %fallback',
                        'named_table:',
                        `    %methods = getelementptr inbounds ptr, ptr %table, i64 {CLASS_HASH_SLOT + 1}`,
                        '    %method = call ptr @sigil_vtable_lookup(ptr %methods, ptr %key, i64 0)',
                        '    ret ptr %method',
                        '}']))
        let table = self.object_vtable(receiver)
        return self.output(`call ptr @.sigil.super_lookup(ptr {table}, ptr {self.super_dispatch_key(owner, name)}, ptr {fallback})`)
