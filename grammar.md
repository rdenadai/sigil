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
let b: byte = 10
let b: byte = b'\x0a'
```

- Byte literals (`b'...'`): byte literals use single-quoted raw bytes
prefixed with `b`:

```sigil
let newline: byte = b'\x0a'
let null: byte = b'\x00'
let ascii_a: byte = b'a'
```

The lexer keeps the body as written (escape pairs like `\x0a` are
preserved as two characters); the analyzer/codegen decode the escapes
when lowering. A bare `b` with no following `'` still lexes as
`IDENTIFIER('b')`, so `let b = 1` keeps working.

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

`++` and `--` are reserved. Implementation is planned post-codegen (tracked as M43). Use explicit assignment (`x = x + 1`) until then.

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

Compound assignment operators are parsed and preserve their operator in the
assignment AST. `:=` is the walrus form: it assigns a value while producing
the assigned expression value for the surrounding expression.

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

`in`, `not in`, `is`, and `is not` are parsed comparison expressions. Analyzer
and codegen define their runtime semantics.

| Operator | Description                                                        | Example    |
| -------- | ------------------------------------------------------------------ | ---------- |
| in       | Returns True if a sequence with the specified value is present     | x in y     |
| not in   | Returns True if a sequence with the specified value is not present | x not in y |

### Bitwise Operators

Bitwise and shift operators are parsed with the precedence shown below. Unary
`~` is also parsed; analyzer and codegen define type rules.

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
| `\|>`                                                            | Pipe (lowest precedence; left-nested)                |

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

## Range expressions

`..` and `..=` produce a `RANGE_EXPRESSION` node that you can iterate with
`for ... in ...:` or assign to a variable. Reverse bounds are accepted;
the step direction is inferred when the range is iterated.

```sigil
for i in 0..3:           # visits 0, 1, 2
  print(i)

for i in 0..=3:          # visits 0, 1, 2, 3
  print(i)

for i in 3..0:           # reverse; iterates backward
  print(i)

let r: int32 = 1..10     # range as a first-class expression
```

`..<` (half-open) is rejected — use `n..` and stop before `n`.

## Loops

### loop infinitely

```sigil
loop:
  ...
```

### loop with clause

Conditional loop clauses are supported:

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

# Zero-arg lambdas:
const always_true = lambda => true
const always_true_v2 = λ => true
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

### Return

`return` may carry a value or stand alone. A `fn` body whose last expression is non-`return` is also accepted.

```sigil
fn double(x: int32) -> int32:
  return x * 2

fn triple(x: int32) -> int32:
  x * 3              # implicit last expression

fn exit_zero() -> none:
  return              # bare return; exits with none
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

Decorators attach to the following declaration. Analyzer/codegen behavior is
still pending.

Just like Python decorators are defined with the `@` at the beginning.

```sigil
@check_permission('admin')
fn record_file(file):
  f: File = file_handler(file)
  f.write('Hello')
  f.close()
```

## Imports

`import` loads a module namespace. `from ... import ...` selects specific
names, and `as` aliases an imported name.

```sigil
import math
import stdlib.math
from math import sqrt
from math import sqrt as root
```

## Match

Match uses an indented list of Rust-style expression arms. `_` is the wildcard
pattern. Analyzer exhaustiveness and result typing remain future work.

```sigil
match value:
  0 => 'zero'
  1 => 'one'
  _ => 'other'
```

## Loop Control

`break` and `continue` are valid inside loop bodies. Analyzer validation of
loop context remains future work.

```sigil
loop:
  if done:
    break
  continue
```

## Pipe Operator

The pipe operator `|>` chains function operations. The left-hand value is forwarded as the **first argument** to the function on the right. All operations are atomic: the original variable remains unchanged. **Status:** parser support shipped (2026-09-07); the `.collect()` lower-to-LazyList is still open (analyzer/codegen).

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

# Without a placeholder, RHS must be a bare identifier or call.
let doubled: int32 = 2 |> double   # doubled == double(2)

# For arbitrary RHS expressions use the `_` placeholder.
let total: int32 = 1 |> _ * 2 |> _ + 3   # total == 5
```
