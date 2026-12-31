from analyzer_scalars import refinement_storage
from analyzer_classes import ClassField, ClassLayout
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
    pub refines_subject: bool = false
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

fn tuple_boolean_width(kind: string, records: RecordLayouts) -> int64:
    if refinement_storage(kind) == 'bool':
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
        let owner = records.enum_type(kind)
        return owner is not EnumLayout or owner.records.get(variant_name(pattern)) is None
    if pattern.kind in ['BindingPattern', 'OrPattern']:
        for child in pattern.children:
            if matches_tuple_case(child, kind, bits, offset, records):
                return true
        return false
    if kind == 'none' and pattern.kind == 'NoneLiteral':
        return true
    if refinement_storage(kind) == 'bool' and pattern.kind == 'BooleanLiteral':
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
    if width > 8:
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
            else:
                present.append(choice)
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
    if refinement_storage(subject) == 'bool':
        return truth and falsehood
    if records.base(subject) == 'tuple':
        return covers_boolean_tuple(subject, choices, records)
    if records.base(subject) == 'Result':
        let arguments = records.arguments(subject)
        return covers_match(arguments.get(0), ok, records) and covers_match(arguments.get(1), err, records)
    return false

export fn names_missing_cases(subject: string, records: RecordLayouts) -> bool:
    return refinement_storage(subject) == 'bool' or records.base(subject) == 'Result'

export fn var_pattern(pattern: Node) -> bool:
    return pattern.kind == 'IdentifierPattern' or pattern.kind == 'ShorthandPattern'

