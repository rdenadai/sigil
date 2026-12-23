# Generic abstract classes

# An abstract class can carry type parameters and abstract generic methods.
abstract class Mapper[T]:
    fn transform[U](self, value: U) -> U:
        pass


class IntMapper(Mapper[int32]):
    override fn transform[U](self, value: U) -> U:
        return value


# An override may rename the type parameters. `super` runs the next generic method, here with a list.
class ListMapper(IntMapper):
    override fn transform[Item](self, value: Item) -> Item:
        let copies: list[Item] = super.transform([value])
        return super.transform(value)

    # The arguments decide `Item`; the lambda gets its parameter type from them.
    fn apply[Item](self, value: Item, change: Callable[Item, Item]) -> Item:
        return change(self.transform(value))


fn use(mapper: Mapper[int32]) -> int32:
    return mapper.transform[int32](40)


fn main() -> int32:
    return ListMapper().apply(use(IntMapper()), lambda value => value + 2)
