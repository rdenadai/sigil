"""Protocol methods that return None, called through a protocol value (#317)."""

from tests.e2e.native_harness import run_with_asan

SOURCE = """
protocol Bumper:
    fn bump(self, by: int32) -> None:
        ...

class Counter:
    pub n: int32 = 0

    pub fn bump(self, by: int32) -> None:
        self.n += by

class Tens(Counter):
    override pub fn bump(self, by: int32) -> None:
        self.n += by * 10

fn poke(b: Bumper) -> None:
    b.bump(1)

fn poke_bound[T: Bumper](b: T) -> None:
    b.bump(2)

fn main() -> None:
    let c = Counter()
    let d = Tens()
    poke(c)
    poke_bound(c)
    poke(d)
    let maybe: Option[Bumper] = c
    maybe?.bump(4)
    print(c.n)
    print(d.n)
"""


def test_none_method_runs_through_a_protocol_value(tmp_path):
    run_with_asan(tmp_path, SOURCE, "7\n10\n")
