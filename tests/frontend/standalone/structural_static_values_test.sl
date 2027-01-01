protocol Scalar:
    static fn highest() -> Self
    static fn default() -> Self
    fn subtract(self, other: Self) -> Self
    fn compare(self, other: Self) -> int32

fn below_ceiling[T: Scalar](item: T) -> bool:
    let upper = T.highest()
    return upper.subtract(T.default()).compare(item) > 0

test 'a scalar satisfies a combination of static and instance requirements':
    assert below_ceiling(12)
    assert below_ceiling(int32.highest()) == false
    assert below_ceiling(1.0)

test 'compile time primitive limits agree with the executable':
    assert (comptime int64.lowest()) == int64.lowest()
    assert (comptime byte.highest()) == byte.highest()
    assert (comptime char.highest()) == char.highest()
    assert (comptime float32.highest()) == float32.highest()
    assert (comptime float64.lowest()) == float64.lowest()
