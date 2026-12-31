from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_local_function_captures_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let base: int32 = 10
    fn add(value: int32) -> int32:
        return value + base
    return add(2)
""",
    )

    assert result.returncode == 12, result.stderr


def test_native_local_function_captures_member_access_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[int32] = [42]
    fn first() -> int32:
        return values.get(0)
    return first()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_function_recurses(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn sum_to(n: int32) -> int32:
        if n == 0:
            return 0
        return n + sum_to(n - 1)
    return sum_to(5)
""",
    )

    assert result.returncode == 15, result.stderr


def test_native_local_generic_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn identity[T](value: T) -> T:
        return value
    return identity(42)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_generic_function_has_multiple_specializations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn identity[T](value: T) -> T:
        return value
    print(identity[string]('ok'))
    return identity(42)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_generic_function_captures_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let prefix: string = 'value'
    fn show[T](value: T) -> None:
        print(prefix)
    show(1)
    return 0
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_local_function_calls_enclosing_local_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn helper(value: int32) -> int32:
        return value + 1
    fn outer(value: int32) -> int32:
        fn inner() -> int32:
            return helper(value)
        return inner()
    return outer(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_generic_local_function_can_be_a_callable_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let base: int32 = 40
    fn add[T](value: T) -> int32:
        return base + 2
    let operation: Callable[int32, int32] = add[int32]
    return operation(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_function_scope_does_not_leak_after_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: int32 = 7
    if true:
        fn value() -> int32:
            return 1
    return value
""",
    )

    assert result.returncode == 7, result.stderr


def test_native_nested_local_function_retains_inherited_capture(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_adder(base: int32) -> Callable[int32, int32]:
    fn outer(value: int32) -> Callable[int32, int32]:
        fn inner(delta: int32) -> int32:
            return base + value + delta
        return inner
    return outer(1)

fn main() -> int32:
    let add = make_adder(40)
    return add(1)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_same_named_local_generics_use_distinct_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        fn identity[T](value: T) -> T:
            return value
        let first: int32 = identity(41)
        return first
    fn identity[T](value: T) -> T:
        return value
    return identity(42)
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_local_function_narrows_captured_option_and_union(tmp_path: Path) -> None:
    # Coverage program: docs/examples/03-advanced/15f-union-patterns.sl.
    run_with_asan(
        tmp_path,
        """
        fn main() -> None:
            let label: Option[string] = `first-{1}`
            let missing: Option[string] = None
            let mixed: Union[int32, string] = `m{2}`
            let number: Union[int32, string] = 5
            fn lens() -> int64:
                if label is string:
                    return len(label)
                return -1
            fn absent() -> int64:
                if missing is string:
                    return len(missing)
                return -2
            fn which() -> string:
                if mixed is string:
                    return mixed
                return 'int'
            fn other() -> string:
                if number is string:
                    return number
                return 'int'
            print(lens())
            print(absent())
            print(which())
            print(other())
        """,
        "7\n-2\nm2\nint\n",
    )


def test_native_none_lambda_releases_the_value_it_drops(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn label(n: int32) -> string:
    return `n{n}`

fn main() -> None:
    let s = label(7)
    let items = [1, 2]
    let f = lambda -> None => label(1)
    let g = lambda -> None => s
    let k = lambda x: list[int32] -> None => x
    f()
    g()
    k(items)
    print(s)
    print(items)
""",
        "n7\n[1, 2]\n",
    )


def test_native_omitted_default_of_a_local_function_reads_its_own_scope(tmp_path: Path) -> None:
    # A call that omits the default is made where another name can hide the captured one.
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let p = 1
    let w = 70
    let tag = [`t{1}`]
    fn g(w: int32, u: int32 = w + p) -> int32:
        return w * 1000 + u
    fn h(p: int32) -> int32:
        return g(p)
    print(g(1))
    print(h(1))
    let k = lambda p: int32 -> int32 => g(p)
    print(k(5))
    for p in range(10, 11):
        print(g(p))
    if true:
        let p = 50
        print(g(2))
        fn last(p: int32, z: int32 = p) -> int32:
            return g(p) + z
        print(last(4))
        print(last(p=4, z=0))
    fn first(n: int32, tags: list[string] = tag) -> list[string]:
        if n == 0:
            return tags
        return first(n - 1)
    fn outer(tag: int32) -> list[string]:
        fn inner() -> list[string]:
            return first(tag)
        return inner()
    print(outer(2))
    fn same[T](value: T, tags: list[string] = tag, copy: T = value) -> T:
        print(tags)
        return copy
    fn generic(tag: string) -> string:
        return same(tag)
    print(generic('v'))
    print(w)
""",
        "1002\n1002\n5006\n10011\n2003\n4009\n4005\n[t1]\n[t1]\nv\n70\n",
    )


def test_native_omitted_default_of_a_local_function_in_a_handler_clause(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask(n: int32) -> int32:
        ...

fn add(a: int32) -> int32 & {Ask}:
    let b = perform Ask.ask(a)
    let c = perform Ask.ask(b)
    return b + c

fn main() -> None:
    let base = ['x', `y{1}`]
    fn g(v: int32, xs: list[string] = base) -> int32:
        return v + int32(len(xs))
    let direct = handle add(1):
        effect Ask.ask(n) => resume g(n)
    print(direct)
    fn go(base: int32) -> int32:
        let own = [`o{base}`]
        let r = handle add(base):
            effect Ask.ask(n) => resume g(n) + int32(len(own))
        return r
    print(go(1))
    print(base)
""",
        "8\n11\n[x, y1]\n",
    )


