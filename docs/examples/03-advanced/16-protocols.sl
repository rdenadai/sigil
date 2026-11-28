# Protocols

# Protocols describe structural behavior shared by multiple types.
protocol SizedValue:
    type Value
    value: Value
    fn get(self) -> Value:
        ...

protocol Comparable:
    fn compare(self, other: Self) -> int32:
        ...

# Associated type is inferred at protocol use sites.
class ExplicitBox:
    value: int32 = 10

    fn get(self) -> int32:
        return self.value

    fn compare(self, other: Self) -> int32:
        return self.value - other.value

# Associated type can be inferred from the required field and method.
class InferredBox:
    value: int32 = 20

    fn get(self) -> int32:
        return self.value

fn update(value: SizedValue[Value=int32]) -> int32:
    value.value := value.get() + 1
    return value.value

fn compare(value: Comparable, other: Comparable) -> int32:
    return value.compare(other)

fn main() -> int32:
    let explicit: ExplicitBox = ExplicitBox()
    let inferred: InferredBox = InferredBox()
    let first: int32 = update(explicit)
    let second: int32 = update(inferred)
    return first + second + compare(explicit, explicit)
