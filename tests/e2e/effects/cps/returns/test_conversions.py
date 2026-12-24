"""Values that functions with effects convert: to a union, a protocol, a base class, an option or a wider result."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20e-effect-values.sl: a value converts in a function with effects as it does in any function.

PRELUDE = """protocol Speaks:
    fn speak(self) -> string:
        ...
class A:
    n: string
    fn new(n: string):
        self.n = n
    fn speak(self) -> string:
        return `A{self.n}`
class B(A):
    override fn speak(self) -> string:
        return `B{self.n}`
effect Num:
    fn n(k: int32) -> int32:
        ...
effect Out:
    fn o(k: string) -> string:
        ...
fn make(k: string) -> B & {Out}:
    return B(perform Out.o(k))
fn num(n: int32) -> int32 & {Num}:
    return perform Num.n(n)
fn okn(n: int32) -> Result[int32, string]:
    return Ok(n)
fn okb(b: B) -> Result[B, string]:
    return Ok(b)
fn part() -> Union[int32, string]:
    return 4
fn pick() -> Union[int32, string] & {Num}:
    return num(4)
fn word(v: Union[int32, string]) -> string:
    return match v:
        n: int32 => `i{n}`
        s: string => `s{s}`
"""

# TARGET is the type of the place, SOURCE the type of the value, PLAIN and PERF a value without and with an operation.
PLACES = """effect Take:
    fn t(v: TARGET) -> string:
        ...
effect Give:
    fn t(k: string) -> TARGET:
        ...
class Box:
    pub f: TARGET
    fn new(f: TARGET):
        self.f = f
    fn go(self) -> SOURCE & {Num, Out}:
        return PERF
    fn returned(self) -> TARGET & {Num, Out}:
        return self.go()
    fn take(self, v: TARGET) -> string:
        return show(v)
fn go() -> SOURCE & {Num, Out}:
    return PERF
fn named() -> TARGET & {Num, Out}:
    num(1)
    let x: SOURCE = PLAIN
    return x
fn performed() -> TARGET & {Num, Out}:
    return PERF
fn called() -> TARGET & {Num, Out}:
    return go()
fn ternary(c: bool) -> TARGET & {Num, Out}:
    return c ? go() : PLAIN
fn matched(c: bool) -> TARGET & {Num, Out}:
    return match c:
        true => go()
        _ => PLAIN
fn looped() -> TARGET & {Num, Out}:
    for i in 0..3:
        let x: SOURCE = go()
        if i == 1:
            return x
    return PLAIN
fn with_default(x: TARGET = PERF) -> string & {Num, Out}:
    return show(x)
fn two(a: TARGET, b: TARGET) -> string:
    return show(b)
fn given() -> TARGET & {Give}:
    return perform Give.t('a')
fn waits() -> TARGET & {Take}:
    perform Take.t(PLAIN)
    return PLAIN
fn returns() -> None & {Num, Out}:
    print(show(named()))
    print(show(performed()))
    print(show(called()))
    print(show(ternary(true)))
    print(show(ternary(false)))
    print(show(matched(true)))
    print(show(looped()))
    print(show(Box(PLAIN).returned()))
fn slots(c: bool) -> None & {Num, Out}:
    let a: TARGET = PERF
    let b: TARGET = go()
    const d: TARGET = Box(PLAIN).go()
    let e: TARGET = c ? go() : PLAIN
    let f: TARGET = PLAIN
    f := go()
    let box: Box = Box(PLAIN)
    box.f := go()
    for v in [a, b, d, e, f, box.f]:
        print(show(v))
fn arguments() -> None & {Num, Out}:
    print(show(go()))
    print(two(PLAIN, go()))
    print(Box(go()).take(go()))
    print(show(Box(go()).f))
    print(with_default())
    let xs: list[TARGET] = [go(), PLAIN]
    xs.append(PERF)
    print(show(xs.get(2)))
    let m: map[string, TARGET] = {'a': go()}
    let spare: TARGET = PLAIN
    print(show(m.get('a', spare)))
