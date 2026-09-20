# Generic abstract classes

# An abstract class can carry type parameters and abstract generic methods.
abstract class Mapper[T]:
    fn transform[U](self, value: U) -> U:
        pass


class IntMapper(Mapper[int32]):
    override fn transform[U](self, value: U) -> U:
        return value


fn use(mapper: Mapper[int32]) -> int32:
    return mapper.transform[int32](40)


fn main() -> int32:
    return use(IntMapper()) + 2
