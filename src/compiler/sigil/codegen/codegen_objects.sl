import std.formats.encoding as encoding
from analyzer_classes import ClassField, ClassLayout, ClassMethod

export class LoweredClass:
    pub source: ClassLayout
    pub fields: list[ClassField] = []
    pub methods: map[string, ClassLayout] = {}
    pub method_order: list[string] = []
    indices: map[string, int64] = {}
    slots: map[string, int64] = {}

    fn new(source: ClassLayout, catalog: map[string, ClassLayout]):
        self.source = source
        let index = source.order.len()
        loop index > 0:
            index -= 1
            let owner = catalog.get(source.order.get(index))
            if owner is ClassLayout:
                for name, field in owner.fields:
                    let prior = self.indices.get(name, -1)
                    if prior < 0:
                        self.indices.set(name, self.fields.len())
                        self.fields.append(field)
                    else:
                        self.fields.set(prior, field)
                for name, method in owner.methods:
                    if name != 'new' and not method.is_static:
                        if self.methods.get(name) is None:
                            self.method_order.append(name)
                            self.slots.set(name, self.method_order.len())
                        self.methods.set(name, owner)

    pub fn field_index(self, name: string) -> int64:
        return self.indices.get(name, -1)

    pub fn method(self, name: string) -> Option[ClassMethod]:
        let owner = self.methods.get(name)
        return owner is ClassLayout ? owner.methods.get(name) : None

    pub fn method_slot(self, name: string) -> int64:
        return self.slots.get(name, -1)

    pub fn defines_equality(self) -> bool:
        let method = self.method('equals')
        return (method is ClassMethod and not method.is_static and not method.is_abstract and not method.signature.asynchronous and
                method.signature.parameter_types == [self.source.name] and method.signature.return_type == 'bool')

    pub fn defines_hash(self) -> bool:
        let method = self.method('hash')
        return (method is ClassMethod and not method.is_static and not method.is_abstract and not method.signature.asynchronous and
                method.signature.parameter_types.len() == 0 and method.signature.return_type == 'int64')

export fn class_type(name: string) -> string:
    return `%class.{encoding.hex(encoding.utf8(name))}`

export fn class_symbol(name: string, entry: string) -> string:
    return `@.sigil.class.{encoding.hex(encoding.utf8(name))}.{encoding.hex(encoding.utf8(entry))}`
