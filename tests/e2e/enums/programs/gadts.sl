# Variants with a result type, in functions that are generic over it. For docs/examples/03-advanced/15h-gadts.sl.

import std.numbers.matrix as matrix

type Age = int32 where value >= 0

enum Value[T]:
    Num { value: int64 } -> Value[int64]
    Text { text: string } -> Value[string]
    Items { items: list[string] } -> Value[list[string]]
    Join { left: Value[string], right: Value[string] } -> Value[string]
    Pick { index: Value[int64], items: Value[list[string]] } -> Value[string]
    Grid { cells: Matrix[float64] } -> Value[Matrix[float64]]
    Mask { cells: Matrix[bool] } -> Value[Matrix[bool]]
    Above { cells: Value[Matrix[float64]], limit: float64 } -> Value[Matrix[bool]]
    Old { age: Age } -> Value[Age]
    Small { small: int32 } -> Value[int32]
    Cond { test: Value[Matrix[bool]], then: Value[T], other: Value[T] } -> Value[T]
    Whole { value: T }
    Zero -> Value[int64]

fn same[U](value: U) -> U:
    return value

fn eval[T](expr: Value[T]) -> T:
    return match expr:
        Num { value } => same(value)
        Text { text } => same(text)
        Items { items } => [...items]
        Join { left, right } => `{eval(left)}{eval(right)}`
        Pick { index, items } => eval(items).get(int32(eval(index)))
        Grid { cells } => cells
        Mask { cells } => cells
        Above { cells, limit } => matrix.greater(eval(cells), limit)
        Old { age } => age
        Small { small } => small + 1
        Cond { test, then, other } if eval(test).any() => eval(then)
        Cond { other } => eval(other)
        Whole { value } => value
        Zero => 0

fn pair[A, B](left: Value[A], right: Value[B], a: A) -> string:
    return match (left, right):
        (Num { value }, Text { text }) => `{value + a}{text}`
        (Text { text }, Text { text: other }) if text == other => `{text}={a}`
        (Text { text }, _) => `{text}{a}`
        (Num or Zero, _) => `number {a + 1}`
        _ => 'none'

fn b_or[A, B](every: list[A], b: B) -> A:
    for item in every:
        return item
    return b_or(every, b)

fn nested[A, B](left: Value[A], right: Value[B], every: list[A], b: B) -> A:
    return match left:
        Num { value } => match right:
            Num { value: other } => value + other + len(every) + b
            Text { text } => value + len(text) + len(b)
            _ => value
        Text { text } => match right:
            Text { text: other } => `{text}{other}{b}{every.get(0)}`
            _ => text
        _ => b_or(every, b)

fn double[T](expr: Value[T]) -> Value[T]:
    return match expr:
        Num { value } => Value.Num { value: value * 2 }
        Text => Value.Join { left: expr, right: expr }
        Cond { test, then, other } => Value.Cond { test: test, then: double(then), other: double(other) }
        _ => expr

fn count[T](expr: Value[T], start: T) -> T:
    let total: T = start
    match expr:
        Num { value } => total := total + value
        Join { left, right } => total := `{eval(left)}{total}{eval(right)}`
        _ => print('other')
    return total

fn only[T](expr: Value[T], held: list[T]) -> Option[T]:
    return match expr:
        Num { value } if value > 5 => None
        Num { value } => value
        Text => held.get(0)
        _ => None

let grid = Value.Grid { cells: matrix.ones([2, 2]) }
let mask = Value.Above { cells: grid, limit: 0.5 }
let word = Value.Join { left: Value.Text { text: 'a' }, right: Value.Text { text: 'b' } }
let names = Value.Items { items: ['x', 'y'] }
let five = Value.Num { value: 5 }
print(eval(word))
print(eval(names))
print(eval(Value.Pick { index: Value.Num { value: 1 }, items: names }))
print(eval(grid))
print(eval(mask))
print(eval(Value.Cond { test: mask, then: word, other: Value.Whole { value: 'c' } }))
print(eval(Value.Cond { test: mask, then: grid, other: grid }))
print(eval(Value.Old { age: 7 }))
print(eval(Value.Small { small: 7 }))
print(eval(Value.Zero))
print(eval(Value.Whole { value: true }))
print(pair(five, Value.Text { text: '!' }, int64(2)))
print(pair(word, word, 'z'))
print(pair(Value.Text { text: 'q' }, Value.Text { text: 'q' }, 'z'))
print(pair(Value.Text { text: 'q' }, five, 'z'))
print(pair(Value.Zero, five, int64(8)))
print(pair(names, five, ['k']))
print(nested(five, five, [int64(10)], int64(100)))
print(nested(five, Value.Text { text: 'abc' }, [int64(10)], 'wxyz'))
print(nested(Value.Text { text: 'abc' }, Value.Text { text: 'def' }, ['g'], 'h'))
print(nested(names, five, [['l']], int64(1)))
print(eval(double(five)))
print(eval(double(Value.Cond { test: mask, then: Value.Text { text: 'dd' }, other: word })))
print(count(five, int64(6)))
print(count(word, '-'))
print(count(names, ['i']))
print(only(five, [int64(1)]) ?? 0)
print(only(Value.Num { value: 6 }, [int64(1)]) ?? 0)
print(only(Value.Text { text: 'o' }, ['held']) ?? 'none')
