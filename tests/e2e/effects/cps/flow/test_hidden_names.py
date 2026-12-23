"""Variables of a block that hide variables of the function around it, across suspensions."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a frame keeps the variables of the function between suspensions.

LOOPS = """effect Ask:
    fn next(a: string) -> string:
        ...
fn work() -> string & {Ask}:
    let v: string = `o{1}`
    for c in ['a', 'b']:
        print(v)
        let v: string = c
        perform Ask.next(v)
    let k: int32 = 0
    loop k < 2:
        k += 1
        let v: int32 = k
        perform Ask.next(`{v}`)
        if v == 2:
            break
    for i in 0..2:
        let v: list[string] = [perform Ask.next(`{i}`)]
        if v.len() == 5:
            continue
    try:
        let q: string = perform Ask.next('q')
        for c in 'xy':
            let v: string = `{c}{q}`
            print(v)
            perform Ask.next(v)
    finally:
        print(v)
    return v
fn main() -> None:
    let r: string = handle work():
        effect Ask.next(a) => resume a
    print(r)
"""

FINALLY = """effect Ask:
    fn next(a: string) -> string:
        ...
fn work(p: string) -> string & {Ask}:
    let v: string = `o{1}`
    try:
        perform Ask.next('1')
        if p == 'a':
            let v: string = `in{p}`
            try:
                perform Ask.next(v)
            finally:
                print(`f1 {v}`)
            perform Ask.next(v)
        for i in 0..1:
            let v: int32 = i
            perform Ask.next(`{v}`)
    finally:
        let k: string = v
        print(`f2 {k} {v}`)
    return v
fn main() -> None:
    let r: string = handle work('a'):
        effect Ask.next(a) => resume a
    print(r)
    let q: string = handle work('a'):
        effect Ask.next(a):
            if a == 'ina':
                return abort a
            return resume a
    print(q)
"""

BRANCHES = """effect Ask:
    fn next(a: string) -> string:
        ...
fn parse(x: string) -> Result[string, string]:
    return x == 'z' ? Err('bad') : Ok(`{x}!`)
fn work(p: string) -> string & {Ask}:
    let v: string = `o{1}`
    let e: string = 'e'
    if p != 'q':
        match parse(p):
            Ok(v) => print(perform Ask.next(v))
            Err(e) => print(perform Ask.next(e))
    print(`{v}{e}`)
    try:
        let w: string = perform Ask.next('w')
        match parse(p):
            Ok(v) => print(perform Ask.next(v))
            Err(w) => print(perform Ask.next(w))
    finally:
        print(`f {v}`)
    for i in 0..2:
        if i == 0:
            let e: int32 = i
            perform Ask.next(`{e}`)
        else:
            match parse(p):
                Ok(v) => print(perform Ask.next(v))
                Err(e) => print(perform Ask.next(e))
    if p == 'a':
        v := `{v}+`
        perform Ask.next('b')
        v := `{v}+`
        let v: string = 'in'
        perform Ask.next(v)
    return `{v}{e}`
fn main() -> None:
    for p in ['a', 'z']:
        let r: string = handle work(p):
            effect Ask.next(a) => resume a
        print(r)
"""


TRY = """effect Ask:
    fn next(a: string) -> string:
        ...
fn parse(x: string) -> Result[string, string]:
    return x.contains('z') ? Err(`bad {x}`) : Ok(`{x}!`)
fn loops(p: string) -> Result[string, string] & {Ask}:
    for x in ['a']:
        perform Ask.next(x)
    for i in 0..1:
        perform Ask.next(`{i}`)
    try:
        let x: list[string] = [perform Ask.next('l'), 'm']
        let i: string = `{x.len()}`
        print(`{i}{try parse(perform Ask.next(p))}`)
    catch e:
        print(e)
    return Ok('loops')
fn after(p: string) -> Result[string, string] & {Ask}:
    let d: string = 'outer'
    let g: string = 'around'
    if p != 'q':
        try:
            let d: string = 'try'
            print(perform Ask.next(d))
        finally:
            print(`f {d}`)
        print(d)
        try:
            let g: string = try parse(perform Ask.next(p))
            print(g)
        catch e:
            print(`{e} {g}`)
        if p == 'a':
            let g: string = 'block'
            perform Ask.next(g)
        print(g)
    return Ok(`{d}{g}`)
