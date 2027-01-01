from verification_conditions import Subject
from verification_program import Program, Target, node_site
from verification_report import Checked, Questions, check_subject
from verification_solver import SolverProblem

# Which functions have a complete proof, so that the calls of lemmas can rest
# on them. Port of src/verification/proofs.py.

export const MAY_NOT_END: string = 'it may not end'

export fn subject_key(subject: Subject) -> string:
    return `{subject.unit} {node_site(subject.node)}`

fn overlap(left: set[string], right: set[string]) -> set[string]:
    let found: set[string] = {}
    for item in left:
        if right.contains(item):
            found.add(item)
    return found

fn is_subset(left: set[string], right: set[string]) -> bool:
    for item in left:
        if not right.contains(item):
            return false
    return true

# A proof can rest on a lemma, and a lemma on the contracts of functions. So all
# of them count as proven at first, and each one without a proof takes away what
# rests on it, until nothing changes. No proof goes round in a circle, because
# functions that call each other without a `decreases` never count.
export class Proofs:
    program: Program
    questions: Questions
    pub proven: set[string] = {}
    pub checked: map[string, Checked] = {}
    # The subjects that can be called by name, by their source.
    known: map[string, Subject] = {}
    wanted: map[string, Subject] = {}

    fn new(program: Program, questions: Questions):
        self.program = program
        self.questions = questions

    fn source(self, subject: Subject) -> string:
        let routine = subject.routine
        if routine is not None:
            return self.program.source_of(Target(subject.unit, routine))
        return ''

    fn may_not_end(self, subject: Subject) -> bool:
        let routine = subject.routine
        if routine is not None:
            return self.program.may_not_end(Target(subject.unit, routine))
        return false

    # Verify what is `chosen`, and those of the `others` on which the calls of lemmas rest.
    pub async fn settle(self, chosen: list[Subject], others: list[Subject]) -> Result[None, SolverProblem]:
        for items in [chosen, others]:
            for item in items:
                if item.routine is not None:
                    self.known.set(self.source(item), item)
        for item in chosen:
            self.wanted.set(subject_key(item), item)
        for source, item in self.known:
            if not self.may_not_end(item):
                self.proven.add(source)
        loop true:
            for key in self.wanted.keys():
                let subject = self.wanted.get(key)
                if subject is not Subject:
                    continue
                let old = self.checked.get(key)
                if old is Checked and old.believed == overlap(old.rests, self.proven):
                    continue
                let fresh = try await check_subject(self.questions, self.program, subject, self.proven.clone())
                fresh.believed := overlap(fresh.rests, self.proven)
                self.checked.set(key, fresh)
            let rests: set[string] = {}
            for item in self.checked.values():
                for source in item.rests:
                    rests.add(source)
            let grown = false
            for source in self.reached(rests):
                let item = self.known.get(source)
                if item is Subject and not self.wanted.contains(subject_key(item)):
                    self.wanted.set(subject_key(item), item)
                    grown := true
            if grown:
                continue
            let before = self.proven
            self.proven := self.still_proven()
            let lost = false
            for source in rests:
                if before.contains(source) and not self.proven.contains(source):
                    lost := true
            if not lost:
                let with_answer = self.by_source()
                let kept: set[string] = {}
                for source in self.proven:
                    if with_answer.contains(source):
                        kept.add(source)
                self.proven := kept
                return Ok(None)
        return Ok(None)

    # What has to be verified so that the calls of lemmas can give a fact.
    fn reached(self, rests: set[string]) -> set[string]:
        let found: set[string] = {}
        let pending: list[string] = []
        for source in rests:
            pending.append(source)
        loop pending.len() != 0:
            let source = pending.get(pending.len() - 1)
            let _ = pending.pop()
            let subject = self.known.get(source)
            if subject is not Subject or found.contains(source):
                continue
            found.add(source)
            let item = self.checked.get(subject_key(subject))
            if item is Checked:
                let conditions = item.found
                if conditions is not None:
                    for used in conditions.uses:
                        pending.append(used)
        return found

    fn by_source(self) -> map[string, Checked]:
        let found: map[string, Checked] = {}
        for item in self.checked.values():
            if item.subject.routine is not None:
                found.set(self.source(item.subject), item)
        return found

    fn uses_unproven(self, item: Checked, proven: set[string]) -> bool:
        let conditions = item.found
        if conditions is not None:
            return not is_subset(conditions.uses, proven)
        return false

    fn failed(self, item: Checked) -> bool:
        let conditions = item.found
        if conditions is not None:
            return item.findings.len() != 0 or conditions.partial
        return true

    # Take away what has no complete proof, and what rests on it. A function that
    # fails stays for now when it believed in one that goes: what that one says
    # can be the reason, and it is verified again without it.
    fn still_proven(self) -> set[string]:
        let checked = self.by_source()
        let failed: set[string] = {}
        let waiting: set[string] = {}
        for source, item in checked:
            if self.failed(item):
                failed.add(source)
                if item.believed.len() != 0:
                    waiting.add(source)
        loop true:
            let proven: set[string] = {}
            for source in self.proven:
                if not failed.contains(source) or waiting.contains(source):
                    proven.add(source)
            let changed = true
            loop changed:
                changed := false
                for source, item in checked:
                    if proven.contains(source) and self.uses_unproven(item, proven):
                        let _ = proven.remove(source)
                        changed := true
            let still: set[string] = {}
            for source in waiting:
                let item = checked.get(source)
                if item is Checked and not is_subset(item.believed, proven):
                    still.add(source)
            if still.len() == waiting.len():
                return proven
            waiting := still
        return {}

    # Why the calls of a lemma give no fact, when no other finding says so.
    pub fn doubt(self, item: Checked) -> string:
        let routine = item.subject.routine
        let conditions = item.found
        if routine is None or conditions is None:
            return ''
        if not routine.proof_only or self.proven.contains(self.source(item.subject)):
            return ''
        if conditions.partial or self.may_not_end(item.subject):
            return MAY_NOT_END
        if item.findings.len() != 0:
            return ''
        let names: list[string] = []
        for source in conditions.uses:
            if not self.proven.contains(source):
                names.append(`'{source.split(' ').pop() ?? source}'`)
        names.sort()
        return `it rests on {' and '.join(names)}, which has no complete proof`
