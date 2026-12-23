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
    "let-match": """let label: string = match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
return resume int32(len(label))""",
    "assign-match": """let label: string = `none`
label := match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
return resume int32(len(label))""",
    "match-statement-assign": """let label: string = `none`
match int32(len(text)):
    3 => label := perform Outer.word()
    _ => print(`other`)
return resume int32(len(label))""",
    "resume-match": """return resume match int32(len(text)):
    3 => int32(len(perform Outer.word()))
    _ => 0""",
    "resume-nested-match": """return resume 10 * match int32(len(text)):
    3 => int32(len(perform Outer.word()))
    _ => 0""",
    "resume-ternary": "return resume len(text) == 3 ? int32(len(perform Outer.word())) : 5",
    "if-resume-perform": """if int32(len(text)) == 3:
    return resume int32(len(perform Outer.word()))
return resume 0""",
    "else-resume-perform": """if int32(len(text)) == 2:
    return resume 0
else:
    return resume int32(len(perform Outer.word()))""",
    "loop-match": """let size: int32 = 0
for i in 0..2:
    let label: string = match i:
        0 => perform Outer.word()
        _ => `ab`
    size := size + int32(len(label))
return resume size""",
    "template-arm": """let label: string = match int32(len(text)):
    3 => `<{perform Outer.word()}>`
    _ => `other`
return resume int32(len(label))""",
    "nested-match": """let label: string = match int32(len(text)):
    3 => match int32(len(text)):
        3 => perform Outer.word()
        _ => `in`
    _ => `other`
return resume int32(len(label))""",
    "range-pattern": """let label: string = match int32(len(text)):
    1..5 => perform Outer.word()
    _ => `other`
return resume int32(len(label))""",
    "guarded-binding": """let label: string = match int32(len(text)):
    n if n > 2 => perform Outer.word()
    _ => `other`
return resume int32(len(label))""",
    "range-statement-assign": """let label: string = `none`
match int32(len(text)):
    1..5 => label := perform Outer.word()
    _ => print(`other`)
return resume int32(len(label))""",
    "nested-if-assign": """let label: string = `none`
if int32(len(text)) > 1:
    if int32(len(text)) == 3:
        label := perform Outer.word()
return resume int32(len(label))""",
    "loop-branch": """let size: int32 = 0
let label: string = `ab`
for i in 0..2:
    if i == 0:
        label := perform Outer.word()
    size := size + int32(len(label))
return resume size""",
    "while-branch": """let size: int32 = 0
loop size < 4:
    if size == 0:
        let label: string = perform Outer.word()
        size := size + int32(len(label))
    else:
        size := size + 10
return resume size""",
    "loop-branch-resume": """let size: int32 = 0
for i in 0..2:
    if i == 0:
        let label: string = perform Outer.word()
        let result: string = resume int32(len(label))
        size := size + int32(len(result))
return `{size}`""",
    "abort-after": """let label: string = match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
return abort `{label}?`""",
    "return-guarded-match": """return match int32(len(text)):
    n if n > 2 => perform Outer.word()
    _ => `other`""",
    "loop-guarded-match": """let size: int32 = 0
for i in 0..2:
    let label: string = match i:
        n if n == 0 => perform Outer.word()
        _ => `ab`
    size := size + int32(len(label))
return resume size""",
    "two-matches": """let first: string = match int32(len(text)):
    3 => perform Outer.word()
    _ => `o`
let second: string = match int32(len(first)):
    1 => perform Outer.word()
    _ => `long`
return resume int32(len(first)) * 10 + int32(len(second))""",
    "call-statement-match": """print(match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
)
return resume 0""",
    "no-resume": """let label: string = match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
return `{label}!`""",
    "two-resumes": """let label: string = match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
let first: string = resume int32(len(label))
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
    "return-guarded-match": "w|xyz",
    "loop-guarded-match": "3|5",
    "two-matches": "11|13|34",
    "call-statement-match": "w\nxyz\n0|0",
    "no-resume": "w!|xyz!",
    "two-resumes": "1,10|3,10",
}


@pytest.mark.parametrize("name", CLAUSES)
def test_clause_performs_to_outer_handler(tmp_path: Path, name: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause arm that performs suspends to the outer handler, and each
    # outer resume continues the clause from that arm with its own string.
    clause = "\n".join(f"            {line}" for line in CLAUSES[name].splitlines())
    run_with_asan(tmp_path, PROGRAM.replace("CLAUSE", clause), f"{EXPECTED[name]}\n")


TYPED_PROGRAM = """record Pair:
    name: string
    size: int32

class Box:
    label: string

    fn new(label: string) -> Box:
        self.label = label
        return self

effect Ask:
    fn note(text: string) -> int32:
        ...

effect Outer:
    fn word() -> string:
        ...

fn describe() -> string & {Ask}:
    let first: int32 = perform Ask.note('abc')
    return `{first}`

fn width(value: tuple[string, int32]) -> int32:
    let (name, size) = value
    return int32(len(name)) + size

fn total(items: list[string]) -> int32:
    let size: int32 = 0
    for item in items:
        size += int32(len(item))
    return size

fn tag(text: string) -> string:
    print(`tag {text}`)
    return text

fn count(text: string) -> int32:
    print(`count {text}`)
    return int32(len(text))

fn add(text: string, size: int32) -> int32:
    return int32(len(text)) * 10 + size

