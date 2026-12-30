from verification_program import CaseShape, Program
from verification_script import Term, CaseValue, Shape, literal_number, value_term, tag_of, length_of, width_of
from verification_script import FORM_VALUE, FORM_SUM, FORM_HIDDEN, FORM_SEQ
from verification_script import SHAPE_UNKNOWN, SHAPE_ITEMS, SHAPE_CHANGED, SHAPE_CHOSEN

# The values of a counterexample as Sigil writes them. Port of src/verification/shown.py.

# A longer list only shows its length.
const MOST_SHOWN: int64 = 8

# The number that these bits mean.
export fn number_of(value: int64, kind: string) -> int64:
    let width = width_of(kind)
    if kind == 'bool' or kind == 'byte' or width <= 0 or width >= 64:
        return value
    let half: int64 = 1 << (width - 1)
    return value >= half ? value - half - half : value

fn add_leaves(value: Term, found: list[Term]) -> None:
    if value.form == FORM_SUM:
        found.append(tag_of(value))
        for entry in value.cases:
            if entry.present:
                for part in entry.parts:
                    add_leaves(part, found)
    else if value.form == FORM_SEQ:
        sequence_leaves(value, found)
    else if value.form == FORM_VALUE:
        found.append(value)

fn sequence_leaves(value: Term, found: list[Term]) -> None:
    let pending: list[Term] = [value]
    let seen: set[int64] = {}
    loop pending.len() != 0:
        let item = pending.get(pending.len() - 1)
        let _ = pending.pop()
        found.append(length_of(item))
        let shape = item.shape
        if shape is not Shape or seen.contains(shape.id):
            continue
        seen.add(shape.id)
        if shape.form == SHAPE_UNKNOWN:
            for index in 0..shape.places.len():
                found.append(shape.places.get(index))
                add_leaves(shape.elements.get(index), found)
        else if shape.form == SHAPE_ITEMS:
            for element in shape.items:
                add_leaves(element, found)
        else if shape.form == SHAPE_CHANGED:
            found.append(shape.index ?? item)
            add_leaves(shape.value ?? item, found)
            pending.append(shape.base ?? item)
        else:
            if shape.form == SHAPE_CHOSEN:
                found.append(value_term('bool', shape.condition))
            pending.append(shape.first ?? item)
            pending.append(shape.second ?? item)

# The parts of a value that the solver knows.
export fn leaves(value: Term) -> list[Term]:
    let found: list[Term] = []
    add_leaves(value, found)
    return found

fn escaped(text: string) -> string:
    return text.replace('\\', '\\\\').replace('\'', '\\\'').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t').replace('\0', '\\0')

# Writes values, given the numbers of the solver by their names.
export class Shown:
    values: map[string, int64]
    program: Program
    unit: int64
    texts: map[string, int64]

    fn new(values: map[string, int64], program: Program, unit: int64, texts: map[string, int64]):
        self.values = values
        self.program = program
        self.unit = unit
        self.texts = texts

    fn number(self, value: Term) -> Option[int64]:
        if value.text == 'true' or value.text == 'false':
            return value.text == 'true' ? 1 : 0
        if value.text.starts_with('(_ bv'):
            return literal_number(value)
        let found = self.values.get(value.text)
        if found is int64:
            return number_of(found, value.kind)
        return None

    pub fn text(self, value: Term) -> string:
        if value.form == FORM_HIDDEN:
            return value.kind == 'none' ? 'None' : '...'
        if value.form == FORM_SUM:
            return value.kind == 'string' ? self.string_text(value) : self.case_text(value)
        if value.form == FORM_SEQ:
            return self.list_text(value)
        if value.form != FORM_VALUE:
            return '?'
        let found = self.number(value)
        if found is not int64:
            return '?'
        if value.kind == 'bool':
            return found != 0 ? 'true' : 'false'
        return string(found)

    # The solver knows the text only when it is one of the source.
    fn string_text(self, value: Term) -> string:
        let parts = value.cases.get(0).parts
        let length = self.number(parts.get(0))
        let identity = self.number(parts.get(1))
        if length is not int64 or identity is not int64:
            return '?'
        for text, number in self.texts:
            if number == identity and text.len() == length:
                return `'{escaped(text)}'`
        let plural = length == 1 ? '' : 's'
        return `'...' with {length} character{plural}`

    # The solver knows the case as a number.
    fn case_text(self, value: Term) -> string:
        let tag = self.number(tag_of(value))
        let cases = self.program.cases(self.unit, value.kind)
        if tag is not int64 or tag < 0 or tag >= cases.len() or tag >= value.cases.len():
            return '?'
        let shape = cases.get(tag)
        let parts: list[string] = []
        let entry = value.cases.get(tag)
        if entry.present:
            for part in entry.parts:
                parts.append(self.text(part))
        if self.program.is_tuple(self.unit, value.kind):
            let comma = parts.len() == 1 ? ',' : ''
            return `({', '.join(parts)}{comma})`
        if (self.program.enumeration(self.unit, value.kind) is not None or
                self.program.is_product(self.unit, value.kind)):
            let name = self.program.shown(self.unit, value.kind)
            if shape.name != '':
                name := `{name}.{shape.name}`
            let named: list[string] = []
            for index in 0..parts.len():
                named.append(`{shape.names.get(index)}: {parts.get(index)}`)
            if named.len() == 0:
                return name
            return ''.join([name, ' { ', ', '.join(named), ' }'])
        if shape.name != '' and parts.len() != 0:
            return `{shape.name}({parts.get(0)})`
        if shape.name != '' or parts.len() == 0:
            return shape.name
        return parts.get(0)

    fn list_text(self, value: Term) -> string:
        let length = self.number(length_of(value))
        if length is not int64:
            return '?'
        let shown: list[string] = []
        let count = length < MOST_SHOWN ? length : MOST_SHOWN
        for place in 0..count:
            shown.append(self.element(value, place))
        if length <= MOST_SHOWN:
            return `[{', '.join(shown)}]`
        loop shown.len() != 0 and shown.get(shown.len() - 1) == '_':
            let _ = shown.pop()
        shown.append('...')
        return `[{', '.join(shown)}] with {length} elements`

    # An element that no part of the proof reads can be any one.
    fn element(self, value: Term, wanted: int64) -> string:
        let place = wanted
        let current = value
        loop true:
            let shape = current.shape
            if shape is not Shape:
                return '?'
            if shape.form == SHAPE_ITEMS:
                return place < shape.items.len() ? self.text(shape.items.get(place)) : '?'
            if shape.form == SHAPE_UNKNOWN:
                for index in 0..shape.places.len():
                    let found = self.number(shape.places.get(index))
                    if found is int64 and found == place:
                        return self.text(shape.elements.get(index))
                return '_'
            if shape.form == SHAPE_CHANGED:
                let written = self.number(shape.index ?? current)
                if written is int64 and written == place:
                    return self.text(shape.value ?? current)
                current := shape.base ?? current
            else if shape.form == SHAPE_CHOSEN:
                let taken = self.number(value_term('bool', shape.condition))
                current := (taken is int64 and taken != 0 ? shape.first : shape.second) ?? current
            else:
                let first = shape.first ?? current
                let start = self.number(length_of(first)) ?? 0
                if place < start:
                    current := first
                else:
                    place -= start
                    current := shape.second ?? current
        return '?'
