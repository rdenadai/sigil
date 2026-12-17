"""Handler clauses whose match arms, branches or loop bodies perform to an outer handler."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """effect Ask:
    fn note(text: string) -> int32:
        ...

effect Outer:
    fn word() -> string:
        ...

fn describe() -> string & {Ask}:
    let first: int32 = perform Ask.note('abc')
    return `{first}`

fn route() -> string & {Outer}:
    let total: string = handle describe():
        effect Ask.note(text):
CLAUSE
    return total

fn main() -> None:
    let result: string = handle route():
        effect Outer.word():
            let short: string = resume `w`
            let long: string = resume `xyz`
            return `{short}|{long}`
    print(result)
"""

# The outer handler resumes every clause twice, with `w` and `xyz`, so each clause continuation runs twice.
CLAUSES = {
    "let-match": """let label: string = match len(text):
    3 => perform Outer.word()
    _ => `other`
return resume len(label)""",
    "assign-match": """let label: string = `none`
label := match len(text):
    3 => perform Outer.word()
    _ => `other`
return resume len(label)""",
    "match-statement-assign": """let label: string = `none`
match len(text):
    3 => label := perform Outer.word()
    _ => print(`other`)
return resume len(label)""",
    "resume-match": """return resume match len(text):
    3 => len(perform Outer.word())
    _ => 0""",
    "resume-nested-match": """return resume 10 * match len(text):
    3 => len(perform Outer.word())
    _ => 0""",
    "resume-ternary": "return resume len(len(text) == 3 ? perform Outer.word() : `other`)",
    "if-resume-perform": """if len(text) == 3:
    return resume len(perform Outer.word())
return resume 0""",
    "else-resume-perform": """if len(text) == 2:
    return resume 0
else:
    return resume len(perform Outer.word())""",
    "loop-match": """let size: int32 = 0
for i in 0..2:
    let label: string = match i:
        0 => perform Outer.word()
        _ => `ab`
    size := size + len(label)
return resume size""",
    "template-arm": """let label: string = match len(text):
    3 => `<{perform Outer.word()}>`
    _ => `other`
return resume len(label)""",
    "nested-match": """let label: string = match len(text):
    3 => match len(text):
        3 => perform Outer.word()
        _ => `in`
    _ => `other`
return resume len(label)""",
    "range-pattern": """let label: string = match len(text):
    1..5 => perform Outer.word()
    _ => `other`
return resume len(label)""",
    "guarded-binding": """let label: string = match len(text):
    n if n > 2 => perform Outer.word()
    _ => `other`
return resume len(label)""",
    "range-statement-assign": """let label: string = `none`
match len(text):
    1..5 => label := perform Outer.word()
    _ => print(`other`)
return resume len(label)""",
    "nested-if-assign": """let label: string = `none`
if len(text) > 1:
    if len(text) == 3:
        label := perform Outer.word()
return resume len(label)""",
    "loop-branch": """let size: int32 = 0
let label: string = `ab`
for i in 0..2:
    if i == 0:
        label := perform Outer.word()
    size := size + len(label)
return resume size""",
    "while-branch": """let size: int32 = 0
loop size < 4:
    if size == 0:
        let label: string = perform Outer.word()
        size := size + len(label)
    else:
        size := size + 10
return resume size""",
    "loop-branch-resume": """let size: int32 = 0
for i in 0..2:
    if i == 0:
        let label: string = perform Outer.word()
        let result: string = resume len(label)
        size := size + len(result)
return `{size}`""",
    "abort-after": """let label: string = match len(text):
    3 => perform Outer.word()
    _ => `other`
return abort `{label}?`""",
    "no-resume": """let label: string = match len(text):
    3 => perform Outer.word()
    _ => `other`
return `{label}!`""",
    "two-resumes": """let label: string = match len(text):
    3 => perform Outer.word()
    _ => `other`
let first: string = resume len(label)
let second: string = resume 10
return `{first},{second}`""",
}
EXPECTED = {
    "let-match": "1|3",
    "assign-match": "1|3",
    "match-statement-assign": "1|3",
    "resume-match": "1|3",
    "resume-nested-match": "10|30",
    "resume-ternary": "1|3",
    "if-resume-perform": "1|3",
    "else-resume-perform": "1|3",
    "loop-match": "3|5",
    "template-arm": "3|5",
    "nested-match": "1|3",
    "range-pattern": "1|3",
    "guarded-binding": "1|3",
    "range-statement-assign": "1|3",
    "nested-if-assign": "1|3",
    "loop-branch": "2|6",
    "while-branch": "11|13",
    "loop-branch-resume": "1|1",
    "abort-after": "w?|xyz?",
    "no-resume": "w!|xyz!",
    "two-resumes": "1,10|3,10",
}


@pytest.mark.parametrize("name", CLAUSES)
def test_clause_performs_to_outer_handler(tmp_path: Path, name: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause arm that performs suspends to the outer handler, and each
    # outer resume continues the clause from that arm with its own string.
    clause = "\n".join(f"            {line}" for line in CLAUSES[name].splitlines())
    run_with_asan(tmp_path, PROGRAM.replace("CLAUSE", clause), f"{EXPECTED[name]}\n")
