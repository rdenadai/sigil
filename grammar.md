- Define a comment:

# Comment

- Data Types

```sigil
byte, int32, int64, float32, float64, complex, bool, string, ellipsis, none, class, function
```

```python
def sum():
  return 1
```

- Data structure types

```sigil
array, list, tuple, map, set
```

- Define a variable of type ellipsis (ellipsis is a special object type that represents an empty object):

```sigil
let x = ...
```

- Defined a variable of type none (none is a special object type that represents the absence of a value, and this variable can assume any value type, you can't set a const to none):

```sigil
let x = none
```

- Defined a variable of type byte:

```sigil
let b = b10
let b: byte = 10
```

- Defined a variable of type integer (32 bits or 64 bits):

```sigil
let x = 1
let x: int32 = 1
let x: int64 = 1
```

- Defined a variable of type float (32 bits or 64 bits):

```sigil
let y = 1.1
let y = .1
let y = 1e-3
let y: float32 = 1.1
let y: float64 = 1.1
```

- Defined a variable of type complex (complex numbers are represented as a pair of floats, the first is the real part and the second is the imaginary part):

```sigil
let c = 1 + 2i
let c: complex = 1 + 2i
```

- Defined a variable of type bool (true or false):

```sigil
let z = true
let z: bool = true # or false
```

- Defined a variable of type string (string should only use 'single quotes'):

```sigil
let name = 'Rodolfo'
let name: string = 'Rodolfo'
```

Strings are immutable in Sigil, meaning that once created they never change. So if you need to concatenate two strings you need to create a new one.
For that we operate using the interpolation of variables, grouping them inside `` ` `` (backticks).

```sigil
let name: string = 'Rodolfo'
let last_name: string = 'De Nadai'
let full_name: string = `{name} {last_name}`
```

- Define a constant (it can be of any type):

```sigil
const k = 1
const k: int32 = 1
k = 2 # Error, can't change
const k = none # Error, can't be set
```

- Define structure types (they all implement iterable interface):

Tuples are immutable, and any objects inside should also be!

```sigil
let array_type: array = ![1, 2, 3]  # We don't need to set the type, infer from the items
let array_type: array[int32] = ![1, 2, 3]

let list_type: list = [1, 2, 3]
let list_type: list[int32] = [1, 2, 3]

let tuple_type: tuple = (1, 2, 3)
let tuple_type: tuple[int32] = (1, 2, 3)

let map_type: map = {1: 'a', 2: 'b', 3: 'c'}
let map_type: map[int32, string] = {1: 'a', 2: 'b', 3: 'c'}

let set_type: set = {1, 2, 3}
let set_type: set[int32] = {1, 2, 3}
```

### Arithmetic Operators

`++` and `--` are reserved by the lexer but are not parsed yet. Use explicit assignment for now (`x = x + 1`, `x = x - 1`).

| Operator | Name           | Example  |
| -------- | -------------- | -------- |
| +        | Addition       | x + y    |
| -        | Subtraction    | x - y    |
| \*       | Multiplication | x \* y   |
| /        | Division       | x / y    |
| %        | Modulus        | x % y    |
| \*\*     | Exponentiation | x \*\* y |
| //       | Floor division | x // y   |
| ++       | Increment      | x++      |
| --       | Decrement      | x--      |

### Assignment Operators

Only `=` is parsed today. Compound assignment and walrus forms below are planned/reserved.

| Operator | Example     | Same As        |
| -------- | ----------- | -------------- |
| =        | x = 5       | x = 5          |
| +=       | x += 3      | x = x + 3      |
| -=       | x -= 3      | x = x - 3      |
| \*=      | x \*= 3     | x = x \* 3     |
| /=       | x /= 3      | x = x / 3      |
| %=       | x %= 3      | x = x % 3      |
| //=      | x //= 3     | x = x // 3     |
| \*\*=    | x \*\*= 3   | x = x \*\* 3   |
| &=       | x &= 3      | x = x & 3      |
| &#124;=  | x &#124;= 3 | x = x &#124; 3 |
| ^=       | x ^= 3      | x = x ^ 3      |
| >>=      | x >>= 3     | x = x >> 3     |
| <<=      | x <<= 3     | x = x << 3     |
| :=       | x := 3      | x = 3          |

### Comparison Operators

| Operator | Name                     | Example |
| -------- | ------------------------ | ------- |
| ==       | Equal                    | x == y  |
| !=       | Not equal                | x != y  |
| >        | Greater than             | x > y   |
| <        | Less than                | x < y   |
| >=       | Greater than or equal to | x >= y  |
| <=       | Less than or equal to    | x <= y  |

### Logical Operators

| Operator | Description                                   | Example               |
| -------- | --------------------------------------------- | --------------------- |
| and      | Returns True if both statements are true      | x < 5 and x < 10      |
| or       | Returns True if one of the statements is true | x < 5 or x < 4        |
| not      | Reverse the result, returns False if true     | not(x < 5 and x < 10) |

### Membership Operators

Membership operators are planned/reserved; parser and analyzer support is pending.

| Operator | Description                                                        | Example    |
| -------- | ------------------------------------------------------------------ | ---------- |
| in       | Returns True if a sequence with the specified value is present     | x in y     |
| not in   | Returns True if a sequence with the specified value is not present | x not in y |

### Bitwise Operators

Bitwise operators are planned/reserved; parser and analyzer support is pending.

| Operator | Name                  | Description                                                            | Example    |
| -------- | --------------------- | ---------------------------------------------------------------------- | ---------- |
| &        | AND                   | Sets each bit to 1 if both bits are 1                                  | x & y      |
| &#124;   | OR                    | Sets each bit to 1 if one of two bits is 1                             | x &#124; y |
| ^        | XOR                   | Sets each bit to 1 if only one of two bits is 1                        | x ^ y      |
| ~        | NOT                   | Inverts all the bits                                                   | ~x         |
| <<       | Zero fill left shift  | Shift left by pushing zeros in from the right, leftmost bits fall off  | x << 2     |
| >>       | Zero fill right shift | Shift right by pushing zeros in from the left, rightmost bits fall off | x >> 2     |

- The precedence order is described in the table below, starting with the highest precedence at the top:

| Operator                                                         | Description                                           |
| ---------------------------------------------------------------- | ----------------------------------------------------- |
| `()`                                                             | Parentheses                                           |
| `**`                                                             | Exponentiation                                        |
| `+x`, `-x`, `~x`                                                 | Unary plus, unary minus, and bitwise NOT              |
| `*`, `/`, `//`, `%`                                              | Multiplication, division, floor division, and modulus |
| `+`, `-`                                                         | Addition and subtraction                              |
| `<<`, `>>`                                                       | Bitwise left and right shifts                         |
| `&`                                                              | Bitwise AND                                           |
| `^`                                                              | Bitwise XOR                                           |
| `&#124;`                                                         | Bitwise OR                                            |
| `==`, `!=`, `>`, `>=`, `<`, `<=`, `is`, `is not`, `in`, `not in` | Comparisons, identity, and membership operators       |
| `not`                                                            | Logical NOT                                           |
| `and`                                                            | AND                                                   |
| `or`                                                             | OR                                                    |

# Structure types

## if statement:

```sigil
if x == 1:
  print('x is 1')
else if x == 2:
  print('x is 2')
else:
  print('x is not 1 or 2')
```

### ternary expression:

```sigil
let z: int32 = x == 1 ? 10 : 20
```

## Loops

### loop infinitely

```sigil
loop:
  ...
```

### loop with clause

Planned: conditional loop clauses. Current parser supports only `loop:`.

```sigil
let x = 20
loop x >= 10:
  x--
```

### loop and break

Planned: `break` parsing/analyzer support.

```sigil
let x = 10
loop:
  if x == 10:
    break
```

### loop and continue on module of 2

Planned: conditional loop clauses and `continue` parsing/analyzer support.

```sigil
let x = 10
loop x > 0:
  if x % 2 == 0:
    continue
  x--
```

## for loop

### break and continue work inside for

#### idx is implicit index of the iterable

Planned: indexed `for idx, x in iterable` form. Current parser supports `for x in iterable:` only.

```sigil
for idx, x in iterable_type:
  ...
```

If you don't add the `idx` only thing that is unpack would be the item itself.

```sigil
for x in iterable_type:
  ...
```

## function

Use `fn` (preferred short form) or `function` (long form). Both spellings are equivalent.

```sigil
fn sum(x, y):
  x + y

function sum(x, y):
  return x + y
```

You could also type the values of the function, that way the compiler is more explicitly. `int` is an alias for `int32`.

```sigil
fn sum(x: int, y: int) -> int:
  x + y
```

### lambda

```sigil
const sum = λ x, y => x + y
const sum = lambda x, y => x + y
const sum: callable -> int32 = λ x, y => x + y
const sum: callable -> int32 = lambda x, y => x + y
const sum: callable -> int32 = λ x: int32, y: int32 -> int32 => x + y
```

### fn function_name(param1: type, param2: type, ...) -> return_type:

```sigil
fn sum(x: int32, y: int32) -> int32:
  x + y  # If function has only one line we don't need return
```

```sigil
function sum(x: int32, y: int32) -> int32:
  return x + y
```

## Classes

The `self` is a internal variable on classes methods making it reference it's internal state. Typed declarations must use `let` or `const`.

```sigil
class Person:
  # attribute: type = default value
  pub name: string = 'Rodolfo'
  pub age: int32 = 40

  # method
  fn new(name: string, age: int32) -> Person:
    self.name = name
    self.age = age

  pub fn birthday():
    # Planned: assigning to `self.age` inside methods.
    let next_age: int = 41


let person: Person = Person()
let person: Person = Person('Rodolfo', 40)
person.birthday()
```

All attributes and method are considere private except if the `pub` keyword is add at it's start. `int` is an alias for `int32`.

```sigil
class Image:
  pub src: string
  pub width: int
  pub height: int

  fn new(src: string) -> Image:
    self.src = src
    self.width = 1024
    self.height = 1024
```

```sigil
class Point:
  pub x: float32
  pub y: float32


class Square:
  pub vertices: list[Point]

  # Planned: varargs (`*args`) and throw/exception support.
  fn new(*args):
    if len(args) > 4:
      throw TooManyValuesException()
    self.vertices = args
```

## Decorators

Planned/reserved. The lexer recognizes `@`, but parser/analyzer support is pending.

Just like Python decorators are defined with the `@` at the beginning.

```sigil
@check_permission('admin')
fn record_file(file):
  f: File = file_handler(file)
  f.write('Hello')
  f.close()
```

## Pipe Operator

The pipe operator `|>` chains function operations. The left-hand value is forwarded as the **first argument** to the function on the right. All operations are atomic: the original variable remains unchanged. Pipelines over iterables are **lazy**; you must call `.collect()` to materialize.

### Rules

- `value |> f` is equivalent to `f(value)`.
- `value |> f(a, b)` is equivalent to `f(value, a, b)` — the piped value is inserted as the first argument.
- `iterable |> f` builds a lazy map: `iterable.map(f)`. Chaining composes lazily: `arr |> f |> g` is `arr.map(f).map(g)`.
- `.collect()` materializes a lazy iterable pipeline into an `array`, `list`, `set`, or other concrete collection.
- For arbitrary expressions on the right-hand side, use the explicit placeholder `_`:
  - `10 |> _ + 5 |> _ / 3` is equivalent to `(10 + 5) / 3`.
- Bare identifier rebound (e.g. `x * 2 |> x + 10`) is **not** allowed; use `_` instead.

### Examples

```sigil
fn multiply(x: int32) -> int32:
  x * 3

fn square(x: int32) -> int32:
  x ** 2

fn add(a: int32, b: int32) -> int32:
  a + b

let arr: array[int32] = ![1, 2, 3]

# Scalar: piped value becomes the first argument.
let y: int32 = 10 |> multiply
# y == 30

# Function call: piped value is inserted as the first argument.
let z: int32 = 10 |> add(5)
# z == 15

# Lazy chained map over an array; arr itself is unchanged.
let lazy_pipeline = arr |> multiply |> square

# Materialize the pipeline.
let n_arr: array[int32] = lazy_pipeline.collect()
# n_arr == [9, 36, 81]

# Arbitrary expressions require the explicit placeholder.
let total: int32 = 10 |> _ + 5 |> _ / 3
# total == 5
```
