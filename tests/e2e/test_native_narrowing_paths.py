"""The type of a name follows the paths of the program: docs/examples/01-basics/03b-optional-values.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_branches_loops_and_errors(tmp_path: Path) -> None:
    """Each branch, arm and loop reads the value in the form that its path gives."""
    source = """class Node:
    pub n: int32 = 0
    pub label: string = ''
    pub next: Option[Node] = None

fn make(n: int32) -> Node:
    let node = Node()
    node.n := n
    node.label := `node {n} with a long label`
    return node

fn chain(n: int32) -> Option[Node]:
    let head: Option[Node] = None
    for i in 0..n:
        let node = make(i + 1)
        node.next := head
        head := node
    return head

fn in_else(x: Option[Node]) -> string:
    let y = x
    if y is None:
        return 'none'
    if y.n > 2:
        y := None
    else:
        return y.label
    return y?.label ?? 'ended'

fn after_leaving(x: Option[Node]) -> string:
    let y = x
    if y is None:
        return 'none'
    if y.n > 2:
        y := make(50)
        return y?.label ?? 'gone'
    return y.label

fn later_arm(x: Option[Node], k: int32) -> string:
    let y = x
    if y is None:
        return 'none'
    match k:
        1 => y := None
        2 => y := make(70)
        _ => print(y.label)
    return y?.label ?? 'ended'

fn arm_leaves(x: Option[Node], k: int32) -> string:
    let y = x
    if y is None:
        return 'none'
    match k:
        1 => print(y.label)
        _ => print(y.n)
    return y.label

fn unions(x: Union[Node, string], k: int32) -> string:
    let y = x
    if y is string:
        return `text {y}`
    if k > 2:
        y := 'new text'
        if k > 3:
            return y is string ? 'set' : 'not set'
    else:
        return y.label
    return match y:
        s: string => s
        n: Node => n.label

fn walk(x: Option[Node]) -> int32:
    let y = x
    loop:
        if y is None:
            break
        if y.n > 2:
            y := y.next
            continue
        return y.n
    return y is None ? -1 : -2

fn only_break(x: Option[Node]) -> string:
    let y = x
    if y is None:
        return 'none'
    for i in 0..4:
        if i == 2:
            y := None
            break
        print(y.label)
    return y?.label ?? 'ended by a break'

fn returns_in_loop(x: Option[Node]) -> string:
    let y = x
    if y is None:
        return 'none'
    for i in 0..4:
        if i == y.n:
            y := make(11)
            return y?.label ?? '-'
        print(y.label)
    return y.label

fn risky(n: int32) -> Result[int32, string]:
    if n > 2:
        return Err(`bad {n}`)
    return Ok(n)

fn tries(x: Option[Node], k: int32) -> Result[string, string]:
    let y = x
    if y is None:
        return Ok('none')
    try:
        if k == 1:
            y := None
            return Ok('left')
        print(try risky(y.n))
        print(y.label)
    catch e:
        print(y is None)
        return Ok(`caught {e} {y?.n ?? -1}`)
    return Ok(y.label)

fn cleanup(x: Option[Node], k: int32) -> string:
    let y = x
    if y is None:
        return 'none'
    for i in 0..3:
        try:
            if i == k:
                break
            if k == 5:
                y := None
                return 'left'
            print(y?.label ?? '-')
        finally:
            if i == k:
                y := make(33)
            print('finally')
    return y?.label ?? 'none after'

fn nested(x: Option[Node]) -> int32:
    let y = x
    if y is None:
        return 0
    let total = 0
    for i in 0..3:
        for j in 0..3:
            if j == 2:
                y := make(100 * (i + 1))
                break
            total := total + (y?.n ?? 0)
    return total

