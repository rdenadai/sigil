import std.formats.encoding as encoding
from analyzer_records import RecordField, RecordLayout
from source_unit import CompileUnit
from parser_ast import Node

export class LoweredRecord:
    pub name: string
    pub source_name: string
    pub fields: list[RecordField]
    pub scope: string
    pub defaults: map[string, Node] = {}
    pub default_effects: map[string, set[string]] = {}
    pub has_invariants: bool = false
    pub parameters: list[string]
    indices: map[string, int64] = {}

    fn new(name: string, source_name: string, fields: list[RecordField], scope: string, parameters: list[string] = []):
        self.name = name
        self.source_name = source_name
        self.fields = fields
        self.scope = scope
        self.parameters = parameters
        for index in 0..fields.len():
            self.indices.set(fields.get(index).name, index)

    pub fn field_index(self, name: string) -> int64:
        return self.indices.get(name, -1)

export fn record_type(name: string) -> string:
    return `%record.{encoding.hex(encoding.utf8(name))}`

export fn record_templates(units: list[CompileUnit]) -> map[string, LoweredRecord]:
    let layouts: map[string, LoweredRecord] = {}
    for unit in units:
        for layout in unit.analysis.records.ordered:
            let template = LoweredRecord(layout.name, layout.source_name, layout.fields, unit.analysis.module_name, layout.generics.names)
            template.has_invariants := layout.invariants.len() != 0
            template.defaults := layout.defaults
            for name, routine in layout.default_routines:
                if routine.inherited_defaults.len() > 0:
                    template.default_effects.set(name, routine.inherited_defaults.get(0))
            layouts.set(layout.name, template)
        for parsed in unit.nodes:
            let node = parsed
            loop node.kind in ['DerivedAttribute', 'ReprAttribute'] or node.kind == 'ExportDeclaration' and node.value == 'declaration':
                node := node.children.get(node.kind in ['DerivedAttribute', 'ReprAttribute'] ? 1 : 0)
            if node.kind == 'RecordDeclaration':
                register_record_defaults(unit, node, layouts)
            else if node.kind == 'EnumDeclaration':
                for variant in node.children:
                    if variant.kind == 'EnumVariant':
                        register_record_defaults(unit, variant, layouts)
    return layouts

fn register_record_defaults(unit: CompileUnit, declaration: Node, layouts: map[string, LoweredRecord]) -> None:
    let layout = unit.analysis.records.get(declaration.value)
    if layout is not RecordLayout:
        return
    let record_layout = layouts.get(layout.name)
    if record_layout is not LoweredRecord:
        return
    for member in declaration.children:
        if member.kind == 'RecordField' and member.children.len() > 0:
            let index: int64 = member.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
            if index < member.children.len():
                record_layout.defaults.set(member.value, member.children.get(index))