# Specialize one column of the remaining arms at a time. Keep fields on
# the same row so that (Red, _) and (_, true) cannot cover (Green, false).
class Coverage:
    records: RecordLayouts
    wildcard: Node
    steps: int64 = 0

    selected: map[string, string]

    fn new(records: RecordLayouts, wildcard: Node, selected: map[string, string]):
        self.selected = selected
        self.records = records
        self.wildcard = wildcard

    fn choices(self, kind: string) -> list[string]:
        if kind == 'none':
            return ['None']
        if refinement_storage(kind) == 'bool':
            return ['true', 'false']
        let family = self.records.base(kind)
        if family == 'Option':
            return ['None', 'present']
        if family == 'Union':
            return self.records.arguments(kind)
        if family == 'Result':
            return ['Ok', 'Err']
        let owner = self.records.enum_type(kind)
        if owner is EnumLayout:
            return owner.variants
        return ['_']

    fn accepts_all(self, kind: string, pattern: Node) -> bool:
        if pattern.kind == 'WildcardPattern' or pattern.kind == 'ShorthandPattern':
            return true
        if pattern.kind == 'IdentifierPattern':
            let payload = self.records.base(kind) == 'Option' ? self.records.arguments(kind).get(0) : kind
            if self.records.base(payload) == 'Union' and self.selected.contains(`{pattern.token.line}:{pattern.token.column}`):
                return false
            let owner = self.records.enum_type(payload)
            return owner is not EnumLayout or owner.records.get(variant_name(pattern)) is None
        return rest_only(pattern) and self.records.base(kind) == 'list'

    fn selects(self, pattern: Node, kind: string, choice: string) -> bool:
        if self.accepts_all(kind, pattern):
            return true
        let family = self.records.base(kind)
        if family == 'none':
            return pattern.kind == 'NoneLiteral'
        if family == 'Option':
            return (pattern.kind == 'NoneLiteral') == (choice == 'None')
        if family == 'Union':
            # Resolve aliases and generic arguments at the same site as
            # the binding. Different instantiations can share a base name.
            let selected = self.selected.get(`{pattern.token.line}:{pattern.token.column}`, '')
            return selected == choice or self.records.base(selected) == 'Union' and self.records.arguments(selected).contains(choice)
        if refinement_storage(kind) == 'bool':
            return pattern.kind == 'BooleanLiteral' and pattern.value == choice
        if family == 'Result':
            return pattern.kind == 'ResultPattern' and pattern.value == choice
        if family in ['tuple', 'tuple...']:
            return pattern.kind == 'TuplePattern'
        if self.records.enum_type(kind) is not None:
            return variant_name(pattern) == choice
        return pattern.kind == 'StructPattern' and (self.records.contains(kind) or self.records.class_layouts.get(family) is not None)

    fn field_pattern(self, part: Node, name: string) -> Node:
        for field in part.children:
            if field.kind != 'RestPattern' and field.value == name and field.children.len() > 0:
                return field.children.get(0)
        return self.wildcard

    fn parts(self, pattern: Node, kind: string, fields: list[string], width: int64) -> list[Node]:
        let result: list[Node] = []
        if self.accepts_all(kind, pattern):
            for index in 0..width:
                result.append(self.wildcard)
            return result
        let family = self.records.base(kind)
        if family in ['Option', 'Union'] and width == 1:
            result.append(pattern.kind == 'TypePattern' ? pattern.children.get(0) : pattern)
        else if family == 'Result':
            result.append(pattern.children.get(0))
        else if family in ['tuple', 'tuple...']:
            for index in 0..width:
                if index < pattern.children.len() and pattern.children.get(index).kind != 'RestPattern':
                    result.append(pattern.children.get(index))
                else:
                    result.append(self.wildcard)
        else:
            for name in fields:
                result.append(self.field_pattern(pattern, name))
        return result

    fn render(self, kind: string, choice: string, fields: list[string], parts: list[string]) -> string:
        let family = self.records.base(kind)
        if family == 'Result':
            return `{choice}({parts.get(0)})`
        if family == 'Option':
            if choice == 'None':
                return 'None'
            if parts.get(0) != '_':
                return parts.get(0)
            # A wildcard would also accept None. Select a real payload.
            let inner = self.records.arguments(kind).get(0)
            let owner = self.records.enum_type(inner)
            if owner is EnumLayout:
                for variant in owner.variants:
                    if self.records.variant_viable(owner, variant, inner):
                        return variant
            return `_: {self.records.shown(inner, source_types=true)}`
        if family == 'Union':
            return parts.get(0) == '_' ? `_: {self.records.shown(choice, source_types=true)}` : parts.get(0)
        if family in ['tuple', 'tuple...']:
            for value in parts:
                if value != '_':
                    return family == 'tuple...' ? `({parts.get(0)}, ..._)` : `({', '.join(parts)})`
            return '_'
        let selected: list[string] = []
        for index in 0..fields.len():
            if parts.get(index) != '_':
                selected.append(`{fields.get(index)}: {parts.get(index)}`)
        if selected.len() == 0:
            return choice
        let layout = self.records.get(kind)
        let label = choice != '_' ? choice : layout is RecordLayout ? layout.source_name : self.records.shown(kind, source_types=true)
        return ''.join([label, ' { ', ', '.join(selected), ' }'])

    # A successful proof returns no witness. Otherwise the first entry
    # describes the current column, followed by a witness for its siblings.
    fn explore(self, columns: list[string], rows: list[list[Node]], depth: int64) -> list[string]:
        self.steps += 1 + rows.len()
        if self.steps > 20000 or depth > 128:
            return ['@limit']
        if rows.len() == 0:
            let missing: list[string] = []
            for column in columns:
                missing.append('_')
            return missing
        if columns.len() == 0:
            return []
        let kind = columns.get(0)
        let active = false
        for row in rows:
            if not self.accepts_all(kind, row.get(0)):
                active := true
            else:
                let total = true
                for index in 1..columns.len():
                    if not self.accepts_all(columns.get(index), row.get(index)):
                        total := false
                        break
                if total:
                    return []
        # Wildcard rows alone may already prove the suffix is total.
        # Try them once before duplicating those rows across a wide enum.
        if not active or columns.len() > 1 and rows.len() > 8 and self.choices(kind).len() > 4:
            let rest: list[string] = []
            for index in 1..columns.len():
                rest.append(columns.get(index))
            let tails: list[list[Node]] = []
            for row in rows:
                if active and not self.accepts_all(kind, row.get(0)):
                    continue
                let tail: list[Node] = []
                for index in 1..columns.len():
                    tail.append(row.get(index))
                tails.append(tail)
            let witness = self.explore(rest, tails, depth + 1)
            if witness.len() == 0 or witness.get(0) == '@limit':
                return witness
            if not active:
                let result = ['_']
                for value in witness:
                    result.append(value)
                return result
        for choice in self.nested_choices(kind, rows):
            let witness = self.split(columns, rows, choice, depth)
            if witness.len() != 0:
                return witness
        return []

    # For a missing nested variant, prefer an unmentioned constructor
    # that imposes no new type equalities. Still explore every alternative.
    fn nested_choices(self, kind: string, rows: list[list[Node]]) -> list[string]:
        let owner = self.records.enum_type(kind)
        if owner is not EnumLayout or owner.variant_results.len() == 0:
            return self.choices(kind)
        let choices: list[string] = []
        for row in rows:
            let alternatives: list[Node] = []
            gather_choices(row.get(0), alternatives)
            for part in alternatives:
                if part.kind in ['IdentifierPattern', 'BareStructPattern', 'StructPattern']:
                    let name = variant_name(part)
                    if owner.variants.contains(name) and not choices.contains(name):
                        choices.append(name)
        for name in owner.variants:
            if not owner.variant_results.contains(name) and not choices.contains(name):
                choices.append(name)
        for name in owner.variants:
            if not choices.contains(name):
                choices.append(name)
        return choices

    fn split(self, columns: list[string], rows: list[list[Node]], choice: string, depth: int64) -> list[string]:
        let kind = columns.get(0)
        let family = self.records.base(kind)
        let inner: list[string] = []
        let fields: list[string] = []
        let equations: map[string, string] = {}
        let owner = self.records.enum_type(kind)
        let layout = self.records.get(kind)
        let arguments: map[string, string] = {}
        if owner is EnumLayout:
            layout := self.records.get(owner.records.get(choice, ''))
            let template = owner.variant_results.get(choice, '')
            if template != '':
                let site = `coverage_{depth}`
                if not self.records.solve_variant_equations(kind, self.records.rename_variant_parameters(owner, template, site), equations):
                    return []
                for name in owner.generics.names:
                    arguments.set(`${name}`, self.records.effective_arm_kind(`$__variant_{site}_{name}`, equations))
        if family in ['tuple', 'tuple...']:
            inner := self.records.arguments(kind).clone()
        else if family == 'Option' and choice == 'present':
            inner.append(self.records.arguments(kind).get(0))
        else if family == 'Union':
            inner.append(choice)
        else if family == 'Result':
            inner.append(self.records.arguments(kind).get(choice == 'Ok' ? 0 : 1))
        else if layout is RecordLayout:
            if arguments.len() == 0:
                arguments := self.records.bindings(layout, kind)
            for entry in layout.fields:
                fields.append(entry.name)
                inner.append(self.records.substitute(entry.kind, arguments))
        else:
            let object_layout = self.records.class_layouts.get(family)
            if object_layout is ClassLayout:
                for ancestor in object_layout.order:
                    let holder = self.records.class_layouts.get(ancestor)
                    if holder is ClassLayout:
                        let bindings = self.records.class_bindings(self.records.class_as(kind, holder.name))
                        for name in holder.fields.keys():
                            let entry = holder.fields.get(name)
                            if entry is ClassField and not fields.contains(name):
                                fields.append(name)
                                inner.append(self.records.substitute(entry.kind, bindings))
        let width = inner.len()
        for index in 1..columns.len():
            inner.append(self.records.effective_arm_kind(columns.get(index), equations))
        let selected: list[list[Node]] = []
        for row in rows:
            let alternatives: list[Node] = []
            gather_choices(row.get(0), alternatives)
            for part in alternatives:
                if self.selects(part, kind, choice):
                    let next = self.parts(part, kind, fields, width)
                    for index in 1..row.len():
                        next.append(row.get(index))
                    selected.append(next)
        let missing: list[string] = []
        if selected.len() == 0:
            for column in inner:
                missing.append('_')
        else:
            missing := self.explore(inner, selected, depth + 1)
            if missing.len() == 0 or missing.get(0) == '@limit':
                return missing
        let components: list[string] = []
        for index in 0..width:
            components.append(missing.get(index))
        let result = [self.render(kind, choice, fields, components)]
        for index in width..missing.len():
            result.append(missing.get(index))
        return result

    pub fn find(self, kind: string, patterns: list[Node]) -> list[string]:
        let rows: list[list[Node]] = []
        for pattern in patterns:
            rows.append([pattern])
        let missing: list[string] = []
        for choice in self.choices(kind):
            let witness = self.split([kind], rows, choice, 0)
            if witness.len() > 0:
                if witness.get(0) == '@limit':
                    return ['@limit']
                # A member can be only partially covered. Expand its variants
                # without losing the selections of qualified or typed arms.
                let family = self.records.base(kind)
                let member = family == 'Union' ? choice : (family == 'Option' and choice == 'present' ? self.records.arguments(kind).get(0) : '')
                let owner = self.records.enum_type(member)
                if owner is EnumLayout:
                    let prior_count = missing.len()
                    let nested: list[list[Node]] = []
                    for pattern in patterns:
                        let alternatives: list[Node] = []
                        gather_choices(pattern, alternatives)
                        for part in alternatives:
                            if self.selects(part, kind, choice):
                                nested.append(self.parts(part, kind, [], 1))
                    for variant in owner.variants:
                        let absent = self.split([member], nested, variant, 1)
                        if absent.len() > 0:
                            if absent.get(0) == '@limit':
                                return ['@limit']
                            missing.append(`{owner.source_name}.{absent.get(0)}`)
                    if missing.len() > prior_count:
                        continue
                missing.append(witness.get(0))
        return missing

export fn missing_patterns(subject: string, patterns: list[Node], records: RecordLayouts, token: Token,
                           selected: map[string, string]) -> list[string]:
    let coverage = Coverage(records, Node('WildcardPattern', '_', token, []), selected)
    return coverage.find(subject, patterns)

# Catch clauses dispatch on the error payload. An Err wrapper belongs to
# each alternative independently, including alternatives nested in a bind.
export fn catch_payload_pattern(pattern: Node) -> Node:
    if pattern.kind == 'ResultPattern':
        if pattern.value == 'Err':
            return catch_payload_pattern(pattern.children.get(0))
        # Only an error enters catch dispatch. A success pattern neither
        # binds its payload nor prevents later clauses from matching.
        return Node('ImpossibleCatchPattern', '', pattern.token, [])
    if pattern.kind not in ['OrPattern', 'BindingPattern']:
        return pattern
    let children: list[Node] = []
    for child in pattern.children:
        children.append(catch_payload_pattern(child))
    return Node(pattern.kind, pattern.value, pattern.token, children)
