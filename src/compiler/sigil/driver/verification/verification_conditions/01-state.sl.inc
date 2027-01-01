from analyzer_comptime_eval import constant_site
from analyzer_records import RecordLayout, EnumLayout, RefinementLayout
from analyzer_scalars import integer_literal, integer_type, refinement_storage
from analyzer_symbols import Signature
from lexer_core import Token
from parser_ast import Node
from source_text import decode_source_text
from source_unit import CompileUnit, arithmetic_proof_site
from verification_program import CaseShape, ModuleConstant, Program, Target, UnitFacts, node_site, nodes_of, loop_has_measure, always_true
from verification_script import Term, CaseValue, Law, Shape, Check, Computed, Script, MOST_LENGTH
from verification_script import FORM_VALUE, FORM_SUM, FORM_HIDDEN, FORM_REF, FORM_SEQ
from verification_script import SHAPE_UNKNOWN, SHAPE_ITEMS, SHAPE_CHANGED, SHAPE_CHOSEN, SHAPE_JOINED
from verification_script import boolean, constant, value_term, hidden_term, sum_term, ref_term, seq_term
from verification_script import tag_of, length_of, same_term, literal_number, lowest_of, highest_of, width_of

# Turn a function into the conditions that have to hold wherever it can stop
# the program. Port of src/verification/{conditions,calls,loops,sequences,
# sums,products,text,definitions,lemmas}.py.

# Enough for a long function, and a bound for calls that repeat their work in each other.
const MOST_STEPS: int64 = 20000
# A follower runs on the 1 MiB stack of a task, which a compiler built without optimization overflows near 800
# expressions inside each other. So it takes a new stack each time it gets this much deeper.
const STACK_DEPTH: int64 = 200
# What `followed` follows: one of these, or the branches of a condition from this index on.
const AS_EXPRESSION: int64 = -2
const AS_STATEMENT: int64 = -1
const CALL_DEPTH: int64 = 2
# Where a list of which only the type is known is: a variable, a record, or
# another list, whose elements it shares.
const SHARED: int64 = 0
const FROZEN: int64 = 1
const INSIDE: int64 = 2
const MOST_ITEMS: int64 = 32
const MOST_READS: int64 = 64
# Each call of a function is compared with so many earlier ones.
const MOST_RELATED: int64 = 12
# What a value of a type that holds itself shows of the others.
const MOST_DEPTH: int64 = 3

# The program uses something that has no exact translation.
export class Gap:
    pub reason: string
    pub token: Option[Token] = None
    pub site: string = ''
    # The call of a lemma rests on something without a complete proof.
    pub no_fact: bool = false

    fn new(reason: string):
        self.reason = reason

fn gap_at(node: Node, reason: string) -> Gap:
    let found = Gap(reason)
    found.token := node.token
    found.site := node_site(node)
    return found

export class NamedTerm:
    pub name: string
    pub value: Term

    fn new(name: string, value: Term):
        self.name = name
        self.value = value

# A call that is known by its contract only, for the counterexample.
export class CallShown:
    pub name: string
    pub arguments: list[Term]
    pub result: Term
    pub path: string

    fn new(name: string, arguments: list[Term], result: Term, path: string):
        self.name = name
        self.arguments = arguments
        self.result = result
        self.path = path

# What must hold where the program gets to `token`, given the first `facts` lines of the script.
export class Obligation:
    pub text: string
    pub token: Token
    pub goal: string
    pub path: string
    pub facts: int64
    pub calls: int64 = 0
    # The number of the last name in the script then.
    pub names: int64 = 0
    # The assumptions of a function or of a call: no goal has to hold.
    pub consistency: bool = false
    pub before: int64 = 0
    pub place: string = ''
    pub message: string = ''
    # The variables of the loops before it, and whether it is inside of one.
    pub states: list[NamedTerm] = []
    pub in_loop: bool = false
    pub key: string = ''

    fn new(text: string, token: Token, goal: string, path: string, facts: int64):
        self.text = text
        self.token = token
        self.goal = goal
        self.path = path
        self.facts = facts

# A function to verify. Without a routine verification does not follow it;
# code outside functions has no name.
export class Subject:
    pub name: string
    pub unit: int64
    pub node: Node
    pub routine: Option[Signature] = None
    pub reason: string = ''
    pub is_main: bool = false
    # The parameters that the solver chooses, when a test has others, such as fixtures.
    pub generated: Option[list[string]] = None

    fn new(name: string, unit: int64, node: Node):
        self.name = name
        self.unit = unit
        self.node = node