fn arms(p: string) -> Result[string, string] & {Ask}:
    let v: string = 'outer'
    try:
        for v in ['i', p]:
            let w: string = match parse(v):
                Ok(v) => try parse(perform Ask.next(`{v}{p}`))
                Err(v) => perform Ask.next(v)
            print(w)
            v := try parse(`{v}{p}`)
        print(v)
    catch e:
        print(`{e} {v}`)
    match parse(p):
        Ok(v) => print(v)
        Err(e) => v := perform Ask.next(e)
    return Ok(v)
fn main() -> None:
    for p in ['a', 'z']:
        for work in [loops, after, arms]:
            let r: Result[string, string] = handle work(p):
                effect Ask.next(a) => resume a
            match r:
                Ok(v) => print(v)
                Err(e) => print(e)
"""

LAST_VALUES = """effect Ask:
    fn next(a: string) -> string:
        ...
fn parse(x: string) -> Result[string, string]:
    return x.contains('z') ? Err(`bad {x}`) : Ok(`{x}!`)
fn work(k: int32) -> Result[string, string] & {Ask}:
    let p: string = 'none'
    try:
        p := perform Ask.next('a')
        for d in 0..2:
            p := `{d}range`
            if k == 0:
                return Ok('range')
        for d in ['x']:
            p := `{d}list`
            if k == 1:
                return Ok('list')
        let n: int32 = 0
        loop n < 2:
            n += 1
            p := `loop{n}`
            if k == 2:
                return Ok('loop')
        for d in 'xz':
            p := `{d}char`
            if k == 3:
                p := try parse(p)
    finally:
        print(p)
    return Ok('end')
fn main() -> None:
    for k in 0..5:
        let r: Result[string, string] = handle work(k):
            effect Ask.next(a) => resume a
        match r:
            Ok(v) => print(v)
            Err(e) => print(e)
"""

INITIALIZERS = """effect Ask:
    fn next(a: string) -> string:
        ...
    fn pair(a: string) -> tuple[string, int32]:
        ...
fn parse(x: string) -> Result[string, string]:
    return x.contains('z') ? Err(`bad {x}`) : Ok(`{x}!`)
fn work(k: string) -> Result[string, string] & {Ask}:
    let x: string = 'outer'
    if k == 'a':
        let x: string = k == 'b' ? perform Ask.next(x) : x
        print(x)
    if k != 'b':
        let x: string = k == 'a' ? perform Ask.next(`{x}+`) : x
        print(x)
    x := try parse(`x{perform Ask.next(k)}`)
    try parse(`y{perform Ask.next(x)}`)
    print(x)
    x := perform Ask.next(perform Ask.next('n'))
    let (a, b) = perform Ask.pair(perform Ask.next('p'))
    print(`{x}{a}{b}`)
    for x in 0..1:
        print(perform Ask.next(`{x}`))
    return Ok(x)
fn main() -> None:
    for k in ['a', 'z']:
        let r: Result[string, string] = handle work(k):
            effect Ask.next(a) => resume `{a}.`
            effect Ask.pair(a) => resume (a, 1)
        match r:
            Ok(v) => print(v)
            Err(e) => print(e)
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(LOOPS, "o1\no1\nxq\nyq\no1\no1\no1\no1\no1\n", id="loops"),
        pytest.param(
            FINALLY,
            "f1 ina\nf2 o1 o1\nf2 o1 o1\nf2 o1 o1\nf1 ina\nf2 o1 o1\nf2 o1 o1\no1\nf1 ina\nf2 o1 o1\nf2 o1 o1\nina\n",
            id="finally",
        ),
        pytest.param(
            BRANCHES,
            "a!\no1e\na!\nf o1\na!\nf o1\nf o1\no1++e\nbad\no1e\nbad\nf o1\nbad\nf o1\nf o1\no1e\n",
            id="branches",
        ),
        pytest.param(
            TRY,
            "2a!\nloops\ntry\nf outer\nouter\na!\naround\nf outer\nouteraround\n"
            "i!a!\na!a!\nouter\na!\nouter\n"
            "bad z\nloops\ntry\nf outer\nouter\nbad z around\naround\nf outer\nouteraround\n"
            "bad i!z outer\nbad z\n",
            id="try",
        ),
        pytest.param(
            LAST_VALUES,
            "0range\nnone\nrange\nxlist\nnone\nlist\nloop1\nnone\nloop\nzchar\nnone\nbad zchar\nzchar\nnone\nend\n",
            id="finally-last-values",
        ),
        pytest.param(
            INITIALIZERS,
            "outer\nouter+.\nxa.!\nn..p.1\n0.\nn..\nouter\nbad xz.\n",
            id="initializers",
        ),
    ],
)
def test_hidden_variables_keep_their_value(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)
