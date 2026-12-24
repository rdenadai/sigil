"""Functions that end with an endless loop, for docs/examples/01-basics/06-control-flow.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PLAIN = """\
fn nested() -> int32:
    let n = 0
    loop:
        loop:
            n++
            if n % 5 == 0:
                break
        for i in 0..3:
            if i == 2:
                break
        if n > 13:
            return n
    print('dead')

fn cleaned() -> string:
    let n = 0
    loop true:
        let text = `n{n}`
        try:
            n++
            if n == 2:
                continue
            if n == 3:
                return `{text}.`
        finally:
            print(text)

fn branch(b: bool) -> string:
    if b:
        return `b{1}`
    else:
        loop:
            return `c{2}`

fn checked(n: int32) -> Result[int32, string]:
    if n > 2:
        return Err(`e{n}`)
    return Ok(n)

fn propagated() -> Result[int32, string]:
    let n = 0
    loop:
        n++
        print(try checked(n))

fn pick[T](values: list[T]) -> T:
    loop:
        for value in values:
            return value

async fn one() -> int32:
    return 1

async fn waited() -> int32:
    let n = 0
    loop:
        n += await one()
        if n > 4:
            return n

pure fn multiple(k: int32) -> int32:
    let n = k
    loop:
        n++
        if n % 7 == 0:
            return n

const SEVEN = comptime multiple(3)

async fn main() -> None:
    print(nested())
    print(cleaned())
    print(branch(false))
    print(propagated())
    print(pick([`a{1}`]))
    print(await waited())
    print(SEVEN)
    let text = `end{1}`
    loop:
        print(text)
        return
"""

EFFECTS = """\
effect Source:
    fn next() -> int32:
        ...

fn checked(n: int32) -> Result[int32, string]:
    if n > 3:
        return Err(`big{n}`)
    return Ok(n)

fn plain() -> string & {Source}:
    loop:
        let v = perform Source.next()
        if v > 2:
            return `v{v}`
    let dead = perform Source.next()
    print(dead)

fn nested() -> string & {Source}:
    let s = 'a'
    loop true:
        s := `{s}|`
        loop:
            let v = perform Source.next()
            if v % 3 == 0:
                s := `{s}{v}`
                if v > 6:
                    return s
                break
            if v % 2 == 0:
                continue
        for k in 0..2:
            s := `{s}.`
            if k == 1:
                break

fn branch() -> string & {Source}:
    let k = perform Source.next()
    if k > 5:
        return 'no'
    else:
        loop:
            k += perform Source.next()
            if k > 9:
                return `k{k}`

fn caught() -> Result[string, string] & {Source}:
    loop:
        try:
            print(try checked(perform Source.next()))
        catch e:
            return Ok(e)

fn endless() -> string & {Source}:
    loop:
        print(perform Source.next())

fn main() -> None:
    let a = 0
    print(handle plain():
        effect Source.next():
            loop:
                a++
                return resume(a))
    let b = 0
    print(handle nested():
        effect Source.next():
            loop:
                b++
                return resume(b))
    let c = 0
    print(handle branch():
        effect Source.next():
            loop:
                c++
                return resume(c))
    let d = 0
    print(handle caught():
        effect Source.next():
            loop:
                d++
                return resume(d))
    let i = 0
    let stopped = handle endless():
        effect Source.next():
            i++
            if i > 2:
                abort `stop{i}`
            return resume(i)
    print(stopped)
"""


def test_a_function_can_end_with_an_endless_loop(tmp_path) -> None:
    run_asan(tmp_path, PLAIN, "15\nn0\nn1\nn2\nn2.\nc2\n1\n2\nErr(e3)\na1\n5\n7\nend1\n")


def test_a_function_with_effects_can_end_with_an_endless_loop(tmp_path) -> None:
    run_asan(tmp_path, EFFECTS, "v3\na|3..|6..|9\nk10\n1\n2\n3\nOk(big4)\n1\n2\nstop3\n")


# docs/examples/04-expert/30b-loop-contracts.sl
CONTRACTS = """effect Files:
    fn read(name: string) -> int32:
        ...

fn down(start: int32) -> string:
    let left = start
    loop true:
        invariant left >= 0, 'left'
        decreases left
        if left == 0:
            return `down{start}`
        left -= 1

fn total() -> string & {Files}:
    let left = 9
    let sum = 0
    loop:
        invariant left >= 0
        decreases left
        sum += perform Files.read('a')
        left -= 1
        if sum > 5:
            return `sum{sum}`

fn answered(limit: int32) -> string:
    return handle total():
        effect Files.read(name):
            let left = limit
            loop:
                decreases left
                if left == 3:
                    return resume(left)
                if left == 1:
                    abort `stop{limit}`
                left -= 1

fn main() -> None:
    print(down(4))
    print(answered(5))
    print(answered(2))
"""


def test_an_endless_loop_can_have_a_contract(tmp_path) -> None:
    run_asan(tmp_path, CONTRACTS, "down4\nsum6\nstop2\n")
