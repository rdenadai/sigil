from lexer_core import Token
from parser_ast import Node
from analyzer_records import EnumLayout, RecordField, RecordLayout, RecordLayouts

export class DestructuredLeaf:
    pub pattern: Node
    pub kind: string

    fn new(pattern: Node, kind: string):
        self.pattern = pattern
        self.kind = kind

export record PatternBinding:
    name: string
    kind: string
    token: Token

export class PatternBindings:
    pub ordered: list[PatternBinding] = []
    kinds: map[string, string] = {}

    pub fn add(self, binding: PatternBinding) -> bool:
        if self.kinds.get(binding.name) is not None:
            return false
        self.ordered.append(binding)
        self.kinds.set(binding.name, binding.kind)
        return true

    pub fn agrees(self, other: PatternBindings) -> bool:
        if self.ordered.len() != other.ordered.len():
            return false
        for binding in self.ordered:
            if other.kinds.get(binding.name, '') != binding.kind:
                return false
        return true

export fn rest_only(pattern: Node) -> bool:
    return pattern.kind == 'ListPattern' and pattern.children.len() == 1 and pattern.children.get(0).kind == 'RestPattern'

export fn bare_wildcard(pattern: Node) -> bool:
    if pattern.kind == 'WildcardPattern':
        return true
    if pattern.kind == 'BindingPattern' or pattern.kind == 'OrPattern':
        for child in pattern.children:
            if bare_wildcard(child):
                return true
    return false

export fn irrefutable(pattern: Node) -> bool:
    if pattern.kind in ['WildcardPattern', 'IdentifierPattern', 'ShorthandPattern'] or rest_only(pattern):
        return true
    if pattern.kind == 'BindingPattern' or pattern.kind == 'OrPattern':
        for child in pattern.children:
            if not irrefutable(child):
                return false
        return true
    return false

export fn covers_fixed_tuple(pattern: Node) -> bool:
    if pattern.kind == 'TuplePattern' or pattern.kind == 'BindingPattern':
        for child in pattern.children:
            if child.kind != 'RestPattern' and not covers_fixed_tuple(child):
                return false
        return true
    return irrefutable(pattern)

fn gather_choices(pattern: Node, choices: list[Node]) -> None:
    if pattern.kind == 'BindingPattern' or pattern.kind == 'OrPattern':
        for child in pattern.children:
            gather_choices(child, choices)
    else:
        choices.append(pattern)

export fn variant_name(pattern: Node) -> string:
    let parts = pattern.value.split('.')
    return parts.get(parts.len() - 1)

fn selects_variant(pattern: Node, enumeration: EnumLayout, variant: string) -> bool:
    if pattern.kind == 'WildcardPattern':
        return true
    let name = variant_name(pattern)
    if pattern.kind == 'ShorthandPattern' or (pattern.kind == 'IdentifierPattern' and enumeration.records.get(name) is None):
        return true
    return name == variant

fn covers_variant(pattern: Node, subject: string, enumeration: EnumLayout, variant: string, records: RecordLayouts) -> bool:
    if not selects_variant(pattern, enumeration, variant) or not records.variant_viable(enumeration, variant, subject):
        return false
    let layout = records.get(enumeration.records.get(variant, ''))
    if layout is RecordLayout:
        let arguments = records.variant_arguments(enumeration, variant, subject)
        if arguments is not list[string]:
            if not subject.contains('$'):
                return false
            let shaped = enumeration.variant_results.get(variant, '')
            arguments := records.variant_arguments(enumeration, variant, shaped)
            if arguments is not list[string]:
                return false
        let kind = records.apply_type(layout.name, arguments ?? [])
        let substitutions = records.bindings(layout, kind)
        for field in pattern.children:
            if field.kind == 'RestPattern':
                continue
            let entry = layout.field(field.value)
            if entry is RecordField and not covers_match(records.substitute(entry.kind, substitutions), [field.children.get(0)], records):
                return false
    return true

fn enum_coverage(subject: string, enumeration: EnumLayout, choices: list[Node], records: RecordLayouts) -> set[string]:
    let covered: set[string] = {}
    for variant in enumeration.variants:
        for choice in choices:
            if covers_variant(choice, subject, enumeration, variant, records):
                covered.add(variant)
                break
    return covered

export fn unreachable_variant(pattern: Node, subject: string, enumeration: EnumLayout, earlier: list[Node], records: RecordLayouts) -> bool:
    let choices: list[Node] = []
    for previous in earlier:
        gather_choices(previous, choices)
    let covered = enum_coverage(subject, enumeration, choices, records)
    let current: list[Node] = []
    gather_choices(pattern, current)
    for variant in enumeration.variants:
        if not records.variant_viable(enumeration, variant, subject):
            continue
        for choice in current:
            if selects_variant(choice, enumeration, variant) and not covered.contains(variant):
                return false
    return true

