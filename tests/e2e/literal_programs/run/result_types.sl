enum Shape:
    Circle { radius: int32 }
    Dot

enum Color:
    Red
    Green

record Meter:
    value: int32

literal positive: bool = $value > 0
literal between: bool = 0 < $value < 10 and $value != 5
literal imag: complex = complex(imag=$value)
literal re: complex = complex($value, 0.0)
literal pair: list[int32] = [$value, $value]
literal tup: tuple[int32, string] = ($value, `n{$value}`)
literal uniq: set[int32] = {$value, $value}
literal entry: map[string, int32] = {'v': $value}
literal meters: list[Meter] = [Meter { value: $value }]
literal letter: char = char($value)
literal text: string = string($value)
literal spelled: string = $value.to_string()
literal counted: int64 = [$value, $value].len()
literal some: Option[int32] = $value
literal okay: Result[int32, string] = $value > 0 ? Ok($value) : Err('negative')
literal circle: Shape = Shape.Circle { radius: $value }
literal color: Color = $value > 0 ? Color.Red : Color.Green
literal grid: Matrix[float64] = m![[$value, 0.0], [0.0, $value]]
literal distance: int32 = abs($value)
literal largest: int32 = max($value, 10)

fn main() -> None:
    print(5positive)
    print(-5positive)
    print(3between)
    print(5between)
    print(2imag)
    print(2re)
    print(5pair)
    print(1tup)
    print(2uniq)
    print(3entry)
    print(4meters.len())
    print(65letter)
    print(7text)
    print(12spelled)
    print(4counted)
    print(8some)
    print(9okay)
    print(-9okay)
    print(match 2circle:
        Shape.Circle { radius } => radius
        Shape.Dot => 0)
    print(match 1color:
        Color.Red => 'red'
        Color.Green => 'green')
    print(3grid)
    print(-3distance)
    print(3largest)
