import std.formats.encoding as encoding
from analyzer_records import RecordLayout

export const ERROR_PROTOCOL = 'sigil_module_3_std_8_language_4_core___Error'

# All protocol values share the runtime's object-and-witness representation.
export const PROTOCOL_VALUE = '{ ptr, ptr }'

export class LoweredProtocol:
    pub source: RecordLayout
    pub name: string
    pub methods: list[string] = []
    pub parents: list[string] = []
    slots: map[string, int64] = {}

    fn new(source: RecordLayout, name: string):
        self.source = source
        self.name = name
        self.methods := source.methods.keys()
        # Slots 0, 1 and 2 contain the type tag, snapshot and equality.
        let index: int64 = 3
        for method in self.methods:
            self.slots.set(method, index)
            index += 1
        for field in source.fields:
            self.slots.set(field.name, index)
            index += 2

    pub fn slot(self, name: string) -> int64:
        return self.slots.get(name, -1)

    pub fn parent_slot(self, name: string) -> int64:
        for index in 0..self.parents.len():
            if self.parents.get(index) == name:
                return 3 + self.methods.len() + 2 * self.source.fields.len() + index
        return -1

export fn protocol_tag(concrete: string) -> string:
    return `@.sigil.protocol.type.{encoding.hex(encoding.utf8(concrete))}`

export fn protocol_witness_name(requirement: string, concrete: string) -> string:
    return `@.sigil.witness.{encoding.hex(encoding.utf8(requirement))}.{encoding.hex(encoding.utf8(concrete))}`

export fn protocol_box_table(concrete: string) -> string:
    return `@.sigil.protocol.box.{encoding.hex(encoding.utf8(concrete))}`