fn clauses() -> None & {Num, Out}:
    let a: TARGET = handle given():
        effect Give.t(k) => resume go()
    let b: TARGET = handle waits():
        effect Take.t(v) => abort go()
    let d: TARGET = handle waits():
        effect Take.t(v):
            let x: TARGET = go()
            return x
    let e: string = handle perform Take.t(go()):
        effect Take.t(v) => resume show(v)
    print(show(a))
    print(show(b))
    print(show(d))
    print(e)
fn main() -> None:
    let c: bool = true
    handle returns():
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
    handle slots(c):
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
    handle arguments():
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
    handle clauses():
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
"""
COUNT = 25

WIDER = """return match v:
        n: int32 => `i{n}`
        _ => 'other'"""
OK_WORD = """return match v:
        Ok(u) => word(u)
        Err(e) => e"""
OK_SPEAK = """return match v:
        Ok(u) => u.speak()
        Err(e) => e"""

# The target, the source, a plain value, one from an operation, the body of `show`, and what it gives.
TARGETS = {
    "union": ("Union[int32, string]", "int32", "4", "perform Num.n(4)", "return word(v)", "i4"),
    "wider_union": ("Union[int32, string, bool]", "Union[int32, string]", "part()", "pick()", WIDER, "i4"),
    "protocol": ("Speaks", "B", "B('b')", "make('b')", "return v.speak()", "Bb"),
    "base": ("A", "B", "B('b')", "make('b')", "return v.speak()", "Bb"),
    "option": ("Option[int32]", "int32", "4", "perform Num.n(4)", "return `i{v ?? 0}`", "i4"),
    "option_union": ("Option[Union[int32, string]]", "int32", "4", "num(4)", "return word(v ?? 'none')", "i4"),
    "option_base": ("Option[A]", "B", "B('b')", "make('b')", "return v?.speak() ?? 'none'", "Bb"),
    "result": ("Result[Union[int32, string], string]", "Result[int32, string]", "okn(4)", "okn(num(4))", OK_WORD, "i4"),
    "result_base": ("Result[A, string]", "Result[B, string]", "okb(B('b'))", "okb(make('b'))", OK_SPEAK, "Bb"),
    "number": ("int64", "int32", "4", "perform Num.n(4)", "return `i{v}`", "i4"),
}

OTHERS = """effect Ask:
    fn next(k: string) -> string:
        ...
class C:
    fn speak(self) -> string:
        return 'C'
effect Bck:
    fn t(v: string) -> Union[int32, string]:
        ...
effect Sp:
    fn t(v: string) -> Speaks:
        ...
fn show(v: Union[int32, string]) -> string:
    return word(v)
fn sp(v: Speaks) -> string:
    return v.speak()
fn mb(k: string) -> B & {Out}:
    return make(k)
fn mc() -> C & {Out}:
    perform Out.o('')
    return C()
"""

PROGRAMS = {
    "mixed_match": (
        """fn f(c: bool) -> Union[int32, string] & {Num, Out}:
    return match c:
        true => num(4)
        _ => perform Out.o('O')
fn main() -> None:
    let r: string = handle `{show(f(true))} {show(f(false))}`:
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
    print(r)
""",
        "i4 sO\n",
    ),
    "mixed_let": (
        """fn f(c: bool) -> string & {Num, Out}:
    let v: Union[int32, string] = c ? num(4) : (perform Out.o('O'))
    return show(v)
fn main() -> None:
    let r: string = handle `{f(true)} {f(false)}`:
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
    print(r)
""",
        "i4 sO\n",
    ),
    "mixed_proto": (
        """fn f(c: bool) -> Speaks & {Out}:
    if c:
        return mb('x')
    return mc()
fn main() -> None:
    let r: string = handle `{sp(f(true))} {sp(f(false))}`:
        effect Out.o(k) => resume k
    print(r)
