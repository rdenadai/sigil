import std.formats.encoding as encoding
from analyzer_records import RecordField
from codegen_unit import CompileUnit

export class LoweredRecord:
    pub name: string
    pub fields: list[RecordField]
    indices: map[string, int64] = {}

    fn new(name: string, fields: list[RecordField]):
        self.name = name
        self.fields = fields
        for index in 0..fields.len():
            self.indices.set(fields.get(index).name, index)

    pub fn field_index(self, name: string) -> int64:
        return self.indices.get(name, -1)

export fn record_type(name: string) -> string:
    return `%record.{encoding.hex(encoding.utf8(name))}`

export fn record_layouts(units: list[CompileUnit]) -> map[string, LoweredRecord]:
    let layouts: map[string, LoweredRecord] = {}
    for unit in units:
        for layout in unit.analysis.records.ordered:
            if layout.generics.names.len() == 0:
                layouts.set(layout.name, LoweredRecord(layout.name, layout.fields))
    return layouts
