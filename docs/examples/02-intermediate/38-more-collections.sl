# The collections of `std.data.collections` with an order or a limit
from std.data.collections import Deque, LruCache, PriorityQueue, SortedMap, SortedSet

record Job:
    name: string
    due: int32

record Stop:
    place: string
    cost: int32

# Breadth-first: visit the places that are near first.
fn reachable(roads: map[string, list[Stop]], start: string) -> list[string]:
    let seen = {start}
    let next = Deque[string]([start])
    let found: list[string] = []
    loop next.len() > 0:
        let place = next.pop_first() ?? ''
        found.append(place)
        for stop in roads.get(place, []):
            if seen.add(stop.place):
                next.append(stop.place)
    return found

# Dijkstra: always go on from the place with the lowest cost.
fn costs(roads: map[string, list[Stop]], start: string) -> map[string, int32]:
    let best: map[string, int32] = {}
    let next = PriorityQueue[Stop]([Stop { place: start, cost: 0 }], by=lambda stop => stop.cost)
    loop next.len() > 0:
        let stop = next.pop() ?? Stop { place: start, cost: 0 }
        if stop.place not in best:
            best.set(stop.place, stop.cost)
            for road in roads.get(stop.place, []):
                next.add(Stop { place: road.place, cost: stop.cost + road.cost })
    return best

fn main() -> None:
    let line = Deque[string](['Ana'])
    line.append('Bia')
    line.append_first('Zoe')
    print(line.pop_first())
    print(line.to_list())

    # With a limit, a new item pushes out the one at the other end.
    let last = Deque[int32](limit=3)
    for number in 1..=5:
        last.append(number)
    print(last.to_list())

    let jobs = PriorityQueue[Job](by=lambda job => job.due)
    jobs.add(Job { name: 'backup', due: 9 })
    jobs.add(Job { name: 'email', due: 2 })
    print(jobs.pop())

    let sales = SortedMap[string, int32]({'2026-12-24': 70, '2026-11-02': 5, '2026-12-01': 12})
    for entry in sales.between('2026-12-01', '2027-01-01'):
        print(`{entry.key}: {entry.value}`)
    print(sales.first())

    let names = SortedSet[string]({'maria', 'ana', 'marcos'})
    print(names.starting_with('mar'))

    let pages = LruCache[string, string](limit=2)
    pages.set('/', 'home')
    pages.set('/about', 'about us')
    print(pages.get('/'))
    pages.set('/news', 'news')
    print(pages.get('/about', 'forgotten'))

    let roads = {
        'home': [Stop { place: 'park', cost: 7 }, Stop { place: 'shop', cost: 2 }],
        'shop': [Stop { place: 'park', cost: 3 }, Stop { place: 'port', cost: 9 }],
        'park': [Stop { place: 'port', cost: 1 }]
    }
    print(reachable(roads, 'home'))
    print(costs(roads, 'home'))