fn check(flag: bool) -> bool:
    print(`check {flag}`)
    return flag

fn maybe(flag: bool) -> Option[string]:
    print(`maybe {flag}`)
    if flag:
        return `here`
    return None

fn pick(first: string, second: int32 = 5) -> int32:
    return int32(len(first)) * 10 + second

fn pick3(first: string, second: int32, third: string) -> int32:
    return int32(len(first)) * 100 + second * 10 + int32(len(third))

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

# Match values of types without a literal zero, and operands evaluated before the match. The outer handler
# resumes every clause twice, with `w` and `xyz`.
TYPED_CLAUSES = {
    "option-let": """let found: Option[string] = match int32(len(text)):
    3 => perform Outer.word()
    _ => None
return resume int32(len(found ?? `none`))""",
    "option-guarded-binding": """let found: Option[string] = match int32(len(text)):
    n if n > 2 => perform Outer.word()
    _ => None
return resume int32(len(found ?? `none`))""",
    "record-assign": """let pair: Pair = Pair { name: `p`, size: 0 }
pair := match int32(len(text)):
    3 => Pair { name: perform Outer.word(), size: 1 }
    _ => Pair { name: `other`, size: 2 }
return resume int32(len(pair.name)) + pair.size""",
    "record-two-resumes": """let pair: Pair = match int32(len(text)):
    3 => Pair { name: perform Outer.word(), size: 1 }
    _ => Pair { name: `other`, size: 2 }
let first: string = resume int32(len(pair.name))
let second: string = resume pair.size
return `{first},{second}`""",
    "tuple-resume": """return resume width(match int32(len(text)):
    3 => (perform Outer.word(), 1)
    _ => (`other`, 2)
)""",
    "list-let": """let items: list[string] = match int32(len(text)):
    3 => [perform Outer.word(), `a`]
    _ => [`other`]
return resume total(items)""",
    "loop-record": """let size: int32 = 0
for i in 0..2:
    let pair: Pair = match i:
        0 => Pair { name: perform Outer.word(), size: 1 }
        _ => Pair { name: `ab`, size: 2 }
    size := size + int32(len(pair.name)) + pair.size
return resume size""",
    "class-let": """let box: Box = match int32(len(text)):
    3 => Box(perform Outer.word())
    _ => Box(`other`)
return resume int32(len(box.label))""",
    "printing-operand": """return resume add(tag(`x`), match int32(len(text)):
    3 => int32(len(perform Outer.word()))
    _ => 0
)""",
    "printing-product": """return resume 1 + count(`h`) * match int32(len(text)):
    3 => int32(len(perform Outer.word()))
    _ => 0""",
    "performing-operand": """return resume add(perform Outer.word(), match int32(len(text)):
    3 => count(perform Outer.word())
    _ => 0
)""",
    "and-left-false": """let ok: bool = check(false) and match int32(len(text)):
    3 => int32(len(perform Outer.word())) > 1
    _ => true
return resume ok ? 1 : 0""",
    "and-left-true": """let ok: bool = check(true) and match int32(len(text)):
    3 => int32(len(perform Outer.word())) > 1
    _ => true
return resume ok ? 1 : 0""",
    "or-left-true": """let ok: bool = check(true) or match int32(len(text)):
    3 => int32(len(perform Outer.word())) > 1
    _ => true
return resume ok ? 1 : 0""",
    "or-left-false": """let ok: bool = check(false) or match int32(len(text)):
    3 => int32(len(perform Outer.word())) > 1
    _ => true
return resume ok ? 1 : 0""",
    "coalesce-present": """let label: string = maybe(true) ?? match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
return resume int32(len(label))""",
    "coalesce-missing": """let label: string = maybe(false) ?? match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
return resume int32(len(label))""",
    "named-arguments": """return resume pick(second = count(`n`), first = match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
)""",
    "default-argument": """return resume pick(match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
)""",
    "spread-argument": """return resume pick3(...(tag(`s`), 1), match int32(len(text)):
    3 => perform Outer.word()
    _ => `other`
)""",
}
TYPED_EXPECTED = {
    "option-let": "1|3",
    "option-guarded-binding": "1|3",
    "record-assign": "2|4",
    "record-two-resumes": "1,1|3,1",
    "tuple-resume": "2|4",
    "list-let": "2|4",
    "loop-record": "6|8",
    "class-let": "1|3",
    "printing-operand": "tag x\n11|13",
    "printing-product": "count h\n2|4",
    "performing-operand": "count w\ncount xyz\ncount w\ncount xyz\n11|13|31|33",
    "and-left-false": "check false\n0",
    "and-left-true": "check true\n0|1",
    "or-left-true": "check true\n1",
    "or-left-false": "check false\n0|1",
    "coalesce-present": "maybe true\n4",
    "coalesce-missing": "maybe false\n1|3",
    "named-arguments": "count n\n11|31",
    "default-argument": "15|35",
    "spread-argument": "tag s\n111|113",
}


@pytest.mark.parametrize("name", TYPED_CLAUSES)
def test_clause_match_values_of_any_type(tmp_path: Path, name: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a match value of any type that performs in a clause arm, with the
    # operands before it evaluated first, continues the clause once for each outer resume.
    clause = "\n".join(f"            {line}" for line in TYPED_CLAUSES[name].splitlines())
    run_with_asan(tmp_path, TYPED_PROGRAM.replace("CLAUSE", clause), f"{TYPED_EXPECTED[name]}\n")