# A check of the program that a build can leave out, as `--verify=remove` does.
export class CheckSite:
    # The key by which code generation finds it.
    pub site: string
    # 'assert' for one of the source, 'call' for the checks that a call runs, 'check' for any other.
    pub kind: string
    # What must hold so that it holds, and that it does not stop the program in another way.
    pub needs: set[string] = {}
    # The functions that run in it, of which only the contract was read.
    pub uses: set[string] = {}
    # The clauses that it tests.
    pub clauses: list[Node] = []
    # The called function of a call.
    pub unit: int64 = -1
    pub name: string = ''

    fn new(site: string, kind: string):
        self.site = site
        self.kind = kind

export class Conditions:
    pub script: Script
    pub obligations: list[Obligation]
    pub parameters: list[NamedTerm]
    pub calls: list[CallShown]
    pub partial: bool
    pub has_loop: bool
    # The functions of which only the contract was read.
    pub uses: set[string]
    # The lemmas that it calls, and the functions in those calls.
    pub rests: set[string]
    pub unit: int64
    pub checks: map[string, CheckSite] = {}
    # The operations of the function itself that can stop it, with what must hold so that they do not.
    pub traps: map[string, set[string]] = {}

    fn new(script: Script, obligations: list[Obligation], parameters: list[NamedTerm], calls: list[CallShown],
           partial: bool, has_loop: bool, uses: set[string], rests: set[string], unit: int64):
        self.script = script
        self.obligations = obligations
        self.parameters = parameters
        self.calls = calls
        self.partial = partial
        self.has_loop = has_loop
        self.uses = uses
        self.rests = rests
        self.unit = unit

class Way:
    pub path: string
    pub value: Option[Term] = None
    pub cells: map[int64, Term]

    fn new(path: string, cells: map[int64, Term]):
        self.path = path
        self.cells = cells

# A loop whose body is followed: the states that go back to its test, and the ones that leave it.
class LoopFrame:
    pub again: list[Way] = []
    pub leaves: list[Way] = []

    fn new():
        self.again := []

# The names of one call. A name leads to a cell, and the cells of all frames have their values together.
class Frame:
    pub unit: int64
    pub returns: string
    pub scopes: list[map[string, int64]] = []
    pub results: list[Way] = []
    pub loops: list[LoopFrame] = []

    fn new(unit: int64, returns: string):
        self.unit = unit
        self.returns = returns
        let first: map[string, int64] = {}
        self.scopes.append(first)

class Fork:
    pub path: string
    pub cells: map[int64, Term]
    pub condition: string
    pub first_path: string = ''
    pub first_cells: map[int64, Term] = {}

    fn new(path: string, cells: map[int64, Term], condition: string):
        self.path = path
        self.cells = cells
        self.condition = condition

class Ways:
    pub first: Option[Term]
    pub second: Option[Term]

    fn new(first: Option[Term], second: Option[Term]):
        self.first = first
        self.second = second

class Memo:
    pub source: string
    pub arguments: list[Term]
    pub result: Term
    pub contents: Term

    fn new(source: string, arguments: list[Term], result: Term, contents: Term):
        self.source = source
        self.arguments = arguments
        self.result = result
        self.contents = contents

class Matched:
    pub condition: string
    pub names: list[NamedTerm]

    fn new(condition: string, names: list[NamedTerm]):
        self.condition = condition
        self.names = names

fn method_names() -> list[string]:
    return ['get', 'set', 'contains', 'append', 'len', 'clone']

fn node_name(node: Node) -> string:
    return match node.kind:
        'FunctionDeclaration' => 'a function inside another one'
        'LambdaExpression' => 'a lambda'
        'TryStatement' => '`try`'
        'TryExpression' => '`try`'
        'RecordLiteral' => 'a record'
        'ClassMemberAccess' => 'a member'
        'PerformExpression' => 'an effect'
        'HandleExpression' => 'an effect'
        'UnsafeBlock' => '`unsafe`'
        'PipeExpression' => 'a pipe'
        _ => 'code that has no exact translation'

fn operator_text(value: string) -> string:
    let tick = '`'
    return `the operator {tick}{value}{tick}`

# The written text of a clause, from its first token to its last one.
fn source_between(lines: list[string], start: Token, end: Token) -> string:
    let parts: list[string] = []
    for number in start.line..=end.line:
        let line = lines.get(number - 1)
        let left = number == start.line ? start.column - 1 : 0
        let right = number == end.line ? end.end_column - 1 : line.len()
        parts.append(line.slice(left, right).trim())
    return ' '.join(parts)

fn clause_part(clause: Node, kind: string) -> Option[Node]:
    for child in clause.children:
        if child.kind == kind:
            return child
    return None

