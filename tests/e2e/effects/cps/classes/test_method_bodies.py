"""Effectful class methods called from, and performing in, unusual positions.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

COUNTER = """effect Log:
    fn note(msg: string) -> None:
        ...

class Counter[T]:
    items: list[T] = []
    fn push(self, v: T) -> int64 & {Log}:
        perform Log.note('push')
        self.items.append(v)
        return len(self.items)
"""


def test_generic_method_on_local_receiver_runs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        COUNTER
        + """
fn work() -> int64 & {Log}:
    let c = Counter[string]()
    c.push('a')
    let k = c.push('b')
    print(k)
    return c.push('c')

fn main() -> None:
    let logs: list[string] = []
    let r: int64 = handle work():
        effect Log.note(msg):
            logs.append(msg)
            return resume None
    print(r)
    print(logs)
""",
        "2\n3\n[push, push, push]\n",
    )


def test_method_templates_with_performs_run(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

class Bag:
    items: list[string] = []
    fn add(self, v: string) -> None & {Name}:
        let s = `{v}:{perform Name.get()}`
        self.items.append(s)
    fn show(self, v: string) -> None & {Name}:
        print(`{v}{perform Name.get()}`)

fn main() -> None:
    let b = Bag()
    handle b.add('x'):
        effect Name.get() => resume 'N'
    handle b.show('y'):
        effect Name.get() => resume 'M'
    print(b.items)
""",
        "yM\n[x:N]\n",
    )


def test_method_returns_effectful_method_call_plus_a_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Log:
    fn note(msg: string) -> None:
        ...

class Base:
    fn one(self) -> int32 & {Log}:
        perform Log.note('one')
        return 1
    fn bump(self) -> int32 & {Log}:
        perform Log.note('bump')
        return self.one() + 100

class Sub(Base):
    override fn bump(self) -> int32 & {Log}:
        perform Log.note('sub')
        return 10 + super.bump()

fn main() -> None:
    let s = Sub()
    let r: int32 = handle s.bump():
        effect Log.note(msg):
            print(msg)
            return resume None
    print(r)
""",
        "sub\nbump\none\n111\n",
    )


def test_effectful_function_releases_a_method_result_read_by_a_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

class Box:
    pub items: list[string] = []
    fn me(self) -> Box:
        return self

fn work(b: Box) -> None & {Name}:
    let v = perform Name.get()
    let r = b.me().items
    r.append(v)

fn main() -> None:
    let b = Box()
    handle work(b):
        effect Name.get() => resume 'N'
    print(b.items)
""",
        "[N]\n",
    )


def test_effectful_method_at_the_end_of_a_field_chain_runs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

class Bag:
    pub items: list[string] = []
    pub fn add(self, v: string) -> None & {Name}:
        self.items.append(`{v}:{perform Name.get()}`)

class Shelf:
    pub bag: Bag = Bag()

class Room:
    pub shelf: Shelf = Shelf()

fn work(r: Room) -> int64 & {Name}:
    r.shelf.bag.add('x')
    for i in 0..2:
        r.shelf.bag.add(`l{i}`)
    return len(r.shelf.bag.items)

fn main() -> None:
    let r = Room()
    let k: int32 = 0
    let n: int64 = handle work(r):
        effect Name.get():
            k += 1
            return resume `n{k}`
    print(n)
    print(r.shelf.bag.items)
""",
        "3\n[x:n1, l0:n2, l1:n3]\n",
    )


def test_static_method_that_performs_runs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

class Tag:
    static fn make(tag: string) -> string & {Name}:
        return `{tag}{perform Name.get()}`

fn main() -> None:
    let s: string = handle Tag.make('s'):
        effect Name.get() => resume 'N'
    print(s)
""",
        "sN\n",
    )


@pytest.mark.parametrize(
    ("work", "clause", "expected"),
    [
        (
            """    let n = r.shelf.c.push('v')
    r.shelf.c.push(`w{n}`)""",
            """            let a: int64 = resume 'a'
            let b: int64 = resume 'b'
            return a * 10 + b""",
            "286\n[v:a, w1:a, w1:b, v:b, w4:a, w4:b]\n",
        ),
        (
            """    r.shelf.c.push('v')
    r.shelf.c.push('w')""",
            """            k += 1
            if k > 1:
                abort 99
            return resume `n{k}`""",
            "99\n[v:n1]\n",
        ),
    ],
    ids=["multi-shot", "abort"],
)
def test_field_chain_receiver_survives_resumes_and_aborts(
    tmp_path: Path, work: str, clause: str, expected: str
) -> None:
    # The staged receiver r.shelf.c is shared by every resumption and released when the method aborts.
    run_with_asan(
        tmp_path,
        f"""effect Pick:
    fn get() -> string:
        ...

class Counter:
    pub items: list[string] = []
    fn push(self, v: string) -> int64 & {{Pick}}:
        self.items.append(`{{v}}:{{perform Pick.get()}}`)
        return len(self.items)

class Shelf:
    pub c: Counter = Counter()

class Room:
    pub shelf: Shelf = Shelf()

fn work(r: Room) -> int64 & {{Pick}}:
{work}
    return len(r.shelf.c.items)

fn main() -> None:
    let r = Room()
    let k: int32 = 0
    let total: int64 = handle work(r):
        effect Pick.get():
{clause}
    print(total)
    print(r.shelf.c.items)
""",
        expected,
    )
