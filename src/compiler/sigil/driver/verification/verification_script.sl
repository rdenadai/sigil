# The SMT-LIB 2 text of one function, and the integer operations of Sigil in it.
# Port of src/verification/script.py: each operation is written on bit
# vectors of its width, and a second time with the integers of mathematics.
from analyzer_scalars import integer_literal

export const FORM_VALUE: int64 = 0
export const FORM_SUM: int64 = 1
export const FORM_HIDDEN: int64 = 2
export const FORM_REF: int64 = 3
export const FORM_SEQ: int64 = 4

export const SHAPE_UNKNOWN: int64 = 0
export const SHAPE_ITEMS: int64 = 1
export const SHAPE_CHANGED: int64 = 2
export const SHAPE_CHOSEN: int64 = 3
export const SHAPE_JOINED: int64 = 4

# More elements than a process can hold: its addresses have 48 bits at most.
export const MOST_LENGTH: int64 = 281474976710656

const SMALLEST: int64 = -9223372036854775808
const LARGEST: int64 = 9223372036854775807

# A value of the program. The fields that count depend on the form.
export class Term:
    pub form: int64
    pub kind: string
    pub text: string = ''
    pub cell: int64 = -1
    pub tag: Option[Term] = None
    pub cases: list[CaseValue] = []
    pub length: Option[Term] = None
    pub shape: Option[Shape] = None

    fn new(form: int64, kind: string, text: string = ''):
        self.form = form
        self.kind = kind
        self.text := text

# The fields of one case of a value. A case that the value can never be is absent.
export class CaseValue:
    pub present: bool
    pub parts: list[Term]

    fn new(present: bool, parts: list[Term]):
        self.present = present
        self.parts = parts

# A statement about every element of a list, for the elements that are read later.
export class Law:
    pub answer: string
    pub length: Term
    pub contains: bool
    pub left: Term
    pub right: Term

    fn new(answer: string, length: Term, contains: bool, left: Term, right: Term):
        self.answer = answer
        self.length = length
        self.contains = contains
        self.left = left
        self.right = right

export class Shape:
    pub form: int64
    pub id: int64
    # Unknown: the elements that were read, with their indices, and the laws.
    pub places: list[Term] = []
    pub elements: list[Term] = []
    pub laws: list[Law] = []
    # Items.
    pub items: list[Term] = []
    # Changed: the same elements but one.
    pub base: Option[Term] = None
    pub index: Option[Term] = None
    pub value: Option[Term] = None
    # Chosen and joined.
    pub condition: string = ''
    pub first: Option[Term] = None
    pub second: Option[Term] = None

    fn new(form: int64, id: int64):
        self.form = form
        self.id = id

export fn value_term(kind: string, text: string) -> Term:
    return Term(FORM_VALUE, kind, text)

export fn hidden_term(kind: string, name: string) -> Term:
    return Term(FORM_HIDDEN, kind, name)

export fn sum_term(kind: string, tag: Term, cases: list[CaseValue]) -> Term:
    let made = Term(FORM_SUM, kind)
    made.tag := tag
    made.cases := cases
    return made

export fn ref_term(kind: string, cell: int64) -> Term:
    let made = Term(FORM_REF, kind)
    made.cell := cell
    return made

export fn seq_term(kind: string, length: Term, shape: Shape) -> Term:
    let made = Term(FORM_SEQ, kind)
    made.length := length
    made.shape := shape
    return made

export fn tag_of(value: Term) -> Term:
    return value.tag ?? value

export fn length_of(value: Term) -> Term:
    return value.length ?? value