fn clause_message(clause: Node) -> string:
    let found = clause_part(clause, 'ContractMessage')
    if found is Node:
        return found.value
    return ''

# The statements of a block, whether a branch wraps them or not.
fn block_of(nodes: list[Node]) -> list[Node]:
    if nodes.len() == 1 and nodes.get(0).kind == 'Block':
        return nodes.get(0).children
    return nodes

fn conjuncts(condition: Node) -> list[Node]:
    if condition.kind == 'LogicalExpression' and condition.value.lower() == 'and':
        return [...conjuncts(condition.children.get(0)), ...conjuncts(condition.children.get(1))]
    return [condition]

fn uses_name(node: Node, name: string) -> bool:
    for part in nodes_of([node]):
        if part.kind == 'Identifier' and part.value == name:
            return true
    return false

fn term_key(value: Term) -> string:
    if value.form == FORM_VALUE or value.form == FORM_HIDDEN:
        return `{value.kind}:{value.text}`
    if value.form == FORM_REF:
        return `ref{value.cell}`
    if value.form == FORM_SEQ:
        let shape = value.shape
        if shape is Shape:
            return `seq{shape.id}:{length_of(value).text}`
        return 'seq'
    let parts: list[string] = [value.kind, term_key(tag_of(value))]
    for entry in value.cases:
        if entry.present:
            for part in entry.parts:
                parts.append(term_key(part))
        parts.append('|')
    return ','.join(parts)

fn keys_of(values: list[Term]) -> string:
    let parts: list[string] = []
    for value in values:
        parts.append(term_key(value))
    return ';'.join(parts)

# The maps and lists of terms are copied, and the terms in them are shared.
fn copy_cells(cells: map[int64, Term]) -> map[int64, Term]:
    let found: map[int64, Term] = {}
    for cell, value in cells:
        found.set(cell, value)
    return found

fn copy_terms(values: list[Term]) -> list[Term]:
    let found: list[Term] = []
    for value in values:
        found.append(value)
    return found

fn copy_laws(laws: list[Law]) -> list[Law]:
    let found: list[Law] = []
    for law in laws:
        found.append(law)
    return found

