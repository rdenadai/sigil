---
sep: 025
status: proposed
proposed: 2026-09-11
approved:
implemented:
superseded-by:
---
# Linear and Affine Values

> **Status:** proposed. Nothing on this page is implemented. The words `linear`
> and `affine` are reserved.

## Overview

Some values must be finished: a transaction is committed or rolled back, memory
from C is freed, a request gets one answer. Forgetting it is a bug, and so is
doing it twice. A `linear` class makes both a compile error:

```sigil
linear class Transaction:
    connection: Connection

    fn new(connection: Connection):
        self.connection = connection

    pub fn execute(self, command: string) -> Result[None, DbError]:
        return self.connection.run(command)

    pub fn commit(consume self) -> Result[None, DbError]:
        return self.connection.run('COMMIT')

    pub fn rollback(consume self) -> None:
        self.connection.run('ROLLBACK')

fn main() -> None:
    let tx = Transaction(connect())
    tx.execute('DELETE FROM old')
    tx.commit()
    tx.execute('DELETE FROM new')   # error: `tx` was consumed by `commit` above
```

Without the `commit`, the error is at the end of `main`: "`tx` is not consumed;
call `commit` or `rollback`".

The words also go on a variable, for a value of an ordinary type. The code that
uses the value then asks for the check:

```sigil
fn save(path: string, text: string) -> Result[None, IoError]:
    affine let file = try fs.create(path)
    try file.write(text)
    try file.close()
    return file.write('more')    # error: `file` was consumed by `close` above
```

- A **linear** value is consumed **exactly once**.
- An **affine** value is consumed **at most once**. It may be forgotten.

The check happens at compile time. The program that runs has no extra code.

## Motivation

A Sigil file already closes itself when nothing refers to it
([SEP-056](056-files-and-io-buffers.md)), and memory is counted. So this SEP is
not about leaks of ordinary values. It covers what counting cannot:

| Situation | Today |
|---|---|
| A transaction that nobody commits | the work is lost in silence |
| A method after `close()` | found when the program runs: `Err(closed)` |
| Memory from C ([SEP-038](038-ffi.md)) | a missing or a second `free` is not detected |
| A reply that must be sent once | a missing one hangs the other side |
| An object with steps (open, then login, then send) | nothing stops a wrong order |

### Other languages

| Language | How |
|---|---|
| Rust | every value without `Copy` is affine; `Drop` runs at the end; `#[must_use]` warns |
| Swift | `~Copyable` types are affine, with `borrowing` and `consuming` parameters |
| C++ | `unique_ptr` and moves, but use after a move compiles |
| Haskell | linear arrows, `a %1 -> b` |
| Austral | linear types, exactly once, checked at compile time |
| Python, Java | `with` and try-with-resources, by convention |

Rust applies its rule to all values, and pays with lifetimes and a hard first
month. This SEP takes the Swift way: ordinary values stay as they are, and only
a class or a variable that asks for the rule gets it.

## Semantics

### On a class and on a variable

| | On the class | On the variable |
|---|---|---|
| Written by | the author of the type | the code that uses the value |
| Applies to | every value of the class | this one variable |
| Protects | the value, wherever it goes | the name, in this function |
| For | transactions, replies, memory from C | a `File`, a socket, a large list |

**On a class**, nobody can forget the rule, and the code that uses it needs no new
word:

```sigil
linear class Reply:
    pub fn send(consume self, text: string) -> None:
        ...

affine class Ticket:
    pub fn redeem(consume self) -> int64:
        ...

fn answer(reply: Reply, ticket: Ticket) -> None:
    ...
```

**On a variable**, any type can be used:

```sigil
fn copy_all(source: string, target: string) -> Result[None, IoError]:
    let text = try fs.read_text(source)
    linear let output = try fs.create(target)
    let written = output.write(text)               # borrows
    return finish(output, written)                 # gives it away

fn finish(consume file: File, written: Result[None, IoError]) -> Result[None, IoError]:
    let closed = file.close()
    return match written:
        Ok(_) => closed
        Err(error) => Err(error)
```