export fn combined_variant_fields(patterns: list[Node], subject: string, enumeration: EnumLayout, records: RecordLayouts) -> bool:
    let choices: list[Node] = []
    for pattern in patterns:
        gather_choices(pattern, choices)
    let covered = enum_coverage(subject, enumeration, choices, records)
    for variant in enumeration.variants:
        if covered.contains(variant):
            continue
        let matching = 0
        for choice in choices:
            if selects_variant(choice, enumeration, variant):
                matching += 1
        if matching > 1:
            return true
    return false

fn tuple_boolean_width(kind: string, records: RecordLayouts) -> int64:
    if kind == 'bool':
        return 1
    let width: int64 = 0
    if records.base(kind) == 'tuple':
        for field in records.arguments(kind):
            width += tuple_boolean_width(field, records)
            if width > 8:
                return width
    return width

fn matches_tuple_case(pattern: Node, kind: string, bits: int64, offset: int64, records: RecordLayouts) -> bool:
    if irrefutable(pattern):
        return true
    if pattern.kind in ['BindingPattern', 'OrPattern']:
        for child in pattern.children:
            if matches_tuple_case(child, kind, bits, offset, records):
                return true
        return false
    if kind == 'bool' and pattern.kind == 'BooleanLiteral':
        let active = ((bits >> offset) & 1) != 0
        return (pattern.value == 'true') == active
    if records.base(kind) != 'tuple' or pattern.kind != 'TuplePattern':
        return false
    let fields = records.arguments(kind)
    let field_index: int64 = 0
    let bit = offset
    for index in 0..pattern.children.len():
        let child = pattern.children.get(index)
        if child.kind == 'RestPattern':
            let ending = fields.len() - (pattern.children.len() - index - 1)
            loop field_index < ending:
                bit += tuple_boolean_width(fields.get(field_index), records)
                field_index += 1
            continue
        if field_index >= fields.len():
            return false
        let field = fields.get(field_index)
        if not matches_tuple_case(child, field, bits, bit, records):
            return false
        bit += tuple_boolean_width(field, records)
        field_index += 1
    return field_index == fields.len()

fn covers_boolean_tuple(subject: string, patterns: list[Node], records: RecordLayouts) -> bool:
    # Values in other fields must be covered by irrefutable patterns.
    # Keep the finite part bounded so a wide tuple cannot make the analysis exponential.
    let width = tuple_boolean_width(subject, records)
    if width == 0 or width > 8:
        return false
    for bits in 0..(1 << width):
        let covered = false
        for pattern in patterns:
            if matches_tuple_case(pattern, subject, bits, 0, records):
                covered := true
                break
        if not covered:
            return false
    return true

export fn covers_match(subject: string, patterns: list[Node], records: RecordLayouts) -> bool:
    let choices: list[Node] = []
    for pattern in patterns:
        gather_choices(pattern, choices)
    let enumeration = records.enum_type(subject)
    if enumeration is EnumLayout:
        let covered = enum_coverage(subject, enumeration, choices, records)
        for variant in enumeration.variants:
            if not covered.contains(variant) and records.variant_viable(enumeration, variant, subject):
                return false
        return true
    if records.base(subject) == 'Option':
        let payload = records.arguments(subject).get(0)
        let variants = records.enum_type(payload)
        let absent = false
        let present: list[Node] = []
        for choice in choices:
            if choice.kind == 'NoneLiteral':
                absent := true
            else if choice.kind == 'TypePattern':
                present.append(choice.children.get(0))
            else if variants is EnumLayout and variants.records.get(variant_name(choice)) is not None:
                present.append(choice)
            else if irrefutable(choice):
                return true
        return absent and covers_match(payload, present, records)
    let truth = false
    let falsehood = false
    let ok: list[Node] = []
    let err: list[Node] = []
    for choice in choices:
        if irrefutable(choice):
            return true
        if choice.kind == 'BooleanLiteral':
            truth := truth or choice.value == 'true'
            falsehood := falsehood or choice.value == 'false'
        else if choice.kind == 'NoneLiteral':
            if subject == 'none':
                return true
        else if choice.kind == 'ResultPattern':
            if choice.value == 'Ok':
                ok.append(choice.children.get(0))
            else:
                err.append(choice.children.get(0))
    if subject == 'bool':
        return truth and falsehood
    if records.base(subject) == 'tuple':
        return covers_boolean_tuple(subject, choices, records)
    if records.base(subject) == 'Result':
        let arguments = records.arguments(subject)
        return covers_match(arguments.get(0), ok, records) and covers_match(arguments.get(1), err, records)
    return false

export fn names_missing_cases(subject: string, records: RecordLayouts) -> bool:
    return subject == 'bool' or records.base(subject) == 'Result'

export fn var_pattern(pattern: Node) -> bool:
    return pattern.kind == 'IdentifierPattern' or pattern.kind == 'ShorthandPattern'