export fn same_term(first: Term, second: Term) -> bool:
    if first.form != second.form or first.kind != second.kind:
        return false
    if first.form == FORM_VALUE or first.form == FORM_HIDDEN:
        return first.text == second.text
    if first.form == FORM_REF:
        return first.cell == second.cell
    if first.form == FORM_SEQ:
        let one = first.shape
        let other = second.shape
        if one is not Shape or other is not Shape:
            return false
        return one.id == other.id and same_term(length_of(first), length_of(second))
    if not same_term(tag_of(first), tag_of(second)) or first.cases.len() != second.cases.len():
        return false
    for index in 0..first.cases.len():
        let one = first.cases.get(index)
        let other = second.cases.get(index)
        if one.present != other.present or one.parts.len() != other.parts.len():
            return false
        for place in 0..one.parts.len():
            if not same_term(one.parts.get(place), other.parts.get(place)):
                return false
    return true

export fn width_of(kind: string) -> int64:
    return match kind:
        'byte' => 8
        'int8' => 8
        'int32' => 32
        'int64' => 64
        _ => 0

export fn is_signed_kind(kind: string) -> bool:
    return kind == 'int8' or kind == 'int32' or kind == 'int64'

export fn lowest_of(kind: string) -> int64:
    return match kind:
        'int8' => -128
        'int32' => -2147483648
        'int64' => SMALLEST
        _ => 0

export fn highest_of(kind: string) -> int64:
    return match kind:
        'byte' => 255
        'int8' => 127
        'int32' => 2147483647
        _ => LARGEST

export fn sort_of(kind: string) -> string:
    return kind == 'bool' ? 'Bool' : `(_ BitVec {width_of(kind)})`

# A number as a term of the integer logic.
export fn whole_number(number: int64) -> string:
    if number >= 0:
        return string(number)
    let digits = string(number)
    return `(- {digits.slice(1, digits.len())})`

# The unsigned decimal of the bits of a number at a width.
fn unsigned_text(number: int64, width: int64) -> string:
    if width < 64:
        let size: int64 = 1 << width
        return string(((number % size) + size) % size)
    if number >= 0:
        return string(number)
    let above = number + LARGEST + 1
    let low = above % 10 + 8
    let carry: int64 = low >= 10 ? 1 : 0
    let high = above // 10 + 922337203685477580 + carry
    return `{high}{low % 10}`

export fn bits(number: int64, width: int64) -> string:
    return `(_ bv{unsigned_text(number, width)} {width})`

export fn constant(number: int64, kind: string) -> Term:
    return value_term(kind, bits(number, width_of(kind)))

export fn boolean(value: bool) -> Term:
    return value_term('bool', value ? 'true' : 'false')

# The number that a literal stands for.
export fn literal_number(value: Term) -> Option[int64]:
    if value.kind == 'bool' or not value.text.starts_with('(_ bv'):
        return None
    let digits = value.text.slice(5, value.text.len()).split(' ').get(0)
    let parsed = integer_literal(digits)
    let width = width_of(value.kind)
    if parsed is int64:
        if parsed > highest_of(value.kind) and width < 64:
            let size: int64 = 1 << width
            return parsed - size
        return parsed
    let high = integer_literal(digits.slice(0, digits.len() - 1))
    let low = integer_literal(digits.slice(digits.len() - 1, digits.len()))
    if high is not int64 or low is not int64:
        return None
    return (high - 1844674407370955161) * 10 + (low - 6)

# A value as an integer of mathematics.
export fn whole(value: Term) -> string:
    let known = literal_number(value)
    if known is int64:
        return whole_number(known)
    return value.text

export fn within_text(term: string, lowest: int64, highest: int64) -> string:
    return `(and (<= {whole_number(lowest)} {term}) (<= {term} {whole_number(highest)}))`

fn extend(term: string, more: int64, signed: bool) -> string:
    let way = signed ? 'sign' : 'zero'
    return `((_ {way}_extend {more}) {term})`

# What must hold so that an operation does not stop the program.
export class Check:
    pub goal: string
    pub text: string
    # What a build can leave out when this always holds: 'overflow', 'zero', 'quotient' or 'shift'.
    pub trap: string

    fn new(goal: string, text: string, trap: string = ''):
        self.goal = goal
        self.text = text
        self.trap = trap

