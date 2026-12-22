# Generic protocol with distinct witness specializations

protocol Producer:
    type Item
    fn get(self) -> Item:
        ...


class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> T:
        return self.value


fn read_int(value: Producer[Item=int32]) -> int32:
    return value.get()


fn read_string(value: Producer[Item=string]) -> int32:
    let text: string = value.get()
    return int32(len(text))


fn main() -> int32:
    let number: Box[int32] = Box[int32](40)
    let text: Box[string] = Box[string]('ok')
    return read_int(number) + read_string(text) - 1
