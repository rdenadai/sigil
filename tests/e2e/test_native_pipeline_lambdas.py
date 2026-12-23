"""Lambdas in pipeline stages take their types from the source (docs/examples/04-expert/27b-pipeline-stages.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_every_stage_types_its_lambda(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record P:
    name: string
    age: int32
fn main() -> Result[None, PipelineError]:
    print(try [1, 2] |> transform(lambda v => v * 2) |> to_list())
    print(try [1, 2, 3, 4] |> filter(lambda v => v % 2 == 0) |> transform(lambda v => `n{v}`) |> transform(lambda s => len(s)) |> to_list())
    print(try range(1, 5) |> reduce(0, lambda a, v => a + v))
    print(try ['a', 'b'] |> reduce('', lambda a, v => `{a}{v}`))
    try [1, 2] |> each(lambda v => print(v))
    try [1, 2] |> each(lambda v => v + 1)
    print(try 'hé' |> transform(lambda c => int32(c)) |> to_list())
    let m: map[string, int32] = {'a': 1, 'b': 20}
    print(try m |> filter(lambda e => e.value > 5) |> transform(lambda e => e.key) |> to_list())
    let ps = [P { name: `x{1}`, age: 3 }, P { name: 'y', age: 9 }]
    print(try ps |> filter(lambda p => p.age > 5) |> transform(lambda p => p.name) |> to_list())
    print(try transform([1, 2], lambda v => v + 1) |> to_list())
    let t: tuple[int64, ...] = (1, 2)
    print(try t |> transform(lambda v => v + 1) |> skip(1) |> take(5) |> to_list())
    return Ok(None)
""",
        "\n".join(["[2, 4]", "[2, 2]", "10", "ab", "1", "2", "[104, 233]", "[b]", "[y]", "[2, 3]", "[3]"]) + "\n",
    )


def test_a_lambda_captures_and_reads_any_element_kind(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn apply(xs: list[string]) -> Result[list[int64], PipelineError]:
    return xs |> transform(lambda s => len(s)) |> to_list()
fn gen(n: int32) -> Iterator[string]:
    for i in 0..n:
        yield `g{i}`
fn each_[T](xs: list[T]) -> Result[list[T], PipelineError]:
    return xs |> transform(lambda v => v) |> to_list()
class K:
    pub n: int32
    fn new(n: int32):
        self.n = n
    pub fn go(self, xs: list[int32]) -> Result[int32, PipelineError]:
        let k: int32 = 0 + self.n
        return xs |> reduce(0, lambda a, v => a + v * k)
fn main() -> Result[None, PipelineError]:
    let add = 10
    print(try apply(['a', 'bcd']))
    print(try gen(3) |> transform(lambda s => `{s}!`) |> to_list())
    print(try ![1, 2] |> transform(lambda v => v + add) |> to_list())
    print(try each_([1, 2]))
    print(try each_(['a']))
    print(try K(3).go([1, 2]))
    print(try [[1], [2, 3]] |> transform(lambda l => l.len()) |> to_list())
    print(try [1, 2] |> transform(lambda v => (v, `t{v}`)) |> filter(lambda p => p == (1, 't1')) |> transform(lambda p => match p:
        (a, b) => b) |> to_list())
    print(try [1, 2] |> transform(lambda v => [v]) |> reduce(0, lambda a, l => a + l.get(0)))
    print(try [1, 2] |> transform(lambda v: int32 => v * 3) |> to_list())
    print(try [1, 2] |> transform(lambda v -> int64 => v) |> to_list())
    let o: list[Option[int32]] = [1, None]
    print(try o |> transform(lambda v => v ?? 0) |> to_list())
    let u: list[Union[int32, string]] = [1, 'a']
    print(try u |> transform(lambda v => v is string) |> to_list())
    let fs = [1, 2] |> transform(lambda v => v)
    print(try fs |> take(1) |> to_list())
    return Ok(None)
""",
        "\n".join(
            [
                "[1, 3]",
                "[g0!, g1!, g2!]",
                "[11, 12]",
                "[1, 2]",
                "[a]",
                "9",
                "[1, 2]",
                "[t1]",
                "3",
                "[3, 6]",
                "[1, 2]",
                "[1, 0]",
                "[false, true]",
                "[1]",
            ]
        )
        + "\n",
    )


def test_a_lambda_of_a_terminal_may_declare_an_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Log:
    fn put(n: int32) -> None:
        ...
fn run() -> Result[None, PipelineError] & {Log}:
    return each([1, 2], lambda n & {Log} => perform Log.put(n))
fn main() -> None:
    let r = handle run():
        effect Log.put(n):
            print(n)
            return resume None
    match r:
        Ok(_) => print('done')
        Err(_) => print('err')
""",
        "\n".join(["1", "2", "done"]) + "\n",
    )