fn main():
    print(cleanup(make(1), 1))
    print(cleanup(make(1), 5))
    print(cleanup(make(1), 9))
    print(nested(make(1)))
    print(in_else(make(1)))
    print(in_else(make(3)))
    print(after_leaving(make(1)))
    print(after_leaving(make(3)))
    for k in 1..4:
        print(later_arm(make(5), k))
        print(arm_leaves(make(6), k))
    for k in 2..5:
        print(unions(make(7), k))
    print(walk(chain(5)))
    print(walk(None))
    print(only_break(make(3)))
    print(returns_in_loop(make(2)))
    print(returns_in_loop(make(9)))
    print(tries(make(1), 1))
    print(tries(make(1), 2))
    print(tries(make(4), 2))
"""
    expected = """node 1 with a long label
finally
finally
node 33 with a long label
finally
left
node 1 with a long label
finally
node 1 with a long label
finally
node 1 with a long label
finally
node 1 with a long label
602
node 1 with a long label
ended
node 1 with a long label
node 50 with a long label
ended
node 6 with a long label
node 6 with a long label
node 70 with a long label
6
node 6 with a long label
node 5 with a long label
node 5 with a long label
6
node 6 with a long label
node 7 with a long label
new text
set
2
-1
node 3 with a long label
node 3 with a long label
ended by a break
node 2 with a long label
node 2 with a long label
node 11 with a long label
node 9 with a long label
node 9 with a long label
node 9 with a long label
node 9 with a long label
node 9 with a long label
Ok(left)
1
node 1 with a long label
Ok(node 1 with a long label)
false
Ok(caught bad 4 4)
"""
    run_with_asan(tmp_path, source, expected)


def test_a_function_that_performs(tmp_path: Path) -> None:
    """The parts of a function that an effect splits read the same forms."""
    source = """effect Ask:
    fn num(k: int32) -> int32:
        ...

class Node:
    pub n: int32 = 0
    pub label: string = ''
    pub next: Option[Node] = None

fn make(n: int32) -> Node:
    let node = Node()
    node.n := n
    node.label := `node {n} with a long label`
    return node

fn in_else(x: Option[Node]) -> string & {Ask}:
    let y = x
    if y is None:
        return 'none'
    if perform Ask.num(y.n) > 2:
        y := None
        print(perform Ask.num(1))
    else:
        print(perform Ask.num(7))
        return y.label
    return y?.label ?? 'ended'

fn after_leaving(x: Option[Node]) -> string & {Ask}:
    let y = x
    if y is None:
        return 'none'
    if y.n > 2:
        y := make(perform Ask.num(50))
        return y?.label ?? 'gone'
    print(perform Ask.num(9))
    return y.label

fn later_arm(x: Option[Node], k: int32) -> string & {Ask}:
    let y = x
    if y is None:
        return 'none'
    match perform Ask.num(k):
        1 => y := None
        2 => y := make(perform Ask.num(70))
        3 => print(perform Ask.num(y.n))
        _ => print(y.label)
    print(perform Ask.num(4))
    return y?.label ?? 'ended'

fn guard(x: Option[Node], k: int32) -> string & {Ask}:
    let y = x
    if y is None:
        return 'none'
    match k:
        1 if (y := None) is None and perform Ask.num(k) > 5 => print('no')
        2 => print(y is None)
        _ => print(y?.label ?? 'nothing')
    let z = k == 2 ? (y := make(perform Ask.num(3))) : y
    print(z?.n ?? 0)
    return y?.label ?? 'ended'

fn only_break(x: Option[Node]) -> string & {Ask}:
    let y = x
    if y is None:
        return 'none'
    for i in 0..4:
        if perform Ask.num(i) == 2:
            y := None
            break
        print(y.label)
    return y?.label ?? 'ended by a break'

fn returns_in_loop(x: Option[Node]) -> string & {Ask}:
    let y = x
    if y is None:
        return 'none'
    for i in 0..4:
        if perform Ask.num(i) == y.n:
            y := make(perform Ask.num(11))
            return y?.label ?? '-'
        print(y.label)
    return y.label

fn risky(n: int32) -> Result[int32, string]:
    if n > 2:
        return Err(`bad {n}`)
    return Ok(n)

