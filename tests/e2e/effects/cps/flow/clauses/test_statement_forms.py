"""Handler clauses that hold the statements of a function."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20d-effect-clauses.sl: a clause is lowered as a function with effects.

FORMS = """effect Ask:
    fn next(k: string) -> string:
        ...
effect Log:
    fn log(k: string) -> string:
        ...
fn parse(t: string) -> Result[string, string]:
    return t.contains('z') ? Err(`bad {t}`) : Ok(`{t}!`)
fn work(k: string) -> Result[string, string] & {Ask}:
    return Ok(`[{perform Ask.next(k)}]`)
fn show(name: string, value: Result[string, string]) -> None:
    match value:
        Ok(text) => print(`{name} ok {text}`)
        Err(text) => print(`{name} err {text}`)
fn falls_through(k: string) -> Result[string, string]:
    return handle work(k):
        effect Ask.next(k):
            let out: Result[string, string] = Ok('none')
            try:
                let v: string = try parse(k)
                out := resume v
            catch e:
                print(e)
            return out
fn resumes_twice(k: string) -> Result[string, string]:
    return handle work(k):
        effect Ask.next(k):
            try:
                resume (try parse(k))
            catch e:
                return resume `{e} caught`
            return resume `{k} again`
fn continues(k: string) -> Result[string, string]:
    return handle work(k):
        effect Ask.next(k):
            let text: string = ''
            for x in ['z', k, 'b', 'c']:
                try:
                    if x == 'c':
                        break
                    text := `{text}{try parse(x)}`
                catch e:
                    text := `{text}-`
                    continue
                text := `{text}{x}`
            return resume text
fn arms(k: string) -> Result[string, string]:
    return handle work(k):
        effect Ask.next(k):
            let last: Result[string, string] = Err('unset')
            for x in ['z', k]:
                let answer: Result[string, string] = match parse(x):
                    Ok(v) => resume v
                    Err(e) => Err(e)
                last := answer
                match parse(x):
                    Ok(v) => resume v
                    Err(e) => print(e)
            return last
fn assigns(k: string) -> Result[string, string] & {Log}:
    return handle work(k):
        effect Ask.next(k):
            let t: string = ''
            for x in ['z', 'a']:
                perform Log.log(x)
                t := `{t}{x}`
            return resume t
fn ends(k: string) -> Result[string, string]:
    return handle work(k):
        effect Ask.next(k):
            fn wrap(t: string) -> string:
                return `<{t}{k}>`
            let v: string = try parse(k)
            return resume wrap(v)
fn aborts(k: string) -> Result[string, string]:
    return handle work(k):
        effect Ask.next(k):
            try:
                return abort Ok(try parse(k))
            catch e:
                return abort Err(`stop {e}`)
            finally:
                print('left')
fn main() -> None:
    for k in ['a', 'z']:
        show('falls', falls_through(k))
        show('twice', resumes_twice(k))
        show('loop', continues(k))
        show('arms', arms(k))
        let assigned: Result[string, string] = handle assigns(k):
            effect Log.log(k) => resume k
        show('assigns', assigned)
        show('ends', ends(k))
        show('aborts', aborts(k))
"""
FORMS_OUTPUT = (
    "falls ok [a!]\n"
    "twice ok [a again]\n"
    "loop ok [-a!ab!b]\n"
    "bad z\narms ok [a!]\n"
    "assigns ok [za]\n"
    "ends ok [<a!a>]\n"
    "left\naborts ok a!\n"
    "bad z\nfalls ok none\n"
    "twice ok [bad z caught]\n"
    "loop ok [--b!b]\n"
    "bad z\nbad z\narms err bad z\n"
    "assigns ok [za]\n"
    "ends err bad z\n"
    "left\naborts err stop bad z\n"
)

# A clause changes the variables around its `handle`, and those of a clause that waits for an inner one.
NESTED = """effect A:
    fn a(k: string) -> string:
        ...
effect B:
    fn b(k: string) -> string:
        ...
effect C:
    fn c(k: string) -> string:
        ...
fn inner() -> string & {A}:
    return `{perform A.a('1')}{perform A.a('2')}`
fn other(p: string) -> string & {B}:
    return `{perform B.b(p)}{perform B.b('y')}`
fn run() -> string & {C}:
    let total: int32 = 0
    let seen: string = ''
    let r: string = handle inner():
        effect A.a(k):
            total += 1
            let mine: string = `m{k}`
            let sub: string = handle other(k):
                effect B.b(q):
                    total += 10
                    seen := `{seen}{mine}{q}`
                    mine := `{mine}+`
                    let v: string = perform C.c(q)
                    resume `{v}x`
                    return resume v
            total += 100
            return resume `{sub}{mine}`
    print(`{total} {seen}`)
    return r
fn main() -> None:
    let r: string = handle run():
        effect C.c(k) => resume `{k}.`
    print(r)
"""

# Each copy that the outer handler resumes has its own `n` and `last`; the list is one object.
SHARED = """effect Src:
    fn put(name: string) -> string:
        ...
    fn tell(name: string) -> None:
        ...
effect Out:
    fn up(t: string) -> string:
        ...
fn work() -> string & {Src}:
    perform Src.tell('t1')
    let a: string = perform Src.put('a')
    perform Src.tell('t2')
    let b: string = perform Src.put('b')
    return `{a}{b}`
fn mid() -> string & {Out}:
    let log: list[string] = []
    let n: int32 = 0
    let last: string = ''
    let r: string = handle work():
        effect Src.put(name):
            n += 1
            last := `{last}{name}`
            for i in 0..2:
                let up: string = perform Out.up(`{name}{i}`)
                if i == 1:
                    last := `{last}!`
                    return resume `{up}{n}`
                n += 10
            return abort 'never'
        effect Src.tell(t):
            log.append(`{t}{n}`)
            n += 100
            return resume None
    print(`{log.len()} {n} {last}`)
    return r
fn main() -> None:
    let r: string = handle mid():
        effect Out.up(t):
            resume `{t}?`
            return resume t
    print(r)
"""
SHARED_OUTPUT = "".join(f"{count} 222 a!b!\n" * 4 for count in (2, 3, 4, 5)) + "a1111b1222\n"


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        pytest.param(FORMS, FORMS_OUTPUT, id="forms"),
        pytest.param(NESTED, "262 m11m1+ym1++ym22m2+ym2++y\n1.y.m1+++2.y.m2+++\n", id="nested"),
        pytest.param(SHARED, SHARED_OUTPUT, id="shared"),
    ],
)
def test_clause_statements(tmp_path: Path, program: str, expected: str) -> None:
    run_with_asan(tmp_path, program, expected)