`linear let` makes the function close the file and see the error of `close()`,
which an implicit close cannot report. `affine let` only forbids using the file
after `close()`.

Rules for a variable:

- `linear` and `affine` go before `let` or `const`: `affine const token = ...`.
- Moving the value to another variable needs a word there too:
  `linear let b = a`. With a plain `let b = a` the rule would be lost, so it is an
  error. A linear value cannot move to an affine variable.
- An ordinary value may already have other names. The check follows this name and
  not the others: it finds mistakes in this function, and does not prove that
  nobody else has the value. Only a class can promise that.
- On a value of a linear class the word is allowed and changes nothing. `affine let`
  on a linear class is an error, because it would weaken the rule.

### Borrowing and consuming

A function receives a linear value in one of two ways:

```sigil
fn log_state(tx: Transaction) -> None:             # borrows
fn finish(consume tx: Transaction) -> None:        # takes it
```

- **Borrow** (the default): the function can call methods and pass the value on
  as a borrow. It cannot consume, store, or return it. The caller still has it.
- **Consume**: the function becomes responsible, and must consume the value in its
  turn. The caller can no longer use it.

The same holds for `self`. A method with `consume self` ends the value: inside it,
the fields are free to be used, and leaving the method is the end. That is the only
place where a linear value stops existing.

`consume` works in ordinary classes and for ordinary types too. It matters only to a
value under the rule: `File.close` becomes `close(consume self)`, which changes
nothing for `let file`, and lets `linear let file` know that `close` finishes it.

A call looks the same in both cases. The declaration and the error message say
which one it is, and the editor can show it.

### What consumes a value

- passing it to a `consume` parameter, or calling a `consume self` method;
- returning it;
- giving it to another variable: `let b = a` moves a value of a linear class, and
  `linear let b = a` moves one from a linear variable; `a` is finished;
- storing it in a field of a linear class, in the constructor.

### Every path

The compiler follows each path from the creation of the value, the same way for a
class and for a variable:

```sigil
if ready:
    tx.commit()
# error: `tx` is consumed only when `ready` is true
tx.rollback()
```

- The branches of an `if` or `match` must agree. A branch that leaves the function
  does not count.
- A loop cannot consume a value created outside of it, unless it then leaves the
  loop.
- `assert` and a stopped program end every obligation.

### Errors

`try` leaves the function early, so it is an error while a linear value is alive:

```sigil
let tx = Transaction(connection)
try tx.execute('...')     # error: `tx` is not consumed when this fails
```

This is the case that matters most, since work is lost exactly when something
fails. The usual shape is a function that borrows, where `try` is free, and one
that finishes:

```sigil
fn move_money(tx: Transaction) -> Result[None, DbError]:
    try tx.execute('UPDATE a ...')
    try tx.execute('UPDATE b ...')
    return Ok(None)

fn transfer(connection: Connection) -> Result[None, DbError]:
    let tx = Transaction(connection)
    return match move_money(tx):
        Ok(_) => tx.commit()
        Err(error) => tx.cancel(error)
```

`cancel` is a method with `consume self` that rolls back and returns `Err(error)`.
When `defer` exists ([SEP-024](024-regions.md)), `errdefer tx.rollback()` will
satisfy the rule too.

For an affine value `try` is allowed: the value is dropped.

### Where linear values can live

| Place | Allowed |
|---|---|
| variables, parameters, results | yes |
| `Option[T]` and `Result[T, E]` | yes; the whole value is then linear, and `match` or `try` moves the inside out |
| fields of a linear or affine class | yes; a linear field needs a linear class |
| lists, sets, maps, arrays, tuples, records | no, later |
| module variables, closures, junctions | no |
| a type parameter `T` | no, later |
| conversion to an ordinary base class or a protocol | no: the rule would be lost |

A subclass of a linear class is linear. A linear class cannot extend an ordinary
one, because the ordinary one lets a copy of the reference escape. Linear values
have no `clone`, and are never set elements or map keys.

### Effects and async

A handler can resume a computation twice ([SEP-022](022-effects.md)), which would
consume a value twice. A linear or affine value cannot be alive across a call that
performs a user effect. `Blocking` is not affected.