fn tries(x: Option[Node], k: int32) -> Result[string, string] & {Ask}:
    let y = x
    if y is None:
        return Ok('none')
    try:
        if perform Ask.num(k) == 1:
            y := None
            return Ok('left')
        print(try risky(perform Ask.num(y.n)))
        print(y.label)
    catch e:
        print(perform Ask.num(5))
        return Ok(`caught {e} {y?.n ?? -1}`)
    print(perform Ask.num(6))
    return Ok(y.label)

fn every() -> None & {Ask}:
    print(in_else(make(1)))
    print(in_else(make(3)))
    print(after_leaving(make(1)))
    print(after_leaving(make(3)))
    for k in 1..5:
        print(later_arm(make(5), k))
    for k in 1..4:
        print(guard(make(5), k))
    print(only_break(make(3)))
    print(returns_in_loop(make(2)))
    print(returns_in_loop(make(9)))
    print(tries(make(1), 1))
    print(tries(make(1), 2))
    print(tries(make(4), 2))

fn main():
    handle every():
        effect Ask.num(k) => resume k
"""
    expected = """7
node 1 with a long label
1
ended
9
node 1 with a long label
node 50 with a long label
4
ended
4
node 70 with a long label
5
4
node 5 with a long label
node 5 with a long label
4
node 5 with a long label
nothing
0
ended
false
3
node 3 with a long label
node 5 with a long label
5
node 5 with a long label
node 3 with a long label
node 3 with a long label
ended by a break
node 2 with a long label
node 2 with a long label
node 11 with a long label
node 9 with a long label
node 9 with a long label
node 9 with a long label
node 9 with a long label
node 9 with a long label
Ok(left)
1
node 1 with a long label
6
Ok(node 1 with a long label)
5
Ok(caught bad 4 4)
"""
    run_with_asan(tmp_path, source, expected)


def test_a_generator_and_an_async_function(tmp_path: Path) -> None:
    """The name lives across a `yield` and an `await`."""
    source = """class Bag:
    pub items: map[string, int32] = {}
    pub text: string = ''

fn bag(n: int32) -> Bag:
    let b = Bag()
    b.text := `bag number {n} of this program`
    for i in 0..n:
        b.items.set(`key {i} of {n}`, i)
    return b

fn numbers(x: Option[Bag]) -> Iterator[string]:
    let y = x
    if y is None:
        return
    for key, value in y.items:
        yield `{key} {value} {y?.text ?? 'gone'}`
        y := value == 0 ? bag(7) : None
    if y is not None:
        yield 'never'
    else:
        yield 'end'

fn run() -> Result[None, Error]:
    for line in numbers(bag(3)):
        print(line)
    return Ok(None)

async fn wait(n: int32) -> int32:
    return n

async fn paths(x: Option[Bag], k: int32) -> string:
    let y = x
    if y is None:
        return 'none'
    if (await wait(k)) == 1:
        y := bag(await wait(9))
        return y?.text ?? 'gone'
    else if k == 2:
        y := None
        print(await wait(2))
    else:
        print(await wait(k))
        return y.text
    for i in 0..3:
        if (await wait(i)) == 1:
            y := bag(i)
            break
        print(y is None)
    return y?.text ?? 'none after'

async fn main() -> None:
    print(run())
    for k in 1..4:
        print(await paths(bag(4), k))
"""
    expected = """key 0 of 3 0 bag number 3 of this program
key 1 of 3 1 bag number 7 of this program
key 2 of 3 2 gone
end
Ok(None)
bag number 9 of this program
2
true
bag number 1 of this program
3
bag number 4 of this program
"""
    run_with_asan(tmp_path, source, expected)


def test_the_source_of_a_loop(tmp_path: Path) -> None:
    """A loop reads its source before the body assigns the name."""
    source = """class Bag:
    pub items: list[string] = []
    pub next: Option[Bag] = None

