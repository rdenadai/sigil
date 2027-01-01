---
sep: 025
status: implemented
proposed: 2026-09-11
approved: 2026-12-23
implemented: 2026-12-23
superseded-by:
categories: [memory, type-system]
depends-on: [002]
related: [024, 038]
---
# Linear and Affine Values

> **Status:** implemented. The compiler checks `linear` and `affine` variables on
> every path; see [Status](#status).

**Guide:** [Linear and Affine Variables](../lang/04-expert/13-linear-and-affine.md). **Example:** [`23-linear-types.sl`](../examples/04-expert/23-linear-types.sl).

## Overview

`linear` and `affine` before `let` or `const` ask the compiler to follow how a
variable is used up:

- **`affine`**: the value is given away or finished **at most once**, and never used
  after that.
- **`linear`**: the same, and it **must** happen: exactly once on every path.

```sigil
fn save(path: string, text: string) -> Result[None, IoError]:
    affine let file = try fs.create(path)
    try file.write(text)
    try file.close()
    return file.write('more')
    # error: `file` was finished by `close` above
```

```sigil
fn main() -> None:
    linear let tx = Transaction(connect())
    tx.execute('DELETE FROM old')
    # error at the end of `main`: `tx` is not finished;
    # call `commit` or `rollback`
```

A variable without these words works as today. The check happens at compile time,
and the program that runs has no extra code.

## Motivation

A Sigil file already closes itself when nothing refers to it
([SEP-056](056-files-and-io-buffers.md)), and memory is counted. So this SEP is
not about leaks of ordinary values. It covers mistakes that counting cannot see:

| Situation | Today |
|---|---|
| A method after `close()` | found when the program runs: `Err(Closed)` |
| A transaction that nobody commits | the work is lost in silence |
| An error of `close()` that nobody reads | an implicit close cannot report it |
| Memory from C ([SEP-038](038-ffi.md)) | a missing or a second `free` is not detected |
| A reply that must be sent once | a missing one hangs the other side |

### Other languages

| Language | How |
|---|---|
| Rust | every value without `Copy` is affine; `#[must_use]` warns about ignored ones |
| Swift | `~Copyable` types are affine, with `borrowing` and `consuming` parameters |
| C++ | `unique_ptr` and moves, but use after a move compiles |
| Haskell, Austral | linear types, exactly once |
| Python, Java | `with` and try-with-resources, by convention |

Those languages put the rule on the type, so everyone who uses the type has to
learn it. In Sigil the code that wants the check asks for it, one variable at a
time.

## Semantics

### What finishes a value

To the compiler, `file.write(...)` and `file.close()` are two method calls like any
other. The author of the class marks the ones that end the value:

```sigil
class Transaction:
    connection: Connection

    fn new(connection: Connection):
        self.connection = connection

    pub fn execute(self, command: string) -> Result[None, DbError]:
        return self.connection.run(command)

    @finishes
    pub fn commit(self) -> Result[None, DbError]:
        return self.connection.run('COMMIT')

    @finishes
    pub fn rollback(self) -> None:
        self.connection.run('ROLLBACK')
```

`@finishes` says: after this call, the value is done. It changes nothing in the
method and nothing for ordinary variables: `let tx` can call `commit` twice, as
today. Only a `linear` or `affine` variable pays attention to it, and a pure
function, where it counts as a change ([SEP-046](046-pure-functions.md)). In `std`, the
`close` methods have it, so most programs never write it.

A function names the parameter that it finishes:

```sigil
@finishes(buffer)
fn release(buffer: NativeBuffer) -> None:
    ...
```

A variable is **finished** by:

1. a method or function marked with `@finishes`;
2. `return`, which gives it to the caller;
3. storing it in a field, a collection, a tuple, or a record, which gives it to
   that value.

Everything else only **uses** it: other methods, ordinary functions, comparing,
printing, `match`. The variable is still there afterwards.

`let b = a` is an error for these variables. Two names for one value are what the
check exists to avoid.

### The part of the class and the part of the variable

A class is never linear or affine. There are two separate roles:

| Who | Writes | Says |
|---|---|---|
| the author of the class | `@finishes` on a method | "this method ends the object" |
| the code that uses the object | `linear let` or `affine let` | "check that I end this one correctly" |

The same class serves both kinds of code:

```sigil
let a = Transaction(bank)          # no check: works as today
affine let b = Transaction(bank)   # `b` cannot be used after `commit`
linear let c = Transaction(bank)   # and `commit` or `rollback` must be called
```

A class without any `@finishes` can also be used: then only `return` and storing the
value end the variable. With `linear let` and no method that ends it, the error says
so.

### Every path

The compiler follows each path from the declaration:

```sigil
linear let tx = Transaction(connection)
if ready:
    tx.commit()
# error: `tx` is finished only when `ready` is true
tx.rollback()
```

- For `linear`, the branches of an `if` or `match` must agree. A branch that leaves
  the function must have finished it before.
- For `affine`, a variable finished in one branch cannot be used after the branches.
- A loop cannot finish a variable declared outside of it, unless it then leaves
  the loop.
- `assert` and a stopped program end every obligation.

### Errors

`try` can leave the function, so with a `linear` variable not yet finished it is an
error:

```sigil
linear let tx = Transaction(connection)
try tx.execute('...')     # error: `tx` is not finished when this fails
```

This is the case that matters most, since work is lost exactly when something
fails. The usual shape is a function that does the work, where `try` is free, and
one that finishes:

```sigil
fn move_money(tx: Transaction) -> Result[None, DbError]:
    try tx.execute('UPDATE a ...')
    try tx.execute('UPDATE b ...')
    return Ok(None)

fn transfer(connection: Connection) -> Result[None, DbError]:
    linear let tx = Transaction(connection)
    return match move_money(tx):
        Ok(_) => tx.commit()
        Err(error) => tx.cancel(error)
```

`cancel` is another method with `@finishes`: it rolls back and returns
`Err(error)`. [SEP-024](024-regions.md#linear-variables) requires that
`errdefer tx.rollback()` satisfies the rule too.

For an `affine` variable, `try` is allowed.

### What is not allowed

- A closure cannot capture a `linear` or `affine` variable.
- It cannot be a module variable, because a path through the program cannot be
  followed there.
- It cannot be used after a call that performs a user effect, if it was declared
  before it. A handler can resume twice ([SEP-022](022-effects.md)), and the code after
  the call would then finish the value twice. `Blocking` is not affected.
- `linear` and `affine` do not go on classes, records, parameters, fields, or types.

A variable can be alive across `await`. A cancelled Task ends without finishing it,
like a stopped program.

### What the check does not promise

The rule belongs to the **variable**, not to the value:

- The value may have other names, from before or through an ordinary function that
  keeps it. The compiler does not follow those.
- Code that writes a plain `let` is not checked. The author of `Transaction` can
  document that it should be `linear`, but cannot force it.

So this finds mistakes inside a function. It is not a proof about the program.

## Rules in detail

The compiler rejects a program when it cannot follow a path. These rules say where.

### The declaration

- One name and a value: no destructuring, no `_`, no declaration without a value.
- The variable never gets another value: no `:=`, `+=`, or `++`.
- A module variable is an error ([E0371](034-structured-diagnostics.md)).

### `@finishes`

- It is the only `@` of its function. It names one parameter of the function, and a
  method takes no name: it always ends `self`. So a decorator cannot have the name
  `finishes`.
- It goes on functions, `async` functions, `extern 'C'` functions, methods, and
  methods of a protocol. It does not go on classes, `new`, or static methods.
- An override keeps the mark of the method that it replaces. An override that adds a
  mark is an error (E0377), since code that knows only the base class would not see it.
- The type of the variable decides. With a protocol, the method counts when the
  protocol marks it.
- A function value carries no mark: calling it only uses the variable.
- The call takes the variable itself. `(c ? a : b).close()` is an error, because
  it is not known which variable ended.
- An `async` call ends the variable when it runs, so it stands under `await` or
  `spawn`. A Task kept for later is an error.

### Giving the value away

| Code | What happens |
|---|---|
| `return tx`, `return Ok(tx)` | given to the caller |
| `self.tx := tx`, `[tx]`, `(tx, 1)`, `Name { tx: tx }` | stored |
| `items.append(tx)`, `insert`, `set`, `add` | stored |
| `Box(tx)`, `work(tx)` | only used: a constructor is a call like any other |
| `append` and `set` of the [persistent collections](053-persistent-collections.md) | only used: they are methods of ordinary classes |
| `clone(tx)`, `tx.clone()` | error: a copy ([SEP-058](058-core-protocols.md#cloning)) |
| `let b = tx`, `yield tx`, `resume tx`, `any(tx, x)`, a pattern that names the whole value | error: a second name |

A class that keeps the value gets it from a function, which says so in its header:

```sigil
@finishes(file)
fn logged(file: File) -> Log:
    return Log(file)

linear let file = try fs.create(path)
let log = logged(file)     # `Log(file)` alone leaves `file` open
```

A tuple, a list, or a record that is written only to be taken apart keeps nothing.
In `let ((a, _), n) = ((tx, 1), 2)`, in `match (tx, 1)`, and in `for x in [tx]`, a
name that gets `tx` is a second name, and without such a name `tx` is still open.

A ternary, `??`, `match`, a conversion, `try`, `min`, `max`, `abs`, and `spawn` give
one of their values on, so `let b = c ? tx : other` is a second name too.

### Values that nothing finishes

- An `Option` ends with `value?.close()`. Or keep it in a plain `let`, and pass the
  value of a `match` to a function that declares it `linear`. A `Union` works like that
  too.
- For a type that no method and no function ends, such as `Child` or `Task`, a plain
  `let` fits. `linear` then accepts only `return` and storing the value.

### Paths

- The arguments of a call are all ready before it starts. So `work(tx, tx.commit())`
  and `tx.add(tx.commit())` use `tx` after its end.
- A call that ends a variable runs once. With a [junction](019-junctions.md) as its
  argument, `tx.commit(any(1, 2))` would run for each member and end `tx` again, so
  that is an error, and so is `drop(tx, any('a', 'b'))` for `@finishes(tx)`. A call that
  takes the whole junction, or that only uses the variable, is allowed.
- The default of an omitted argument counts as if the call had that argument written.
  With `fn commit(self, at: int32 = now())`, where `now` performs a user effect,
  `tx.commit()` is the same error as `tx.commit(now())`.
- A guard of a `match` may not run, unless its pattern matches everything:
  `0 if tx.commit() > 5` is a path where `tx` stays open.
- The right side of `and`, `or`, and `??`, and the later parts of a chained
  comparison, may not run. A `linear` variable that ends there is an error.
  `value?.close()` ends the variable on both paths, since `None` has nothing to end.
- A loop is an error when it can run again after a turn that ended a variable from
  outside.
- `finally` runs from every place that leaves its `try`, and it can end the variable
  for all of them.
- `process.exit` ends every obligation, like `assert`.
- A pipeline that a `for` reads can fail and leave the function, as `try` does.
- The consumer of a generator can stop at any `yield`, so a `linear` variable cannot be
  open there.

### Effects

- Before a call that performs an effect, a `linear` variable must be finished. An
  `affine` one cannot be used after it.
- When a `handle` in the same function answers the effect, the variable is free again
  after the `handle`.
- A clause can perform an effect itself. A handler further out can then run the clause
  twice, and with it the code after the `handle`: this counts like a call after the
  `handle` that performs the effect.
- A handler clause, a lambda, and a local function are separate functions: they check
  their own variables, and cannot use the ones outside. `linear` variables of a clause
  must be finished before `resume`.

### Errors

`E0394` is a path that leaves a `linear` variable open, and `E0395` is every other
misuse. The compiler reports the first error of each variable, since the next ones
follow from it.

## Linear or affine

| Write | When | Example |
|---|---|---|
| `affine let` | using it again is a bug, forgetting is fine | a file, a socket, a token that works once |
| `linear let` | forgetting is a bug too | a transaction, a reply, memory from C |

## A complete program

A bank transfer. A transaction collects changes and must end with `commit` or
`rollback`, and a report goes to a file. Without `linear`, `affine`, and the
`@finishes` lines, this program runs today.

```sigil
import std.files.fs as fs
from std.files.io import IoError

record BankError:
    message: string

class Bank:
    pub balances: map[string, int64]

    fn new(balances: map[string, int64]):
        self.balances = balances

    pub fn begin(self) -> Transaction:
        return Transaction(self)

# An ordinary class. It only says which methods end a transaction.
class Transaction:
    bank: Bank
    changes: map[string, int64] = {}

    fn new(bank: Bank):
        self.bank = bank

    pub fn add(self, name: string, amount: int64) -> Result[None, BankError]:
        let balance = self.bank.balances.get(name, 0) + self.changes.get(name, 0)
        if balance + amount < 0:
            return Err(BankError { message: `{name} has only {balance}` })
        self.changes.set(name, self.changes.get(name, 0) + amount)
        return Ok(None)

    @finishes
    pub fn commit(self) -> string:
        for name in self.changes.keys():
            let balance = self.bank.balances.get(name, 0)
            self.bank.balances.set(name, balance + self.changes.get(name, 0))
        return 'done'

    @finishes
    pub fn rollback(self, reason: BankError) -> string:
        return `cancelled: {reason.message}`

# Uses the transaction. `try` is free here: this function does not have to end it.
fn move_money(tx: Transaction, source: string, target: string, amount: int64) -> Result[None, BankError]:
    try tx.add(source, -amount)
    try tx.add(target, amount)
    return Ok(None)

# Owns the transaction: every path ends it, once.
fn transfer(bank: Bank, source: string, target: string, amount: int64) -> string:
    linear let tx = bank.begin()
    return match move_money(tx, source, target, amount):
        Ok(_) => tx.commit()
        Err(reason) => tx.rollback(reason)

# A file may be forgotten, since it closes itself, but not used after `close`.
fn save(path: string, lines: list[string]) -> Result[None, IoError]:
    affine let file = try fs.create(path)
    for line in lines:
        try file.write_line(line)
    return file.close()

fn main() -> None:
    let bank = Bank({'ana': 100, 'bia': 20})
    let report = [transfer(bank, 'ana', 'bia', 70), transfer(bank, 'ana', 'bia', 70)]
    print(report)
    print(bank.balances)
    match save('report.txt', report):
        Ok(_) => print('saved')
        Err(error) => print(error.message)
```

It prints:

```text
[done, cancelled: ana has only 30]
{ana: 30, bia: 90}
saved
```

What each word is worth here, with the mistake it finds:

| Mistake | Error |
|---|---|
| `Err(reason) => reason.message` in `transfer` | "`tx` is not finished when the match takes `Err(reason)`; call `commit` or `rollback`" |
| `try move_money(tx, ...)` in `transfer` | "`tx` is not finished when this `try` leaves the function" |
| `tx.commit()` in `transfer`, then `tx.add('ana', 1)` | "`tx` was finished by `commit` above" |
| `let other = tx` | "`tx` is linear and cannot have a second name" |
| `file.write_line('end')` after `file.close()` in `save` | "`file` was finished by `close` above" |
| no `file.close()` in `save` | none: `file` is `affine`, and a file closes itself |

`move_money` receives `tx` as an ordinary parameter. It can call `add`, and `try` may
leave it early, because `transfer` is the function that has to end the transaction.

## Implementation

- **Parser:** `linear` or `affine` before `let` and `const`. The reserved form inside
  a type (`x: linear File`) is removed from the grammar. `@finishes` is an
  attribute of the compiler, like `@repr(C)` ([SEP-038](038-ffi.md)), and the only
  `@` that a method takes ([SEP-014](014-decorators.md)).
- **Analyzer:** one pass per function follows the state of each such variable
  (alive, finished, or different per path) through branches, loops, `match`, `try`,
  and `finally`. The declarations of the called functions are enough.
- **Code generation:** no change.
  A function without these words is not read again, and the cost for the others
  follows their size.
- **Diagnostics:** each error shows the declaration, the place that finished the
  variable, and the methods that can finish it, with the codes E0394 and E0395
  ([SEP-034](034-structured-diagnostics.md)).

## Alternatives considered

- **`linear class`**, where every value of a type has the rule. It gives a stronger
  promise, and the author of a type can force it. Rejected by the maintainer: it is
  confusing, because a class then behaves unlike the others in assignments,
  collections, generics, and inheritance.
- **Every call with the variable as an argument consumes it** (the earlier version of
  this SEP). It needs no mark, but `file.close()` would not count, since it is a
  method, and a helper that only reads the value would end it.
- **`consume self` in the parameter list**, as in Swift. It reads as if the method
  did something to `self`, and adds a word to the grammar for a rare case.
- **A word at the call** (`finish file.close()`). No mark in the class, but whoever
  forgets the word gets no check, which is the mistake to be found.
- **Only a warning for an ignored value**, like `#[must_use]`. Cheaper, but finds
  neither a second use nor a forgotten path.
- **Affine by default for everything**, as in Rust. Rejected: it changes every
  existing program and needs lifetimes.
- **A `with` statement.** It closes at the end of a block, and fits files. It does
  not say whether to commit or roll back. Both can exist.

## Decisions

- `linear` and `affine` go only on `let` and `const`.
- `try` with a `linear` variable not yet finished is an error. Nothing runs in
  secret: the program shows how each path ends.

## Dependencies

- [SEP-002](002-variables.md): `let` and `const`.
- [SEP-018](018-result-and-try.md): `try`.
- [SEP-022](022-effects.md): resuming more than once.

## Status

Implemented: the syntax, `@finishes`, and the check on every path. In `std`,
`File.close`, `net.close`, and `process.close` have the mark.

A test compares the check with a model that runs every path of random programs.

## See also

- [Variables](002-variables.md)
- [Functions](007-functions.md)
- [FFI](038-ffi.md)

## Revision history

### Update — 2026-12-28

- Recorded the dependency on bindings and linked regions and foreign calls for
  ownership review.