""",
        "Bx C\n",
    ),
    "resume_union": (
        """fn f(k: string) -> Union[int32, string] & {Bck}:
    return perform Bck.t(k)
fn g(k: string) -> string & {Out}:
    return handle show(f(k)):
        effect Bck.t(v):
            if v == 'a':
                return resume 4
            return resume `{v}{perform Out.o('b')}`
fn main() -> None:
    let r: string = handle `{g('a')} {g('a2').replace('2', '')}`:
        effect Out.o(k) => resume k
    print(r)
""",
        "i4 sab\n",
    ),
    "resume_let": (
        """fn f(k: string) -> int32 & {Out}:
    perform Out.o(k)
    return 4
fn main() -> None:
    let r: Union[int32, string] = handle f('a'):
        effect Out.o(k):
            let v: Union[int32, string] = resume k
            print(show(v))
            return 4
    print(`{show(r)}!`)
""",
        "i4\ni4!\n",
    ),
    "handle_return": (
        """fn f(k: string) -> int32 & {Out, Num}:
    perform Out.o(k)
    return num(4)
fn g() -> Union[int32, string] & {Num}:
    return handle f('a'):
        effect Out.o(k) => resume k
fn main() -> None:
    let r: string = handle show(g()):
        effect Num.n(k) => resume k
    print(r)
""",
        "i4\n",
    ),
    "handle_return_clause": (
        """fn f(k: string) -> int32 & {Out, Num}:
    perform Out.o(k)
    return num(4)
fn g(c: bool) -> Union[int32, string] & {Num}:
    return handle f('a'):
        effect Out.o(k):
            if c:
                return num(5)
            return abort 6
fn main() -> None:
    let r: string = handle `{show(g(true))} {show(g(false))}`:
        effect Num.n(k) => resume k
    print(r)
""",
        "i5 i6\n",
    ),
    "generic": (
        """fn g[T](v: T) -> T & {Out}:
    perform Out.o('')
    let w: T = v
    return w
fn main() -> None:
    let r: string = handle g(sp(g(mb('x')))):
        effect Out.o(k) => resume k
    print(r)
""",
        "Bx\n",
    ),
    "generic_union": (
        """fn g[T](v: T) -> Union[T, string] & {Out}:
    perform Out.o('')
    return v
fn main() -> None:
    let r: string = handle show(g(4)):
        effect Out.o(k) => resume k
    print(r)
""",
        "i4\n",
    ),
    "err_union": (
        """fn a() -> Result[string, int32] & {Num}:
    return Err(num(4))
fn b() -> Result[string, Union[int32, string]] & {Num}:
    return a()
fn main() -> None:
    let r: Result[string, Union[int32, string]] = handle b():
        effect Num.n(k) => resume k
    match r:
        Ok(v) => print(v)
        Err(e) => print(`e{show(e).replace('i', '')}`)
""",
        "e4\n",
    ),
    "list_literal": (
        """fn a() -> string & {Num, Out}:
    let xs: list[Union[int32, string]] = [num(4), perform Out.o('x')]
    return `{show(xs.get(0))} {show(xs.get(1))}`
fn main() -> None:
    let r: string = handle a():
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
    print(r)
""",
        "i4 sx\n",
    ),
    "list_of_protocols": (
        """fn a() -> list[Speaks] & {Out}:
    return [mb('x'), mc()]
fn main() -> None:
    let xs: list[Speaks] = handle a():
        effect Out.o(k) => resume k
    print(`{sp(xs.get(0))} {sp(xs.get(1))}`)
""",
        "Bx C\n",
    ),
    "resumed_twice": (
        """fn a() -> Speaks & {Out, Ask}:
    let k: string = perform Ask.next('')
    let b: B = mb(k)
    b.n := `{b.n}{perform Out.o('z')}`
    return b