fn bag(n: int32) -> Bag:
    let b = Bag()
    for i in 0..n:
        b.items.append(`item number {i} of {n}`)
    return b

fn f(x: Option[Bag]) -> int64:
    let y = x
    if y is None:
        return 0
    let n: int64 = 0
    for item in y.items:
        y := None
        n := n + item.len()
        print(item)
    return n

fn g(n: int32) -> int64:
    let y: Option[list[string]] = bag(n).items
    if y is None:
        return 0
    let total: int64 = 0
    for item in y:
        if total == 0:
            y := [`other {n}`]
        total := total + item.len()
        print(item)
    print(y?.len() ?? -1)
    return total

fn main():
    print(f(bag(3)))
    print(g(3))
"""
    expected = """item number 0 of 3
item number 1 of 3
item number 2 of 3
54
item number 0 of 3
item number 1 of 3
item number 2 of 3
1
54
"""
    run_with_asan(tmp_path, source, expected)


def test_a_handler_clause_assigns_the_name(tmp_path: Path) -> None:
    """The computation reads the new value after a `resume`."""
    source = """effect Ask:
    fn num(k: int32) -> int32:
        ...

fn ask(k: int32) -> int32 & {Ask}:
    return perform Ask.num(k)

fn both(a: int32, b: string) -> string:
    return `{a} {b}`

fn f(x: Option[string]) -> string:
    let y = x
    if y is None:
        return 'none'
    let z = handle both(perform Ask.num(3), y ?? 'gone'):
        effect Ask.num(k):
            y := `new {k} text that is long`
            return resume k + 1
    print(z)
    if y is None:
        return z
    let n = handle ask(4):
        effect Ask.num(k):
            y := None
            return resume k + 1
    print(n)
    return y ?? 'ended'

fn g(x: Union[string, int32]) -> string:
    let y = x
    if y is int32:
        return 'none'
    if y.len() > 3:
        let n = handle ask(4):
            effect Ask.num(k):
                y := k
                return resume k + 1
        print(n)
        return y is int32 ? 'number' : 'text'
    return y

fn main():
    print(f(`a long text here {1}`))
    print(g(`a long text here {1}`))
    print(g(`a{1}`))
"""
    expected = """4 new 3 text that is long
5
ended
5
number
a1
"""
    run_with_asan(tmp_path, source, expected)


def test_assignments_inside_expressions(tmp_path: Path) -> None:
    """An arm, a branch or a guard assigns the name in the middle of an expression."""
    source = """fn guard(x: Option[int32], k: int32) -> int32:
    let y = x
    if y is None:
        return 0
    match k:
        1 if (y := None) is None and k > 5 => print('no')
        2 => print(y is None)
        _ => print(y)
    return y ?? 1

fn condition(x: Option[int32], k: int32) -> int32:
    let y = x
    if y is None:
        return 0
    if k == 1 and (y := None) is None and k > 5:
        print('no')
    else if k == 2:
        print(y is None)
    else:
        print(y)
    return y ?? 1

fn value(x: Option[int32], k: int32) -> int32:
    let y = x
    if y is None:
        return 0
    let a = match k:
        1 => y := 5
        _ => y + 1
    if y is None:
        return 0
    let b = k == 2 ? (y := None) : y + 1
    print((a, b, y))
    return y ?? 1

fn nested(x: Option[int32], k: int32) -> int32:
    let y = x
    if y is None:
        return 0
    match k:
        1 => match k:
            1 => y := None
            _ => y := 8
        _ => print(y + 1)
    return y ?? 1

fn main():
    for k in 1..4:
        print(guard(4, k))
        print(condition(4, k))
        print(value(4, k))
        print(nested(4, k))
"""
    expected = """None
1
None
1
(5, 6, 5)
5
1
false
4
false
4
(5, None, None)
1
5
4
4
4
4
4
(5, 5, 4)
4
5
4
"""
    run_with_asan(tmp_path, source, expected)
