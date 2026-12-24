"""Junctions whose members have a refinement type (docs/examples/04-expert/31-refinement-types.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """type Port = int32 where value > 0
type Big = int64 where value > 0
type Name = string where len(value) > 0

record Item:
    price: int32

type Card = Item where value.price > 0

record Range:
    ends: any[Port]

class Host:
    pub port: Port = 1
    pub open: any[Port] = any(5, 6)

    pub fn uses(port: Port) -> bool:
        return port == self.port

fn negative(x: int32) -> int32:
    return -x

fn listens(port: Port) -> bool:
    return port == 81

fn several(ports: list[Port]) -> bool:
    return len(ports) == 1

fn ends(ports: any[Port] = any(1, 2)) -> any[Port]:
    return ports

fn found(name: Option[Name]) -> string:
    return name ?? 'nobody'

fn main() -> None:
    let port: Port = 80
    let ports: any[Port] = any(port, 81)
    print(ports > 80)
    print(ports + 1)
    print(ports + ports)
    print(-ports)
    print(negative(ports))
    print(listens(ports))
    print(listens(any(port, 81)))
    print(several(any([port], [1, 2])))
    print(ports[0] == 80)
    for each in ports:
        let same: any[Port] = each
        print(same)
    if ports > 80:
        print(ports)
    print(ports in [80, 5])
    print(ends())
    print(ends(any(port)))
    print(Range { ends: any(1, port) }.ends)
    let host = Host()
    print(host.uses(any(1, port)))
    print(host.open)
    let hosts = any(Host(), all(Host(), Host()))
    hosts.port := 7
    print(hosts.port * 2)
    let names: any[Name] = any(Name(`a{port}`), 'bcd')
    print(names.len())
    print(found(names))
    print(`{names}`)
    let cards: all[Card] = all(Card(Item { price: 3 }), Card(Item { price: 4 }))
    print(cards.price)
    let big: any[Big] = any(1, 5)
    print(big)
    let mixed: any[Port, string] = any('x', 7)
    print(mixed)
    let nested: any[all[Port]] = any(all(1, port))
    print(nested + 1)
    let pairs: any[tuple[Port, string]] = any((port, 'a'), (3, 'b'))
    print(pairs)
"""

EXPECTED = """any(false, true)
any(81, 82)
any(160, 161, 161, 162)
any(-80, -81)
any(-80, -81)
any(false, true)
any(false, true)
any(true, false)
any(true)
any(80)
any(81)
any(81)
any(true, false)
any(1, 2)
any(80)
any(1, 80)
any(true, false)
any(5, 6)
any(14, all(14, 14))
any(3, 3)
any('a80', 'bcd')
any('a80', 'bcd')
all(3, 4)
any(1, 5)
any('x', 7)
any(all(2, 81))
any((80, 'a'), (3, 'b'))
"""


@pytest.mark.parametrize("optimize", [False, True])
def test_members_enter_a_refinement_and_act_as_its_base(tmp_path: Path, optimize: bool) -> None:
    run_with_asan(tmp_path, PROGRAM, EXPECTED, optimize=optimize)


def test_a_default_can_be_a_member(tmp_path: Path) -> None:
    source = """type Seat = int32 where value >= 0

@derive(Default)
record Place:
    seat: Seat
    name: string

fn made[T: Default]() -> T:
    return T.default()

fn main() -> None:
    let seats: any[Seat, Seat] = any(Seat.default(), 80)
    print(seats == 80)
    let bases: any[int32, int32] = seats
    print(bases == 0)
    print(any(made[Seat](), 7) == 7)
    print(any(Place.default().seat, 7) == 0)
    if seats in [0, 1]:
        print('in')
"""
    run_with_asan(tmp_path, source, "any(false, true)\nany(true, false)\nany(false, true)\nany(true, false)\nin\n")
