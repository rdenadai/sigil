from parser_ast import Node
from verification_conditions import CheckSite, Conditions, Subject, followed_conditions
from verification_program import Program, Target, nodes_of
from verification_proofs import Proofs
from verification_report import Questions, check_obligation
from verification_solver import SolverProblem

# Take the proven checks out of a program (`--verify=remove`). Port of
# src/verification/removal.py.
#
# A fact that a proof uses is a check that ran before, or one that another proof
# made superfluous. So a check goes only when its proof holds without anything
# that is not proven, and a clause goes only when all the code that runs in it is
# proven to end and never to stop.

class Waiting:
    pub unit: int64
    pub check: CheckSite

    fn new(unit: int64, check: CheckSite):
        self.unit = unit
        self.check = check

fn disjoint(needs: set[string], refused: set[string]) -> bool:
    for key in needs:
        if refused.contains(key):
            return false
    return true

fn changes(clause: Node) -> bool:
    for part in nodes_of(clause.children):
        if part.kind == 'AssignmentExpression' or part.kind == 'DestructuringAssignment':
            return true
        if part.kind == 'UnaryExpression' and part.token.kind in ['++', '--']:
            return true
    return false

export class Removal:
    program: Program
    questions: Questions
    proofs: Proofs
    removed: int64 = 0
    # The checks of contracts with a proof, which go when the functions that they call can neither stop nor hang.
    waiting: list[Waiting] = []
    # The functions with a complete proof, with those of which it uses the contract.
    complete: map[string, set[string]] = {}

    fn new(program: Program, questions: Questions, proofs: Proofs):
        self.program = program
        self.questions = questions
        self.proofs = proofs

    fn place(self, unit: int64, clause: Node) -> string:
        return `{unit}:{clause.token.line}:{clause.token.column}`

    # Remove what is proven of a function and needs no other one, and keep the rest for `apply`.
    #
    # After a check without a proof the rest took it for a fact, as the program stops there. The proofs that
    # count here do not use such facts, so the function is followed again without them until everything that
    # it uses is proven.
    pub async fn add(self, subject: Subject, first: Conditions, failed: set[string]) -> Result[None, SolverProblem]:
        let routine = subject.routine
        let found = first
        let refused = failed.clone()
        if routine is not None:
            if refused.len() == 0 and not found.partial:
                self.complete.set(self.program.source_of(Target(subject.unit, routine)), found.uses)
            if routine.proof_only:
                return Ok(None)  # No check of it is in the program.
        loop refused.len() != 0 and not refused.contains(''):
            let again = followed_conditions(self.program, subject, self.proofs.proven.clone(), refused.clone())
            if again.gap is not None:
                return Ok(None)
            found := again.found
            let more: set[string] = {}
            for obligation in found.obligations:
                if refused.contains(obligation.key):
                    continue
                let finding = try await check_obligation(self.questions, self.program, found, obligation)
                if finding is not None:
                    more.add(obligation.key)
            if more.len() == 0:
                break
            for key in more:
                refused.add(key)
        if refused.contains(''):
            return Ok(None)  # The assumptions may contradict each other, so a proof would mean nothing.
        let unit = self.program.units.get(subject.unit).unit
        for site, needs in found.traps:
            if disjoint(needs, refused):
                unit.verified_arithmetic.add(site)
                self.removed += 1
        if not found.partial:
            for check in found.checks.values():
                if disjoint(check.needs, refused):
                    self.waiting.append(Waiting(subject.unit, check))
        return Ok(None)

    # Remove the checks of contracts, and return how many checks the program goes without.
    pub fn apply(self) -> int64:
        loop true:
            let incomplete: list[string] = []
            for name, uses in self.complete:
                for used in uses:
                    if not self.complete.contains(used):
                        incomplete.append(name)
                        break
            if incomplete.len() == 0:
                break
            for name in incomplete:
                let _ = self.complete.remove(name)
        # A clause that changes a value stays, with every other check of it: a `decreases` has more than one.
        let kept: set[string] = {}
        for item in self.waiting:
            let place = item.check.unit < 0 ? item.unit : item.check.unit
            for clause in item.check.clauses:
                if changes(clause):
                    kept.add(self.place(place, clause))
        for item in self.waiting:
            let check = item.check
            let place = check.unit < 0 ? item.unit : check.unit
            let stays = false
            for clause in check.clauses:
                stays := stays or kept.contains(self.place(place, clause))
            if stays:
                continue
            let unit = self.program.units.get(item.unit).unit
            if check.kind != 'assert':
                let proven = true
                for used in check.uses:
                    proven := proven and self.complete.contains(used)
                if not proven:
                    continue
            if check.kind == 'call':
                unit.verified_calls.add(check.site)
                self.program.units.get(check.unit).unit.proven_entries.add(check.name)
            else:
                unit.verified_arithmetic.add(check.site)
            self.removed += 1
        return self.removed
