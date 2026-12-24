"""Calls at the end of a member chain whose arguments perform an operation.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

HOLDER = """effect Num:
    fn get() -> int32:
        ...

class Inner:
    pub items: list[int32] = [7]

class Holder:
    pub items: list[int32] = [4]
    pub names: list[string] = ['n']
    pub rows: list[list[int32]] = [[1]]
    pub tags: map[string, int32] = {}
    pub inner: Inner = Inner()
"""


def test_entry_value_call_with_performed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Num:
    fn get() -> int32:
        ...

fn wrap(value: string, side: string) -> string:
    return `{side}{value}{side}`

fn fill(groups: map[string, list[string]]) -> Result[None, PipelineError] & {Num}:
    for entry in iter(groups):
        entry.value.append(string(perform Num.get()))
        entry.value.insert(0, wrap(string(perform Num.get()), entry.key))
        let found: bool = entry.value.contains(string(perform Num.get()))
        print(found)
    return Ok(None)

fn main() -> Result[None, PipelineError]:
    let groups: map[string, list[string]] = {'k': ['a'], 'j': []}
    let result: Result[None, PipelineError] = handle fill(groups):
        effect Num.get() => resume 4
    print(groups)
    return Ok(None)
""",
        "true\ntrue\n{k: [k4k, a, 4], j: [j4j, 4]}\n",
    )


@pytest.mark.parametrize(
    ("statements", "expected"),
    [
        ("h.items.append(perform Num.get())", "[4, 3]\n[[1]]\n{}\n[7]\n"),
        ("h.inner.items.append(perform Num.get() * 2)", "[4]\n[[1]]\n{}\n[7, 6]\n"),
        ("h.rows.append([perform Num.get()])", "[4]\n[[1], [3]]\n{}\n[7]\n"),
        ("h.tags.set(string(perform Num.get()), perform Num.get())", "[4]\n[[1]]\n{3: 3}\n[7]\n"),
        ("print(h.items.contains(perform Num.get() + 1))", "true\n[4]\n[[1]]\n{}\n[7]\n"),
        ("let name: string = h.names.get(perform Num.get() - 3)\n    print(name)", "n\n[4]\n[[1]]\n{}\n[7]\n"),
        (
            "let first: int32 = 0\n    first := h.inner.items.get(perform Num.get() - 3)\n    print(first)",
            "7\n[4]\n[[1]]\n{}\n[7]\n",
        ),
    ],
)
def test_field_chain_call_with_performed_argument(tmp_path: Path, statements: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""{HOLDER}
fn fill(h: Holder) -> None & {{Num}}:
    {statements}
    return None

fn main() -> None:
    let h = Holder()
    handle fill(h):
        effect Num.get() => resume 3
    print(h.items)
    print(h.rows)
    print(h.tags)
    print(h.inner.items)
""",
        expected,
    )


def test_handle_runs_field_chain_call_with_performed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        f"""{HOLDER}
fn main() -> None:
    let h = Holder()
    handle h.items.append(perform Num.get()):
        effect Num.get() => resume 5
    handle h.inner.items.insert(0, perform Num.get()):
        effect Num.get() => resume 6
    let found: bool = handle h.items.contains(perform Num.get()):
        effect Num.get() => resume 5
    print(found)
    print(h.items)
    print(h.inner.items)
""",
        "true\n[4, 5]\n[6, 7]\n",
    )


STORE = """module store
export let names: list[string] = ['a']

export class Bag:
    pub items: list[string] = []

export let bag: Bag = Bag()
"""


@pytest.mark.parametrize(
    ("body", "printed", "expected"),
    [
        ("store.names.append(input())", "store.names", "[a, a, x]\n"),
        ("store.bag.items.append(input())", "store.bag.items", "[a, x]\n"),
        ("print(store.names.contains(input()))", "store.names", "true\n[a, x]\n"),
        ("let found: bool = store.names.contains(input())\n    print(found)", "store.names", "true\n[a, x]\n"),
    ],
)
def test_module_variable_chain_reads_argument_once(tmp_path: Path, body: str, printed: str, expected: str) -> None:
    # The input is read once: a second read would take 'two'.
    (tmp_path / "store.sl").write_text(STORE, encoding="utf-8")
    run_with_asan(
        tmp_path,
        f"""import store

effect Name:
    fn get() -> string:
        ...

fn fill() -> None & {{Name, Blocking}}:
    {body}
    let name: string = perform Name.get()
    {printed}.append(name)
    return None

fn main() -> None:
    handle fill():
        effect Name.get() => resume 'x'
    print({printed})
""",
        expected,
        input_data="a\ntwo\n",
    )


@pytest.mark.parametrize("target", ["store.names", "store.bag.items"])
def test_module_variable_chain_call_with_performed_argument(tmp_path: Path, target: str) -> None:
    (tmp_path / "store.sl").write_text(STORE, encoding="utf-8")
    prefix = "[a, " if target == "store.names" else "["
    run_with_asan(
        tmp_path,
        f"""import store

effect Name:
    fn get() -> string:
        ...

fn fill() -> None & {{Name}}:
    {target}.append(perform Name.get())
    let found: bool = {target}.contains(perform Name.get())
    print(found)
    return None

fn main() -> None:
    handle fill():
        effect Name.get() => resume 'x'
    handle {target}.append(perform Name.get()):
        effect Name.get() => resume 'y'
    let seen: bool = handle {target}.contains(perform Name.get()):
        effect Name.get() => resume 'y'
    print(seen)
    print({target})
""",
        f"true\ntrue\n{prefix}x, y]\n",
    )


def test_receiver_chain_is_read_before_an_argument_that_performs(tmp_path: Path) -> None:
    # docs/lang/04-expert/01-effects.md: a clause that reassigns the field does not move the call to the new list.
    run_with_asan(
        tmp_path,
        """effect Num:
    fn get() -> int32:
        ...

class Holder:
    pub items: list[int32] = [4]

fn fill(h: Holder) -> None & {Num}:
    h.items.append(perform Num.get())
    return None

fn main() -> None:
    let b = Holder()
    let first = b.items
    handle fill(b):
        effect Num.get():
            b.items := [100]
            return resume 3
    print(first)
    print(b.items)
""",
        "[4, 3]\n[100]\n",
    )


def test_chain_through_a_call_runs_the_call_once_before_the_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

class Box:
    pub items: list[string] = []
    fn me(self) -> Box:
        print('me')
        return self

fn work(b: Box) -> None & {Name}:
    b.me().items.append(perform Name.get())
    b.me().items.insert(0, `<{perform Name.get()}>`)
    let m: map[string, list[string]] = {'k': []}
    m.get('k', []).append(perform Name.get())
    let rows: list[list[string]] = [[]]
    rows.get(0).append(perform Name.get())
    print(m)
    print(rows)

fn main() -> None:
    let b = Box()
    handle work(b):
        effect Name.get():
            print('get')
            return resume 'N'
    print(b.items)
""",
        "me\nget\nme\nget\nget\nget\n{k: [N]}\n[[N]]\n[<N>, N]\n",
    )


def test_chain_through_a_call_runs_the_call_before_every_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

fn side(t: string) -> string:
    print(`side {t}`)
    return t

class Box:
    pub tags: map[string, string] = {}
    fn me(self) -> Box:
        print('me')
        return self

fn work(b: Box) -> None & {Name}:
    b.me().tags.set(perform Name.get(), side('v'))
    print(b.tags)

fn main() -> None:
    let b = Box()
    handle work(b):
        effect Name.get():
            print('get')
            return resume 'N'
""",
        "me\nget\nside v\n{N: v}\n",
    )