export class Computed:
    pub value: Term
    pub checks: list[Check]

    fn new(value: Term, checks: list[Check]):
        self.value = value
        self.checks = checks

export class Script:
    pub lines: list[string] = []
    # The same lines with integers of mathematics. A line is empty when nothing there needs its name.
    pub whole_lines: list[string] = []
    pub first_unknown: int64 = -1
    pub first_product: int64 = -1
    pub first_hard_product: int64 = -1
    pub names: int64 = 0
    # The number of each string of the source, with the empty one first.
    pub texts: map[string, int64] = {'': 0}
    # The bounds of a term that are narrower than its type, as after a conversion to a wider one.
    low_bounds: map[string, int64] = {}
    high_bounds: map[string, int64] = {}

    fn new():
        self.names := 0

    fn low(self, value: Term) -> int64:
        let known = literal_number(value)
        if known is int64:
            return known
        return self.low_bounds.get(value.text, lowest_of(value.kind))

    fn high(self, value: Term) -> int64:
        let known = literal_number(value)
        if known is int64:
            return known
        return self.high_bounds.get(value.text, highest_of(value.kind))

    fn next_name(self, prefix: string) -> string:
        self.names += 1
        return `{prefix}{self.names}`

    pub fn add(self, line: string, whole_line: string) -> None:
        self.lines.append(line)
        self.whole_lines.append(whole_line)

    fn declaration(self, name: string, kind: string) -> string:
        return `(declare-fun {name} () Int) (assert {within_text(name, lowest_of(kind), highest_of(kind))})`

    # A value of which only the type is known.
    pub fn declare(self, kind: string) -> Term:
        let name = self.next_name('v')
        let line = `(declare-fun {name} () {sort_of(kind)})`
        self.add(line, kind == 'bool' ? line : self.declaration(name, kind))
        return value_term(kind, name)

    # Give a term a name, so that no text grows with the number of its uses.
    # `exact` is the term with integers of mathematics; an empty one has no use there.
    pub fn define(self, kind: string, term: string, exact: Option[string] = None) -> Term:
        if not term.starts_with('(') or term.starts_with('(_ bv'):
            return value_term(kind, term)
        let name = self.next_name('t')
        let second = ''
        if exact is None and kind != 'bool':
            if self.first_unknown < 0:
                self.first_unknown := self.lines.len()
            second := self.declaration(name, kind)
        else:
            let text = exact ?? term
            if text != '':
                let domain = kind == 'bool' ? 'Bool' : 'Int'
                second := `(define-fun {name} () {domain} {text})`
        self.add(`(define-fun {name} () {sort_of(kind)} {term})`, second)
        return value_term(kind, name)

    pub fn add_fact(self, term: string) -> None:
        self.add(`(assert {term})`, `(assert {term})`)

    fn condition(self, goal: string, exact: string, text: string, trap: string = '') -> Check:
        return Check(self.define('bool', goal, exact).text, text, trap)

    pub fn both(self, left: string, right: string) -> string:
        if left == 'false' or right == 'false':
            return 'false'
        if left == 'true':
            return right
        return right == 'true' ? left : self.define('bool', `(and {left} {right})`).text

    pub fn negated(self, term: string) -> string:
        if term == 'true':
            return 'false'
        if term == 'false':
            return 'true'
        return self.define('bool', `(not {term})`).text

    pub fn either(self, left: string, right: string) -> string:
        if left == 'true' or right == 'true':
            return 'true'
        if left == 'false':
            return right
        return right == 'false' ? left : self.define('bool', `(or {left} {right})`).text

    pub fn hide(self, kind: string) -> Term:
        return hidden_term(kind, self.next_name('h'))

    # The first value under the condition, else the second one of the same type.
    pub fn choose(self, condition: string, first: Term, second: Term) -> Term:
        if condition == 'true' or same_term(first, second):
            return first
        if condition == 'false':
            return second
        if first.form == FORM_HIDDEN or second.form == FORM_HIDDEN:
            return self.hide(first.kind)
        if first.form == FORM_REF or second.form == FORM_REF:
            return self.hide(first.kind)
        if first.form == FORM_SEQ:
            let length = self.choose(condition, length_of(first), length_of(second))
            let one = first.shape
            let other = second.shape
            if one is Shape and other is Shape and one.id == other.id:
                return seq_term(first.kind, length, one)
            self.names += 1
            let chosen = Shape(SHAPE_CHOSEN, self.names)
            chosen.condition := condition
            chosen.first := first
            chosen.second := second
            return seq_term(first.kind, length, chosen)
        if first.form == FORM_SUM:
            let cases: list[CaseValue] = []
            for index in 0..first.cases.len():
                let one = first.cases.get(index)
                let other = second.cases.get(index)
                if not one.present:
                    cases.append(other)
                else if not other.present:
                    # Only one of the two can be this case, so only its fields can be read.
                    cases.append(one)
                else:
                    let parts: list[Term] = []
                    for place in 0..one.parts.len():
                        parts.append(self.choose(condition, one.parts.get(place), other.parts.get(place)))
                    cases.append(CaseValue(true, parts))
            return sum_term(first.kind, self.choose(condition, tag_of(first), tag_of(second)), cases)
        let exact = `(ite {condition} {whole(first)} {whole(second)})`
        return self.define(first.kind, `(ite {condition} {first.text} {second.text})`, exact)

    # Convert an integer to a type that holds every value of its own.
    pub fn widen(self, value: Term, kind: string) -> Term:
        if value.kind == kind:
            return value
        let known = literal_number(value)
        if known is int64:
            return constant(known, kind)
        let more = width_of(kind) - width_of(value.kind)
        let result = self.define(kind, extend(value.text, more, value.kind != 'byte'), whole(value))
        self.low_bounds.set(result.text, self.low(value))
        self.high_bounds.set(result.text, self.high(value))
        return result

    # `+`, `-` and `*`, which stop the program when the result does not fit.
    pub fn arithmetic(self, operator: string, left: Term, right: Term) -> Computed:
        let kind = left.kind
        let width = width_of(kind)
        let more = operator == '*' ? width : 1
        let signed = kind != 'byte'
        let name = operator == '+' ? 'bvadd' : operator == '-' ? 'bvsub' : 'bvmul'
        if operator == '*':
            if self.first_product < 0:
                self.first_product := self.lines.len()
            if self.first_hard_product < 0 and literal_number(left) is None and literal_number(right) is None:
                self.first_hard_product := self.lines.len()
        let exact = `({operator} {whole(left)} {whole(right)})`
        let result = self.define(kind, `({name} {left.text} {right.text})`, exact)
        let word = operator == '+' ? 'sum' : operator == '-' ? 'difference' : 'product'
        let text = `this {word} fits {kind}`
        let fits = true
        let smallest = LARGEST
        let largest = SMALLEST
        for one in [self.low(left), self.high(left)]:
            for other in [self.low(right), self.high(right)]:
                let found = exact_result(operator, one, other)
                if found is int64:
                    smallest := found < smallest ? found : smallest
                    largest := found > largest ? found : largest
                else:
                    fits := false
        if fits and lowest_of(kind) <= smallest and largest <= highest_of(kind):
            # It always fits, as a product of two `int32` in `int64`, which is hard for a solver.
            self.low_bounds.set(result.text, smallest)
            self.high_bounds.set(result.text, largest)
            return Computed(result, [Check('true', text, 'overflow')])
        let sides = `{extend(left.text, more, signed)} {extend(right.text, more, signed)}`
        let goal = `(= {extend(result.text, more, signed)} ({name} {sides}))`
        let inside = within_text(result.text, lowest_of(kind), highest_of(kind))
        return Computed(result, [self.condition(goal, inside, text, 'overflow')])

    # `//` and `%` of signed integers, which round the quotient down.
    pub fn division(self, operator: string, left: Term, right: Term) -> Computed:
        let kind = left.kind
        let width = width_of(kind)
        let zero = bits(0, width)
        let minus_one = bits(-1, width)
        let checks = [self.condition(`(distinct {right.text} {zero})`, `(distinct {whole(right)} 0)`,
                                     'this divisor is not 0', 'zero')]
        let divisor = right
        if operator == '%':
            divisor := self.define(kind, `(ite (= {right.text} {minus_one}) {bits(1, width)} {right.text})`, '')
        else:
            let lowest = bits(lowest_of(width == 8 ? 'int8' : kind), width)
            let overflows = `(and (= {left.text} {lowest}) (= {right.text} {minus_one}))`
            let edge = `(not (and (= {whole(left)} {whole_number(lowest_of(kind))}) (= {whole(right)} (- 1))))`
            checks.append(self.condition(`(not {overflows})`, edge, `this quotient fits {kind}`, 'quotient'))
        let remainder = self.define(kind, `(bvsrem {left.text} {divisor.text})`, '').text
        let adjust = self.define(
            'bool', `(and (distinct {remainder} {zero}) (bvslt (bvxor {remainder} {divisor.text}) {zero}))`, '').text
        let result = ''
        if operator == '%':
            result := `(ite {adjust} (bvadd {remainder} {divisor.text}) {remainder})`
        else:
            let quotient = self.define(kind, `(bvsdiv {left.text} {divisor.text})`, '').text
            result := `(ite {adjust} (bvsub {quotient} {bits(1, width)}) {quotient})`
        let rounded = self.define(kind, result, rounded_text(operator, left, right))
        if operator == '%' and literal_number(right) is None:
            # What is true of every remainder. A solver finds it only after a long search.
            let above = `(and (bvsle {zero} {rounded.text}) (bvslt {rounded.text} {right.text}))`
            let below = `(and (bvsle {rounded.text} {zero}) (bvslt {right.text} {rounded.text}))`
            let bound = `(ite (bvsgt {right.text} {zero}) {above} (or (= {right.text} {zero}) {below}))`
            self.add(`(assert {bound})`, '')
        return Computed(rounded, checks)

    # An operation on two values of one type. `most_shift` is the first count that a shift refuses.
    pub fn binary(self, operator: string, left: Term, right: Term, most_shift: int64 = 0) -> Computed:
        let kind = left.kind
        let width = width_of(kind)
        if operator == '+' or operator == '-' or operator == '*':
            return self.arithmetic(operator, left, right)
        if operator == '//' or operator == '%':
            return self.division(operator, left, right)
        if operator == '<<' or operator == '>>':
            let most = most_shift == 0 ? width : most_shift
            let check = self.condition(`(bvult {right.text} {bits(most, width)})`, within_text(whole(right), 0, most - 1),
                                       `this shift count is from 0 to {most - 1}`, 'shift')
            let shift = operator == '<<' ? 'bvshl' : 'bvlshr'
            return Computed(self.define(kind, `({shift} {left.text} {right.text})`), [check])
        let name = operator == '&' ? 'bvand' : operator == '|' ? 'bvor' : 'bvxor'
        return Computed(self.define(kind, `({name} {left.text} {right.text})`), [])

    pub fn negate(self, value: Term) -> Computed:
        let lowest = bits(lowest_of(value.kind), width_of(value.kind))
        let edge = `(distinct {whole(value)} {whole_number(lowest_of(value.kind))})`
        let check = self.condition(`(distinct {value.text} {lowest})`, edge, `this negated value fits {value.kind}`,
                                   'overflow')
        return Computed(self.define(value.kind, `(bvneg {value.text})`, `(- {whole(value)})`), [check])

    pub fn complement(self, value: Term) -> Term:
        return self.define(value.kind, `(bvnot {value.text})`, `(- (- {whole(value)}) 1)`)

    pub fn compare(self, operator: string, left: Term, right: Term) -> Term:
        if operator == '==' or operator == '!=':
            let name = operator == '==' ? '=' : 'distinct'
            return self.define('bool', `({name} {left.text} {right.text})`, `({name} {whole(left)} {whole(right)})`)
        let name = operator == '<' ? 'lt' : operator == '<=' ? 'le' : operator == '>' ? 'gt' : 'ge'
        let sign = left.kind == 'byte' ? 'u' : 's'
        let exact = `({operator} {whole(left)} {whole(right)})`
        return self.define('bool', `(bv{sign}{name} {left.text} {right.text})`, exact)

    # The next value of a range. Whoever uses it knows that it fits.
    pub fn step(self, value: Term, change: int64) -> Term:
        let term = `(bvadd {value.text} {bits(change, width_of(value.kind))})`
        return self.define(value.kind, term, `(+ {whole(value)} {whole_number(change)})`)

    # An explicit conversion. One to a narrower type drops bits; only one to a byte can stop the program.
    pub fn cast(self, value: Term, kind: string) -> Computed:
        if value.kind == kind:
            return Computed(value, [])
        if kind == 'bool':
            return Computed(self.compare('!=', value, constant(0, value.kind)), [])
        let width = width_of(kind)
        let source = width_of(value.kind)
        let checks: list[Check] = []
        if kind == 'byte':
            let inside = `(bvsge {value.text} {bits(0, source)})`
            if source > 8:
                inside := `(and {inside} (bvslt {value.text} {bits(256, source)}))`
            checks.append(self.condition(inside, within_text(whole(value), 0, 255), 'this value fits byte'))
        if (kind == 'int8' or kind == 'int32') and (source > width or value.kind == 'byte' and kind == 'int8'):
            let half: int64 = 1 << (width - 1)
            let inside = value.kind == 'byte' ? `(bvult {value.text} {bits(half, source)})` :
                         `(and (bvsge {value.text} {bits(-half, source)}) (bvslt {value.text} {bits(half, source)}))`
            checks.append(self.condition(inside, within_text(whole(value), -half, half - 1), `this value fits {kind}`))
        if source < width:
            return Computed(self.widen(value, kind), checks)
        let term = source == width ? value.text : `((_ extract {width - 1} 0) {value.text})`
        let exact = whole(value)
        if kind == 'int8' or kind == 'int32':
            let half: int64 = 1 << (width - 1)
            exact := `(- (mod (+ {exact} {half}) {2 * half}) {half})`
        else if kind == 'int64':
            exact := `(- (mod (+ {exact} 9223372036854775808) 18446744073709551616) 9223372036854775808)`
        return Computed(self.define(kind, term, exact), checks)

# The exact result of an operation, or nothing when an int64 does not hold it.
fn exact_result(operator: string, left: int64, right: int64) -> Option[int64]:
    if operator == '+':
        if right > 0 and left > LARGEST - right or right < 0 and left < SMALLEST - right:
            return None
        return left + right
    if operator == '-':
        if right < 0 and left > LARGEST + right or right > 0 and left < SMALLEST + right:
            return None
        return left - right
    if left == 0 or right == 0:
        return 0
    if left == SMALLEST or right == SMALLEST:
        return None
    let one = left < 0 ? -left : left
    let other = right < 0 ? -right : right
    if one > LARGEST // other:
        return None
    return left * right

# `div` and `mod` of the solver round down when the divisor is positive.
fn rounded_text(operator: string, left: Term, right: Term) -> string:
    let name = operator == '//' ? 'div' : 'mod'
    let up = `({name} {whole(left)} {whole(right)})`
    let down = `(div (- {whole(left)}) (- {whole(right)}))`
    if operator == '%':
        down := `(- (mod (- {whole(left)}) (- {whole(right)})))`
    let known = literal_number(right)
    if known is int64:
        return known > 0 ? up : down
    return `(ite (> {right.text} 0) {up} {down})`
