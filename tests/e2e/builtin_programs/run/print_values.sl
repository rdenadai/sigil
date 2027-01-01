class Dog:
    pub fn to_string(self) -> string:
        return 'Dog'

record Point:
    x: int32

fn main() -> None:
    let pair = (1, 2)
    print('a', 1, 2.5, true, byte(1), [1, 2], Dog(), Point { x: 1 }, None, any(1, 2))
    print(...pair)
    let values: list[int32] = []
    print(values, values.append(1) == None ? 'x' : 'y')
    print('one')
    print('a', '', 'b')