export class Follower:
    pub program: Program
    refused: set[string] = {}
    pub script: Script = Script()
    pub obligations: list[Obligation] = []
    pub parameters: list[NamedTerm] = []
    pub calls: list[CallShown] = []
    path: string = 'true'
    cells: map[int64, Term] = {}
    # The declared type of a cell whose type has a condition.
    declared_kinds: map[int64, string] = {}
    # The cells with the elements of a list, and the ones among them that no other code can change.
    objects: set[int64] = {}
    own: set[int64] = {}
    settled_count: int64 = 0
    touched: int64 = 0
    # What the variables of the loops so far had before the test that was followed.
    loop_states: map[string, Term] = {}
    loops: int64 = 0
    inside: int64 = 0
    pub partial: bool = false
    pub has_loop: bool = false
    frame: Frame = Frame(0, 'none')
    cell: int64 = 0
    steps: int64 = 0
    shapes: int64 = 0
    # Set while a clause that the program already checked is read.
    trusting: bool = false
    # The call of the verified function in which the followed code runs.
    site: Option[Node] = None
    # The functions that are followed now, by their source names.
    open: list[string] = []
    open_names: list[string] = []
    proven: set[string] = {}
    pub rests: set[string] = {}
    pub uses: set[string] = {}
    lemma_call: string = ''
    unrun: bool = false
    specifying: bool = false
    defining: bool = false
    clauses: int64 = 0
    defined: set[string] = {}
    memos: map[string, Memo] = {}
    pub checks: map[string, CheckSite] = {}
    pub traps: map[string, set[string]] = {}
    # The checks of the program that run in the code that is followed now.
    watching: list[CheckSite] = []
    # Set while the condition of a type is read, which is code of another function.
    foreign: int64 = 0
    # Set while a loop's measure is computed to compare it, which code generation does in a second place.
    copy_mark: string = ''
    subject_target: Option[Target] = None
    entry_measure: Option[Term] = None
    depth: int64 = 0
    # The depth at which the stack that runs now started.
    stack_start: int64 = 0
    # The measure and the source of the function whose definition is read.
    defined_measure: Option[Term] = None
    defined_source: string = ''

    fn new(program: Program, refused: set[string], proven: set[string]):
        self.program = program
        self.refused := refused
        self.proven := proven

    # Facts and obligations.

    fn assume(self, goal: string) -> None:
        if goal != 'true':
            self.script.add_fact(self.path == 'true' ? goal : `(=> {self.path} {goal})`)

    # Something that is true whether the program gets here or not.
    fn state_fact(self, fact: string) -> None:
        if fact != 'true':
            self.script.add_fact(fact)

    fn is_code_of_function(self) -> bool:
        return not self.trusting and self.foreign == 0 and self.open.len() <= 1

    # Whether a check that runs here is one of the verified function.
    fn is_own_check(self) -> bool:
        return self.site is None and self.is_code_of_function()

    # Collect what a check of the program needs, when it is one that a build can leave out.
    fn watch(self, direct: bool, place: string, kind: string, clauses: list[Node]) -> bool:
        if not direct:
            return false
        let site = `{place}{self.copy_mark}`
        let found = self.checks.get(site)
        if found is not CheckSite:
            let made = CheckSite(site, kind)
            made.clauses := clauses
            self.checks.set(site, made)
        let check = self.checks.get(site)
        if check is CheckSite:
            self.watching.append(check)
        return true

    fn unwatch(self, watched: bool) -> None:
        if watched:
            let _ = self.watching.pop()

    fn oblige(self, goal: string, text: string, node: Node, message: string = '', trap: string = '') -> None:
        # Each copy of a measure is its own place: the proof of one does not hold for the other.
        let key = `{node_site(node)}{self.copy_mark}|{text}`
        if self.unrun:
            # No check of it runs, so nothing stops the program here: what follows counts only where the goal holds.
            if not self.trusting and goal != 'true':
                self.add_obligation(goal, text, node, message, key)
            self.path := self.script.both(self.path, goal)
            return
        if trap != '' and self.is_own_check():
            let place = `{trap}{self.copy_mark}`
            let needs = self.traps.get(place, {})
            needs.add(key)
            self.traps.set(place, needs)
        if not self.trusting:
            for check in self.watching:
                check.needs.add(key)
        if not self.trusting and goal != 'true':
            self.add_obligation(goal, text, node, message, key)
        if not self.refused.contains(key):
            self.assume(goal)

    fn add_obligation(self, goal: string, text: string, node: Node, message: string, key: string) -> None:
        let token = node.token
        let place = ''
        let around = self.site
        if around is Node and node_site(around) != node_site(node):
            let name = self.open_names.len() == 0 ? '' : self.open_names.get(self.open_names.len() - 1)
            let file = self.program.units.get(self.frame.unit).unit.filename
            place := `in '{name}', at {file}:{node.token.line}`
            token := around.token
        let made = Obligation(text, token, goal, self.path, self.script.lines.len())
        made.calls := self.calls.len()
        made.names := self.script.names
        made.place := place
        made.message := message
        for name, value in self.loop_states:
            made.states.append(NamedTerm(name, value))
        made.in_loop := self.inside > 0
        made.key := key
        self.obligations.append(made)

    fn require_checks(self, checks: list[Check], node: Node, kind: string = '', operator: string = '') -> None:
        for check in checks:
            let name = match check.trap:
                'overflow' => operator
                'zero' => 'divisor'
                _ => check.trap
            let trap = name == '' ? '' : arithmetic_proof_site(node.token, kind, name)
            self.oblige(check.goal, check.text, node, trap=trap)

    # Ask whether the facts since `before` can hold, because everything follows from a contradiction.
    fn check_consistency(self, text: string, node: Node, before: int64) -> None:
        if self.trusting:
            return
        let asserted = false
        for index in before..self.script.lines.len():
            if self.script.lines.get(index).starts_with('(assert'):
                asserted := true
                break
        if not asserted:
            return
        let around = self.site
        let token = around is Node ? around.token : node.token
        let made = Obligation(text, token, 'true', self.path, self.script.lines.len())
        made.calls := self.calls.len()
        made.names := self.script.names
        made.consistency := true
        made.before := before
        self.obligations.append(made)

    # Names.

    fn declare_name(self, name: string, value: Term, declared: string = '') -> None:
        self.cell += 1
        if declared.starts_with('.refined.'):
            self.declared_kinds.set(self.cell, declared)
        self.cells.set(self.cell, value)
        let scope = self.frame.scopes.get(self.frame.scopes.len() - 1)
        scope.set(name, self.cell)

    fn find_cell(self, name: string) -> int64:
        let index = self.frame.scopes.len()
        loop index > 0:
            index -= 1
            let found = self.frame.scopes.get(index).get(name, -1)
            if found >= 0:
                return found
        return -1

    fn cell_value(self, cell: int64) -> Term:
        return self.cells.get(cell) ?? hidden_term('none', 'none')

    fn push_scope(self) -> None:
        let scope: map[string, int64] = {}
        self.frame.scopes.append(scope)

    fn pop_scope(self) -> None:
        let _ = self.frame.scopes.pop()

    fn facts(self) -> UnitFacts:
        return self.program.units.get(self.frame.unit)

    fn annotation(self, node: Node) -> string:
        return self.facts().kinds.get(node_site(node), '')

    fn shown(self, kind: string) -> string:
        return self.program.shown(self.frame.unit, kind)

    fn kind_of(self, node: Node) -> Result[string, Gap]:
        let kind = self.annotation(node)
        if kind == '':
            return Err(gap_at(node, node_name(node)))
        return self.modelled(kind, node)

    fn modelled(self, kind: string, node: Node, unit: int64 = -1) -> Result[string, Gap]:
        let place = unit < 0 ? self.frame.unit : unit
        let wide = refinement_storage(kind)
        if (wide == 'bool' or wide == 'string' or width_of(wide) != 0 or self.program.is_sum(place, wide) or
                self.program.is_list(place, wide)):
            return Ok(wide)
        return Err(gap_at(node, `a value of type {self.program.shown(place, wide)}`))

    # Branches.

    fn fork(self, condition: string) -> Fork:
        let made = Fork(self.path, self.cells, condition)
        self.path := self.script.both(self.path, condition)
        self.cells := copy_cells(made.cells)
        return made

    fn other_way(self, made: Fork) -> None:
        made.first_path := self.path
        made.first_cells := self.cells
        self.path := self.script.both(made.path, self.script.negated(made.condition))
        self.cells := copy_cells(made.cells)

    fn join_ways(self, made: Fork, first: Option[Term] = None, second: Option[Term] = None) -> Ways:
        let one = first
        let two = second
        if made.first_path == 'false' or self.path == 'false':
            if self.path == 'false':
                self.path := made.first_path
                self.cells := made.first_cells
            return Ways(one, two)
        if one is Term and two is Term and self.differ(one, two):
            # The elements of their lists have to be read before the branches become one.
            one := self.settle(one, made.first_cells)
            two := self.settle(two, self.cells)
        # Where a branch cannot stop or return, its path is that of its condition, and the merged one is the old one.
        self.path := self.script.define('bool', `(or {made.first_path} {self.path})`).text
        self.cells := self.join_cells(made.condition, made.first_cells, self.cells)
        return Ways(one, two)

    # `and` and `or`: the right side runs only when the left one does not decide.
    fn lazily(self, left: string, right: Node, stops_with: bool) -> Result[Term, Gap]:
        let made = self.fork(left)
        let found: Option[Term] = None
        if not stops_with and self.path != 'false':
            found := try self.condition_term(right)
        self.other_way(made)
        if stops_with and self.path != 'false':
            found := try self.condition_term(right)
        let _ = self.join_ways(made)
        return Ok(self.decided(left, found, stops_with))

    fn decided(self, left: string, found: Option[Term], stops_with: bool) -> Term:
        let known = boolean(stops_with)
        let other = found ?? known
        if stops_with:
            return self.script.choose(left, known, other)
        return self.script.choose(left, other, known)

    fn condition_term(self, node: Node) -> Result[Term, Gap]:
        let value = try self.value_of(node)
        if value.kind != 'bool':
            return Err(gap_at(node, `a condition of type {self.shown(value.kind)}`))
        return Ok(value)

    fn truth(self, node: Node) -> Result[string, Gap]:
        let value = try self.condition_term(node)
        return Ok(value.text)

    # A condition of a contract, which the reference compiles into a function of its own.
    fn clause_truth(self, node: Node) -> Result[string, Gap]:
        let path = self.path
        self.clauses += 1
        let found = self.truth(node)
        self.clauses -= 1
        # A check in it that fails stops the program, so the way after it is the one that led there.
        if not self.unrun:
            self.path := path
        return found

    fn trusted_truth(self, node: Node) -> Result[string, Gap]:
        let trusting = self.trusting
        let unrun = self.unrun
        self.trusting := true
        self.unrun := false
        let found = self.clause_truth(node)
        self.trusting := trusting
        self.unrun := unrun
        return found

    fn clause_text(self, clause: Node) -> string:
        let end = clause_part(clause, 'SourceEnd')
        if end is not Node:
            return clause.value
        return source_between(self.facts().unit.source, clause.token, end.token)

    fn check_clause(self, clause: Node, site: Node) -> Result[None, Gap]:
        let goal = try self.clause_truth(clause.children.get(0))
        let tick = '`'
        self.oblige(goal, `{tick}{self.clause_text(clause)}{tick}`, site, clause_message(clause))
        return Ok(None)