fn main() -> None:
    let r: string = handle sp(a()):
        effect Out.o(k) => resume k
        effect Ask.next(k):
            let one: string = resume 'x'
            return `{one} {resume 'y'}`
    print(r)
""",
        "Bxz Byz\n",
    ),
    "lambda": (
        """fn main() -> None:
    let g = lambda x: int32 -> Union[int32, string] & {Num} => num(x)
    let r: string = handle show(g(4)):
        effect Num.n(k) => resume k
    print(r)
""",
        "i4\n",
    ),
    "local_function": (
        """fn main() -> None:
    fn g(x: int32) -> Union[int32, string] & {Num}:
        let y: int32 = num(x)
        return y
    let r: string = handle show(g(5)):
        effect Num.n(k) => resume k
    print(r)
""",
        "i5\n",
    ),
    "ok_wrap": (
        """fn a() -> Result[Union[int32, string], string] & {Num}:
    return Ok(num(4))
fn main() -> None:
    let r: Result[Union[int32, string], string] = handle a():
        effect Num.n(k) => resume k
    match r:
        Ok(v) => print(show(v))
        Err(e) => print(e)
""",
        "i4\n",
    ),
    "ok_proto": (
        """fn a() -> Result[Speaks, string] & {Out}:
    let v: Result[Speaks, string] = Ok(mb('x'))
    return v
fn main() -> None:
    let r: Result[Speaks, string] = handle a():
        effect Out.o(k) => resume k
    match r:
        Ok(v) => print(sp(v))
        Err(e) => print(e)
""",
        "Bx\n",
    ),
    "field_of_self": (
        """class H:
    pub u: Union[int32, string] = 'a'
    fn set(self) -> None & {Num}:
        self.u := num(4)
fn a() -> string & {Num}:
    let h: H = H()
    h.set()
    return show(h.u)
fn main() -> None:
    let r: string = handle a():
        effect Num.n(k) => resume k
    print(r)
""",
        "i4\n",
    ),
    "named_argument": (
        """class H:
    pub u: Union[int32, string] = 'a'
    fn put(self, a: string, u: Union[int32, string]) -> string & {Num}:
        self.u := u
        num(1)
        return show(self.u)
fn a() -> string & {Num}:
    return H().put(u=num(4), a='a')
fn main() -> None:
    let r: string = handle a():
        effect Num.n(k) => resume k
    print(r)
""",
        "i4\n",
    ),
    "tuple_literal": (
        """fn a() -> tuple[Union[int32, string], string] & {Num, Out}:
    return (num(4), perform Out.o('x'))
fn main() -> None:
    let r: tuple[Union[int32, string], string] = handle a():
        effect Num.n(k) => resume k
        effect Out.o(k) => resume k
    let (x, y) = r
    print(`{show(x)}{y}`)
""",
        "i4x\n",
    ),
    "tuple": (
        """fn t() -> tuple[int32, string] & {Num}:
    return (num(4), 'x')
fn a() -> tuple[Union[int32, string], string] & {Num}:
    return t()
fn main() -> None:
    let r: tuple[Union[int32, string], string] = handle a():
        effect Num.n(k) => resume k
    let (x, y) = r
    print(`{show(x)}{y}`)
""",
        "i4x\n",
    ),
}


@pytest.mark.parametrize("name", list(TARGETS))
def test_every_place_converts_its_value(tmp_path: Path, name: str) -> None:
    target, source, plain, performed, show, printed = TARGETS[name]
    places = PLACES
    for word, text in (("TARGET", target), ("SOURCE", source), ("PLAIN", plain), ("PERF", performed)):
        places = places.replace(word, text)
    program = f"{PRELUDE}fn show(v: {target}) -> string:\n    {show}\n{places}"
    run_with_asan(tmp_path, program, f"{printed}\n" * COUNT)


@pytest.mark.parametrize("name", list(PROGRAMS))
def test_conversions(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, PRELUDE + OTHERS + source, expected)
