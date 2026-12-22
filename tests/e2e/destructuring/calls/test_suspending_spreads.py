"""Spread operands across suspension for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("statement", ["let (a, b) = VALUE", "let a = 0\n    let b = 0\n    (a, b) := VALUE"])
def test_suspending_member_result_preserves_destructuring_pattern(tmp_path: Path, statement: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
class Box:
    pub fn pair(self, value: int32) -> tuple[int32, int32]:
        return (value, 1)
fn choose(box: Box) -> int32 & {Choice}:
    STATEMENT
    return a + b
fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""".replace("STATEMENT", statement).replace("VALUE", "box.pair(perform Choice.pick())"),
        "3\n",
    )


def test_list_spread_survives_effectful_following_element(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let values = [1, 2]
    let combined = [...values, perform Choice.pick()]
    return combined.get(0) + combined.get(2)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 4
    print(result)
""",
        "5\n",
    )


def test_list_spread_snapshots_before_effect_mutates_source(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: list[int32]) -> int32 & {Choice}:
    let combined = [...values, perform Choice.pick()]
    return int32(combined.len()) * 10 + combined.get(2)

fn main() -> None:
    let values = [1, 2]
    let result: int32 = handle choose(values):
        effect Choice.pick():
            values.append(9)
            return resume 4
    print(result)
""",
        "34\n",
    )


def test_tuple_spread_before_effectful_call_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn add(left: int32, right: int32, last: int32) -> int32:
    return left + right + last

fn choose() -> int32 & {Choice}:
    let pair = (1, 2)
    return add(...pair, perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 4
    print(result)
""",
        "7\n",
    )


def test_managed_tuple_spread_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(label: string, value: int32) -> int32:
    print(label)
    return value

fn choose() -> int32 & {Choice}:
    let pair = (`hello {1}`,)
    return use(...pair, perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "hello 1\nhello 1\n5\n",
    )


def test_tuple_spread_before_named_effectful_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn add(left: int32, right: int32, last: int32) -> int32:
    return left + right + last

fn choose() -> int32 & {Choice}:
    let pair = (1, 2)
    return add(...pair, last=perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 4
    print(result)
""",
        "7\n",
    )


def test_record_spread_before_effectful_field(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Config:
    host: string
    port: int32

fn choose(base: Config) -> int32 & {Choice}:
    let updated = Config { ...base, port: perform Choice.pick() }
    print(updated.host)
    return updated.port

fn main() -> None:
    let result: int32 = handle choose(Config { host: `server {1}`, port: 1 }):
        effect Choice.pick() => resume 4
    print(result)
""",
        "server 1\n4\n",
    )


def test_record_spread_keeps_managed_fields_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Config:
    host: string
    port: int32

fn choose(base: Config) -> int32 & {Choice}:
    let updated = Config { ...base, port: perform Choice.pick() }
    print(updated.host)
    return updated.port

fn main() -> None:
    let result: int32 = handle choose(Config { host: `server {1}`, port: 1 }):
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "server 1\nserver 1\n5\n",
    )


def test_record_spread_releases_managed_fields_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Config:
    host: string
    port: int32

fn choose(base: Config) -> int32 & {Choice}:
    let updated = Config { ...base, port: perform Choice.pick() }
    print(updated.host)
    return updated.port

fn main() -> None:
    let result: int32 = handle choose(Config { host: `server {1}`, port: 1 }):
        effect Choice.pick():
            abort 7
    print(result)
""",
        "7\n",
    )


def test_list_spread_operand_performs_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn values() -> list[int32]:
        ...

fn choose() -> int32 & {Choice}:
    let values = [1, ...perform Choice.values(), 4]
    print(values)
    return int32(len(values))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.values():
            let first: int32 = resume [2, 3]
            let second: int32 = resume [5]
            return first + second
    print(result)
""",
        "[1, 2, 3, 4]\n[1, 5, 4]\n7\n",
    )


def test_call_spread_operand_performs_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pair() -> tuple[int32, int32]:
        ...

fn add(first: int32, second: int32) -> int32:
    return first + second

fn choose() -> int32 & {Choice}:
    return add(...perform Choice.pair())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pair():
            let first: int32 = resume (1, 2)
            let second: int32 = resume (3, 4)
            return first + second
    print(result)
""",
        "10\n",
    )


def test_record_spread_operand_performs_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn config() -> Config:
        ...

record Config:
    host: string
    port: int32

fn choose() -> int32 & {Choice}:
    let value = Config { ...perform Choice.config(), port: 9 }
    print(value.host)
    return value.port

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.config():
            let first: int32 = resume Config { host: `host {1}`, port: 1 }
            let second: int32 = resume Config { host: `host {2}`, port: 2 }
            return first + second
    print(result)
""",
        "host 1\nhost 2\n18\n",
    )


def test_effectful_record_spread_keeps_fields_that_have_defaults(tmp_path):
    # docs/examples/02-intermediate/18-destructuring.sl: spread fields replace defaults in source order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Config:
    name: string = 'default'
    port: int32 = perform Choice.pick()
    retries: int32 = 3

fn update(base: Config) -> Config & {Choice}:
    return Config { port: perform Choice.pick(), ...base, retries: perform Choice.pick() }

fn main() -> None:
    let name: string = input()
    let config: Config = handle update(Config { name: name, port: 1, retries: 99 }):
        effect Choice.pick():
            print('pick')
            return resume 443
    print(config.name)
    print(config.port)
    print(config.retries)
""",
        "pick\npick\nowned\n1\n443\n",
        input_data="owned\n",
    )
