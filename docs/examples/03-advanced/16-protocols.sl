# Protocols

# Protocols describe structural behavior shared by multiple types.
protocol Comparable:
    fn compare(self, other: Self) -> int32

protocol Display:
    fn show(self) -> string

# A class can implement a protocol by name.
class Score(Comparable, Display):
    value: int32 = 0

    fn compare(self, other: Score) -> int32:
        return self.value - other.value

    fn show(self) -> string:
        return 'Score({self.value})'

fn main() -> None:
    let a: Score = Score(10)
    let b: Score = Score(20)
    print(a.compare(b))
    print(a.show())