def test_native_omitted_default_of_an_async_local_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """async fn main() -> None:
    let p = [7]
    async fn a(w: int32, u: int32 = w + p.get(0)) -> int32:
        return w * 100 + u
    async fn b(w: int32, p: int32) -> int32:
        return await a(p)
    print(await b(1, 2))
""",
        "209\n",
    )


def test_a_lambda_in_a_local_function_captures_what_the_function_captured(tmp_path: Path) -> None:
    source = """
fn main() -> None:
    let s = [`l{1}`]
    fn f(x: list[string] = s) -> int64:
        return x.len()
    fn g(k: int32) -> int64:
        let call = lambda n: int32 -> int64 => f()
        let read = lambda n: int32 -> int64 => s.len()
        s.append('b')
        return call(1) + read(1) * 10
    print(g(3))
"""
    run_with_asan(tmp_path, source, "22\n")


def test_a_local_function_captures_names_of_conditions_and_try_bodies(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
fn work(p: string, n: int32) -> string:
    fn receiver(z: string) -> string:
        if p.contains('a'):
            return z
        return 'n'
    fn branch(z: string) -> string:
        if z == 'k':
            return z
        else if n > 0:
            return 'else'
        return 'n'
    fn nested(z: string) -> string:
        if z == 'q':
            if n > 0:
                return 'nested'
        return z
    fn attempt() -> string:
        try:
            print(p.contains('p'))
        finally:
            print('done')
        return 'try'
    fn outer() -> string:
        fn inner(u: int32) -> string:
            for i in range(0, 5):
                if i > n:
                    return `{i}`
            return 'no'
        return inner(1)
    return `{receiver('q')} {branch('q')} {nested('q')} {attempt()} {outer()}`

fn main() -> None:
    print(work(`p{1}`, 1))
""",
        "true\ndone\nn else nested try 2\n",
    )


def test_local_function_parameter_does_not_mutate_the_enclosing_size(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main():
    let size = 3
    fn nested(size: int32) -> int32:
        return size++
    let (length,) = (size,)
    let values: array[int32, length] = ![1, 2, 3]
    print(nested(7))
    print(size)
    print(length)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n3\n3\n"
