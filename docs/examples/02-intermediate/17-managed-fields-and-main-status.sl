# Managed fields, Option[T] defaults, and explicit main status

# Outer class with an `Option[int32]` field. An `Option[T]` field with no
# initializer starts as `None`, so the constructor only needs to cover the
# class-valued field.
class Pair:
    first: int32
    extra: Option[int32]

    fn new(first: int32):
        self.first = first
        self.extra = None

    # Method without explicit `(self)` parameter list.
    fn total() -> int32:
        return self.first

fn main() -> int32:
    # Replacing `left` releases the previous Pair via the class destructor
    # (vtable slot 0). Observable behavior here is that the program returns
    # an explicit exit code.
    let left: Pair = Pair(40)
    let updated: Pair = Pair(2)
    left := updated             # releases the previous Pair
    return left.total()
