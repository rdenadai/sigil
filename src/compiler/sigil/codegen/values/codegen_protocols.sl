import std.formats.encoding as encoding
from analyzer_records import RecordLayout

export const ERROR_PROTOCOL = 'sigil_module_3_std_8_language_4_core___Error'

# All protocol values share the runtime's object-and-witness representation.
export const PROTOCOL_VALUE = '{ ptr, ptr }'
export const PROTOCOL_HASH_SLOT: int64 = 3
export const PROTOCOL_EQUALITY_TAG_SLOT: int64 = 4
const PROTOCOL_HEADER_SLOTS: int64 = 5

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
        # The witness header holds the concrete tag, snapshot, equality, hash and equality tag.
        let index = PROTOCOL_HEADER_SLOTS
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
                return PROTOCOL_HEADER_SLOTS + self.methods.len() + 2 * self.source.fields.len() + index
        return -1

    pub fn text_slot(self) -> int64:
        return PROTOCOL_HEADER_SLOTS + self.methods.len() + 2 * self.source.fields.len() + self.parents.len()

export fn protocol_return_kind(kind: string, receiver: string) -> string:
    if kind == '$Self':
        return receiver
    if kind == 'Task[$Self]':
        return `Task[{receiver}]`
    if kind == 'Task[Option[$Self]]':
        return `Task[Option[{receiver}]]`
    return kind == 'Option[$Self]' ? `Option[{receiver}]` : kind

export fn protocol_tag(concrete: string) -> string:
    return `@.sigil.protocol.type.{encoding.hex(encoding.utf8(concrete))}`

export fn protocol_witness_name(requirement: string, concrete: string) -> string:
    return `@.sigil.witness.{encoding.hex(encoding.utf8(requirement))}.{encoding.hex(encoding.utf8(concrete))}`

export fn protocol_box_table(concrete: string) -> string:
    return `@.sigil.protocol.box.{encoding.hex(encoding.utf8(concrete))}`