A value can be alive across `await`, and a Task can receive one. A cancelled Task
ends without finishing it, like a stopped program. The guide says so clearly: the
rule covers the paths of the code, not cancellation.

### Steps in order

Consuming one type and returning another describes a protocol of steps:

```sigil
linear class Handshake:
    pub fn login(consume self, user: string) -> Result[Session, NetError]:
        ...

linear class Session:
    pub fn send(self, text: string) -> Result[None, NetError]:
        ...
    pub fn quit(consume self) -> None:
        ...
```

`send` before `login` is impossible to write, and so is a session without `quit`.

## Linear or affine

Use `linear` when forgetting is a bug (a transaction, a reply). Use `affine` when
only the second use is (a token that works once, a buffer given away). Both share
one checker: affine skips the question at the end of each path.

The types of `std` stay ordinary. A `File` can be shared, kept in a list, and
forgotten, which is the right choice for most programs. A program that wants more
writes `linear let` or `affine let`.

## Implementation

- **Parser:** `linear` or `affine` before `class`, `let`, and `const`, and `consume`
  before a parameter or `self`. `consume` is a word only in that place, so it stays
  free as a name. The reserved form inside a type (`x: linear File`) is removed from
  the grammar.
- **Analyzer:** one pass per function follows the state of each linear variable
  (alive, consumed, or different per path) through branches, loops, `match`, `try`,
  and `finally`. It is local: the declarations of the called functions are enough.
- **Code generation:** no change is needed. Skipping the counting of moved values
  is a later optimization.
- **Diagnostics:** each error shows where the value was created, where it was
  consumed, and the methods that can finish it.
  [SEP-034](034-structured-diagnostics.md) reserves the place of the codes.

A program without these words is not affected.

## Phasing

1. `linear` and `affine` on variables and classes, `consume` parameters, the check
   on every path, `Option` and `Result`, and `consume self` in the `close` methods
   of `std`.
2. Fields of linear classes, and memory from C as an example of the guide.
3. Lists and other collections that move their elements in and out, and type
   parameters that accept linear types.
4. Moves without counting, and moves to a worker without a copy
   ([SEP-045](045-workers-and-isolates.md)).

## Alternatives considered

- **Only on the variable** (the earlier version). The author of `Transaction` could
  force nobody to finish it, and the rule was lost in the first function with an
  ordinary parameter.
- **Only on the class.** Then `File` would have to be linear for everybody or for
  nobody.
- **Only a warning for an ignored value**, like `#[must_use]`. Much cheaper, and
  catches `begin()` alone on a line, but neither a second use nor a forgotten path.
- **Affine by default for everything**, as in Rust. Rejected: it changes every
  existing program and needs lifetimes.
- **Consume by default, borrow with a word** (the earlier version). Most calls
  borrow, so the common case would need the extra word.
- **A `with` statement.** It closes at the end of a block, and fits files. It does
  not say whether to commit or roll back, and does not catch a later use. Both can
  exist.
- **Doing nothing.** Reasonable: files, sockets, and memory already release
  themselves. The gain is for libraries of databases, protocols, and C.

## Decisions

- `linear` and `affine` exist on classes and on variables, from the first phase.

## Open questions

- Is `consume` the right word? `take` is a pipeline function, `move` is familiar
  from C++ and Rust, and `linear self` would need no new word.
- Should a `try` with a linear value alive be an error, as proposed, or should the
  class name a method that runs then?

## Dependencies

- [SEP-012](012-classes.md): classes and constructors.
- [SEP-018](018-result-and-try.md): `try` and `finally`.
- [SEP-022](022-effects.md): resuming more than once.

Optional: [SEP-024](024-regions.md) for `errdefer`, [SEP-058](058-core-protocols.md)
for `Closeable`, whose `close` could consume, and
[SEP-047](047-design-by-contract.md), which checks at run time what a type cannot
say.

## Status

Proposed. The checker and the syntax are not implemented.

## See also

- [Variables](002-variables.md)
- [Functions](007-functions.md)
- [Classes](012-classes.md)
- [Regions and cleanup](024-regions.md)
- [FFI](038-ffi.md)
